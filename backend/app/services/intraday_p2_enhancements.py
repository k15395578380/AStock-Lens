"""盘中两大实战感知增强子模块（P2）：
1. 09:25 开盘集合竞价定调速报（Opening Auction Digest）：
   - 利用四大宽基指数今开 vs 昨收（精确还原 09:25 开盘高低开幅度，全天可回看）；
   - 昨日涨停股今日开盘平均溢价率（直接反映早盘接力资金承接意愿，是否有核按钮恐慌或超预期抢筹）；
   - 自动生成一句 120 字可直接发微信群的《开盘竞价定调速评》。
2. 宽基 ETF 盘中放量脉冲雷达（Intraday Broad ETF Volume Pulse Radar）：
   - 统一通过腾讯 1 分钟分时源监控沪深四大核心护盘/风向宽基 ETF：
     `sh510300`（沪深300ETF）、`sh510050`（上证50ETF）、`sh512100`（中证1000ETF）、`sz159915`（创业板ETF）；
   - 差分计算每分钟真实成交量（避开 09:30~09:34 早盘常规集合放量噪声），自动捕获日内突发 `>= 4.2x` 日内均量的集中放量脉冲（常见于盘中神秘资金托底或机构集中调仓）。
"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import concurrent.futures
import logging
from typing import Any

import pandas as pd

from ..datasource.akshare_source import parse_cn_num, source
from . import cache
from .utils import safe_round

log = logging.getLogger(__name__)

RADAR_BROAD_ETFS: list[tuple[str, str, str]] = [
    ("sh510300", "510300", "沪深300ETF"),
    ("sh510050", "510050", "上证50ETF"),
    ("sh512100", "512100", "中证1000ETF"),
    ("sz159915", "159915", "创业板ETF"),
]


def _scan_single_etf_pulses(sym: str, code: str, label: str, ttl_sec: int) -> dict[str, Any]:
    curve = cache.cached(f"etf_pulse_curve:{sym}", ttl=ttl_sec, fn=lambda: source.index_intraday_curve(sym)) or {}
    pts = curve.get("points") or []
    pre_close = float(curve.get("pre_close") or 0.0)
    if len(pts) < 15:
        return {"code": code, "name": label, "latest_pct": None, "pulses": [], "day_amount_yi": None}

    # 腾讯分时接口第 4 列 (cum_amount) 在个股/ETF中为累计成交量（手），乘 100 * 现价 折算每分钟成交额（万元）
    per_min: list[dict[str, Any]] = []
    prev_cum = 0.0
    for idx, p in enumerate(pts):
        cum_v = float(p.get("cum_amount") or 0.0)
        px = float(p.get("price") or pre_close or 1.0)
        delta_vol = cum_v if idx == 0 else max(0.0, cum_v - prev_cum)
        prev_cum = max(prev_cum, cum_v)
        amt_wan = delta_vol * 100.0 * px / 1e4
        per_min.append({
            "time": str(p.get("time") or ""),
            "price": px,
            "pct": float(p.get("pct") or 0.0),
            "amt_wan": amt_wan,
        })

    # 过滤掉 09:30~09:34 开盘天然脉冲，计算常规盘中每分钟中位/平均成交额
    normal_mins = [m for m in per_min if m["time"] >= "09:35" and m["amt_wan"] > 0]
    total_amt_yi = round(sum(m["amt_wan"] for m in per_min) / 1e4, 2)
    latest_pct = safe_round(per_min[-1]["pct"], 2)

    if len(normal_mins) < 10:
        return {"code": code, "name": label, "latest_pct": latest_pct, "pulses": [], "day_amount_yi": total_amt_yi}

    avg_wan = sum(m["amt_wan"] for m in normal_mins) / len(normal_mins)
    pulses: list[dict[str, Any]] = []
    if avg_wan > 50:  # 均量至少大于 50 万/分钟才具备统计意义
        for i, m in enumerate(per_min):
            if m["time"] < "09:35":
                continue
            mult = m["amt_wan"] / avg_wan
            # 单分钟放量 >= 4.2 倍均值且单分钟成交额 >= 2500 万元（0.25亿）
            if mult >= 4.2 and m["amt_wan"] >= 2500:
                prev_pct = per_min[max(0, i - 3)]["pct"]
                dir_hint = "放量拉升托底" if m["pct"] >= prev_pct - 0.02 else "放量承接/分歧"
                # 合并 5 分钟内的连续脉冲保留峰值
                if pulses and abs(int(m["time"][:2]) * 60 + int(m["time"][3:5]) - (int(pulses[-1]["time"][:2]) * 60 + int(pulses[-1]["time"][3:5]))) <= 5:
                    if mult > pulses[-1]["multiple"]:
                        pulses[-1] = {
                            "time": m["time"],
                            "code": code,
                            "name": label,
                            "multiple": round(mult, 1),
                            "minute_amt_yi": round(m["amt_wan"] / 1e4, 2),
                            "pct_at_pulse": round(m["pct"], 2),
                            "action": dir_hint,
                        }
                else:
                    pulses.append({
                        "time": m["time"],
                        "code": code,
                        "name": label,
                        "multiple": round(mult, 1),
                        "minute_amt_yi": round(m["amt_wan"] / 1e4, 2),
                        "pct_at_pulse": round(m["pct"], 2),
                        "action": dir_hint,
                    })

    pulses.sort(key=lambda x: x["multiple"], reverse=True)
    return {
        "code": code,
        "name": label,
        "latest_pct": latest_pct,
        "day_amount_yi": total_amt_yi,
        "pulses": sorted(pulses[:3], key=lambda x: x["time"], reverse=True),
    }


def build_broad_etf_pulse_radar(ttl_sec: int = 45) -> dict[str, Any]:
    """扫描沪深四大宽基 ETF 盘中突发巨量成交脉冲。"""
    etf_cards: list[dict[str, Any]] = []
    all_pulses: list[dict[str, Any]] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_scan_single_etf_pulses, sym, code, nm, ttl_sec) for sym, code, nm in RADAR_BROAD_ETFS]
        for fut in futs:
            try:
                res = fut.result(timeout=8)
                etf_cards.append({
                    "code": res["code"],
                    "name": res["name"],
                    "latest_pct": res["latest_pct"],
                    "day_amount_yi": res["day_amount_yi"],
                    "pulse_count": len(res.get("pulses") or []),
                })
                all_pulses.extend(res.get("pulses") or [])
            except Exception as e:
                log.debug("宽基ETF脉冲扫描跳过: %s", e)

    all_pulses.sort(key=lambda x: x["time"], reverse=True)
    return {
        "etfs": etf_cards,
        "pulses": all_pulses[:6],
        "has_pulse": len(all_pulses) > 0,
    }


def build_opening_auction_digest(
    curve_date: str,
    idx_df: pd.DataFrame | None,
    prev_zt_df: pd.DataFrame | None,
    ind_df: pd.DataFrame | None,
    latest_hhmm: str,
) -> dict[str, Any]:
    """构建 09:25 开盘集合竞价定调速报（全天保留早盘开盘定锚，09:20~10:00 默认高亮）。"""
    open_indices: list[dict[str, Any]] = []
    wanted = [
        ("sh000001", "上证综指"),
        ("sz399106", "深证综指"),
        ("sz399001", "深证成指"),
        ("sz399006", "创业板指"),
        ("sh000688", "科创50"),
    ]
    if idx_df is not None and not idx_df.empty:
        by_sym = {str(r.get("symbol") or "").lower(): r for _, r in idx_df.iterrows()}
        for sym, label in wanted:
            r = by_sym.get(sym)
            if r is None:
                continue
            op = parse_cn_num(r.get("open"))
            pre = parse_cn_num(r.get("pre_close"))
            cur_pct = safe_round(r.get("pct"), 2)
            if op and pre and pre > 0:
                open_pct = round((op - pre) / pre * 100.0, 2)
                open_indices.append({
                    "symbol": sym,
                    "name": label,
                    "open_price": round(op, 2),
                    "open_pct": open_pct,
                    "current_pct": cur_pct,
                })

    # 昨日涨停股今日开盘竞价承接溢价（拉取腾讯快照中的今开与昨收精确计算竞价溢价）
    prev_zt_open_avg: float | None = None
    prev_zt_high_open_cnt = 0
    prev_zt_total = 0
    top_auction_leaders: list[str] = []
    if prev_zt_df is not None and not prev_zt_df.empty:
        c_code = next((c for c in prev_zt_df.columns if "代码" in str(c)), None)
        c_name = next((c for c in prev_zt_df.columns if "名称" in str(c)), None)
        if c_code:
            codes = [
                str(r.get(c_code)).zfill(6)
                for _, r in prev_zt_df.head(35).iterrows()
                if "ST" not in str(r.get(c_name) or "").upper()
            ]
            if codes:
                try:
                    qdf = cache.cached(f"auction:prev_zt_quotes:{curve_date}", ttl=300, fn=lambda: source.spot_quotes(codes))
                    if qdf is not None and not qdf.empty:
                        open_pcts: list[tuple[str, float]] = []
                        for _, qr in qdf.iterrows():
                            op = parse_cn_num(qr.get("open"))
                            pre = parse_cn_num(qr.get("pre_close"))
                            if op and pre and pre > 0:
                                op_pct = (op - pre) / pre * 100.0
                                open_pcts.append((str(qr.get("name") or qr.get("code")), op_pct))
                        if open_pcts:
                            prev_zt_total = len(open_pcts)
                            prev_zt_open_avg = round(sum(x[1] for x in open_pcts) / prev_zt_total, 2)
                            prev_zt_high_open_cnt = sum(1 for x in open_pcts if x[1] > 0)
                            open_pcts.sort(key=lambda x: x[1], reverse=True)
                            top_auction_leaders = [f"{nm}({p:+.1f}%)" for nm, p in open_pcts[:3]]
                except Exception:
                    pass

    sh_open = next((x["open_pct"] for x in open_indices if "上证" in x["name"]), 0.0)
    cy_open = next((x["open_pct"] for x in open_indices if "创业板" in x["name"]), 0.0)
    avg_open = (sh_open + cy_open) / 2.0

    if avg_open >= 0.35 and (prev_zt_open_avg is None or prev_zt_open_avg >= 1.5):
        tone_tag = "🟢 高开偏强 · 抢筹积极"
        tone_color = "success"
    elif avg_open <= -0.35 or (prev_zt_open_avg is not None and prev_zt_open_avg <= -0.8):
        tone_tag = "🔴 低开承压 · 留意分歧承接"
        tone_color = "error"
    else:
        tone_tag = "🟡 平开震荡 · 重结构轻指数"
        tone_color = "warning"

    top_inds = []
    if ind_df is not None and not ind_df.empty and "name" in ind_df.columns and "pct" in ind_df.columns:
        for _, r in ind_df.sort_values("pct", ascending=False).head(3).iterrows():
            top_inds.append(f"{r['name']}({float(r['pct']):+.2f}%)")

    idx_open_str = "、".join(f"{x['name']} {x['open_pct']:+.2f}%" for x in open_indices) or "等待 09:25 竞价定格"
    prem_phrase = (
        f"昨日涨停股今开平均溢价 {prev_zt_open_avg:+.2f}%（红盘开 {prev_zt_high_open_cnt}/{prev_zt_total} 家"
        + (f"，前排 {'/'.join(top_auction_leaders)}" if top_auction_leaders else "")
        + "）"
        if prev_zt_open_avg is not None
        else "短线前排承接平稳观察中"
    )
    wechat_brief = (
        f"【09:25 开盘竞价定调｜{curve_date}】\n"
        f"• 宽基开盘：{idx_open_str}（定调：{tone_tag[2:].strip()}）。\n"
        f"• 情绪溢价：{prem_phrase}。\n"
        + (f"• 盘初活跃方向：{'、'.join(top_inds)}。\n" if top_inds else "")
        + "• 观察锚点：早盘前 30 分钟重点观察量能配合度，高开方向勿盲目追高，留意回踩分时均线承接力。"
    )

    auction_facts = {
        "open_indices": open_indices,
        "prev_zt_open_avg_pct": prev_zt_open_avg,
        "sample_count": prev_zt_total,
        "high_open_count": prev_zt_high_open_cnt,
        "top_auction_leaders": top_auction_leaders,
        "top_industries": top_inds,
    }
    require_numeric_grounding(wechat_brief, auction_facts)
    is_morning_window = "09:20" <= str(latest_hhmm or "") <= "10:05"
    return {
        "available": len(open_indices) > 0,
        "date": curve_date,
        "is_morning_window": is_morning_window,
        "tone_tag": tone_tag,
        "tone_color": tone_color,
        **auction_facts,
        "prev_zt_high_open_ratio": f"{prev_zt_high_open_cnt}/{prev_zt_total}" if prev_zt_total else "--",
        "wechat_brief": wechat_brief,
    }
