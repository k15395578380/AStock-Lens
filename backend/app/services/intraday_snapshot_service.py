"""盘中即时战报、外盘(日韩/美股)采集与历史时刻快照对比子模块。"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

import akshare as ak
import pandas as pd

from ..db import (
    Report,
    SessionLocal,
    delete_setting,
    get_setting,
    list_intraday_timeseries,
    prune_intraday_timeseries,
    set_intraday_timeseries,
    set_setting,
)
from . import cache, llm
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK
from .intraday_brief_curator import curate_intraday_flash_brief
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)


def fetch_external_asia_us_env() -> dict[str, Any]:
    """获取真正的外部环境：日经225、韩国KOSPI（实时）+ 隔夜美股（纳指/标普/道指）。"""
    asia_items: list[dict[str, Any]] = []
    us_items: list[dict[str, Any]] = []

    wanted_asia = [
        ("日经225", "日经225"),
        ("韩国KOSPI", "韩国KOSPI"),
    ]
    wanted_us = [
        ("纳斯达克", "隔夜纳指"),
        ("标普500", "标普500"),
        ("道琼斯", "隔夜道指"),
    ]

    try:
        gdf = cache.cached("cockpit:global_spot_v2", ttl=90, fn=ak.index_global_spot_em)
        if gdf is not None and not gdf.empty:
            c_nm = next((c for c in gdf.columns if "名称" in str(c)), "名称")
            c_px = next((c for c in gdf.columns if "最新价" in str(c)), "最新价")
            c_pct = next((c for c in gdf.columns if "涨跌幅" in str(c)), "涨跌幅")
            for kw, label in wanted_asia:
                hit = gdf[gdf[c_nm].astype(str).str.contains(kw, na=False)]
                if not hit.empty:
                    r0 = hit.iloc[0]
                    asia_items.append({
                        "name": label,
                        "value": safe_round(pd.to_numeric(r0.get(c_px), errors="coerce"), 2),
                        "pct": safe_round(pd.to_numeric(r0.get(c_pct), errors="coerce"), 2),
                    })
            for kw, label in wanted_us:
                hit = gdf[gdf[c_nm].astype(str).str.contains(kw, na=False)]
                if not hit.empty:
                    r0 = hit.iloc[0]
                    us_items.append({
                        "name": label,
                        "value": safe_round(pd.to_numeric(r0.get(c_px), errors="coerce"), 2),
                        "pct": safe_round(pd.to_numeric(r0.get(c_pct), errors="coerce"), 2),
                    })
    except Exception as e:
        log.debug("全球指数获取异常: %s", e)

    return {"asia": asia_items, "us": us_items}


def get_prev_day_turnover_fallback(curve_date: str) -> float | None:
    """优先从复盘表取昨日总成交额，若无则用上证+深证日线最近一日成交额兜底。"""
    try:
        from sqlalchemy import desc, select

        with SessionLocal() as s:
            row = (
                s.execute(
                    select(Report)
                    .where(Report.kind == "market_review", Report.ref == "daily", Report.date < curve_date)
                    .order_by(desc(Report.date))
                    .limit(1)
                )
                .scalar_one_or_none()
            )
            if row and row.data and row.data.get("total_turnover_yi"):
                return float(row.data["total_turnover_yi"])
    except Exception:
        pass

    try:
        from ..datasource.akshare_source import source

        sh_df = cache.cached("cockpit:prev_sh_daily", ttl=3600, fn=lambda: source.index_daily("000001", days=10))
        sz_df = cache.cached("cockpit:prev_sz_daily", ttl=3600, fn=lambda: source.index_daily("399001", days=10))
        if sh_df is not None and not sh_df.empty and sz_df is not None and not sz_df.empty:
            sh_prev = sh_df[sh_df["date"].astype(str) < curve_date].tail(1)
            sz_prev = sz_df[sz_df["date"].astype(str) < curve_date].tail(1)
            if not sh_prev.empty and not sz_prev.empty:
                tot = float(sh_prev.iloc[0].get("amount") or 0) + float(sz_prev.iloc[0].get("amount") or 0)
                if tot > 0:
                    return round(tot / 1e8, 1)
    except Exception:
        pass
    return None


VOL_CURVE_KEY = "intraday_vol_curves"
VOL_CURVE_KIND = "vol_curve"


def _load_all_vol_curves() -> dict[str, dict[str, float]]:
    curves = list_intraday_timeseries(VOL_CURVE_KIND, limit_days=6)
    if curves:
        return curves
    legacy = get_setting(VOL_CURVE_KEY, {}) or {}
    if isinstance(legacy, dict) and legacy:
        for d, cmap in sorted(legacy.items())[-6:]:
            if isinstance(cmap, dict):
                set_intraday_timeseries(VOL_CURVE_KIND, str(d)[:10], cmap)
        delete_setting(VOL_CURVE_KEY)
        return list_intraday_timeseries(VOL_CURVE_KIND, limit_days=6)
    return {}


_DEFAULT_U_ANCHORS: list[tuple[int, float]] = [
    (9 * 60 + 30, 0.018),
    (9 * 60 + 35, 0.115),
    (9 * 60 + 40, 0.170),
    (9 * 60 + 45, 0.220),
    (10 * 60 + 0, 0.330),
    (10 * 60 + 30, 0.465),
    (11 * 60 + 30, 0.625),
    (13 * 60 + 0, 0.625),
    (14 * 60 + 0, 0.810),
    (14 * 60 + 30, 0.885),
    (15 * 60 + 0, 1.000),
]


def _hhmm_to_min(hhmm: str) -> int | None:
    s = str(hhmm or "").strip()
    if len(s) >= 16 and s[4] == "-":
        s = s[11:16]
    parts = s.split(":")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1][:2].isdigit():
        return None
    return int(parts[0]) * 60 + int(parts[1][:2])


def _interp_anchors(anchors: list[tuple[int, float]], m: int) -> float:
    if m <= anchors[0][0]:
        return anchors[0][1]
    if m >= anchors[-1][0]:
        return anchors[-1][1]
    for i in range(1, len(anchors)):
        m0, r0 = anchors[i - 1]
        m1, r1 = anchors[i]
        if m <= m1:
            if m1 == m0:
                return r1
            return r0 + (r1 - r0) * ((m - m0) / (m1 - m0))
    return 1.0


def _is_full_day_curve(curve_map: Any) -> bool:
    if not isinstance(curve_map, dict) or len(curve_map) < 40:
        return False
    return max(str(k) for k in curve_map.keys()) >= "14:50"


def _backfill_intraday_vol_curves(curve_date: str, min_days: int = 3) -> dict[str, dict[str, float]]:
    """当本地缺少近期完整分时占比曲线时，用上证 5 分钟历史成交额冷启动补齐近 5 个交易日。"""
    all_curves = _load_all_vol_curves()
    valid_hist = [d for d, m in all_curves.items() if d < curve_date and _is_full_day_curve(m)]
    if len(valid_hist) >= min_days:
        return all_curves

    def _fetch_hist_curves() -> dict[str, dict[str, float]]:
        sh_df = ak.stock_zh_a_minute(symbol="sh000001", period="5", adjust="")
        if sh_df is None or sh_df.empty:
            return {}
        sh_df = sh_df.copy()
        sh_df["date"] = sh_df["day"].astype(str).str[:10]
        sh_df["hhmm"] = sh_df["day"].astype(str).str[11:16]
        sh_df["amount"] = pd.to_numeric(sh_df["amount"], errors="coerce").fillna(0.0)
        try:
            sz_df = ak.stock_zh_a_minute(symbol="sz399001", period="5", adjust="")
        except Exception:
            sz_df = None
        if sz_df is not None and not sz_df.empty:
            sz_df = sz_df.copy()
            sz_df["date"] = sz_df["day"].astype(str).str[:10]
            sz_df["hhmm"] = sz_df["day"].astype(str).str[11:16]
            sz_df["amount"] = pd.to_numeric(sz_df["amount"], errors="coerce").fillna(0.0)
            merged = pd.merge(
                sh_df[["date", "hhmm", "amount"]],
                sz_df[["date", "hhmm", "amount"]],
                on=["date", "hhmm"],
                how="left",
                suffixes=("_sh", "_sz"),
            )
            merged["amount"] = merged["amount_sh"] + merged["amount_sz"].fillna(0.0)
        else:
            merged = sh_df[["date", "hhmm", "amount"]].copy()
        hist_dates = sorted(d for d in merged["date"].unique() if d < curve_date)
        built: dict[str, dict[str, float]] = {}
        for d in hist_dates[-7:]:
            sub = merged[merged["date"] == d].sort_values("hhmm")
            if len(sub) < 44:
                continue
            cum = sub["amount"].fillna(0.0).cumsum()
            full_amt = float(cum.iloc[-1]) if not cum.empty else 0.0
            if full_amt <= 0:
                continue
            c_map: dict[str, float] = {}
            for hhmm, val in zip(sub["hhmm"], cum):
                c_map[str(hhmm)] = round(float(val) / full_amt, 4)
            if "09:30" not in c_map and "09:35" in c_map:
                c_map["09:30"] = round(max(0.015, c_map["09:35"] * 0.16), 4)
            if _is_full_day_curve(c_map):
                built[d] = c_map
        return {k: built[k] for k in sorted(built.keys())[-5:]}

    try:
        fetched = cache.cached(f"cockpit:vol_curve_backfill_v2:{curve_date}", ttl=3600, fn=_fetch_hist_curves)
        if fetched:
            updated = dict(all_curves)
            changed_dates: list[str] = []
            for d, cmap in fetched.items():
                existing = updated.get(d)
                # 已有 1 分钟精细曲线时不覆盖
                if isinstance(existing, dict) and len(existing) >= 180:
                    continue
                if existing != cmap:
                    updated[d] = cmap
                    changed_dates.append(d)
            if changed_dates:
                keep_keys = sorted(updated.keys())[-6:]
                for d in changed_dates:
                    if d in keep_keys:
                        set_intraday_timeseries(VOL_CURVE_KIND, d, updated[d])
                prune_intraday_timeseries(VOL_CURVE_KIND, keep_days=6)
                return {k: updated[k] for k in keep_keys}
    except Exception as e:
        log.debug("近5日分时占比曲线冷启动补齐失败: %s", e)

    return all_curves


def save_intraday_vol_curve(curve_date: str, points: list[dict[str, Any]]) -> None:
    """持久化当日分时累计成交额占比曲线至独立时序表（保留最近 6 天），供次日盘中同期对比。"""
    if not curve_date or not points or len(points) < 20:
        return
    last_amt = next((float(p["cum_amount"]) for p in reversed(points) if p.get("cum_amount")), 0.0)
    if last_amt <= 0:
        return
    curve_map: dict[str, float] = {}
    for p in points:
        t = str(p.get("time") or "")
        ca = p.get("cum_amount")
        if t and ca is not None:
            curve_map[t] = round(float(ca) / last_amt, 4)
    if len(curve_map) < 20:
        return
    set_intraday_timeseries(VOL_CURVE_KIND, curve_date, curve_map)
    prune_intraday_timeseries(VOL_CURVE_KIND, keep_days=6)


def get_intraday_progress_ratio(curve_date: str, latest_hhmm: str) -> tuple[float, str]:
    """优先使用近 5 日真实同分钟累计成交占比混合均值，若无则使用校准后的 A 股 U 型兜底曲线。"""
    m = _hhmm_to_min(latest_hhmm)
    if m is None:
        return 1.0, "default"
    if m >= 15 * 60:
        return 1.0, "full_day"

    all_curves = _backfill_intraday_vol_curves(curve_date)
    if isinstance(all_curves, dict):
        prev_dates = sorted(
            d for d in all_curves.keys()
            if d < curve_date and _is_full_day_curve(all_curves[d])
        )[-5:]
        if prev_dates:
            hhmm = f"{m // 60:02d}:{m % 60:02d}"
            day_ratios: list[float] = []
            for d in prev_dates:
                prev_map = all_curves[d]
                if hhmm in prev_map and float(prev_map[hhmm]) > 0.005:
                    day_ratios.append(float(prev_map[hhmm]))
                else:
                    anchors = sorted(
                        ((_hhmm_to_min(k), float(v)) for k, v in prev_map.items() if _hhmm_to_min(k) is not None and float(v) > 0),
                        key=lambda x: x[0],
                    )
                    if anchors:
                        day_ratios.append(max(0.015, _interp_anchors(anchors, m)))
            if len(day_ratios) >= 3:
                latest_r = day_ratios[-1]
                sorted_r = sorted(day_ratios)
                trimmed_r = sum(sorted_r[1:-1]) / len(sorted_r[1:-1])
                blended = 0.4 * latest_r + 0.6 * trimmed_r
                return max(0.015, round(blended, 4)), f"sync_{len(day_ratios)}d_mix:{prev_dates[-1]}"
            if len(day_ratios) == 2:
                blended = 0.5 * day_ratios[-1] + 0.5 * (sum(day_ratios) / 2.0)
                return max(0.015, round(blended, 4)), f"sync_2d_mix:{prev_dates[-1]}"
            if len(day_ratios) == 1:
                return max(0.015, round(day_ratios[0], 4)), f"sync_prev:{prev_dates[-1]}"

    return max(0.015, round(_interp_anchors(_DEFAULT_U_ANCHORS, m), 4)), "u_curve_fallback"


def get_prev_day_sync_ratio(curve_date: str, latest_hhmm: str) -> float | None:
    """返回上一交易日在 latest_hhmm 时刻的真实累计成交占比，用于计算昨日同期成交额。"""
    m = _hhmm_to_min(latest_hhmm)
    if m is None:
        return None
    if m >= 15 * 60:
        return 1.0
    all_curves = _backfill_intraday_vol_curves(curve_date)
    if not isinstance(all_curves, dict):
        return None
    prev_dates = sorted(
        d for d in all_curves.keys()
        if d < curve_date and _is_full_day_curve(all_curves[d])
    )
    if not prev_dates:
        return None
    prev_map = all_curves[prev_dates[-1]]
    hhmm = f"{m // 60:02d}:{m % 60:02d}"
    if hhmm in prev_map and float(prev_map[hhmm]) > 0.005:
        return float(prev_map[hhmm])
    anchors = sorted(
        ((_hhmm_to_min(k), float(v)) for k, v in prev_map.items() if _hhmm_to_min(k) is not None and float(v) > 0),
        key=lambda x: x[0],
    )
    if anchors:
        return max(0.015, round(_interp_anchors(anchors, m), 4))
    return None


def _intraday_override_key(curve_date: str) -> str:
    return f"intraday_verdict_override_v2:{curve_date}"


def save_intraday_scenarios_override(curve_date: str, payload: dict[str, Any]) -> dict[str, Any]:
    d = str(curve_date or datetime.now().strftime("%Y-%m-%d")).strip()
    raw_sigs = payload.get("watch_signals")
    if isinstance(raw_sigs, list):
        sigs = [str(x).strip() for x in raw_sigs if str(x or "").strip()][:3]
    elif isinstance(raw_sigs, str) and raw_sigs.strip():
        sigs = [ln.strip() for ln in raw_sigs.splitlines() if ln.strip()][:3]
    else:
        sigs = []
    saved = {
        "stage_verdict": str(payload.get("stage_verdict") or payload.get("interpretation") or "").strip(),
        "key_variables": str(payload.get("key_variables") or "").strip(),
        "watch_signals": sigs,
    }
    set_setting(_intraday_override_key(d), saved)
    return saved


def _build_dynamic_rule_intraday_verdict(
    snap_t: str,
    up_ratio: float,
    med_v: float | None,
    est_yi: float | None,
    vol_diff_pct: float | None,
    vol_label: str,
    scissors_v: float,
    up_sectors: list[dict[str, Any]],
    down_sectors: list[dict[str, Any]],
) -> tuple[str, str, list[str]]:
    """按当前真实市况生成黄金三段式（盘中定调 + 核心变量 + 关键观察信号），不凑绿黄红三态。"""
    phase_word = "午后" if snap_t < "13:00" else ("尾盘及明日开盘" if snap_t >= "14:15" else "后半程")
    top_sec = up_sectors[0]["name"] if up_sectors else "抗跌前排"
    dn_sec = down_sectors[0]["name"] if down_sectors else "高位调整板块"
    est_str = f"{est_yi:.0f}亿" if est_yi else "当前预估量"
    med_num = float(med_v) if med_v is not None else 0.0
    vd_num = float(vol_diff_pct) if vol_diff_pct is not None else 0.0

    # 分档 1：普跌承压盘
    if up_ratio <= 36.0 or med_num <= -1.0:
        vol_state = "放量宣泄抛压" if vd_num >= 6 else "尚未出现恐慌盘换手出清与极致缩量"
        stage_verdict = (
            f"截至 {snap_t} 全市场中位数 {med_num:+.2f}%、上涨占比仅 {up_ratio:.0f}%，当前{vol_state}，"
            "盘面处于防守控回撤窗口，弱势无行情方向先放一边，不急着左侧伸手接飞刀。"
        )
        key_variables = f"预计全天成交 {est_str}（{vol_label or '量能变化'}），{dn_sec} 领跌拖累情绪，重点看护盘资金承接力度。"
        watch_signals = [
            f"{phase_word}承接锚点：只盯宽基 ETF 或 {top_sec} 能否带量把上涨家数拉起来、跌停家数收敛；单边走弱没行情的板块直接跳过。",
            "仓位纪律：连续下杀的低位方向不追跌割肉，仓位调整留到修复反抽阳线时顺势处理；反抽阳线也不急着追高加回，先看能否放量扭转趋势。",
        ]
        return stage_verdict, key_variables, watch_signals

    # 分档 2：普涨强势盘
    if up_ratio >= 64.0 or med_num >= 0.8:
        stage_verdict = (
            f"截至 {snap_t} 盘面做多情绪饱满（上涨占比 {up_ratio:.0f}%、中位数 {med_num:+.2f}%），"
            f"处于良性进攻窗口，前排核心筹码顺势拿稳，日内情绪高点别追后排。"
        )
        key_variables = f"预计全天成交 {est_str}（{vol_label or '放量配合'}），资金向 {top_sec} 集中聚拢。"
        watch_signals = [
            f"{phase_word}续航确认：盯紧两市量能能否稳在 {est_str} 上方，以及 {top_sec} 前排封单稳固、炸板率可控。",
            "操作应对节奏：去弱留强守住逻辑硬核方向，后半程遇到放量滞涨冲高回落时管住手不追高加仓。",
        ]
        return stage_verdict, key_variables, watch_signals

    # 分档 3：存量分化与剪刀差博弈盘
    style_conflict = (
        f"双创成长领先蓝筹 {scissors_v:+.2f}%"
        if scissors_v >= 0.5
        else f"大盘蓝筹护盘领先双创 {abs(scissors_v):.2f}%"
        if scissors_v <= -0.5
        else "大小盘窄幅拉锯"
    )
    stage_verdict = (
        f"截至 {snap_t} 市场呈典型存量结构分化（中位数 {med_num:+.2f}%），指数波幅受控而板块冷热不均，"
        "操作上重结构催化、严守『买分歧不追一致』节奏。"
    )
    key_variables = f"风格剪刀差呈「{style_conflict}」，预计全天量能 {est_str}，{top_sec} 与 {dn_sec} 高低切换明显。"
    watch_signals = [
        f"{phase_word}破局信号：留意量能较 {est_str} 能否温和放大，以及大小盘剪刀差能否收敛形成同向合力。",
        f"盘中应对节奏：聚焦有催化支撑的 {top_sec} 核心承接，回避 {dn_sec} 及无量跟风脉冲品种。",
    ]
    return stage_verdict, key_variables, watch_signals


def build_intraday_instant_brief(
    curve_date: str,
    latest_hhmm: str,
    indices_bar: list[dict[str, Any]],
    five_gauges: dict[str, Any],
    breadth: dict[str, Any],
    sector_lifters: list[dict[str, Any]],
    sector_draggers: list[dict[str, Any]],
    top_lifters: list[dict[str, Any]],
    top_draggers: list[dict[str, Any]],
    allow_sync_ai: bool = False,
) -> dict[str, Any]:
    """构建《早盘捷报/盘中快报》长卡所需结构化数据与纯文字版（接入三岗独立采编与时间门禁）。"""
    me = five_gauges.get("money_effect") or {}
    vp = five_gauges.get("volume_pulse") or {}
    mf = five_gauges.get("mainline_focus") or {}
    ss = five_gauges.get("style_scissors") or {}

    snap_t = latest_hhmm or datetime.now().strftime("%H:%M")
    up_sectors = [
        {
            "name": x["name"],
            "pct": x["pct"],
            "net_inflow_yi": x["net_inflow_yi"],
            "leader": x.get("leader", "--"),
            "leader_pct": x.get("leader_pct"),
        }
        for x in sector_lifters[:3]
    ]
    down_sectors = [
        {"name": x["name"], "pct": x["pct"], "net_inflow_yi": x["net_inflow_yi"], "leader": x.get("leader", "--")}
        for x in sector_draggers[:3]
    ]

    curated = curate_intraday_flash_brief(
        curve_date=curve_date,
        snapshot_time=snap_t,
        indices_bar=indices_bar,
        me=me,
        vp=vp,
        ss=ss,
        up_sectors=up_sectors,
        down_sectors=down_sectors,
        limit=2,
        force=False,
        allow_sync_ai=allow_sync_ai,
    )
    badge = curated["verdict_badge"]
    catalysts = curated["catalysts"]
    fallback_note = curated.get("fallback_note") or f"截至 {snap_t}，领涨主线暂未见单一公开重磅消息突发，盘面以场内资金结构轮动为主。"

    idx_str = " ｜ ".join(
        f"{x['name'].replace('指数', '')} {'+' if (x.get('pct') or 0) > 0 else ''}{x.get('pct')}%"
        for x in indices_bar[:4]
    )
    up_str = "\n".join(
        f"  • {s['name']} {'+' if (s.get('pct') or 0) > 0 else ''}{s['pct']}%（领涨：{s['leader']}"
        + (f" {'+' if (s.get('leader_pct') or 0) > 0 else ''}{s['leader_pct']}%" if s.get("leader_pct") is not None else "")
        + "）"
        for s in up_sectors
    )
    dn_str = "、".join(f"{s['name']} {s['pct']}%" for s in down_sectors) or "--"
    cat_str = (
        "\n".join(f"  • [{c['source']} {c['time']}] {c['title']}" for c in catalysts[:2])
        if catalysts
        else f"  • {fallback_note}"
    )
    inflow_str = "、".join(
        f"{x['name']} {'+' if x['net_inflow_yi'] > 0 else ''}{x['net_inflow_yi']}亿"
        for x in (mf.get("top3_inflow") or [])[:3]
    ) or "--"
    med_v = breadth.get("median_pct")
    med_str = f"{med_v}%" if med_v is not None else "--"

    main_capital_focus = (
        f"主力净流入居前：{inflow_str}（前3行业成交占比 {mf.get('top3_turnover_share_pct') or '--'}%）"
    )
    scissors_v = float(ss.get("scissors_pct") or 0.0)
    lifter_names = "、".join(x["name"] for x in top_lifters[:2])
    dragger_names = "、".join(x["name"] for x in top_draggers[:2])
    if scissors_v >= 0.5:
        rhythm_summary = f"成长与题材方向领跑带节奏（双创领先蓝筹 {scissors_v:+.2f}%），" + (
            f"权重中 {lifter_names} 稳盘配合。" if lifter_names else "中小盘弹性占优。"
        )
    elif scissors_v <= -0.5:
        rhythm_summary = f"大盘权重护盘带节奏（蓝筹领先双创 {abs(scissors_v):.2f}%），" + (
            f"拉升主力为 {lifter_names}，" if lifter_names else ""
        ) + "中小题材相对分化。"
    else:
        rhythm_summary = "权重与题材同步震荡轮动，" + (
            f"拉升看 {lifter_names}，承压看 {dragger_names}。" if (lifter_names or dragger_names) else "盘面均衡推进。"
        )

    phase_title = "午后关键观察路标" if snap_t < "13:00" else ("尾盘与明日关键观察路标" if snap_t >= "14:15" else "后半程关键观察路标")
    rule_verdict, rule_vars, rule_sigs = _build_dynamic_rule_intraday_verdict(
        snap_t=snap_t,
        up_ratio=float(me.get("up_ratio_pct") or 50.0),
        med_v=med_v,
        est_yi=vp.get("est_full_day_yi"),
        vol_diff_pct=vp.get("vol_diff_pct"),
        vol_label=str(vp.get("label") or ""),
        scissors_v=scissors_v,
        up_sectors=up_sectors,
        down_sectors=down_sectors,
    )
    override_v = get_setting(_intraday_override_key(curve_date), {}) or {}
    if not isinstance(override_v, dict):
        override_v = {}

    stage_verdict = (
        str(override_v.get("stage_verdict") or "").strip()
        or str(curated.get("stage_verdict") or "").strip()
        or rule_verdict
    )
    key_variables = (
        str(override_v.get("key_variables") or "").strip()
        or str(curated.get("key_variables") or "").strip()
        or rule_vars
    )
    ov_sigs = [str(x).strip() for x in (override_v.get("watch_signals") or []) if str(x).strip()]
    ai_sigs = [str(x).strip() for x in (curated.get("watch_signals") or []) if str(x).strip()]
    watch_signals = (ov_sigs or ai_sigs or rule_sigs)[:3]

    from .compliance_guard import build_intraday_card_hero

    card_hero = build_intraday_card_hero(
        indices_bar=indices_bar,
        five_gauges=five_gauges,
        breadth=breadth,
        ai_candidate=str(curated.get("polished_headline") or "").strip() or None,
    )

    wechat_flash_text = (
        f"【{card_hero['headline']}】\n"
        f"⚡ 盘中快报｜{curve_date[5:]} {snap_t} · {badge['text']}\n"
        f"📊 指数：{idx_str}\n"
        f"🌡️ 情绪：涨 {me.get('up_count', 0)} / 跌 {me.get('down_count', 0)}（中位数 {med_str}）｜涨停 {me.get('limit_up_count', 0)} 家 · 跌停 {me.get('limit_down_count', 0)} 家\n"
        f"💰 量能：已成交 {vp.get('current_turnover_yi') or '--'} 亿 ｜ 预计全天 {vp.get('est_full_day_yi') or '--'} 亿（{vp.get('label', '')}）\n"
        f"🧲 资金主攻：{main_capital_focus}\n"
        f"⚖️ 盘面节奏：{rhythm_summary}\n\n"
        f"🔥 领涨主线：\n{up_str}\n"
        f"💧 领跌方向：{dn_str}\n\n"
        f"📰 核心催化线索：\n{cat_str}\n\n"
        f"🎯 当前盘面定调：\n  {stage_verdict}\n"
        f"⚡ 盘中核心变量：\n  {key_variables}\n"
        f"👀 {phase_title}：\n" + "\n".join(f"  {i + 1}. {w}" for i, w in enumerate(watch_signals))
    )

    return {
        "snapshot_time": snap_t,
        "curve_date": curve_date,
        "verdict_badge": badge,
        "indices_summary": [
            {"name": x["name"], "price": x["price"], "pct": x["pct"]}
            for x in indices_bar[:4]
        ],
        "breadth_summary": {
            "up_count": me.get("up_count", 0),
            "down_count": me.get("down_count", 0),
            "up_ratio_pct": me.get("up_ratio_pct", 0),
            "limit_up_count": me.get("limit_up_count", 0),
            "limit_down_count": me.get("limit_down_count", 0),
            "median_pct": med_v,
            "label": me.get("label", ""),
        },
        "volume_summary": {
            "market_scope": vp.get("market_scope") or "沪深两市",
            "current_turnover_yi": vp.get("current_turnover_yi"),
            "est_full_day_yi": vp.get("est_full_day_yi"),
            "prev_day_yi": vp.get("prev_day_yi"),
            "prev_sync_yi": vp.get("prev_sync_yi"),
            "sync_diff_yi": vp.get("sync_diff_yi"),
            "vol_diff_pct": vp.get("vol_diff_pct"),
            "vol_diff_yi": vp.get("vol_diff_yi"),
            "label": vp.get("label", ""),
        },
        "leaders": {
            "up_sectors": up_sectors,
            "down_sectors": down_sectors,
            "weight_lifters": [{"name": x["name"], "pct": x["pct"]} for x in top_lifters[:3]],
            "weight_draggers": [{"name": x["name"], "pct": x["pct"]} for x in top_draggers[:3]],
        },
        "capital_summary": {
            "top3_inflow": mf.get("top3_inflow") or [],
            "top3_turnover_share_pct": mf.get("top3_turnover_share_pct"),
            "style_label": ss.get("label", ""),
            "scissors_pct": ss.get("scissors_pct", 0.0),
        },
        "main_capital_focus": main_capital_focus,
        "rhythm_summary": rhythm_summary,
        "scenario_title": phase_title,
        "stage_verdict": stage_verdict,
        "key_variables": key_variables,
        "watch_signals": watch_signals,
        "afternoon_watchpoints": watch_signals,
        "news_catalysts": catalysts,
        "fallback_note": fallback_note,
        "ai_pending": bool(curated.get("ai_pending")),
        "card_hero": card_hero,
        "wechat_flash_text": wechat_flash_text,
    }


def _snapshot_key(trade_date: str) -> str:
    return f"intraday_snapshots:{trade_date}"


def list_intraday_snapshots(trade_date: str) -> list[dict[str, Any]]:
    rows = get_setting(_snapshot_key(trade_date), []) or []
    return rows if isinstance(rows, list) else []


def save_intraday_snapshot(cockpit_data: dict[str, Any]) -> dict[str, Any]:
    """保存当前时刻盘中快照，供盘中后续对比变化。"""
    brief = cockpit_data.get("instant_brief") or {}
    trade_date = brief.get("curve_date") or datetime.now().strftime("%Y-%m-%d")
    snap_time = brief.get("snapshot_time") or datetime.now().strftime("%H:%M")

    sh_idx = next((x for x in (brief.get("indices_summary") or []) if "上证" in x["name"]), {})
    cy_idx = next((x for x in (brief.get("indices_summary") or []) if "创业板" in x["name"]), {})
    br = brief.get("breadth_summary") or {}
    vol = brief.get("volume_summary") or {}
    cap = brief.get("capital_summary") or {}
    up_secs = [x["name"] for x in ((brief.get("leaders") or {}).get("up_sectors") or [])[:3]]

    entry = {
        "saved_at": datetime.now().strftime("%H:%M:%S"),
        "snap_time": snap_time,
        "sh_pct": sh_idx.get("pct"),
        "cy_pct": cy_idx.get("pct"),
        "up_count": br.get("up_count"),
        "down_count": br.get("down_count"),
        "limit_up": br.get("limit_up_count"),
        "limit_down": br.get("limit_down_count"),
        "current_turnover_yi": vol.get("current_turnover_yi"),
        "est_full_day_yi": vol.get("est_full_day_yi"),
        "vol_diff_pct": vol.get("vol_diff_pct"),
        "scissors_pct": cap.get("scissors_pct"),
        "top_sectors": up_secs,
    }

    existing = list_intraday_snapshots(trade_date)
    filtered = [x for x in existing if x.get("snap_time") != snap_time]
    filtered.append(entry)
    filtered.sort(key=lambda x: str(x.get("snap_time") or ""))
    filtered = filtered[-12:]
    set_setting(_snapshot_key(trade_date), filtered)
    return {"ok": True, "snapshots": filtered, "latest": entry}


def generate_intraday_ai_brief(cockpit_data: dict[str, Any], custom_focus: str = "") -> dict[str, Any]:
    """调用系统大模型，基于当前即时战报 + 投顾一句话定调，同步生成 200 字盘中简评与长卡黄金三段式（定调 / 核心变量 / 观察信号）。"""
    import re

    brief = cockpit_data.get("instant_brief") or {}
    curve_date = str(brief.get("curve_date") or datetime.now().strftime("%Y-%m-%d"))
    focus_str = str(custom_focus or "").strip()
    sys_prompt = (
        "你是实战派买方盘中观察员与私人银行投顾主编。请根据当前时刻盘面客观数据与投顾一句话定调，"
        "同时输出【盘中即时战报简评】与同步至对客长卡的【黄金三段式：当前盘面定调 + 盘中核心变量 + 关键观察信号】。\n"
        "【硬性要求】：\n"
        "1. 严禁编造数据、游资黑话、具体个股代码或『空仓/满仓/做空/抄底』等喊单字眼；\n"
        "2. **彻底废除涨跌平两头堵的绿/黄/红三态套话**：态度鲜明地钉死当前所处阶段（如普跌未出恐慌盘/未极致缩量时直接提示防守控回撤、不急着左侧接飞刀），只抓核心矛盾与 2 条真正值得盯的量能/主线锚点及中性仓位纪律（普跌没行情的板块直接跳过，严禁机械写观察是否企稳或硬塞红利底仓）；\n"
        + ANTI_AI_SLOP_PROMPT_BLOCK
        + "3. 严格返回 JSON 对象（无多余文字）：\n"
        '{"brief_text": "180~240字盘中简评", '
        '"stage_verdict": "🎯当前盘面定调（1~2句，35~75字）", '
        '"key_variables": "⚡盘中核心变量（1句，30~65字）", '
        '"watch_signals": ["关键观察与应对信号1（28~58字，不带序号）", "关键观察与应对信号2"]}'
    )
    user_payload = {
        "盘中客观战报快照": {
            "snapshot_time": brief.get("snapshot_time"),
            "verdict_badge": brief.get("verdict_badge"),
            "indices_summary": brief.get("indices_summary"),
            "breadth_summary": brief.get("breadth_summary"),
            "volume_summary": brief.get("volume_summary"),
            "leaders": brief.get("leaders"),
            "capital_summary": brief.get("capital_summary"),
            "news_catalysts": brief.get("news_catalysts"),
            "fallback_note": brief.get("fallback_note"),
        },
        "投顾盘中一句话定调": focus_str or "鲜明定调当前盘面水温与位置，点出最大核心变量与后半程关键观察信号",
    }

    raw_text, model_name = llm.chat(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"```json\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}\n```"},
        ],
        scene="intraday_instant_brief",
        temperature=0.2,
    )
    cleaned = raw_text.strip()
    if "```" in cleaned:
        cleaned = cleaned.split("```json")[-1].split("```")[0].strip() if "```json" in cleaned else cleaned.split("```")[1].strip()
    try:
        parsed = json.loads(cleaned)
    except Exception:
        parsed = {"brief_text": raw_text}
    if not isinstance(parsed, dict):
        parsed = {"brief_text": raw_text}

    out_verdict = str(parsed.get("stage_verdict") or brief.get("stage_verdict") or "").strip()
    out_vars = str(parsed.get("key_variables") or brief.get("key_variables") or "").strip()
    raw_sigs = parsed.get("watch_signals")
    out_sigs = [
        re.sub(r"^[\d①②③④•·.\s、]+", "", str(x).strip()).strip()
        for x in (raw_sigs if isinstance(raw_sigs, list) else [])
        if str(x or "").strip()
    ][:3] or (brief.get("watch_signals") or [])

    if out_verdict or out_sigs:
        save_intraday_scenarios_override(
            curve_date,
            {
                "stage_verdict": out_verdict,
                "key_variables": out_vars,
                "watch_signals": out_sigs,
            },
        )

    return clean_json({
        "model": model_name,
        "generated_at": datetime.now().strftime("%H:%M:%S"),
        "snapshot_time": brief.get("snapshot_time"),
        "brief_text": str(parsed.get("brief_text") or raw_text).strip(),
        "stage_verdict": out_verdict,
        "key_variables": out_vars,
        "watch_signals": out_sigs,
    })
