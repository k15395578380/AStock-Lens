"""行业与主题透视镜主引擎（多篮子横向 PK + 同花顺单行业深潜 + AI 客观对比提炼）。"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import concurrent.futures
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import akshare as ak
import pandas as pd

from ..datasource.akshare_source import source, tracked_call
from . import market_facts
from . import cache, llm
from .hot_aggregator_service import get_hot_aggregation
from .compliance_guard import build_sector_card_hero
from .market_calendar import market_phase_label


def _build_sector_hero(baskets: list[dict[str, Any]], period_label: str) -> dict[str, Any]:
    return build_sector_card_hero(baskets=baskets, period_label=period_label)
from .sector_lens_ai_service import (
    build_insight_target_key,
    generate_sector_causal_insight,
    get_saved_sector_insight,
    save_sector_insight,
)
from .sector_lens_data import (
    fetch_stock_fundamental,
    fetch_tx_recent_kline,
    get_basket_groups,
    get_sector_lens_config,
    list_ths_industries_catalog,
    norm_codes_list,
    safe_median,
)
from .ths_industry_service import _load_ths_mapping, enrich_industries_with_5d_persistence
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

PERIOD_META: dict[str, tuple[int, str]] = {
    "5d": (5, "近5个交易日"),
    "20d": (20, "近20个交易日"),
    "60d": (60, "近60个交易日"),
    "ytd": (250, "今年以来(YTD)"),
}


def _slice_anchor_dates(all_dates: list[str], period: str) -> list[str]:
    if not all_dates:
        return []
    p = period if period in PERIOD_META else "60d"
    if p == "ytd":
        cur_y = f"{datetime.now().year}-01-01"
        ytd_idx = next((i for i, d in enumerate(all_dates) if d >= cur_y), 0)
        start_idx = max(0, ytd_idx - 1)
        return all_dates[start_idx:]
    n_days = PERIOD_META[p][0]
    return all_dates[-(n_days + 1):] if len(all_dates) > n_days else all_dates


def _build_stitched_close_map(
    code_or_sym: str,
    bench_date: str,
    live_price: float | None = None,
    live_pct: float | None = None,
    is_index: bool = False,
) -> dict[str, float]:
    rows = fetch_tx_recent_kline(code_or_sym, start_date=f"{datetime.now().year - 1}-01-01", is_index=is_index)
    cmap = {r["date"]: float(r["close"]) for r in rows if r.get("date") and r.get("close")}
    if bench_date and cmap:
        last_dt = max(cmap.keys())
        if last_dt < bench_date:
            if live_pct is not None and pd.notna(live_pct):
                cmap[bench_date] = cmap[last_dt] * (1.0 + float(live_pct) / 100.0)
            elif live_price and live_price > 0:
                cmap[bench_date] = float(live_price)
        elif last_dt == bench_date and live_price and live_price > 0 and is_index:
            cmap[bench_date] = float(live_price)
    return cmap


def _compute_equal_weight_curve(dates: list[str], close_maps: list[dict[str, float]]) -> list[float]:
    if not dates:
        return []
    cum = 1.0
    out = [0.0]
    for i in range(1, len(dates)):
        d_prev, d_cur = dates[i - 1], dates[i]
        rets: list[float] = []
        for cm in close_maps:
            p0 = cm.get(d_prev)
            p1 = cm.get(d_cur)
            if p0 and p1 and p0 > 0:
                rets.append(p1 / p0 - 1.0)
        if rets:
            cum *= 1.0 + (sum(rets) / len(rets))
        out.append(round((cum - 1.0) * 100.0, 2))
    return out


def _fmt_opt(val: float | None, suffix: str = "%") -> str:
    if val is None:
        return "--"
    sign = "+" if suffix == "%" and val > 0 else ""
    return f"{sign}{val}{suffix}"


_NEW_IPO_NAME_RE = re.compile(r"^[NC][\u4e00-\u9fa5A-Za-z]")


def _is_unbounded_new_stock(name: Any, kline_days: int | None = None, pct: float | None = None) -> bool:
    """识别上市首日(N)及前5日无涨跌幅限制次新股(C)，避免极端涨跌幅与失真估值污染篮子统计。"""
    nm = str(name or "").strip()
    if _NEW_IPO_NAME_RE.match(nm):
        return True
    if kline_days is not None and 0 < kline_days <= 5 and pct is not None and abs(float(pct)) > 21.0:
        return True
    return False



def compare_sector_baskets(
    group_id: str = "tech_chains",
    baskets_override: list[dict[str, Any]] | None = None,
    period: str = "60d",
    force: bool = False,
) -> dict[str, Any]:
    """多篮子（2~3个）走势剪刀差、资金热度与同花顺基本面中位数横向 PK。"""
    p_key = period if period in PERIOD_META else "60d"
    _, p_label = PERIOD_META[p_key]
    phase = market_phase_label()
    bench_date = phase["benchmark_date"]

    groups = get_basket_groups()
    target_group = next((g for g in groups if g["id"] == group_id), groups[0])
    raw_baskets = baskets_override if (isinstance(baskets_override, list) and len(baskets_override) >= 2) else target_group["baskets"]

    palette = ["#dc2626", "#2563eb", "#d97706"]
    resolved_baskets: list[dict[str, Any]] = []
    all_codes: list[str] = []

    for idx, b in enumerate(raw_baskets[:3]):
        codes = norm_codes_list(b.get("codes") or [])
        dyn = str(b.get("dynamic_source") or "").strip()
        if not codes and dyn == "hot_top10":
            try:
                hot_res = get_hot_aggregation(limit=16, force=False)
                top_pool = list(hot_res.get("top10") or [])
                codes = [
                    str(x["code"]).zfill(6)
                    for x in top_pool
                    if x.get("code") and not _is_unbounded_new_stock(x.get("name"), pct=x.get("pct"))
                ][:8]
                if len(codes) < 8:
                    seen_c = set(codes)
                    for p_node in (hot_res.get("platforms") or {}).values():
                        for it in (p_node.get("items") or [])[:15]:
                            c_str = str(it.get("code") or "").zfill(6)
                            if (
                                len(c_str) == 6
                                and c_str not in seen_c
                                and not _is_unbounded_new_stock(it.get("name"), pct=it.get("pct"))
                            ):
                                codes.append(c_str)
                                seen_c.add(c_str)
                                if len(codes) >= 8:
                                    break
                        if len(codes) >= 8:
                            break
            except Exception:
                codes = []
            if not codes:
                codes = ["000158", "600839", "002195", "600410", "002230", "300339"]
        resolved_baskets.append({
            "key": str(b.get("key") or f"b_{idx + 1}"),
            "name": str(b.get("name") or f"篮子{idx + 1}"),
            "color": str(b.get("color") or palette[idx % len(palette)]),
            "desc": str(b.get("desc") or ""),
            "dynamic_source": dyn,
            "codes": codes,
        })
        all_codes.extend(codes)

    unique_codes = list(dict.fromkeys(all_codes))

    # 1. 实时批量行情 + 沪深300基准现价
    q_map: dict[str, dict[str, Any]] = {}
    if unique_codes:
        qdf = source.spot_quotes(unique_codes)
        if qdf is not None and not qdf.empty:
            for c_str, rec in zip(qdf["code"].astype(str).str.zfill(6), qdf.to_dict("records")):
                q_map[c_str] = rec

    market_total_yi = 0.0
    hs300_live_px: float | None = None
    hs300_live_pct: float | None = None
    try:
        idx_df = market_facts.Fact("index_spot").read(45)
        if idx_df is not None and not idx_df.empty:
            for _, r in idx_df.iterrows():
                sym = str(r.get("symbol") or "")
                if sym in ("sh000001", "sz399001") and pd.notna(r.get("amount")):
                    market_total_yi += float(r["amount"]) / 1e8
                if sym == "sh000300" and pd.notna(r.get("price")):
                    hs300_live_px = float(r["price"])
                    hs300_live_pct = safe_round(r.get("pct"), 2)
    except Exception:
        pass

    # 2. 并发拉取日线序列与同花顺基本面
    kline_by_code: dict[str, dict[str, float]] = {}
    fin_by_code: dict[str, dict[str, Any]] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        f_hs300 = pool.submit(_build_stitched_close_map, "sh000300", bench_date, hs300_live_px, hs300_live_pct, True)
        f_klines = {
            c: pool.submit(
                _build_stitched_close_map,
                c,
                bench_date,
                q_map.get(c, {}).get("price"),
                q_map.get(c, {}).get("pct"),
                False,
            )
            for c in unique_codes
        }
        f_fins = {
            c: pool.submit(fetch_stock_fundamental, c, q_map.get(c))
            for c in unique_codes
        }

        hs300_cmap = f_hs300.result(timeout=10) or {}
        for c, fut in f_klines.items():
            try:
                kline_by_code[c] = fut.result(timeout=10) or {}
            except Exception:
                kline_by_code[c] = {}
        for c, fut in f_fins.items():
            try:
                fin_by_code[c] = fut.result(timeout=12) or fetch_stock_fundamental(c, q_map.get(c))
            except Exception:
                fin_by_code[c] = {"code": c, "name": q_map.get(c, {}).get("name") or c}

    base_dates = sorted(hs300_cmap.keys())
    if not base_dates and kline_by_code:
        longest = max(kline_by_code.values(), key=len)
        base_dates = sorted(longest.keys())
    chart_dates = _slice_anchor_dates(base_dates, p_key)
    hs300_curve = _compute_equal_weight_curve(chart_dates, [hs300_cmap]) if hs300_cmap else [0.0] * len(chart_dates)
    hs300_ret = hs300_curve[-1] if hs300_curve else 0.0

    # 3. 聚合各篮子走势、交易热度与基本面中位数
    basket_summaries: list[dict[str, Any]] = []
    chart_series: list[dict[str, Any]] = []

    for b in resolved_baskets:
        b_codes = b["codes"]
        stocks_detail: list[dict[str, Any]] = []
        valid_cmaps: list[dict[str, float]] = []
        for c in b_codes:
            item = dict(fin_by_code.get(c) or {"code": c, "name": c})
            cm = kline_by_code.get(c) or {}
            is_ipo = _is_unbounded_new_stock(item.get("name"), kline_days=len(cm) if cm else None, pct=item.get("pct"))
            item["is_new_ipo"] = is_ipo
            if len(chart_dates) >= 2 and cm.get(chart_dates[0]) and cm.get(chart_dates[-1]):
                item["period_pct"] = safe_round((cm[chart_dates[-1]] / cm[chart_dates[0]] - 1.0) * 100.0, 2)
            else:
                item["period_pct"] = None
            if cm and not is_ipo:
                valid_cmaps.append(cm)
            stocks_detail.append(item)

        if not valid_cmaps:
            valid_cmaps = [kline_by_code[c] for c in b_codes if kline_by_code.get(c)]
        curve = _compute_equal_weight_curve(chart_dates, valid_cmaps) if valid_cmaps else [0.0] * len(chart_dates)
        period_ret = curve[-1] if curve else 0.0
        recent_5d_ret = safe_round(curve[-1] - curve[-6], 2) if len(curve) >= 6 else period_ret

        stocks_detail.sort(key=lambda x: (not x.get("is_new_ipo"), x.get("pct") is not None, x.get("pct") or -999.0), reverse=True)
        clean_stocks = [s for s in stocks_detail if not s.get("is_new_ipo")] or stocks_detail

        pcts = [s["pct"] for s in clean_stocks if s.get("pct") is not None]
        amts = [s["amount_yi"] for s in clean_stocks if s.get("amount_yi") is not None]
        turns = [s["turnover"] for s in clean_stocks if s.get("turnover") is not None]
        up_cnt = sum(1 for v in pcts if v > 0)
        down_cnt = sum(1 for v in pcts if v < 0)
        tot_b_amt = safe_round(sum(amts), 1) if amts else None
        crowding_pct = safe_round((tot_b_amt / market_total_yi) * 100.0, 2) if (tot_b_amt and market_total_yi > 0) else None

        leader = clean_stocks[0] if clean_stocks else None
        heavyweights = sorted(clean_stocks, key=lambda s: float(s.get("amount_yi") or 0.0), reverse=True)[:2]
        core_anchor_text = "、".join(
            f"{h['name']}({_fmt_opt(h.get('pct'))})" for h in heavyweights if h.get("name")
        ) or "--"

        summary = {
            "key": b["key"],
            "name": b["name"],
            "color": b["color"],
            "desc": b["desc"],
            "dynamic_source": b["dynamic_source"],
            "codes": b_codes,
            "stock_count": len(clean_stocks),
            "today_avg_pct": safe_round(sum(pcts) / len(pcts), 2) if pcts else None,
            "period_return_pct": period_ret,
            "recent_5d_return_pct": recent_5d_ret,
            "excess_vs_hs300_pct": safe_round(period_ret - hs300_ret, 2),
            "total_amount_yi": tot_b_amt,
            "crowding_pct": crowding_pct,
            "avg_turnover": safe_round(sum(turns) / len(turns), 2) if turns else None,
            "up_count": up_cnt,
            "down_count": down_cnt,
            "leader_text": f"{leader['name']}({_fmt_opt(leader.get('pct'))})" if leader else "--",
            "core_anchor_text": core_anchor_text,
            "fundamentals": {
                "median_pe": safe_median([s.get("pe") for s in clean_stocks if 0 < (s.get("pe") or 0) < 500], 1),
                "median_pb": safe_median([s.get("pb") for s in clean_stocks if (s.get("pb") or 0) > 0], 2),
                "median_fwd_pe": safe_median([s.get("fwd_pe") for s in clean_stocks if 0 < (s.get("fwd_pe") or 0) < 500], 1),
                "median_rev_yoy": safe_median([s.get("rev_yoy") for s in clean_stocks], 1),
                "median_profit_yoy": safe_median([s.get("profit_yoy") for s in clean_stocks], 1),
                "median_fwd_eps_growth": safe_median([s.get("fwd_eps_growth") for s in clean_stocks], 1),
                "median_gross_margin": safe_median([s.get("gross_margin") for s in clean_stocks], 1),
                "median_roe": safe_median([s.get("roe") for s in clean_stocks], 1),
            },
            "stocks": stocks_detail,
        }
        basket_summaries.append(summary)
        chart_series.append({"key": b["key"], "name": b["name"], "color": b["color"], "data": curve})

    scissors: dict[str, Any] | None = None
    if len(chart_series) >= 2 and chart_dates:
        s_a, s_b = chart_series[0], chart_series[1]
        diff_arr = [round((a or 0.0) - (bb or 0.0), 2) for a, bb in zip(s_a["data"], s_b["data"])]
        recent_5d_delta = round(diff_arr[-1] - diff_arr[-6], 2) if len(diff_arr) >= 6 else (diff_arr[-1] if diff_arr else 0.0)
        scissors = {
            "label": f"{s_a['name']} − {s_b['name']} 剪刀差",
            "latest_spread_pct": diff_arr[-1] if diff_arr else 0.0,
            "recent_5d_delta_pct": recent_5d_delta,
            "data": diff_arr,
        }

    # 4. 生成去套话的盘面资金结构初稿（若已有当日 AI 因果归因或人工改稿则优先采用）
    sorted_by_ret = sorted(basket_summaries, key=lambda x: x["period_return_pct"] or -999.0, reverse=True)
    top_b, bot_b = sorted_by_ret[0], sorted_by_ret[-1]
    spread_v = round((top_b["period_return_pct"] or 0.0) - (bot_b["period_return_pct"] or 0.0), 2)
    recent_gap_5d = round((top_b.get("recent_5d_return_pct") or 0.0) - (bot_b.get("recent_5d_return_pct") or 0.0), 2)
    slope_word = f"近5日继续走扩 {recent_gap_5d:+.2f}%" if recent_gap_5d >= 0 else f"近5日边际收敛 {recent_gap_5d:+.2f}%"

    stage_verdict = (
        f"{p_label}「{top_b['name']}」累计 {_fmt_opt(top_b['period_return_pct'])} 占优，"
        f"相对「{bot_b['name']}」（{_fmt_opt(bot_b['period_return_pct'])}）拉开 {spread_v:+.2f}% 剪刀差"
        f"（{slope_word}，同期沪深300 {_fmt_opt(hs300_ret)}）。"
    )
    structure_parts = []
    for b in basket_summaries:
        crowd_s = f"、占全A {b['crowding_pct']}%" if b.get("crowding_pct") else ""
        structure_parts.append(
            f"「{b['name']}」今日红盘 {b['up_count']}/{b['stock_count']} 家（成交 {b['total_amount_yi'] or '--'} 亿{crowd_s}），"
            f"大成交中军集中于 {b['core_anchor_text']}"
        )
    key_variables = "；".join(structure_parts) + "。"
    watch_signals = [
        f"中军承接定强弱：观察强势端成交重心 {top_b['core_anchor_text']} 能否稳住分时与短均线，以及弱势端 {bot_b['core_anchor_text']} 何时缩量止跌。",
        f"资金重心与边际拐点：当前「{top_b['name']}」成交 {top_b['total_amount_yi'] or '--'} 亿 vs「{bot_b['name']}」{bot_b['total_amount_yi'] or '--'} 亿，留意外部事件落地后的资金高低切换信号。",
    ]

    target_key = build_insight_target_key(mode="pk", group_id=target_group["id"], baskets=basket_summaries)
    insight_source = "rule_draft"
    insight_model = ""
    saved_custom_focus = ""
    if not force:
        saved_ins = get_saved_sector_insight(target_key, bench_date, p_key)
        if saved_ins:
            stage_verdict = saved_ins["stage_verdict"]
            key_variables = saved_ins["key_variables"]
            watch_signals = saved_ins.get("watch_signals") or watch_signals
            insight_source = str(saved_ins.get("source_mode") or "ai")
            insight_model = str(saved_ins.get("model") or "")
            saved_custom_focus = str(saved_ins.get("custom_focus") or "")

    cfg = get_sector_lens_config()
    headline = " vs ".join(b["name"] for b in basket_summaries)
    wechat_lines = [
        f"【{cfg['card_title']}｜{headline}】",
        f"📅 统计区间：{p_label}（截至 {bench_date}）",
        "",
        f"🎯 阶段表现定调：\n{stage_verdict}",
        "",
        f"⚡ 核心驱动与资金分歧：\n{key_variables}",
        "",
        "📊 核心指标横向对比（篮子中位数）：",
    ]
    for b in basket_summaries:
        fn = b["fundamentals"]
        wechat_lines.append(
            f"• {b['name']}：当日 {_fmt_opt(b['today_avg_pct'])}｜区间 {_fmt_opt(b['period_return_pct'])}｜"
            f"PE {fn['median_pe'] or '--'}x｜净利同比 {_fmt_opt(fn['median_profit_yoy'])}｜ROE {_fmt_opt(fn['median_roe'])}"
        )
    wechat_lines.extend([
        "",
        "👀 关键观察与应对路标：",
        *[f"{i + 1}. {s}" for i, s in enumerate(watch_signals)],
        "",
        cfg["compliance_footer"],
    ])

    comparison = {
        "spread_pct": spread_v,
        "recent_gap_5d_pct": recent_gap_5d,
        "benchmark_pct": hs300_ret,
        "scissors": scissors,
    }
    require_numeric_grounding(wechat_lines, [basket_summaries, comparison, {"market_total_yi": market_total_yi}])
    return clean_json({
        "mode": "pk",
        "comparison": comparison,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "benchmark_date": bench_date,
        "group_id": target_group["id"],
        "target_key": target_key,
        "market_total_yi": safe_round(market_total_yi, 1) if market_total_yi > 0 else None,
        "ai_available": llm.available(),
        "headline": headline,
        "subtitle": target_group.get("subtitle") or "",
        "period": p_key,
        "period_label": p_label,
        "chart": {
            "dates": [d[5:] for d in chart_dates],
            "full_dates": chart_dates,
            "series": chart_series,
            "benchmark": {"name": "沪深300", "data": hs300_curve, "period_return_pct": hs300_ret},
            "scissors": scissors,
        },
        "baskets": basket_summaries,
        "card_hero": _build_sector_hero(basket_summaries, p_label),
        "client_card": {
            "headline": headline,
            "card_hero": _build_sector_hero(basket_summaries, p_label),
            "subtitle": f"{p_label} · 走势剪刀差与驱动归因",
            "stage_verdict": stage_verdict,
            "key_variables": key_variables,
            "watch_signals": watch_signals,
            "source_mode": insight_source,
            "model": insight_model,
            "custom_focus": saved_custom_focus,
            "wechat_text": "\n".join(wechat_lines),
        },
        "config": cfg,
        "preset_groups": groups,
    })


def get_single_industry_lens(
    industry_name: str = "食品饮料",
    period: str = "60d",
    force: bool = False,
) -> dict[str, Any]:
    """同花顺单行业深潜（兼容一级大类如『食品饮料』与二级细分如『白酒/半导体/银行』，全链路同花顺同源）。"""
    nm = str(industry_name or "食品饮料").strip()
    p_key = period if period in PERIOD_META else "60d"
    _, p_label = PERIOD_META[p_key]
    phase = market_phase_label()
    bench_date = phase["benchmark_date"]

    mapping = _load_ths_mapping()
    by_l2: dict[str, list[dict[str, str]]] = mapping.get("by_l2") or {}

    is_l1 = False
    sub_l2_names: list[str] = []
    members: list[dict[str, str]] = []
    if nm in by_l2:
        members = by_l2[nm]
        sub_l2_names = [nm]
    else:
        for l2_k, arr in by_l2.items():
            matched = [x for x in arr if x.get("l1") == nm]
            if matched:
                is_l1 = True
                sub_l2_names.append(l2_k)
                members.extend(matched)
        if not members and by_l2:
            fuzzy = next((k for k in by_l2 if nm in k or k in nm), next(iter(by_l2.keys())))
            nm = fuzzy
            members = by_l2[nm]
            sub_l2_names = [nm]

    codes = list(dict.fromkeys(m["code"] for m in members))

    # 1. 同花顺板块资金流 + 全市场总成交额（算拥挤度）+ 全部成分股实时行情
    board_rows: dict[str, dict[str, Any]] = {}
    try:
        bdf = market_facts.Fact("industry_boards").read(90)
        if bdf is not None and not bdf.empty:
            for _, r in bdf.iterrows():
                bn = str(r.get("name") or "").strip()
                if bn:
                    board_rows[bn] = r.to_dict()
    except Exception:
        pass

    market_total_yi = 0.0
    hs300_live_px: float | None = None
    hs300_live_pct: float | None = None
    try:
        idx_df = market_facts.Fact("index_spot").read(45)
        if idx_df is not None and not idx_df.empty:
            for _, r in idx_df.iterrows():
                sym = str(r.get("symbol") or "")
                if sym in ("sh000001", "sz399001") and pd.notna(r.get("amount")):
                    market_total_yi += float(r["amount"]) / 1e8
                if sym == "sh000300" and pd.notna(r.get("price")):
                    hs300_live_px = float(r["price"])
                    hs300_live_pct = safe_round(r.get("pct"), 2)
    except Exception:
        pass

    q_df = source.spot_quotes(codes) if codes else pd.DataFrame()
    q_map: dict[str, dict[str, Any]] = {}
    if q_df is not None and not q_df.empty:
        for _, r in q_df.iterrows():
            q_map[str(r["code"]).zfill(6)] = r.to_dict()

    # 汇总板块涨跌幅、成交额、净流入、涨跌家数
    sub_breakdown: list[dict[str, Any]] = []
    tot_amt_yi = 0.0
    tot_net_yi = 0.0
    has_net = False
    for s_l2 in sorted(sub_l2_names):
        br = board_rows.get(s_l2)
        if br:
            a_yi = float(br["amount"]) / 1e8 if pd.notna(br.get("amount")) else 0.0
            n_yi = float(br["net_inflow"]) / 1e8 if pd.notna(br.get("net_inflow")) else 0.0
            tot_amt_yi += a_yi
            tot_net_yi += n_yi
            has_net = True
            sub_breakdown.append({
                "name": s_l2,
                "pct": safe_round(br.get("pct"), 2),
                "amount_yi": safe_round(a_yi, 1),
                "net_inflow_yi": safe_round(n_yi, 2),
                "leader": br.get("leader") or "--",
            })

    pcts_all = [float(q["pct"]) for q in q_map.values() if q.get("pct") is not None and pd.notna(q.get("pct"))]
    if tot_amt_yi <= 0:
        tot_amt_yi = sum(float(q["amount"]) / 1e8 for q in q_map.values() if q.get("amount") is not None and pd.notna(q.get("amount")))
    up_cnt = sum(1 for p in pcts_all if p > 0)
    down_cnt = sum(1 for p in pcts_all if p < 0)
    today_pct = (
        sub_breakdown[0]["pct"]
        if (not is_l1 and len(sub_breakdown) == 1 and sub_breakdown[0].get("pct") is not None)
        else (safe_round(sum(pcts_all) / len(pcts_all), 2) if pcts_all else None)
    )
    crowding_pct = safe_round(tot_amt_yi / market_total_yi * 100.0, 2) if (tot_amt_yi > 0 and market_total_yi > 0) else None

    persistence_info = None
    if not is_l1 and sub_breakdown:
        enr = enrich_industries_with_5d_persistence(
            [{"name": nm, "pct": today_pct, "amount_yi": safe_round(tot_amt_yi, 1)}],
            ref_date=bench_date,
            max_boards=1,
        )
        if enr:
            persistence_info = enr[0]

    # 2. 遴选核心龙头与高活跃前排成分股（市值前10 + 当日成交额前6 去重取前12）
    ranked_by_cap = sorted(
        q_map.values(),
        key=lambda x: float(x.get("mkt_cap") or 0.0),
        reverse=True,
    )
    ranked_by_amt = sorted(
        q_map.values(),
        key=lambda x: float(x.get("amount") or 0.0),
        reverse=True,
    )
    core_codes = list(dict.fromkeys(
        [str(x["code"]).zfill(6) for x in ranked_by_cap[:10]]
        + [str(x["code"]).zfill(6) for x in ranked_by_amt[:6]]
    ))[:12]

    # 3. 走势曲线（二级行业优先用同花顺官方行业日线指数，一级大类用核心成分股等权净值）+ 核心股基本面
    hs300_cmap = _build_stitched_close_map("sh000300", bench_date, hs300_live_px, hs300_live_pct, is_index=True)
    base_dates = sorted(hs300_cmap.keys())
    chart_dates = _slice_anchor_dates(base_dates, p_key)
    hs300_curve = _compute_equal_weight_curve(chart_dates, [hs300_cmap]) if hs300_cmap else [0.0] * len(chart_dates)

    ind_cmap: dict[str, float] = {}
    if not is_l1:
        try:
            start_s = (datetime.now() - timedelta(days=400)).strftime("%Y%m%d")
            end_s = datetime.now().strftime("%Y%m%d")
            idf = cache.cached(
                f"lens:ths_idx_hist:{nm}:{bench_date}",
                ttl=7200,
                fn=lambda: tracked_call(
                    "行业日线指数(同花顺)",
                    lambda: ak.stock_board_industry_index_ths(symbol=nm, start_date=start_s, end_date=end_s),
                    retries=0,
                ),
            )
            if idf is not None and not idf.empty:
                c_dt = next((c for c in idf.columns if "日期" in str(c)), "日期")
                c_cl = next((c for c in idf.columns if "收盘" in str(c)), "收盘价")
                for _, r in idf.iterrows():
                    ds = pd.to_datetime(r[c_dt]).strftime("%Y-%m-%d")
                    cv = float(r[c_cl])
                    if ds and cv > 0:
                        ind_cmap[ds] = cv
                if ind_cmap and max(ind_cmap.keys()) < bench_date and today_pct is not None:
                    last_cl = ind_cmap[max(ind_cmap.keys())]
                    ind_cmap[bench_date] = last_cl * (1.0 + float(today_pct) / 100.0)
        except Exception as e:
            log.debug("同花顺行业指数 %s 回退成分股合成: %s", nm, e)

    core_klines: dict[str, dict[str, float]] = {}
    core_fins: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        f_kl = {
            c: pool.submit(
                _build_stitched_close_map,
                c,
                bench_date,
                q_map.get(c, {}).get("price"),
                q_map.get(c, {}).get("pct"),
                False,
            )
            for c in core_codes
        }
        f_fn = {c: pool.submit(fetch_stock_fundamental, c, q_map.get(c)) for c in core_codes}
        for c, fut in f_kl.items():
            try:
                core_klines[c] = fut.result(timeout=10) or {}
            except Exception:
                core_klines[c] = {}
        for c in core_codes:
            try:
                item = f_fn[c].result(timeout=12)
            except Exception:
                item = fetch_stock_fundamental(c, q_map.get(c))
            cm = core_klines.get(c) or {}
            item["is_new_ipo"] = _is_unbounded_new_stock(
                item.get("name"),
                kline_days=len(cm) if cm else None,
                pct=item.get("pct"),
            )
            if len(chart_dates) >= 2 and cm.get(chart_dates[0]) and cm.get(chart_dates[-1]):
                item["period_pct"] = safe_round((cm[chart_dates[-1]] / cm[chart_dates[0]] - 1.0) * 100.0, 2)
            else:
                item["period_pct"] = None
            core_fins.append(item)

    if ind_cmap:
        ind_curve = _compute_equal_weight_curve(chart_dates, [ind_cmap])
        curve_source_note = "同花顺官方行业日线指数"
    else:
        ind_curve = _compute_equal_weight_curve(chart_dates, [cm for cm in core_klines.values() if cm])
        curve_source_note = "同花顺行业核心成分股等权净值"

    alpha_curve = [round((a or 0.0) - (b or 0.0), 2) for a, b in zip(ind_curve, hs300_curve)]
    ind_ret = ind_curve[-1] if ind_curve else 0.0
    ind_recent_5d = safe_round(ind_curve[-1] - ind_curve[-6], 2) if len(ind_curve) >= 6 else ind_ret
    hs300_ret = hs300_curve[-1] if hs300_curve else 0.0
    alpha_ret = round(ind_ret - hs300_ret, 2)
    alpha_5d_delta = round(alpha_curve[-1] - alpha_curve[-6], 2) if len(alpha_curve) >= 6 else alpha_ret

    clean_core = [s for s in core_fins if not s.get("is_new_ipo")] or core_fins
    fundamentals_med = {
        "median_pe": safe_median([s.get("pe") for s in clean_core if 0 < (s.get("pe") or 0) < 500], 1),
        "median_pb": safe_median([s.get("pb") for s in clean_core if (s.get("pb") or 0) > 0], 2),
        "median_fwd_pe": safe_median([s.get("fwd_pe") for s in clean_core if 0 < (s.get("fwd_pe") or 0) < 500], 1),
        "median_rev_yoy": safe_median([s.get("rev_yoy") for s in clean_core], 1),
        "median_profit_yoy": safe_median([s.get("profit_yoy") for s in clean_core], 1),
        "median_fwd_eps_growth": safe_median([s.get("fwd_eps_growth") for s in clean_core], 1),
        "median_gross_margin": safe_median([s.get("gross_margin") for s in clean_core], 1),
        "median_roe": safe_median([s.get("roe") for s in clean_core], 1),
    }

    net_inflow_yi = safe_round(tot_net_yi, 2) if has_net else None
    net_str = f"主力净流入 {net_inflow_yi:+.2f} 亿" if net_inflow_yi is not None else f"总成交 {tot_amt_yi:.1f} 亿"
    heavyweights = sorted(clean_core, key=lambda x: float(x.get("amount_yi") or 0.0), reverse=True)[:3]
    heavy_str = "、".join(f"{x['name']}({_fmt_opt(x.get('pct'))})" for x in heavyweights) or "--"
    top3_leaders = sorted(clean_core, key=lambda x: x.get("pct") or -999.0, reverse=True)[:3]
    leader_str = "、".join(f"{x['name']}({_fmt_opt(x.get('pct'))})" for x in top3_leaders) or "--"

    stage_verdict = (
        f"「{nm}」今日 {_fmt_opt(today_pct)}（红盘 {up_cnt} / 绿盘 {down_cnt} 家），"
        f"{p_label}累计 {_fmt_opt(ind_ret)}，相对沪深300超额 {_fmt_opt(alpha_ret)}（近5日超额边际 {alpha_5d_delta:+.2f}%）。"
    )
    sub_hint = ""
    if is_l1 and sub_breakdown:
        sub_sorted = sorted(sub_breakdown, key=lambda s: s.get("pct") or -999.0, reverse=True)
        sub_hint = f"；细分内部以「{sub_sorted[0]['name']}」({_fmt_opt(sub_sorted[0].get('pct'))}) 相对占优"
    key_variables = (
        f"今日板块 {net_str}（占全A成交 {crowding_pct or '--'}%），大成交中军权重集中于 {heavy_str}{sub_hint}。"
    )
    watch_signals = [
        f"中军权重承接：观察成交重心 {heavy_str} 能否稳住分时均线并维持量能配合。",
        f"拥挤度与超额拐点：当前占全A成交 {crowding_pct or '--'}%，跟踪后续催化落地后的净流入持续性。",
    ]

    target_key = build_insight_target_key(mode="industry", industry=nm)
    insight_source = "rule_draft"
    insight_model = ""
    saved_custom_focus = ""
    if not force:
        saved_ins = get_saved_sector_insight(target_key, bench_date, p_key)
        if saved_ins:
            stage_verdict = saved_ins["stage_verdict"]
            key_variables = saved_ins["key_variables"]
            watch_signals = saved_ins.get("watch_signals") or watch_signals
            insight_source = str(saved_ins.get("source_mode") or "ai")
            insight_model = str(saved_ins.get("model") or "")
            saved_custom_focus = str(saved_ins.get("custom_focus") or "")

    cfg = get_sector_lens_config()
    wechat_text = "\n".join([
        f"【{cfg['card_title']}｜{nm}深度体检】",
        f"📅 统计区间：{p_label}（截至 {bench_date}）",
        "",
        f"🎯 阶段表现定调：\n{stage_verdict}",
        "",
        f"⚡ 核心驱动与资金分歧：\n{key_variables}",
        "",
        "👀 关键观察与应对路标：",
        *[f"{i + 1}. {s}" for i, s in enumerate(watch_signals)],
        "",
        cfg["compliance_footer"],
    ])

    single_basket_as_card = [{
        "key": "industry_main",
        "name": nm,
        "color": "#dc2626",
        "desc": f"同花顺{'一级行业大类' if is_l1 else '二级细分行业'}（共 {len(codes)} 只成分股）",
        "stock_count": len(codes),
        "today_avg_pct": today_pct,
        "period_return_pct": ind_ret,
        "recent_5d_return_pct": ind_recent_5d,
        "excess_vs_hs300_pct": alpha_ret,
        "total_amount_yi": safe_round(tot_amt_yi, 1),
        "crowding_pct": crowding_pct,
        "avg_turnover": safe_median([s.get("turnover") for s in clean_core], 2),
        "up_count": up_cnt,
        "down_count": down_cnt,
        "leader_text": leader_str,
        "core_anchor_text": heavy_str,
        "fundamentals": fundamentals_med,
        "stocks": core_fins,
    }]

    require_numeric_grounding(wechat_text, {
        "baskets": single_basket_as_card,
        "market_total_yi": safe_round(market_total_yi, 1) if market_total_yi > 0 else None,
        "alpha_5d_delta_pct": alpha_5d_delta,
        "net_inflow_yi": net_inflow_yi,
        "sub_industries": sub_breakdown,
    })
    return clean_json({
        "mode": "industry",
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "benchmark_date": bench_date,
        "industry": nm,
        "target_key": target_key,
        "market_total_yi": safe_round(market_total_yi, 1) if market_total_yi > 0 else None,
        "ai_available": llm.available(),
        "level": "L1" if is_l1 else "L2",
        "total_stocks": len(codes),
        "period": p_key,
        "period_label": p_label,
        "curve_source": curve_source_note,
        "capital": {
            "today_pct": today_pct,
            "amount_yi": safe_round(tot_amt_yi, 1),
            "crowding_pct": crowding_pct,
            "net_inflow_yi": net_inflow_yi,
            "up_count": up_cnt,
            "down_count": down_cnt,
            "persistence": persistence_info,
            "sub_industries": sub_breakdown,
        },
        "fundamentals": fundamentals_med,
        "core_stocks": core_fins,
        "chart": {
            "dates": [d[5:] for d in chart_dates],
            "full_dates": chart_dates,
            "series": [{"key": "ind", "name": nm, "color": "#dc2626", "data": ind_curve}],
            "benchmark": {"name": "沪深300", "data": hs300_curve, "period_return_pct": hs300_ret},
            "scissors": {
                "label": f"{nm} 相对沪深300超额(Alpha)",
                "latest_spread_pct": alpha_ret,
                "recent_5d_delta_pct": alpha_5d_delta,
                "data": alpha_curve,
            },
        },
        "baskets": single_basket_as_card,
        "client_card": {
            "headline": f"{nm} · 行业走势与基本面透视",
            "subtitle": f"{p_label} · 相对沪深300超额与驱动归因",
            "stage_verdict": stage_verdict,
            "key_variables": key_variables,
            "watch_signals": watch_signals,
            "source_mode": insight_source,
            "model": insight_model,
            "custom_focus": saved_custom_focus,
            "wechat_text": wechat_text,
        },
        "config": cfg,
        "catalog": list_ths_industries_catalog(),
    })


def generate_sector_lens_ai_insight(payload: dict[str, Any]) -> dict[str, Any]:
    """委托独立因果归因子服务：结合实时快讯时间线、跨市场锚点与投顾线索生成去 AI 腔结论并归档。"""
    return generate_sector_causal_insight(payload)


def save_sector_lens_custom_insight(payload: dict[str, Any]) -> dict[str, Any]:
    """持久化用户在行业透视长卡中手工微调的定调与路标。"""
    mode = str(payload.get("mode") or "pk").strip()
    group_id = str(payload.get("group_id") or "").strip()
    industry = str(payload.get("industry") or "").strip()
    period = str(payload.get("period") or "60d").strip()
    bench_date = str(payload.get("benchmark_date") or datetime.now().strftime("%Y-%m-%d")).strip()
    baskets = payload.get("baskets") or []
    target_key = str(payload.get("target_key") or "").strip() or build_insight_target_key(
        mode=mode,
        group_id=group_id,
        industry=industry,
        baskets=baskets,
    )
    require_numeric_grounding(
        {key: payload.get(key) for key in ("stage_verdict", "key_variables", "watch_signals")},
        {key: payload.get(key) for key in ("baskets", "comparison", "capital", "scissors", "market_total_yi")},
    )
    saved = save_sector_insight(
        target_key=target_key,
        bench_date=bench_date,
        period=period,
        stage_verdict=str(payload.get("stage_verdict") or ""),
        key_variables=str(payload.get("key_variables") or ""),
        watch_signals=payload.get("watch_signals") or [],
        source_mode="custom",
        custom_focus=str(payload.get("custom_focus") or ""),
    )
    return {"ok": True, "saved": saved}
