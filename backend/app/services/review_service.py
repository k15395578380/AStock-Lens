"""每日盘后复盘引擎：
聚合大盘指数、两市成交额、涨跌分布、涨跌停/炸板/昨日涨停溢价、0-100℃ 情绪温度计、
行业/概念热力图、当日主线题材自动识别、短线连板梯队、北向与主力资金流向、自选股表现汇总及 AI 复盘长文。
"""
from __future__ import annotations

import concurrent.futures
import logging
import re
from collections import Counter
from datetime import datetime
from typing import Any

import akshare as ak
import pandas as pd
from sqlalchemy import desc, select

from ..datasource.akshare_source import parse_cn_num, source
from ..db import NewsItem, Report, SessionLocal
from ..market_store import classify_board
from . import cache, llm
from .etf_flow_service import get_etf_flow_overview
from .intraday_snapshot_service import get_prev_day_turnover_fallback
from .market_calendar import is_trade_date, latest_trade_date, market_phase_label, recent_trade_dates
from .review_catalyst_service import extract_market_catalysts_async
from .ths_industry_service import get_stock_industry_map, get_ths_industry_stocks
from .utils import clean_json, safe_round

REVIEW_TARGET_INDICES = ("sh000001", "sz399106", "sh000680", "sz399006", "sh000300", "sh000688")

log = logging.getLogger(__name__)


def _fmt_seal_time(val: Any) -> str:
    s = str(val or "").strip().replace(":", "")
    if len(s) == 5:
        s = "0" + s
    if len(s) >= 6 and s[:6].isdigit():
        return f"{s[:2]}:{s[2:4]}:{s[4:6]}"
    return str(val or "--")


def _compute_sentiment_temp(
    up_cnt: int,
    down_cnt: int,
    zt_non_st: int,
    dt_non_st: int,
    seal_rate: float,
    prev_zt_avg_pct: float | None,
    max_board: int,
) -> dict[str, Any]:
    total = max(1, up_cnt + down_cnt)
    up_ratio = up_cnt / total  # 0 ~ 1

    # 分项加权（满分 100）
    s_breadth = min(30.0, max(0.0, up_ratio * 34.0))
    s_zt = min(25.0, zt_non_st / 3.5)
    s_dt_penalty = min(18.0, dt_non_st * 0.9)
    s_seal = min(15.0, max(0.0, (seal_rate - 40.0) * 0.35))
    s_height = min(15.0, max_board * 2.5)
    prem = prev_zt_avg_pct if prev_zt_avg_pct is not None else 1.0
    s_prem = min(15.0, max(-8.0, (prem + 2.0) * 2.5))

    raw = s_breadth + s_zt + s_seal + s_height + s_prem - s_dt_penalty
    temp = int(round(max(5.0, min(98.0, raw))))

    if temp >= 80:
        stage = "高潮偏热（留意次日分歧兑现）"
        color = "#cf1322"
    elif temp >= 62:
        stage = "多头活跃（积极围绕主线做多）"
        color = "#f5222d"
    elif temp >= 45:
        stage = "震荡轮动（重结构轻指数，买跌不追高）"
        color = "#fa8c16"
    elif temp >= 28:
        stage = "低温防守（控制仓位，聚焦高股息/核心前排）"
        color = "#1677ff"
    else:
        stage = "情绪冰点（恐慌宣泄尾声，观察先手试错信号）"
        color = "#0958d9"

    return {
        "temperature": temp,
        "stage": stage,
        "color": color,
        "up_ratio_pct": round(up_ratio * 100, 1),
        "seal_rate_pct": round(seal_rate, 1),
        "prev_zt_premium_pct": safe_round(prev_zt_avg_pct, 2),
        "max_board": max_board,
    }


def build_market_review_data(target_date: str | None = None, force: bool = False) -> dict[str, Any]:
    latest_td = latest_trade_date()
    date_str = target_date or latest_td
    phase = market_phase_label()

    # 若请求历史日期且数据库已存快照，且未强制刷新，直接读取快照
    if not force:
        with SessionLocal() as s:
            saved = s.execute(
                select(Report).where(Report.kind == "market_review", Report.ref == "daily", Report.date == date_str)
            ).scalar_one_or_none()
            # 对于非今日历史复盘，或今日收盘后已生成的有效快照（indices非空），可直接复用
            if saved and saved.data and saved.data.get("indices") and (date_str < latest_td or not phase["is_market_open"]):
                out = dict(saved.data)
                has_6_idx = any(str(x.get("symbol") or "") == "sh000680" for x in (out.get("indices") or []))
                if has_6_idx or date_str < latest_td:
                    out["ai_report"] = {
                        "content": saved.ai_text or "",
                        "model": saved.ai_model or "",
                        "updated_at": saved.updated_at.strftime("%Y-%m-%d %H:%M:%S") if saved.updated_at else "",
                    } if saved.ai_text else None
                    if out.get("prev_turnover_yi") is None:
                        prev_yi = get_prev_day_turnover_fallback(date_str)
                        tot_yi = out.get("total_turnover_yi")
                        out["prev_turnover_yi"] = prev_yi
                        out["turnover_diff_yi"] = round(tot_yi - prev_yi, 1) if (tot_yi and prev_yi) else None
                        out["turnover_diff_pct"] = round((tot_yi - prev_yi) / prev_yi * 100.0, 2) if (tot_yi and prev_yi and prev_yi > 0) else None
                    ths_ind_map = get_stock_industry_map()
                    for tier in (out.get("ladder") or []):
                        for st in (tier.get("stocks") or []):
                            full_ind = ths_ind_map.get(str(st.get("code") or "").zfill(6))
                            if full_ind and st.get("industry") != full_ind:
                                old_ind = str(st.get("industry") or "")
                                st["industry"] = full_ind
                                if old_ind and old_ind in str(st.get("zt_reason") or ""):
                                    st["zt_reason"] = str(st["zt_reason"]).replace(old_ind, full_ind, 1)
                    out.update(_build_review_extras(out, force=force))
                    return clean_json(out)

    ttl_sec = 90 if (date_str == latest_td and phase["is_market_open"]) else 1800

    # 并发采集复盘所需数据源
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        f_idx = pool.submit(lambda: cache.cached("review:index_spot", ttl=ttl_sec, fn=source.index_spot))
        f_ind = pool.submit(lambda: cache.cached("review:industry_boards", ttl=ttl_sec, fn=source.industry_boards))
        f_con = pool.submit(lambda: cache.cached("review:concept_boards", ttl=ttl_sec, fn=source.concept_boards))
        f_zt = pool.submit(lambda: cache.cached(f"review:zt:{date_str}", ttl=ttl_sec, fn=lambda: source.limit_up_pool(date_str)))
        f_dt = pool.submit(lambda: cache.cached(f"review:dt:{date_str}", ttl=ttl_sec, fn=lambda: source.limit_down_pool(date_str)))
        f_zb = pool.submit(lambda: cache.cached(f"review:zb:{date_str}", ttl=ttl_sec, fn=lambda: source.broken_pool(date_str)))
        f_pzt = pool.submit(lambda: cache.cached(f"review:pzt:{date_str}", ttl=ttl_sec, fn=lambda: source.prev_limit_up_pool(date_str)))
        f_act = pool.submit(lambda: cache.cached("review:activity", ttl=ttl_sec, fn=source.market_activity))
        f_hsgt = pool.submit(lambda: cache.cached("review:hsgt", ttl=600, fn=source.hsgt_summary))
        f_ff = pool.submit(lambda: cache.cached("review:ff_ind", ttl=ttl_sec, fn=source.fund_flow_all))

        def _res(fut: concurrent.futures.Future, name: str) -> pd.DataFrame:
            try:
                r = fut.result(timeout=18)
                return r if isinstance(r, pd.DataFrame) else pd.DataFrame()
            except Exception as e:
                log.warning("复盘子项 [%s] 获取异常: %s", name, e)
                return pd.DataFrame()

        idx_df = _res(f_idx, "指数")
        ind_df = _res(f_ind, "行业板块")
        con_df = _res(f_con, "概念板块")
        zt_df = _res(f_zt, "涨停池")
        dt_df = _res(f_dt, "跌停池")
        zb_df = _res(f_zb, "炸板池")
        pzt_df = _res(f_pzt, "昨日涨停池")
        act_df = _res(f_act, "赚钱效应")
        hsgt_df = _res(f_hsgt, "沪深港通")
        ff_df = _res(f_ff, "个股资金流")

    # 1. 固定 6 大核心指数（上证综指、深证综指、科创综指、创业板指、沪深300、科创50）与两市成交额
    raw_idx_map: dict[str, dict[str, Any]] = {}
    sh_amt = sz_amt = 0.0
    for _, r in idx_df.iterrows():
        nm = str(r.get("name") or "")
        sym = str(r.get("symbol") or "").lower()
        amt = float(r.get("amount") or 0.0)
        if "上证" in nm or sym == "sh000001":
            sh_amt = amt
        elif "深证成指" in nm or sym == "sz399001":
            sz_amt = amt
        item = {
            "symbol": sym,
            "code": str(r.get("code") or sym[-6:] or ""),
            "name": nm,
            "price": safe_round(r.get("price"), 2),
            "pct": safe_round(r.get("pct"), 2),
            "chg": safe_round(r.get("chg"), 2),
            "amount_yi": safe_round(amt / 1e8, 1) if amt else None,
        }
        if sym:
            raw_idx_map[sym] = item
    indices: list[dict[str, Any]] = [raw_idx_map[s] for s in REVIEW_TARGET_INDICES if s in raw_idx_map]
    if not indices:
        indices = list(raw_idx_map.values())[:6]
    total_turnover_yi = safe_round((sh_amt + sz_amt) / 1e8, 1) if (sh_amt + sz_amt) > 0 else None

    # 2. 涨跌家数统计（优先乐咕，次选同花顺行业汇总）
    up_cnt = down_cnt = flat_cnt = 0
    if not act_df.empty and "item" in act_df.columns and "value" in act_df.columns:
        act_map = {str(k).strip(): parse_cn_num(v) for k, v in zip(act_df["item"], act_df["value"])}
        up_cnt = int(act_map.get("上涨") or 0)
        down_cnt = int(act_map.get("下跌") or 0)
        flat_cnt = int(act_map.get("平盘") or 0)
    if (up_cnt + down_cnt) == 0 and not ind_df.empty and "up" in ind_df.columns:
        up_cnt = int(ind_df["up"].sum())
        down_cnt = int(ind_df["down"].sum())

    # 3. 涨跌停与连板梯队解析
    ladder_map: dict[int, list[dict[str, Any]]] = {}
    zt_industry_counter: Counter[str] = Counter()
    zt_non_st = 0
    max_board = 1

    if not zt_df.empty:
        c_code = next((c for c in zt_df.columns if "代码" in str(c)), "代码")
        c_name = next((c for c in zt_df.columns if "名称" in str(c)), "名称")
        c_pct = next((c for c in zt_df.columns if "涨跌幅" in str(c)), None)
        c_price = next((c for c in zt_df.columns if "最新价" in str(c)), None)
        c_turn = next((c for c in zt_df.columns if "换手率" in str(c)), None)
        c_fseal = next((c for c in zt_df.columns if "首次封板" in str(c)), None)
        c_zb_n = next((c for c in zt_df.columns if "炸板次数" in str(c)), None)
        c_streak = next((c for c in zt_df.columns if "连板数" in str(c)), None)
        c_ind = next((c for c in zt_df.columns if "所属行业" in str(c)), None)
        c_stat = next((c for c in zt_df.columns if "涨停统计" in str(c)), None)
        c_seal_amt = next((c for c in zt_df.columns if "封板资金" in str(c)), None)

        ths_ind_map = get_stock_industry_map()
        for _, r in zt_df.iterrows():
            code = str(r.get(c_code, "")).zfill(6)
            name = str(r.get(c_name, "")).strip()
            if "ST" in name.upper():
                continue
            zt_non_st += 1
            streak = int(parse_cn_num(r.get(c_streak)) or 1) if c_streak else 1
            max_board = max(max_board, streak)
            raw_ind = str(r.get(c_ind) or "").strip()
            ind_name = ths_ind_map.get(code) or (raw_ind if raw_ind != "nan" else "")
            if ind_name and ind_name != "nan":
                zt_industry_counter[ind_name] += 1
            seal_yuan = parse_cn_num(r.get(c_seal_amt)) if c_seal_amt else None
            b_type = classify_board(code, name)
            first_seal_str = _fmt_seal_time(r.get(c_fseal)) if c_fseal else "--"
            zb_cnt_stock = int(parse_cn_num(r.get(c_zb_n)) or 0) if c_zb_n else 0
            zt_stat_str = str(r.get(c_stat) or "").strip() if c_stat else ""
            reason_parts = [p for p in (ind_name, zt_stat_str, f"{first_seal_str[:5]}首封" if first_seal_str != "--" else "") if p and p != "nan"]
            if zb_cnt_stock > 0:
                reason_parts.append(f"炸板{zb_cnt_stock}次")
            ladder_map.setdefault(streak, []).append({
                "code": code,
                "name": name,
                "board_tag": "20cm" if "20%" in b_type else ("30cm" if "30%" in b_type else "10cm"),
                "streak": streak,
                "price": safe_round(r.get(c_price), 2) if c_price else None,
                "pct": safe_round(r.get(c_pct), 2) if c_pct else None,
                "turnover": safe_round(r.get(c_turn), 2) if c_turn else None,
                "first_seal": first_seal_str,
                "broken_count": zb_cnt_stock,
                "seal_funds_wan": safe_round(seal_yuan / 1e4, 0) if seal_yuan else None,
                "industry": ind_name or "综合",
                "zt_stat": zt_stat_str,
                "zt_reason": " · ".join(reason_parts) if reason_parts else (ind_name or "板块联动涨停"),
            })

    dt_non_st = 0
    if not dt_df.empty:
        c_dn = next((c for c in dt_df.columns if "名称" in str(c)), None)
        if c_dn:
            dt_non_st = int((~dt_df[c_dn].astype(str).str.upper().str.contains("ST")).sum())
        else:
            dt_non_st = len(dt_df)

    broken_cnt = len(zb_df) if not zb_df.empty else 0
    seal_rate = (zt_non_st / (zt_non_st + broken_cnt) * 100.0) if (zt_non_st + broken_cnt) > 0 else 70.0

    prev_zt_avg_pct = None
    if not pzt_df.empty:
        c_ppct = next((c for c in pzt_df.columns if "涨跌幅" in str(c)), None)
        if c_ppct:
            s_vals = pd.to_numeric(pzt_df[c_ppct], errors="coerce").dropna()
            if len(s_vals) > 0:
                prev_zt_avg_pct = safe_round(float(s_vals.mean()), 2)

    sentiment = _compute_sentiment_temp(
        up_cnt=up_cnt,
        down_cnt=down_cnt,
        zt_non_st=zt_non_st,
        dt_non_st=dt_non_st,
        seal_rate=seal_rate,
        prev_zt_avg_pct=prev_zt_avg_pct,
        max_board=max_board,
    )

    # 组装连板梯队（从高板到首板，首板展示封单前 12 名）
    ladder: list[dict[str, Any]] = []
    for st in sorted(ladder_map.keys(), reverse=True):
        stocks = sorted(
            ladder_map[st],
            key=lambda x: (-(x.get("seal_funds_wan") or 0), x.get("first_seal") or "99:99:99"),
        )
        ladder.append({
            "streak": st,
            "label": f"{st}连板" if st >= 2 else "首板核心前排",
            "total_count": len(stocks),
            "stocks": stocks if st >= 2 else stocks[:15],
        })

    # 4. 行业与概念板块榜单 + 热力图 + 当日主线题材识别
    ind_top: list[dict[str, Any]] = []
    ind_bottom: list[dict[str, Any]] = []
    treemap_data: list[dict[str, Any]] = []
    if not ind_df.empty and "pct" in ind_df.columns:
        ind_sorted = ind_df.dropna(subset=["pct"]).sort_values("pct", ascending=False)

        def _fmt_board(r: pd.Series) -> dict[str, Any]:
            nm = str(r.get("name") or "")
            return {
                "name": nm,
                "pct": safe_round(r.get("pct"), 2),
                "amount_yi": safe_round((r.get("amount") or 0) / 1e8, 1) if r.get("amount") else None,
                "net_inflow_yi": safe_round((r.get("net_inflow") or 0) / 1e8, 2) if r.get("net_inflow") is not None else None,
                "up": int(r.get("up") or 0),
                "down": int(r.get("down") or 0),
                "leader": str(r.get("leader") or ""),
                "leader_pct": safe_round(r.get("leader_pct"), 2),
                "zt_count": zt_industry_counter.get(nm, 0),
            }

        ind_top = [_fmt_board(r) for _, r in ind_sorted.head(12).iterrows()]
        ind_bottom = [_fmt_board(r) for _, r in ind_sorted.tail(8).sort_values("pct").iterrows()]
        for _, r in ind_sorted.head(36).iterrows():
            amt_yi = safe_round((r.get("amount") or 1e9) / 1e8, 1) or 10.0
            treemap_data.append({
                "name": str(r.get("name") or ""),
                "value": max(5.0, amt_yi),
                "pct": safe_round(r.get("pct"), 2) or 0.0,
                "leader": str(r.get("leader") or ""),
                "net_inflow_yi": safe_round((r.get("net_inflow") or 0) / 1e8, 2),
            })

    con_top: list[dict[str, Any]] = []
    con_bottom: list[dict[str, Any]] = []
    if not con_df.empty and "pct" in con_df.columns:
        con_sorted = con_df.dropna(subset=["pct"]).sort_values("pct", ascending=False)

        def _fmt_con(r: pd.Series) -> dict[str, Any]:
            return {
                "name": str(r.get("name") or ""),
                "pct": safe_round(r.get("pct"), 2),
                "net_inflow_yi": safe_round((r.get("net_inflow") or 0) / 1e8, 2) if r.get("net_inflow") is not None else None,
                "count": int(r.get("count") or 0) if pd.notna(r.get("count")) else None,
                "leader": str(r.get("leader") or ""),
                "leader_pct": safe_round(r.get("leader_pct"), 2),
            }

        con_top = [_fmt_con(r) for _, r in con_sorted.head(12).iterrows()]
        con_bottom = [_fmt_con(r) for _, r in con_sorted.tail(8).sort_values("pct").iterrows()]

    # 当日主线题材识别（结合行业涨停集中度 + 涨幅 + 资金净流入综合打分）
    main_themes: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    candidates: list[dict[str, Any]] = []
    for b in ind_top[:8]:
        strength = (b["pct"] or 0) * 12 + (b["zt_count"] or 0) * 8 + max(0.0, (b["net_inflow_yi"] or 0) * 1.5)
        candidates.append({
            "name": b["name"],
            "kind": "核心行业主线",
            "pct": b["pct"],
            "net_inflow_yi": b["net_inflow_yi"],
            "zt_count": b["zt_count"],
            "leader": b["leader"],
            "leader_pct": b["leader_pct"],
            "strength": round(strength, 1),
        })
    for c_item in con_top[:8]:
        strength = (c_item["pct"] or 0) * 11 + max(0.0, (c_item["net_inflow_yi"] or 0) * 1.5)
        candidates.append({
            "name": c_item["name"],
            "kind": "强势概念题材",
            "pct": c_item["pct"],
            "net_inflow_yi": c_item["net_inflow_yi"],
            "zt_count": None,
            "leader": c_item["leader"],
            "leader_pct": c_item["leader_pct"],
            "strength": round(strength, 1),
        })
    for item in sorted(candidates, key=lambda x: x["strength"], reverse=True):
        if item["name"] not in seen_names:
            seen_names.add(item["name"])
            main_themes.append(item)
        if len(main_themes) >= 4:
            break

    # 5. 北向与主力资金流向
    hsgt_items: list[dict[str, Any]] = []
    if not hsgt_df.empty:
        for _, r in hsgt_df.iterrows():
            direction = str(r.get("资金方向") or "")
            board_nm = str(r.get("板块") or "")
            if "北向" in direction or board_nm in ("沪股通", "深股通"):
                amt_deal = parse_cn_num(r.get("成交总额"))
                amt_net = parse_cn_num(r.get("成交净买额"))
                hsgt_items.append({
                    "board": board_nm,
                    "direction": direction,
                    "trade_status": str(r.get("交易状态") or ""),
                    "turnover_yi": safe_round(amt_deal * 1e8 / 1e8, 2) if amt_deal is not None and amt_deal < 1e6 else (safe_round(amt_deal / 1e8, 2) if amt_deal else None),
                    "net_buy_yi": safe_round(amt_net, 2) if amt_net is not None and abs(amt_net) > 0.001 else None,
                    "up_count": int(r.get("上涨数") or 0) if pd.notna(r.get("上涨数")) else None,
                    "down_count": int(r.get("下跌数") or 0) if pd.notna(r.get("下跌数")) else None,
                })

    top_inflow_stocks: list[dict[str, Any]] = []
    if not ff_df.empty and "net" in ff_df.columns:
        ff_sorted = ff_df.dropna(subset=["net"]).sort_values("net", ascending=False)
        for _, r in ff_sorted.head(10).iterrows():
            top_inflow_stocks.append({
                "code": r["code"],
                "name": r["name"],
                "net_inflow_yi": safe_round((r["net"] or 0) / 1e8, 2),
                "turnover": safe_round(r.get("turnover"), 2),
            })

    sector_inflow_top: list[dict[str, Any]] = []
    sector_outflow_top: list[dict[str, Any]] = []
    if not ind_df.empty and "net_inflow" in ind_df.columns:
        inflow_sorted = ind_df.dropna(subset=["net_inflow"]).sort_values("net_inflow", ascending=False)
        sector_inflow_top = [
            {"name": str(r["name"]), "net_inflow_yi": safe_round(r["net_inflow"] / 1e8, 2), "pct": safe_round(r.get("pct"), 2)}
            for _, r in inflow_sorted.head(8).iterrows()
        ]
        sector_outflow_top = [
            {"name": str(r["name"]), "net_inflow_yi": safe_round(r["net_inflow"] / 1e8, 2), "pct": safe_round(r.get("pct"), 2)}
            for _, r in inflow_sorted.tail(8).sort_values("net_inflow").iterrows()
        ]

    prev_turnover_yi = get_prev_day_turnover_fallback(date_str)
    turnover_diff_yi = round(total_turnover_yi - prev_turnover_yi, 1) if (total_turnover_yi and prev_turnover_yi) else None
    turnover_diff_pct = (
        round((total_turnover_yi - prev_turnover_yi) / prev_turnover_yi * 100.0, 2)
        if (total_turnover_yi and prev_turnover_yi and prev_turnover_yi > 0)
        else None
    )
    watchlist_digest = _build_watchlist_digest()

    review_payload = clean_json({
        "date": date_str,
        "is_trade_date": is_trade_date(date_str),
        "market_status": phase,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "indices": indices,
        "total_turnover_yi": total_turnover_yi,
        "prev_turnover_yi": prev_turnover_yi,
        "turnover_diff_yi": turnover_diff_yi,
        "turnover_diff_pct": turnover_diff_pct,
        "breadth": {
            "up": up_cnt,
            "down": down_cnt,
            "flat": flat_cnt,
            "limit_up": zt_non_st,
            "limit_down": dt_non_st,
            "broken": broken_cnt,
            "seal_rate_pct": round(seal_rate, 1),
            "prev_zt_premium_pct": prev_zt_avg_pct,
            "max_board": max_board,
        },
        "sentiment": sentiment,
        "main_themes": main_themes,
        "industry_top": ind_top,
        "industry_bottom": ind_bottom,
        "concept_top": con_top,
        "concept_bottom": con_bottom,
        "treemap": treemap_data,
        "ladder": ladder,
        "capital": {
            "hsgt": hsgt_items,
            "hsgt_rule_note": "提示：根据沪深港通披露机制，盘中不披露北向实时净买入额，以盘后成交概况与主力资金流向为主。",
            "sector_inflow_top": sector_inflow_top,
            "sector_outflow_top": sector_outflow_top,
            "stock_inflow_top": top_inflow_stocks,
        },
        "watchlist_digest": watchlist_digest,
    })
    review_payload.update(_build_review_extras(review_payload, force=force))

    # 仅在确实获取到有效行情数据（indices 非空）时才持久化写入数据库，防止断网空数据污染历史归档
    ai_rep = None
    if indices:
        with SessionLocal() as s:
            row = s.execute(
                select(Report).where(Report.kind == "market_review", Report.ref == "daily", Report.date == date_str)
            ).scalar_one_or_none()
            if row is None:
                row = Report(kind="market_review", ref="daily", date=date_str, data=review_payload)
                s.add(row)
            else:
                row.data = review_payload
                if row.ai_text:
                    ai_rep = {
                        "content": row.ai_text,
                        "model": row.ai_model or "",
                        "updated_at": row.updated_at.strftime("%Y-%m-%d %H:%M:%S") if row.updated_at else "",
                    }
            s.commit()

    review_payload["ai_report"] = ai_rep
    return review_payload


def _build_watchlist_digest() -> dict[str, Any]:
    return {
        "groups": [],
        "top_gainers": [],
        "top_losers": [],
        "all_items": [],
    }


def _build_review_extras(payload: dict[str, Any], force: bool = False) -> dict[str, Any]:
    """组装宽基 ETF 摘要、核心消息催化与对客汇报长卡结构化数据。"""
    date_str = str(payload.get("date") or "")
    indices: list[dict[str, Any]] = payload.get("indices") or []
    tot_yi = payload.get("total_turnover_yi")
    diff_yi = payload.get("turnover_diff_yi")
    diff_pct = payload.get("turnover_diff_pct")
    breadth: dict[str, Any] = payload.get("breadth") or {}
    sentiment: dict[str, Any] = payload.get("sentiment") or {}
    ind_top: list[dict[str, Any]] = payload.get("industry_top") or []
    ind_bottom: list[dict[str, Any]] = payload.get("industry_bottom") or []
    ladder: list[dict[str, Any]] = payload.get("ladder") or []

    etf_summary: dict[str, Any] = {"available": False}
    try:
        etf_res = get_etf_flow_overview(window="3m", force=False)
        if etf_res.get("available"):
            stats = etf_res.get("stats") or {}
            series = etf_res.get("series") or []
            latest_diff = None
            if len(series) >= 2:
                latest_diff = round(float(series[-1]["shares_yi"]) - float(series[-2]["shares_yi"]), 2)
            etf_summary = {
                "available": True,
                "latest_date": stats.get("latest_date"),
                "latest_shares_yi": stats.get("latest_shares_yi"),
                "latest_diff_yi": latest_diff,
                "phase_label": etf_res.get("phase_label"),
                "recovery_ratio_pct": stats.get("recovery_ratio_pct"),
                "summary_text": etf_res.get("summary_text"),
            }
    except Exception as e:
        log.debug("盘后汇总宽基ETF摘要跳过: %s", e)

    # 2. 基于全天完整快讯上下文（08:30-15:05，无截断、无硬编码关键词锁死）做 AI 因果归因
    catalysts, catalyst_note, ai_pending = extract_market_catalysts_async(
        date_str=date_str,
        indices=indices,
        ind_top=ind_top,
        ind_bottom=ind_bottom,
        force=force,
        allow_sync_ai=force,
    )

    sh = next((x for x in indices if "上证" in str(x.get("name"))), {})
    sz = next((x for x in indices if "深证" in str(x.get("name"))), {})
    cy = next((x for x in indices if "创业板" in str(x.get("name"))), {})
    kc = next((x for x in indices if "科创50" in str(x.get("name")) or "科创" in str(x.get("name"))), {})

    vol_desc = "--"
    if tot_yi is not None:
        if diff_yi is not None and diff_pct is not None:
            sign = "+" if diff_yi >= 0 else ""
            act = "放量" if diff_yi >= 0 else "缩量"
            vol_desc = f"{tot_yi:,.1f} 亿元（较昨日{act} {sign}{diff_yi:,.1f}亿 / {sign}{diff_pct:.1f}%）"
        else:
            vol_desc = f"{tot_yi:,.1f} 亿元"

    top_ind_str = "、".join(f"{x['name']}({x.get('pct', 0):+.2f}%)" for x in ind_top[:3]) or "--"
    bot_ind_str = "、".join(f"{x['name']}({x.get('pct', 0):+.2f}%)" for x in ind_bottom[:2]) or "--"
    up_cnt = breadth.get("up", 0)
    down_cnt = breadth.get("down", 0)
    zt_cnt = breadth.get("limit_up", 0)
    dt_cnt = breadth.get("limit_down", 0)
    zb_cnt = breadth.get("broken", 0)
    seal_rate = breadth.get("seal_rate_pct", "--")
    max_board = breadth.get("max_board", 1)
    prev_zt_prem = breadth.get("prev_zt_premium_pct")
    prem_str = f"{prev_zt_prem:+.2f}%" if prev_zt_prem is not None else "--"

    ladder_summary = [
        {
            "streak": x.get("streak"),
            "label": x.get("label"),
            "total_count": x.get("total_count"),
            "stocks": [
                f"{s.get('name')}({s.get('industry') or '综合'})"
                + (f"[{s.get('board_tag')}]" if s.get("board_tag") != "10cm" else "")
                for s in (x.get("stocks") or [])[:6]
            ],
        }
        for x in ladder[:4]
    ]
    ladder_line = "；".join(
        f"{x['label']}({x['total_count']}家): {'、'.join(x['stocks'][:4])}"
        for x in ladder_summary
        if x.get("stocks")
    ) or "暂无连板数据"

    etf_line = (
        f"沪市8只核心宽基ETF合计份额 {etf_summary['latest_shares_yi']} 亿份（较前日 {etf_summary['latest_diff_yi']:+.2f} 亿份，{etf_summary['phase_label']}）"
        if etf_summary.get("available") and etf_summary.get("latest_diff_yi") is not None
        else (etf_summary.get("summary_text") or "宽基 ETF 日频份额将在上交所收盘披露后自动更新")
    )

    key_points = [
        {
            "tag": "大盘量能",
            "title": f"上证 {sh.get('pct', 0):+.2f}% / 创业板 {cy.get('pct', 0):+.2f}%，两市成交 {vol_desc}" if sh.get("pct") is not None else f"两市成交 {vol_desc}",
            "hint": f"情绪温度 {sentiment.get('temperature', '--')}℃，{sentiment.get('stage', '常规震荡')}",
        },
        {
            "tag": "赚钱效应",
            "title": f"涨 {up_cnt} / 跌 {down_cnt}，涨停 {zt_cnt} / 炸板 {zb_cnt}（封板率 {seal_rate}%），昨涨停今溢价 {prem_str}",
            "hint": f"最高 {max_board} 板 · 领涨主线：{top_ind_str}",
        },
        {
            "tag": "资金与催化",
            "title": etf_line,
            "hint": f"关注催化：{catalysts[0]['title'][:42]}" if catalysts else f"回调方向：{bot_ind_str}",
        },
    ]

    interpretation = (
        f"{date_str} A 股收盘：上证指数 {sh.get('pct', 0):+.2f}%（{sh.get('price', '--')} 点）、"
        f"深证成指 {sz.get('pct', 0):+.2f}%、创业板指 {cy.get('pct', 0):+.2f}%、科创50 {kc.get('pct', 0):+.2f}%。"
        f"沪深两市全天成交 {vol_desc}，全市场 {up_cnt} 只个股上涨、{down_cnt} 只下跌，"
        f"昨涨停今溢价 {prem_str}、封板率 {seal_rate}%，资金主要围绕 {top_ind_str} 等方向活跃，{bot_ind_str} 相对承压。"
    )

    scenarios = [
        {
            "tag": "🟢 偏强延续",
            "desc": f"若明日早盘量能维持放量且 {ind_top[0]['name'] if ind_top else '领涨主线'} 前排承接有力，大盘有望延续震荡上行节奏。",
        },
        {
            "tag": "🔵 结构轮动",
            "desc": "若两市成交维持当前水平，指数大概率区间整理，板块间保持高低切换与结构分化，关注低位滞涨与业绩支撑方向。",
        },
        {
            "tag": "🟠 审慎防守",
            "desc": "若量能明显萎缩或高位题材炸板增多，需留意短线情绪回落风险，控制节奏并关注红利及核心宽基配置价值。",
        },
    ]

    wechat_lines = [
        f"【盘后大盘复盘｜{date_str}】",
        f"1. 指数与量能：上证 {sh.get('pct', 0):+.2f}%（{sh.get('price', '--')}），深成 {sz.get('pct', 0):+.2f}%，创业板 {cy.get('pct', 0):+.2f}%，科创50 {kc.get('pct', 0):+.2f}%；两市成交 {vol_desc}。",
        f"2. 情绪与赚钱效应：涨 {up_cnt} / 跌 {down_cnt}，涨停 {zt_cnt} / 跌停 {dt_cnt} / 炸板 {zb_cnt}（封板率 {seal_rate}%），昨涨停今溢价 {prem_str}，情绪温度 {sentiment.get('temperature', '--')}℃。",
        f"3. 涨停连板阶梯：{ladder_line}。",
        f"4. 领涨主线：{top_ind_str}；回调方向：{bot_ind_str}。",
        f"5. 宽基ETF资金：{etf_line}。",
    ]
    if catalysts:
        wechat_lines.append("6. 市场消息催化：" + "；".join(f"[{c['source']}] {c['title']}" for c in catalysts[:3]))
    wechat_lines.append("（以上基于公开市场数据整理，仅供交流参考，不构成投资建议。）")

    return {
        "etf_flow_summary": etf_summary,
        "news_catalysts": catalysts,
        "catalyst_note": catalyst_note,
        "ai_pending": ai_pending,
        "client_card": {
            "subtitle": "大盘复盘 · 赚钱效应 · 连板阶梯与资金动向",
            "key_points": key_points,
            "ladder_summary": ladder_summary,
            "money_effect": {
                "up": up_cnt,
                "down": down_cnt,
                "limit_up": zt_cnt,
                "limit_down": dt_cnt,
                "broken": zb_cnt,
                "seal_rate_pct": seal_rate,
                "max_board": max_board,
                "prev_zt_premium_pct": prev_zt_prem,
                "temperature": sentiment.get("temperature"),
                "stage": sentiment.get("stage"),
            },
            "interpretation": interpretation,
            "scenarios": scenarios,
            "wechat_text": "\n".join(wechat_lines),
            "compliance_footer": "风险提示：以上内容基于公开市场数据与客观资讯整理，仅作日常市场交流参考，不构成任何具体证券的投资建议或收益承诺。",
        },
    }


def generate_review_ai_report(
    target_date: str | None = None,
    provider: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    date_str = target_date or latest_trade_date()
    data = build_market_review_data(date_str, force=False)

    if not force and data.get("ai_report") and data["ai_report"].get("content"):
        return data["ai_report"]

    facts = {
        "复盘日期": date_str,
        "核心指数": data["indices"],
        "两市总成交额(亿元)": data["total_turnover_yi"],
        "昨日成交额(亿元)": data.get("prev_turnover_yi"),
        "较昨日量能变化": f"{data.get('turnover_diff_yi')}亿 ({data.get('turnover_diff_pct')}%)",
        "涨跌家数与情绪": {**data["breadth"], **data["sentiment"]},
        "当日识别主线题材": data["main_themes"],
        "领涨行业TOP6": data["industry_top"][:6],
        "领跌行业TOP4": data["industry_bottom"][:4],
        "宽基ETF资金动向": data.get("etf_flow_summary"),
        "核心消息催化": [c["title"] for c in (data.get("news_catalysts") or [])[:5]],
    }

    system_prompt = (
        "你是一位专业、克制的证券投顾与客户服务内容编辑，负责撰写面向客户的《每日盘后大盘复盘》报告。\n"
        "请严格依据提供的当日真实收盘数据撰写（Markdown格式），严禁捏造未出现的数字、指数或个股，语言清晰平实、适合直接对客交流：\n"
        "1. **大盘与量能总览**：汇报上证、深证、创业板、科创50收盘点位与涨跌幅，以及两市全天成交额与较昨日放缩量变化；\n"
        "2. **盘面结构与主线板块**：简明说明涨跌家数、涨停/炸板/连板情绪、领涨与回调板块及背后消息催化；\n"
        "3. **宽基 ETF 资金动向**：结合沪市核心宽基 ETF 份额变化说明中长期资金节奏；\n"
        "4. **后市观察要点（🟢偏强 / 🔵震荡 / 🟠谨慎 三态路标）**：给出客观观察信号，不做绝对化预测。\n"
        "文末附一行合规提示：以上内容基于公开市场数据整理，仅供市场交流参考，不构成任何投资建议。"
    )
    user_prompt = f"以下是 {date_str} 的结构化收盘统计数据：\n```json\n{facts}\n```\n请生成今日盘后深度复盘报告。"

    ai_text, model_name = llm.chat(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        scene="market_review",
        provider=provider,
        temperature=0.35,
    )

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with SessionLocal() as s:
        row = s.execute(
            select(Report).where(Report.kind == "market_review", Report.ref == "daily", Report.date == date_str)
        ).scalar_one_or_none()
        if row is None:
            row = Report(kind="market_review", ref="daily", date=date_str, data=data)
            s.add(row)
        row.ai_text = ai_text
        row.ai_model = model_name
        row.updated_at = datetime.now()
        s.commit()

    return {"content": ai_text, "model": model_name, "updated_at": now_str}


def get_review_industry_stocks(industry_name: str, limit: int = 30) -> dict[str, Any]:
    """同花顺行业成分股查询入口（读取本地同花顺行业映射 data/ths_industry_stocks.csv 并拉取腾讯批量行情）。"""
    return get_ths_industry_stocks(industry_name, limit=limit)


def list_review_history(limit: int = 30) -> dict[str, Any]:
    with SessionLocal() as s:
        rows = s.execute(
            select(Report)
            .where(Report.kind == "market_review", Report.ref == "daily")
            .order_by(desc(Report.date))
            .limit(limit)
        ).scalars().all()
        archived = [
            {
                "date": r.date,
                "has_ai": bool(r.ai_text),
                "ai_model": r.ai_model or "",
                "temperature": (r.data or {}).get("sentiment", {}).get("temperature"),
                "stage": (r.data or {}).get("sentiment", {}).get("stage", ""),
                "updated_at": r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
            }
            for r in rows
        ]
    return {
        "latest_trade_date": latest_trade_date(),
        "recent_trade_dates": recent_trade_dates(25),
        "archived_reports": archived,
    }
