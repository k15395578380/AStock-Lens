"""周末 / 节假日周度深度复盘与下周重磅财经日历模式：
1. 聚合最近 5 个完整交易日的：
   - 六大核心宽基指数 5 日累计涨跌幅与高点/低点；
   - 两市近 5 日逐日成交额序列与日均成交额环比变化；
   - 同花顺重点行业近 5 日累计领涨 TOP5 / 回调 TOP5（严格同花顺指数同源口径）；
   - 宽基 ETF 近 5 个披露日净申赎变化。
2. 并发拉取未来 7 天（下周）中美欧日重磅宏观经济日历事件（CPI/PPI/PMI/社融/LPR/美联储/非农等）。
3. 自动组装可直接复制发送给客户的《本周市场回顾与下周观察日历》文字底稿。
"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import concurrent.futures
import logging
from datetime import datetime, timedelta
from typing import Any

import akshare as ak
import pandas as pd

from ..datasource.akshare_source import source, tracked_call
from ..db import Report, SessionLocal
from . import cache
from .etf_flow_service import get_etf_flow_overview
from .market_calendar import latest_trade_date, recent_trade_dates
from .news_sources_adapter import MACRO_COUNTRY_ALLOW, MACRO_INDICATOR_ALLOW_KWS
from .utils import clean_json, safe_round
from sqlalchemy import select

log = logging.getLogger(__name__)

WEEKLY_CORE_INDICES: list[tuple[str, str]] = [
    ("sh000001", "上证综指"),
    ("sz399106", "深证综指"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000300", "沪深300"),
    ("sh000688", "科创50"),
]


def _fetch_index_weekly_perf(sym: str, name: str, start_s: str, end_s: str) -> dict[str, Any] | None:
    try:
        s_dt = (datetime.strptime(end_s[:10], "%Y-%m-%d") - timedelta(days=25)).strftime("%Y%m%d")
        df = tracked_call(
            f"指数近月日线({sym})",
            lambda: ak.stock_zh_a_hist_tx(symbol=sym, start_date=s_dt),
            retries=0,
        )
        if df is None or df.empty:
            return None
        df["date_str"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        for col in ("open", "close", "high", "low"):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        sub = df[df["date_str"] <= end_s].tail(6).reset_index(drop=True)
        if len(sub) < 2:
            return None
        # 最近 5 个交易日区间涨跌幅：以倒数第 6 日收盘为基准（若满 6 行）
        base_close = float(sub.iloc[0]["close"]) if len(sub) >= 6 else float(sub.iloc[0]["open"] or sub.iloc[0]["close"])
        win5 = sub.tail(5)
        last_close = float(win5.iloc[-1]["close"])
        wk_pct = (last_close - base_close) / base_close * 100.0 if base_close > 0 else 0.0
        amt_col = "amount" if "amount" in win5.columns else None
        daily_pts = []
        for _, r in win5.iterrows():
            daily_pts.append({
                "date": str(r["date_str"]),
                "close": round(float(r["close"]), 2),
                "amount": float(r[amt_col]) if amt_col and pd.notna(r[amt_col]) else None,
            })
        return {
            "symbol": sym,
            "name": name,
            "close": round(last_close, 2),
            "week_pct": round(wk_pct, 2),
            "high": round(float(win5["high"].max()), 2),
            "low": round(float(win5["low"].min()), 2),
            "daily": daily_pts,
        }
    except Exception as e:
        log.debug("周度指数 %s 计算跳过: %s", sym, e)
        return None


def _clean_cal_event(region: str, ev: str) -> str:
    s = str(ev or "").strip()
    reg = str(region or "").strip()
    if reg and s.startswith(reg):
        s = s[len(reg):].lstrip(" ：:-")
    return s or str(ev or "").strip()


def _score_cal_relevance(region: str, ev: str) -> int:
    reg = str(region or "").strip()
    low = str(ev or "").lower()
    is_rate = any(k in low for k in ("利率决议", "美联储", "fomc", "加息", "降息", "降准", "mlf", "lpr", "央行行长", "鲍威尔"))
    is_core_cn = any(k in low for k in ("社融", "m2", "cpi", "ppi", "gdp", "pmi", "工业增加值", "社会消费品", "政治局", "工作会议", "国新办", "财政"))
    is_core_us = any(k in low for k in ("cpi", "pce", "非农", "gdp", "失业率", "零售销售"))
    if "中国" in reg:
        return 100 if (is_rate or is_core_cn) else 55
    if "美国" in reg:
        return 85 if (is_rate or is_core_us) else 45
    if "日本" in reg or "欧元区" in reg:
        return 65 if is_rate else 15
    return 25


def _fetch_upcoming_macro_calendar(days_ahead: int = 8) -> list[dict[str, Any]]:
    now = datetime.now()
    date_list = [(now + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(0, days_ahead + 1)]

    def _one_day(d_fmt: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        try:
            df = source.economic_calendar_baidu(d_fmt)
            if df is None or df.empty:
                return out
            c_region = next((c for c in df.columns if "地区" in str(c) or "国家" in str(c)), None)
            c_event = next((c for c in df.columns if "事件" in str(c) or "指标" in str(c)), None)
            c_time = next((c for c in df.columns if "时间" in str(c)), None)
            c_exp = next((c for c in df.columns if "预期" in str(c)), None)
            c_prev = next((c for c in df.columns if "前值" in str(c)), None)
            c_imp = next((c for c in df.columns if "重要" in str(c)), None)
            for _, r in df.iterrows():
                region = str(r.get(c_region) or "").strip() if c_region else ""
                raw_ev = str(r.get(c_event) or "").strip() if c_event else ""
                if not raw_ev or raw_ev.lower() == "nan":
                    continue
                if region and not any(k in region for k in MACRO_COUNTRY_ALLOW):
                    continue
                imp = str(r.get(c_imp) or "").strip() if c_imp else ""
                is_key = any(k.lower() in raw_ev.lower() for k in MACRO_INDICATOR_ALLOW_KWS)
                if not is_key and imp not in ("3", "高", "★★★"):
                    continue
                ev = _clean_cal_event(region, raw_ev)
                rel_score = _score_cal_relevance(region, ev)
                tm = str(r.get(c_time) or "待定").strip()[:5]
                exp_v = str(r.get(c_exp) or "").strip()
                prev_v = str(r.get(c_prev) or "").strip()
                out.append({
                    "date": d_fmt,
                    "weekday": "周一二三四五六日"[datetime.strptime(d_fmt, "%Y-%m-%d").weekday()],
                    "time": tm if tm.lower() != "nan" else "--",
                    "region": region,
                    "event": ev,
                    "expected": "" if exp_v.lower() in ("nan", "--") else exp_v,
                    "previous": "" if prev_v.lower() in ("nan", "--") else prev_v,
                    "importance": "高" if rel_score >= 65 else ("中" if rel_score >= 40 else "低"),
                    "relevance_score": rel_score,
                })
        except Exception:
            pass
        return out

    events: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for res in pool.map(_one_day, date_list):
            events.extend(res)

    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for ev in events:
        k = f"{ev['date']}:{ev['region']}:{ev['event'][:16]}"
        if k in seen:
            continue
        seen.add(k)
        deduped.append(ev)

    # 同日同时段同地区批量细分指标折叠（如日本短观3项同一分钟公布 -> 折叠为1条）
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for ev in deduped:
        gk = (ev["date"], ev["region"], ev["time"])
        grouped.setdefault(gk, []).append(ev)

    folded: list[dict[str, Any]] = []
    for _, grp in grouped.items():
        grp.sort(key=lambda x: (-x["relevance_score"], len(x["event"]))) 
        lead = dict(grp[0])
        if len(grp) > 1:
            lead["event"] = f"{lead['event']}（等{len(grp)}项）"
        folded.append(lead)

    folded.sort(key=lambda x: (-int(x.get("relevance_score") or 0), x["date"], x["time"]))
    return folded[:25]


def get_weekly_review_and_calendar(force: bool = False) -> dict[str, Any]:
    """构建近 5 个交易日周度复盘与四维合一《下周作战日历》（统一消费 market.db，彻底淘汰 37 次实时爬虫）。"""
    ref_td = latest_trade_date()
    cache_key = f"review:weekly_overview:v2:{ref_td}"
    if force:
        cache.invalidate(cache_key)

    def _build() -> dict[str, Any]:
        from .hard_defense_service import compute_next_day_hard_defenses
        from .lhb_service import get_period_lhb_rollup
        from .periodic_data_ledger import (
            backfill_daily_facts_from_reports,
            get_index_period_performance,
            get_industry_period_ranking,
        )
        from .unified_calendar_service import get_unified_combat_calendar

        backfill_daily_facts_from_reports()
        tds_10 = recent_trade_dates(10)
        win5_dates = tds_10[-5:] if len(tds_10) >= 5 else tds_10
        prev5_dates = tds_10[-10:-5] if len(tds_10) >= 10 else []
        start_s = win5_dates[0] if win5_dates else ref_td

        # 1. 核心宽基 5 日表现（优先直接从 market.db 零网络读取）
        idx_results: list[dict[str, Any]] = []
        try:
            idx_pack = get_index_period_performance(start_s, ref_td)
            for item in idx_pack.get("indices") or []:
                idx_results.append({
                    "symbol": item.get("symbol"),
                    "name": item.get("name"),
                    "close": item.get("end_close"),
                    "week_pct": item.get("period_pct"),
                    "high": item.get("high"),
                    "low": item.get("low"),
                    "max_drawdown_pct": item.get("max_drawdown_pct"),
                    "days": item.get("days") or [],
                })
        except Exception as e:
            log.debug("market.db 宽基周度读取降级: %s", e)

        if not idx_results:
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futs = [pool.submit(_fetch_index_weekly_perf, sym, nm, start_s, ref_td) for sym, nm in WEEKLY_CORE_INDICES]
                for fut in futs:
                    r = fut.result()
                    if r:
                        idx_results.append(r)

        # 2. 近 5 日两市成交额与情绪温度（统一从 market.db + reports 补齐）
        from ..market_store import market_store

        facts_10 = market_store.get_market_daily_facts(tds_10[0] if tds_10 else start_s, ref_td)
        facts_by_date = {str(f.get("date") or "")[:10]: f for f in facts_10}
        archived_by_date: dict[str, dict[str, Any]] = {}
        with SessionLocal() as s:
            rows = s.execute(
                select(Report).where(Report.kind == "market_review", Report.ref == "daily", Report.date.in_(tds_10))
            ).scalars().all()
            for r in rows:
                if isinstance(r.data, dict):
                    archived_by_date[r.date] = r.data

        daily_turnovers: list[dict[str, Any]] = []
        prev_turnovers: list[float] = []
        for d in prev5_dates:
            tv = (facts_by_date.get(d) or {}).get("total_turnover_yi") or (archived_by_date.get(d) or {}).get("total_turnover_yi")
            if tv:
                prev_turnovers.append(float(tv))

        for d in win5_dates:
            fnode = facts_by_date.get(d) or {}
            node = archived_by_date.get(d) or {}
            tv = fnode.get("total_turnover_yi") or node.get("total_turnover_yi")
            temp = fnode.get("sentiment_temp") if fnode.get("sentiment_temp") is not None else (node.get("sentiment") or {}).get("temperature")
            top1 = ((node.get("industry_top") or [{}])[0]).get("name") if node.get("industry_top") else ""
            daily_turnovers.append({
                "date": d,
                "turnover_yi": safe_round(tv, 1),
                "temperature": temp,
                "top_sector": top1 or "--",
            })

        valid_tvs = [float(x["turnover_yi"]) for x in daily_turnovers if x.get("turnover_yi")]
        avg_5d_yi = round(sum(valid_tvs) / len(valid_tvs), 1) if valid_tvs else None
        prev_avg_yi = round(sum(prev_turnovers) / len(prev_turnovers), 1) if prev_turnovers else None
        avg_diff_pct = (
            round((avg_5d_yi - prev_avg_yi) / prev_avg_yi * 100.0, 1)
            if (avg_5d_yi and prev_avg_yi and prev_avg_yi > 0)
            else None
        )

        # 3. 行业 5 日排行（统一消费 market.db industry_daily_facts，彻底淘汰 22 次实时爬虫）
        ind_5d_top: list[dict[str, Any]] = []
        ind_5d_bot: list[dict[str, Any]] = []
        try:
            ind_pack = get_industry_period_ranking(start_s, ref_td, expected_days=5)
            for row in (ind_pack.get("top") or [])[:5]:
                ind_5d_top.append({
                    "name": row.get("name"),
                    "week_pct": row.get("period_pct"),
                    "up_days": row.get("up_days"),
                    "avg_crowding_pct": row.get("avg_crowding_pct"),
                    "days": [],
                })
            for row in (ind_pack.get("bottom") or [])[:5]:
                ind_5d_bot.append({
                    "name": row.get("name"),
                    "week_pct": row.get("period_pct"),
                    "up_days": row.get("up_days"),
                    "avg_crowding_pct": row.get("avg_crowding_pct"),
                    "days": [],
                })
        except Exception as e:
            log.debug("周度行业台账读取跳过: %s", e)

        # 4. 宽基 ETF 近 5 次披露份额净变动 + 周度龙虎榜主力上卷 + 下周硬防线
        etf_week_note = "暂无近5日宽基ETF份额变动数据"
        try:
            etf_ov = get_etf_flow_overview(window="3m", force=False)
            ser = etf_ov.get("series") or []
            if len(ser) >= 2:
                s_end = ser[-1]
                s_start = ser[-min(6, len(ser))]
                diff_sh = round(float(s_end["shares_yi"]) - float(s_start["shares_yi"]), 2)
                act = "净申购扩张" if diff_sh >= 0 else "净赎回收缩"
                etf_week_note = (
                    f"上交所 8 只核心宽基 ETF 最新合计份额 {s_end['shares_yi']} 亿份，"
                    f"近一周（{s_start['date']}~{s_end['date']}）累计{act} {diff_sh:+.2f} 亿份。"
                )
        except Exception:
            pass

        lhb_weekly = get_period_lhb_rollup(start_s, ref_td)
        top_sec_name = str(ind_5d_top[0]["name"]) if ind_5d_top else ""
        hard_defenses = compute_next_day_hard_defenses(
            date_str=ref_td,
            today_turnover_yi=avg_5d_yi,
            top_sector=top_sec_name,
        )

        # 5. 四维合一《下周作战日历》（SQLite WAL 6h 持久化缓存）
        combat_cal = get_unified_combat_calendar(days_ahead=10, force=force)
        upcoming_events = combat_cal.get("events") or []

        # 6. 组装对客周报纯文字一键复制稿
        idx_txt = "、".join(f"{x['name']} {x['week_pct']:+.2f}%（收于 {x['close']}）" for x in idx_results[:6] if x.get("week_pct") is not None) or "--"
        top_txt = "、".join(f"{x['name']}({x['week_pct']:+.2f}%)" for x in ind_5d_top[:4] if x.get("week_pct") is not None) or "--"
        bot_txt = "、".join(f"{x['name']}({x['week_pct']:+.2f}%)" for x in ind_5d_bot[:3] if x.get("week_pct") is not None) or "--"
        cal_lines = [
            f"• {e['date'][5:]}({e.get('weekday', '')}) [{e.get('category', '宏观')}] {e['event']}"
            for e in upcoming_events[:6]
        ] or ["• 下周暂无已披露的重磅一级宏观数据节点，重点关注国内产业政策与资金面变化。"]

        vol_line = f"近5个交易日两市日均成交额约 {avg_5d_yi} 亿元" if avg_5d_yi else "两市维持结构性交投"
        if avg_diff_pct is not None:
            vol_line += f"（较前一周均值 {avg_diff_pct:+.1f}%）"

        lhb_line = ""
        if lhb_weekly.get("available"):
            lhb_top = "、".join(f"{x['industry']}({x['net_yi']:+.2f}亿)" for x in (lhb_weekly.get("top_industries") or [])[:3] if x.get("net_yi", 0) > 0)
            lhb_line = (
                f"\n▸ 龙虎榜主力动向（近{lhb_weekly['days']}日）：整体净{'买' if lhb_weekly['total_net_yi'] >= 0 else '卖'} "
                f"{abs(lhb_weekly['total_net_yi']):.2f} 亿、机构净{'买' if lhb_weekly['jg_net_yi'] >= 0 else '卖'} {abs(lhb_weekly['jg_net_yi']):.2f} 亿"
                + (f"，主力集中流入 {lhb_top}" if lhb_top else "")
                + "。"
            )

        hd_lines = [f"• {s['axis']}：{s['trigger']} → {s['action']}" for s in (hard_defenses.get("signposts") or [])[:2]]
        hd_block = ("\n\n🛡️ 四、下周初关键硬防线与应对路标\n" + "\n".join(hd_lines)) if hd_lines else ""

        weekly_wechat = (
            f"【周度市场复盘与下周作战日历｜{start_s} ~ {ref_td}】\n"
            f"━━━━━━━━━━━━━━\n"
            f"📈 一、近 5 个交易日核心宽基表现\n"
            f"▸ 指数周度定格：{idx_txt}。\n"
            f"▸ 量能中枢：{vol_line}。\n\n"
            f"🔥 二、周度板块持续性与主力结构\n"
            f"▸ 5日累计领涨方向：{top_txt}；\n"
            f"▸ 5日相对回调方向：{bot_txt}；\n"
            f"▸ 宽基ETF观察：{etf_week_note}{lhb_line}\n\n"
            f"📅 三、下周四维作战日历（宏观 / 制度 / 打新）\n"
            + "\n".join(cal_lines)
            + hd_block
            + "\n\n💡 风险提示：以上内容基于公开市场数据与官方日历整理，仅供日常交流参考，不构成任何投资建议。"
        )

        require_numeric_grounding(weekly_wechat, {
            "indices": idx_results, "industries": [ind_5d_top, ind_5d_bot], "avg_5d_yi": avg_5d_yi,
            "avg_diff_pct": avg_diff_pct, "etf": etf_week_note, "lhb": lhb_weekly,
            "calendar": upcoming_events, "defenses": hard_defenses,
        })
        return clean_json({
            "available": True,
            "period_start": start_s,
            "period_end": ref_td,
            "indices_weekly": idx_results,
            "avg_turnover_5d_yi": avg_5d_yi,
            "avg_turnover_diff_pct": avg_diff_pct,
            "daily_turnovers": daily_turnovers,
            "industry_5d_top": ind_5d_top,
            "industry_5d_bottom": ind_5d_bot,
            "etf_week_note": etf_week_note,
            "lhb_weekly": lhb_weekly,
            "hard_defenses": hard_defenses,
            "combat_calendar": combat_cal,
            "upcoming_calendar": upcoming_events,
            "weekly_wechat_copy": weekly_wechat,
        })

    result = cache.cached(cache_key, ttl=900, fn=_build)
    if result:
        require_numeric_grounding(result.get("weekly_wechat_copy"), result)
    return result
