"""每日盘后复盘引擎（核心数据聚合与归档）：
聚合大盘指数、两市成交额、涨跌分布、涨跌停/炸板/昨日涨停溢价、0-100℃ 情绪温度计、
行业/概念热力图、当日主线题材自动识别、短线连板梯队、北向与主力资金流向；
扩展卡片组装与 AI 报告生成分别委托给 review_extras_service 与 review_ai_service。
"""
from __future__ import annotations

import concurrent.futures
import logging
import threading
from collections import Counter, OrderedDict
from datetime import datetime
from typing import Any

import pandas as pd
from sqlalchemy import desc, select

from ..datasource.akshare_source import parse_cn_num, source
from . import market_facts
from ..db import Report, SessionLocal, get_setting, set_setting
from ..market_store import classify_board
from . import cache
from .data_watchdog import audit_market_review
from .fact_gate import build_blocked_review_client_card, gate_market_review_facts
from .intraday_snapshot_service import get_prev_day_turnover_fallback
from .market_calendar import is_trade_date, latest_trade_date, market_phase_label, recent_trade_dates
from .review_ai_service import (  # noqa: F401
    _build_review_ai_messages,
    _persist_review_ai_report,
    generate_review_ai_report,
    polish_or_generate_review_scenarios,
    stream_review_ai_report,
)
from .review_extras_service import (  # noqa: F401
    _build_dynamic_rule_review_verdict,
    _build_watchlist_digest,
    build_review_extras,
)
from .scenario_tracker_service import build_review_verification
from .ths_industry_service import (
    enrich_industries_with_5d_persistence,
    get_stock_industry_map,
    get_ths_industry_stocks,
)
from .utils import clean_json, safe_round

_build_review_extras = build_review_extras

REVIEW_TARGET_INDICES = ("sh000001", "sz399106", "sh000680", "sz399006", "sh000300", "sh000688", "bj899050")
REVIEW_CARD_CFG_KEY = "review_card_config"
DEFAULT_REVIEW_CARD_CONFIG: dict[str, str] = {
    "card_title": "盘后大盘复盘",
    "author_tag": "dakang",
}

log = logging.getLogger(__name__)

REVIEW_ARTIFACT_VERSION = 3
_IMMUTABLE_REVIEW_LOCK = threading.Lock()
_IMMUTABLE_REVIEW_CACHE: OrderedDict[tuple[str, str], dict[str, Any]] = OrderedDict()
_IMMUTABLE_REVIEW_MAX = 16


def _review_cache_scope() -> str:
    bind = getattr(SessionLocal, "kw", {}).get("bind")
    return str(getattr(bind, "url", "default"))


def invalidate_review_cache(date_str: str | None = None) -> None:
    scope = _review_cache_scope()
    with _IMMUTABLE_REVIEW_LOCK:
        if date_str:
            _IMMUTABLE_REVIEW_CACHE.pop((scope, str(date_str).strip()), None)
        else:
            for k in [k for k in _IMMUTABLE_REVIEW_CACHE if k[0] == scope]:
                _IMMUTABLE_REVIEW_CACHE.pop(k, None)


def _get_immutable_review_cached(date_str: str) -> dict[str, Any] | None:
    key = (_review_cache_scope(), date_str)
    with _IMMUTABLE_REVIEW_LOCK:
        item = _IMMUTABLE_REVIEW_CACHE.get(key)
        if item is None:
            return None
        _IMMUTABLE_REVIEW_CACHE.move_to_end(key)
        return dict(item)


def _set_immutable_review_cached(date_str: str, payload: dict[str, Any]) -> None:
    key = (_review_cache_scope(), date_str)
    with _IMMUTABLE_REVIEW_LOCK:
        _IMMUTABLE_REVIEW_CACHE[key] = dict(payload)
        _IMMUTABLE_REVIEW_CACHE.move_to_end(key)
        while len(_IMMUTABLE_REVIEW_CACHE) > _IMMUTABLE_REVIEW_MAX:
            _IMMUTABLE_REVIEW_CACHE.popitem(last=False)


def get_review_card_config() -> dict[str, str]:
    saved = get_setting(REVIEW_CARD_CFG_KEY, {}) or {}
    if not isinstance(saved, dict):
        saved = {}
    return {
        "card_title": str(saved.get("card_title") or DEFAULT_REVIEW_CARD_CONFIG["card_title"]).strip() or "盘后大盘复盘",
        "author_tag": str(saved.get("author_tag") or DEFAULT_REVIEW_CARD_CONFIG["author_tag"]).strip() or "dakang",
    }


def save_review_card_config(payload: dict[str, Any]) -> dict[str, str]:
    cur = get_review_card_config()
    if "card_title" in payload and payload["card_title"] is not None:
        cur["card_title"] = str(payload["card_title"]).strip() or "盘后大盘复盘"
    if "author_tag" in payload and payload["author_tag"] is not None:
        cur["author_tag"] = str(payload["author_tag"]).strip() or "dakang"
    set_setting(REVIEW_CARD_CFG_KEY, cur)
    return cur


def _fmt_seal_time(val: Any) -> str:
    s = str(val or "").strip().replace(":", "")
    if len(s) == 5:
        s = "0" + s
    if len(s) >= 6 and s[:6].isdigit():
        return f"{s[:2]}:{s[2:4]}:{s[4:6]}"
    return str(val or "--")


def _compute_ladder_structure(ladder_map: dict[int, list[dict[str, Any]]], max_board: int) -> dict[str, Any]:
    """纯代码检测连板梯队断层（例如最高 5 板但缺少 4 板），零额外接口开销。"""
    if not ladder_map or max_board <= 1:
        return {
            "max_board": max_board,
            "top_board_count": len(ladder_map.get(1) or []),
            "missing_tiers": [],
            "has_gap": False,
            "structure_label": "仅首板活跃 · 暂无连板高度",
        }
    top_cnt = len(ladder_map.get(max_board) or [])
    missing = [b for b in range(max_board - 1, 1, -1) if len(ladder_map.get(b) or []) == 0]
    top_desc = f"最高{max_board}板(独苗)" if top_cnt == 1 else f"最高{max_board}板({top_cnt}家)"
    if missing:
        gap_str = "/".join(f"{b}板" for b in missing)
        label = f"{top_desc} · {gap_str}断层"
    elif max_board >= 3:
        label = f"{top_desc} · 梯队完整"
    else:
        label = f"{top_desc} · 高度偏低"
    return {
        "max_board": max_board,
        "top_board_count": top_cnt,
        "missing_tiers": missing,
        "has_gap": len(missing) > 0,
        "structure_label": label,
    }


def _compute_sector_vane_and_extremes(
    indices: list[dict[str, Any]],
    total_turnover_yi: float | None,
    ind_top=None, ind_bottom=None, ladder=None, zt_non_st=None,
    limit_down_stocks=None, broken_stocks=None, *, breadth=None,
    industry_top=None, industry_bottom=None, zt_industry_counter=None,
    dt_industry_counter=None, zb_industry_counter=None,
) -> dict[str, Any]:
    """零额外网络请求计算板块风向标（成交额占比/涨停集中度/大小盘风格）与爆发/被砸板块分布。"""
    ind_top = ind_top or industry_top or []
    ind_bottom = ind_bottom or industry_bottom or []
    if zt_non_st is None:
        zt_non_st = (breadth or {}).get("limit_up") or 0
    # 1. 涨停板块分布（优先用 ladder 实际个股行业聚合 + ind_top 交叉补齐）
    zt_by_sec: dict[str, list[dict[str, Any]]] = {}
    for tier in ladder or []:
        for st in tier.get("stocks") or []:
            ind = str(st.get("industry") or "").strip()
            if ind and ind != "综合":
                zt_by_sec.setdefault(ind, []).append(st)

    ind_pct_map: dict[str, float | None] = {}
    ind_leader_map: dict[str, str] = {}
    for b in [*(ind_top or []), *(ind_bottom or [])]:
        nm = str(b.get("name") or "").strip()
        if nm:
            ind_pct_map[nm] = b.get("pct")
            if b.get("leader"):
                ind_leader_map[nm] = str(b.get("leader"))

    zt_sector_top: list[dict[str, Any]] = []
    # 合并 ind_top 中自带 zt_count 与 ladder 聚合
    sec_candidates: dict[str, dict[str, Any]] = {}
    for b in (ind_top or [])[:10]:
        nm = str(b.get("name") or "").strip()
        if not nm:
            continue
        stocks_in = zt_by_sec.get(nm) or []
        cnt = max(int(b.get("zt_count") or 0), len(stocks_in), (zt_industry_counter or {}).get(nm,0))
        top_st = max(stocks_in, key=lambda x: (int(x.get("streak") or 1), float(x.get("seal_funds_wan") or 0)), default=None)
        sec_candidates[nm] = {
            "name": nm,
            "zt_count": cnt,
            "pct": b.get("pct"),
            "leader": (top_st.get("name") if top_st else None) or str(b.get("leader") or ""),
            "leader_streak": int(top_st.get("streak") or 1) if top_st else 0,
            "persistence_tag": str(b.get("persistence_tag") or ""),
        }
    for ind, stocks_in in zt_by_sec.items():
        if ind not in sec_candidates:
            top_st = max(stocks_in, key=lambda x: (int(x.get("streak") or 1), float(x.get("seal_funds_wan") or 0)))
            sec_candidates[ind] = {
                "name": ind,
                "zt_count": len(stocks_in),
                "pct": ind_pct_map.get(ind),
                "leader": str(top_st.get("name") or ind_leader_map.get(ind) or ""),
                "leader_streak": int(top_st.get("streak") or 1),
                "persistence_tag": "",
            }
    zt_sector_top = sorted(
        sec_candidates.values(),
        key=lambda x: (-(x.get("zt_count") or 0), -(x.get("pct") or -99.0)),
    )[:4]

    # 2. 被砸板块分布（跌停 + 炸板 + 领跌行业交叉排序）
    dt_by_sec: dict[str, list[str]] = {}
    for st in limit_down_stocks or []:
        ind = str(st.get("industry") or "").strip()
        if ind and ind != "综合":
            dt_by_sec.setdefault(ind, []).append(str(st.get("name") or ""))
    zb_by_sec: dict[str, list[str]] = {}
    for st in broken_stocks or []:
        ind = str(st.get("industry") or "").strip()
        if ind and ind != "综合":
            zb_by_sec.setdefault(ind, []).append(str(st.get("name") or ""))

    smash_candidates: dict[str, dict[str, Any]] = {}
    for b in (ind_bottom or [])[:6]:
        nm = str(b.get("name") or "").strip()
        if not nm:
            continue
        dt_names = dt_by_sec.get(nm) or []
        zb_names = zb_by_sec.get(nm) or []
        reps = (dt_names + [x for x in zb_names if x not in dt_names])[:3]

        smash_candidates[nm] = {
            "name": nm,
            "dt_count": (dt_industry_counter or {}).get(nm,len(dt_names)),
            "zb_count": (zb_industry_counter or {}).get(nm,len(zb_names)),
            "pct": b.get("pct"),
            "representative_stocks": reps,
            "persistence_tag": str(b.get("persistence_tag") or ""),
        }
    for ind in sorted(dt_by_sec.keys() | zb_by_sec.keys()):
        dt_names = dt_by_sec.get(ind, [])
        if ind not in smash_candidates:
            zb_names = zb_by_sec.get(ind) or []
            smash_candidates[ind] = {
                "name": ind,
                "dt_count": len(dt_names),
                "zb_count": len(zb_names),
                "pct": ind_pct_map.get(ind),
                "representative_stocks": (dt_names + zb_names)[:3],
                "persistence_tag": "",
            }
    smash_sector_top = sorted(
        (s for s in smash_candidates.values() if s["dt_count"] or s["zb_count"] or (s.get("pct") or 0)<0),
        key=lambda x: (-(x.get("dt_count") or 0) * 3 - (x.get("zb_count") or 0), x.get("pct") if x.get("pct") is not None else 99.0),
    )[:4]

    # 3. 板块风向标 C 维度指标（成交额占比、涨停板块集中度、大小盘风格剪刀差）
    top3_amt = sum(float(b.get("amount_yi") or 0.0) for b in (ind_top or [])[:3])
    top3_amount_share_pct = (
        safe_round(min(100.0, top3_amt / float(total_turnover_yi) * 100.0), 1)
        if total_turnover_yi and float(total_turnover_yi) > 0 and top3_amt > 0
        else None
    )
    top3_zt_sum = sum(int(x.get("zt_count") or 0) for x in zt_sector_top[:3])
    zt_concentration_pct = (
        safe_round(min(100.0, top3_zt_sum / float(zt_non_st) * 100.0), 1)
        if zt_non_st > 0 and top3_zt_sum > 0
        else None
    )

    hs300 = next((x for x in (indices or []) if "300" in str(x.get("name") or "") or x.get("symbol") == "sh000300"), {})
    cy = next((x for x in (indices or []) if "创业板" in str(x.get("name") or "") or x.get("symbol") == "sz399006"), {})
    kc = next((x for x in (indices or []) if "科创" in str(x.get("name") or "") or x.get("symbol") == "sh000688"), {})
    hs_pct = hs300.get("pct")
    cy_pct = cy.get("pct")
    kc_pct = kc.get("pct")
    growth_vals = [float(v) for v in (cy_pct, kc_pct) if v is not None]
    growth_avg = sum(growth_vals) / len(growth_vals) if growth_vals else None
    spread = safe_round(growth_avg - float(hs_pct), 2) if (hs_pct is not None and growth_avg is not None) else None
    if spread is None:
        style_label = ""
    elif spread >= 0.45:
        style_label = "中小盘成长占优"
    elif spread <= -0.45:
        style_label = "沪深300占优"
    else:
        style_label = "风格接近"

    return {
        "zt_sector_top": zt_sector_top,
        "smash_sector_top": smash_sector_top,
        "sector_vane": {
            "top3_amount_share_pct": top3_amount_share_pct,
            "zt_concentration_pct": zt_concentration_pct,
            "top_focus_sector": zt_sector_top[0]["name"] if zt_sector_top else (ind_top[0]["name"] if ind_top else ""),
            "style_label": style_label,
            "style_spread_pct": spread,
            "hs300_pct": hs_pct,
            "cy_pct": cy_pct,
            "kc_pct": kc_pct,
        },
    }


def _load_prev_day_ladder_counts(date_str: str) -> dict[int, int]:
    """读取本地 SQLite 上一交易日复盘存档的各连板梯队家数，用于计算 1进2 / 2进3 晋级率。"""
    try:
        with SessionLocal() as s:
            prev_row = s.execute(
                select(Report)
                .where(Report.kind == "market_review", Report.ref == "daily", Report.date < date_str)
                .order_by(desc(Report.date))
                .limit(1)
            ).scalar_one_or_none()
        if not prev_row or not isinstance(prev_row.data, dict):
            return {}
        counts: dict[int, int] = {}
        for tier in (prev_row.data.get("ladder") or []):
            st = int(tier.get("streak") or 0)
            cnt = int(tier.get("total_count") or len(tier.get("stocks") or []))
            if st >= 1 and cnt > 0:
                counts[st] = cnt
        return counts
    except Exception:
        return {}


def _compute_sentiment_temp(
    up_cnt: int,
    down_cnt: int,
    zt_non_st: int,
    dt_non_st: int,
    seal_rate: float,
    prev_zt_avg_pct: float | None,
    max_board: int,
    promotion_rate_pct: float | None = None,
    prev_zt_red_rate_pct: float | None = None,
) -> dict[str, Any]:
    total = max(1, up_cnt + down_cnt)
    up_ratio = up_cnt / total

    s_breadth = min(28.0, max(0.0, up_ratio * 32.0))
    s_zt = min(23.0, zt_non_st / 3.6)
    s_dt_penalty = min(18.0, dt_non_st * 0.9)
    s_seal = min(14.0, max(0.0, (seal_rate - 40.0) * 0.32))
    s_height = min(13.0, max_board * 2.2)
    prem = prev_zt_avg_pct if prev_zt_avg_pct is not None else 1.0
    s_prem = min(14.0, max(-8.0, (prem + 2.0) * 2.3))
    # 晋级率微调项（基准 18%，高晋级率加分、低于 10% 扣分，范围 -4 ~ +8）
    s_promo = 0.0
    if promotion_rate_pct is not None:
        s_promo = min(8.0, max(-4.0, (promotion_rate_pct - 18.0) * 0.28))

    raw = s_breadth + s_zt + s_seal + s_height + s_prem + s_promo - s_dt_penalty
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
        stage = "低温磨底（不追杀低位，只看抗跌前排）"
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
        "prev_zt_red_rate_pct": safe_round(prev_zt_red_rate_pct, 1),
        "promotion_rate_pct": safe_round(promotion_rate_pct, 1),
        "max_board": max_board,
    }


def build_market_review_data(target_date: str | None = None, force: bool = False) -> dict[str, Any]:
    latest_td = latest_trade_date()
    date_str = target_date or latest_td
    phase = market_phase_label()
    status_lbl = str(phase.get("status_label") or "")
    is_immutable_day = (date_str < latest_td) or (not phase.get("is_market_open") and status_lbl != "午间休市")

    # 无日期的行情只描述当前市场。休市日与历史日严格走不可变每日成品（0外部请求、0重复计算、0写库）。
    if (not force or date_str < latest_td) and is_immutable_day:
        mem_hit = _get_immutable_review_cached(date_str)
        if mem_hit is not None:
            mem_hit["card_config"] = get_review_card_config()
            return mem_hit

        with SessionLocal() as s:
            saved = s.execute(
                select(Report).where(Report.kind == "market_review", Report.ref == "daily", Report.date == date_str)
            ).scalar_one_or_none()
            if saved and saved.data and saved.data.get("indices"):
                out = dict(saved.data)
                has_7_idx = any(str(x.get("symbol") or "") == "bj899050" for x in (out.get("indices") or []))
                if has_7_idx or date_str < latest_td:
                    ai_rep_obj = {
                        "content": saved.ai_text or "",
                        "model": saved.ai_model or "",
                        "updated_at": saved.updated_at.strftime("%Y-%m-%d %H:%M:%S") if saved.updated_at else "",
                    } if saved.ai_text else None
                    if (
                        out.get("_artifact_version") == REVIEW_ARTIFACT_VERSION
                        and out.get("client_card")
                        and out.get("watchdog")
                    ):
                        if not (out.get("signal_backtest") or {}).get("available"):
                            try:
                                from .signal_backtest_service import compute_sentiment_backtest_evidence
                                out["signal_backtest"] = compute_sentiment_backtest_evidence(
                                    as_of_date=date_str,
                                    temperature=(out.get("sentiment") or {}).get("temperature"),
                                    turnover_yi=out.get("total_turnover_yi"),
                                )
                            except Exception:
                                pass
                        out["ai_report"] = ai_rep_obj
                        out["card_config"] = get_review_card_config()
                        _set_immutable_review_cached(date_str, out)
                        return out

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
                    if out.get("industry_top") and not (out["industry_top"][0] or {}).get("days_5d"):
                        out["industry_top"] = enrich_industries_with_5d_persistence(out["industry_top"], date_str, max_boards=8)
                    if out.get("industry_bottom") and not (out["industry_bottom"][0] or {}).get("days_5d"):
                        out["industry_bottom"] = enrich_industries_with_5d_persistence(out["industry_bottom"], date_str, max_boards=4, budget_sec=2.0)
                    if not out.get("sector_vane") or not out.get("zt_sector_top"):
                        vane_extra = _compute_sector_vane_and_extremes(
                            indices=out.get("indices") or [],
                            total_turnover_yi=out.get("total_turnover_yi"),
                            ind_top=out.get("industry_top") or [],
                            ind_bottom=out.get("industry_bottom") or [],
                            ladder=out.get("ladder") or [],
                            zt_non_st=int((out.get("breadth") or {}).get("limit_up") or 0),
                            limit_down_stocks=out.get("limit_down_stocks") or [],
                            broken_stocks=out.get("broken_stocks") or [],
                        )
                        out.update(vane_extra)
                    pre_gate = gate_market_review_facts(out)
                    out["fact_gate"] = pre_gate
                    if pre_gate["conclusion_allowed"]:
                        out.update(build_review_extras(out, force=False, persist=False))
                        out["fact_gate"] = gate_market_review_facts(out)
                        out["prior_verification"] = build_review_verification(out)
                        out["watchdog"] = audit_market_review(out)
                    else:
                        out["etf_flow_summary"] = {"available": False, "quarantined": True}
                        out["client_card"] = build_blocked_review_client_card(date_str, pre_gate)
                        out["prior_verification"] = None
                        out["watchdog"] = pre_gate["watchdog"]
                    out["_artifact_version"] = REVIEW_ARTIFACT_VERSION
                    materialized = clean_json(out)
                    try:
                        saved.data = {
                            k: v for k, v in materialized.items()
                            if k not in ("ai_report", "card_config")
                        }
                        s.commit()
                    except Exception as e:
                        log.debug("升级物化不可变复盘成品跳过(%s): %s", date_str, e)
                    materialized["ai_report"] = ai_rep_obj
                    materialized["card_config"] = get_review_card_config()
                    _set_immutable_review_cached(date_str, materialized)
                    return materialized

    ttl_sec = 90 if (date_str == latest_td and phase["is_market_open"]) else 1800
    # 仅在用户主动点击「刷新大盘数据」(force=True) 时绕过旧行情缓存，同时保留旧值作超时/断流兜底
    use_force = bool(force)

    import time as _time
    _t0 = _time.monotonic()
    _deadline = _t0 + 6.5  # 全局并发抓取硬上限 6.5 秒（原逻辑 10 项串行 timeout=12s 最坏可卡 120s）

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=10)
    try:
        facts = market_facts.snapshot_facts(date_str)
        jobs = {k: pool.submit(fact.read, ttl_sec, use_force) for k, fact in facts.items()}
        f_act = pool.submit(lambda: cache.cached("review:activity", ttl=ttl_sec, fn=source.market_activity, force_refresh=use_force))
        f_hsgt = pool.submit(lambda: cache.cached("review:hsgt", ttl=600, fn=source.hsgt_summary, force_refresh=use_force))
        f_ff = pool.submit(lambda: cache.cached("review:ff_top", ttl=ttl_sec, fn=lambda: source.fund_flow_top(20), force_refresh=use_force))
        from .intraday_cockpit_service import _build_breadth_distribution
        f_full_breadth = pool.submit(_build_breadth_distribution, ttl_sec, use_force)

        def _res(fut: concurrent.futures.Future, name: str, fallback_key: str) -> pd.DataFrame:
            rem = max(0.05, _deadline - _time.monotonic())
            try:
                r = fut.result(timeout=rem)
                return r if isinstance(r, pd.DataFrame) else pd.DataFrame()
            except Exception as e:
                stale = cache.get(fallback_key, allow_stale=True)
                if isinstance(stale, pd.DataFrame) and not stale.empty:
                    log.info("复盘子项 [%s] 超时/异常(%s)，已瞬时回退本地缓存", name, e)
                    out = stale.copy(deep=True)
                    out.attrs["stale"] = True
                    return out
                log.warning("复盘子项 [%s] 获取异常: %s", name, e)
                return pd.DataFrame()

        idx_df = _res(jobs["idx"], "指数", facts["idx"].key)
        ind_df = _res(jobs["ind"], "行业板块", facts["ind"].key)
        con_df = _res(jobs["con"], "概念板块", facts["con"].key)
        zt_df = _res(jobs["zt"], "涨停池", facts["zt"].key)
        dt_df = _res(jobs["dt"], "跌停池", facts["dt"].key)
        zb_df = _res(jobs["zb"], "炸板池", facts["zb"].key)
        pzt_df = _res(jobs["pzt"], "昨日涨停池", facts["pzt"].key)
        act_df = _res(f_act, "赚钱效应", "review:activity")
        hsgt_df = _res(f_hsgt, "沪深港通", "review:hsgt")
        ff_df = _res(f_ff, "个股资金流", "review:ff_top")
        full_breadth: dict[str, Any] = {}
        try:
            rem_b = max(0.05, _deadline - _time.monotonic())
            full_breadth = f_full_breadth.result(timeout=rem_b) or {}
        except Exception:
            full_breadth = {}
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    raw_idx_map: dict[str, dict[str, Any]] = {}
    sh_amt = sz_amt = bj_amt = 0.0
    for _, r in idx_df.iterrows():
        nm = str(r.get("name") or "")
        sym = str(r.get("symbol") or "").lower()
        amt = float(r.get("amount") or 0.0)
        if "上证" in nm or sym == "sh000001":
            sh_amt = amt
        elif "深证成指" in nm or sym == "sz399001":
            sz_amt = amt
        elif "北证" in nm or sym == "bj899050":
            bj_amt = amt
        item = {
            "symbol": sym,
            "code": str(r.get("code") or sym[-6:] or ""),
            "name": nm,
            "price": safe_round(r.get("price"), 2),
            "high": safe_round(r.get("high"), 2),
            "low": safe_round(r.get("low"), 2),
            "pct": safe_round(r.get("pct"), 2),
            "chg": safe_round(r.get("chg"), 2),
            "amount_yi": safe_round(amt / 1e8, 1) if amt else None,
        }
        if sym:
            raw_idx_map[sym] = item
    if bj_amt <= 0 and isinstance(full_breadth.get("exchanges"), dict):
        bj_ex_yi = ((full_breadth.get("exchanges") or {}).get("bj") or {}).get("amount_yi")
        if bj_ex_yi:
            bj_amt = float(bj_ex_yi) * 1e8
    indices: list[dict[str, Any]] = [raw_idx_map[s] for s in REVIEW_TARGET_INDICES if s in raw_idx_map]
    if not indices:
        indices = list(raw_idx_map.values())[:7]
    total_turnover_yi = safe_round((sh_amt + sz_amt + bj_amt) / 1e8, 1) if (sh_amt + sz_amt + bj_amt) > 0 else None

    up_cnt = down_cnt = flat_cnt = 0
    median_pct = None
    total_stocks_cnt = None
    exchanges_breakdown = None
    if full_breadth.get("available") and (full_breadth.get("up_total") or full_breadth.get("down_total")):
        up_cnt = int(full_breadth.get("up_total") or 0)
        down_cnt = int(full_breadth.get("down_total") or 0)
        flat_cnt = int(full_breadth.get("flat_total") or 0)
        median_pct = full_breadth.get("median_pct")
        total_stocks_cnt = full_breadth.get("total_stocks")
        exchanges_breakdown = full_breadth.get("exchanges")
    elif not act_df.empty and "item" in act_df.columns and "value" in act_df.columns:
        act_map = {str(k).strip(): parse_cn_num(v) for k, v in zip(act_df["item"], act_df["value"])}
        up_cnt = int(act_map.get("上涨") or 0)
        down_cnt = int(act_map.get("下跌") or 0)
        flat_cnt = int(act_map.get("平盘") or 0)
    if (up_cnt + down_cnt) == 0 and not ind_df.empty and "up" in ind_df.columns:
        up_cnt = int(ind_df["up"].sum())
        down_cnt = int(ind_df["down"].sum())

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

    ths_ind_map_global = get_stock_industry_map()
    dt_non_st = 0
    limit_down_stocks: list[dict[str, Any]] = []
    dt_industry_counter: Counter[str] = Counter()
    if not dt_df.empty:
        c_dc = next((c for c in dt_df.columns if "代码" in str(c)), "代码")
        c_dn = next((c for c in dt_df.columns if "名称" in str(c)), None)
        c_dpct = next((c for c in dt_df.columns if "涨跌幅" in str(c)), None)
        c_dind = next((c for c in dt_df.columns if "所属行业" in str(c)), None)
        c_damt = next((c for c in dt_df.columns if "成交额" in str(c)), None)
        for _, r in dt_df.iterrows():
            nm = str(r.get(c_dn, "")).strip() if c_dn else ""
            if nm and "ST" in nm.upper():
                continue
            dt_non_st += 1
            code = str(r.get(c_dc, "")).zfill(6)
            raw_ind = str(r.get(c_dind) or "").strip() if c_dind else ""
            ind_nm = ths_ind_map_global.get(code) or (raw_ind if raw_ind and raw_ind != "nan" else "")
            if ind_nm:
                dt_industry_counter[ind_nm] += 1
            amt_v = parse_cn_num(r.get(c_damt)) if c_damt else None
            b_type = classify_board(code, nm)
            limit_down_stocks.append({
                "code": code,
                "name": nm or code,
                "industry": ind_nm or "综合",
                "pct": safe_round(r.get(c_dpct), 2) if c_dpct else -10.0,
                "amount_yi": safe_round(amt_v / 1e8, 2) if amt_v and amt_v > 1e5 else safe_round(amt_v, 2),
                "board_tag": "20cm" if "20%" in b_type else ("30cm" if "30%" in b_type else "10cm"),
            })
        limit_down_stocks.sort(key=lambda x: -(x.get("amount_yi") or 0.0))

    broken_cnt = 0
    broken_stocks: list[dict[str, Any]] = []
    zb_industry_counter: Counter[str] = Counter()
    if not zb_df.empty:
        c_zc = next((c for c in zb_df.columns if "代码" in str(c)), "代码")
        c_zn = next((c for c in zb_df.columns if "名称" in str(c)), None)
        c_zpct = next((c for c in zb_df.columns if "涨跌幅" in str(c)), None)
        c_zind = next((c for c in zb_df.columns if "所属行业" in str(c)), None)
        c_zcnt = next((c for c in zb_df.columns if "炸板次数" in str(c)), None)
        c_zamt = next((c for c in zb_df.columns if "成交额" in str(c)), None)
        for _, r in zb_df.iterrows():
            nm = str(r.get(c_zn, "")).strip() if c_zn else ""
            if nm and "ST" in nm.upper():
                continue
            broken_cnt += 1
            code = str(r.get(c_zc, "")).zfill(6)
            raw_ind = str(r.get(c_zind) or "").strip() if c_zind else ""
            ind_nm = ths_ind_map_global.get(code) or (raw_ind if raw_ind and raw_ind != "nan" else "")
            if ind_nm:
                zb_industry_counter[ind_nm] += 1
            amt_v = parse_cn_num(r.get(c_zamt)) if c_zamt else None
            broken_stocks.append({
                "code": code,
                "name": nm or code,
                "industry": ind_nm or "综合",
                "pct": safe_round(r.get(c_zpct), 2) if c_zpct else None,
                "broken_count": int(parse_cn_num(r.get(c_zcnt)) or 1) if c_zcnt else 1,
                "amount_yi": safe_round(amt_v / 1e8, 2) if amt_v and amt_v > 1e5 else safe_round(amt_v, 2),
            })
        broken_stocks.sort(key=lambda x: (x.get("pct") if x.get("pct") is not None else 99.0, -(x.get("amount_yi") or 0.0)))
    seal_rate = (zt_non_st / (zt_non_st + broken_cnt) * 100.0) if (zt_non_st + broken_cnt) > 0 else 70.0

    prev_zt_avg_pct = None
    prev_zt_red_rate_pct = None
    prev_zt_count = 0
    if not pzt_df.empty:
        c_pnm = next((c for c in pzt_df.columns if "名称" in str(c)), None)
        pzt_valid = pzt_df[~pzt_df[c_pnm].astype(str).str.upper().str.contains("ST")] if c_pnm else pzt_df
        prev_zt_count = len(pzt_valid)
        c_ppct = next((c for c in pzt_valid.columns if "涨跌幅" in str(c)), None)
        if c_ppct:
            s_vals = pd.to_numeric(pzt_valid[c_ppct], errors="coerce").dropna()
            if len(s_vals) > 0:
                prev_zt_avg_pct = safe_round(float(s_vals.mean()), 2)
                prev_zt_red_rate_pct = safe_round(float((s_vals > 0).sum()) / len(s_vals) * 100.0, 1)

    # 纯代码计算连板晋级率（零额外接口开销）
    prev_ladder_counts = _load_prev_day_ladder_counts(date_str)
    if prev_zt_count == 0 and prev_ladder_counts:
        prev_zt_count = sum(prev_ladder_counts.values())
    continuous_zt_count = sum(len(v) for k, v in ladder_map.items() if k >= 2)
    promotion_rate_pct = (
        safe_round(min(100.0, continuous_zt_count / prev_zt_count * 100.0), 1)
        if prev_zt_count > 0
        else None
    )
    one_to_two_rate_pct = (
        safe_round(min(100.0, len(ladder_map.get(2) or []) / prev_ladder_counts[1] * 100.0), 1)
        if prev_ladder_counts.get(1)
        else None
    )
    two_to_three_rate_pct = (
        safe_round(min(100.0, len(ladder_map.get(3) or []) / prev_ladder_counts[2] * 100.0), 1)
        if prev_ladder_counts.get(2)
        else None
    )
    ladder_structure = _compute_ladder_structure(ladder_map, max_board)

    sentiment = _compute_sentiment_temp(
        up_cnt=up_cnt,
        down_cnt=down_cnt,
        zt_non_st=zt_non_st,
        dt_non_st=dt_non_st,
        seal_rate=seal_rate,
        prev_zt_avg_pct=prev_zt_avg_pct,
        max_board=max_board,
        promotion_rate_pct=promotion_rate_pct,
        prev_zt_red_rate_pct=prev_zt_red_rate_pct,
    )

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
                "dt_count": dt_industry_counter.get(nm, 0),
                "zb_count": zb_industry_counter.get(nm, 0),
            }

        ind_top = [_fmt_board(r) for _, r in ind_sorted.head(12).iterrows()]
        ind_top = enrich_industries_with_5d_persistence(ind_top, date_str, max_boards=8)
        ind_bottom = [_fmt_board(r) for _, r in ind_sorted.tail(8).sort_values("pct").iterrows()]
        ind_bottom = enrich_industries_with_5d_persistence(ind_bottom, date_str, max_boards=4, budget_sec=2.0)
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
    vane_extra = _compute_sector_vane_and_extremes(
        indices=indices,
        total_turnover_yi=total_turnover_yi,
        ind_top=ind_top,
        ind_bottom=ind_bottom,
        ladder=ladder,
        zt_non_st=zt_non_st,
        limit_down_stocks=limit_down_stocks,
        broken_stocks=broken_stocks,
    )

    review_payload = clean_json({
        "date": date_str,
        "is_trade_date": is_trade_date(date_str),
        "market_status": phase,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "indices": indices,
        "market_scope": "沪深京全市场",
        "total_turnover_yi": total_turnover_yi,
        "sh_turnover_yi": safe_round(sh_amt / 1e8, 1) if sh_amt > 0 else None,
        "sz_turnover_yi": safe_round(sz_amt / 1e8, 1) if sz_amt > 0 else None,
        "bj_turnover_yi": safe_round(bj_amt / 1e8, 1) if bj_amt > 0 else None,
        "prev_turnover_yi": prev_turnover_yi,
        "turnover_diff_yi": turnover_diff_yi,
        "turnover_diff_pct": turnover_diff_pct,
        "breadth": {
            "market_scope": "沪深京全市场",
            "total_stocks": total_stocks_cnt,
            "median_pct": median_pct,
            "exchanges": exchanges_breakdown,
            "up": up_cnt,
            "down": down_cnt,
            "flat": flat_cnt,
            "limit_up": zt_non_st,
            "limit_down": dt_non_st,
            "broken": broken_cnt,
            "seal_rate_pct": round(seal_rate, 1),
            "prev_zt_premium_pct": prev_zt_avg_pct,
            "prev_zt_red_rate_pct": prev_zt_red_rate_pct,
            "prev_zt_count": prev_zt_count,
            "continuous_zt_count": continuous_zt_count,
            "promotion_rate_pct": promotion_rate_pct,
            "one_to_two_rate_pct": one_to_two_rate_pct,
            "two_to_three_rate_pct": two_to_three_rate_pct,
            "max_board": max_board,
        },
        "sentiment": sentiment,
        "ladder_structure": ladder_structure,
        "main_themes": main_themes,
        "industry_top": ind_top,
        "industry_bottom": ind_bottom,
        "concept_top": con_top,
        "concept_bottom": con_bottom,
        "treemap": treemap_data,
        "ladder": ladder,
        "limit_down_stocks": limit_down_stocks[:12],
        "broken_stocks": broken_stocks[:10],
        "zt_sector_top": vane_extra["zt_sector_top"],
        "smash_sector_top": vane_extra["smash_sector_top"],
        "sector_vane": vane_extra["sector_vane"],
        "capital": {
            "hsgt": hsgt_items,
            "hsgt_rule_note": "提示：根据沪深港通披露机制，盘中不披露北向实时净买入额，以盘后成交概况与主力资金流向为主。",
            "sector_inflow_top": sector_inflow_top,
            "sector_outflow_top": sector_outflow_top,
            "stock_inflow_top": top_inflow_stocks,
        },
        "watchlist_digest": watchlist_digest,
    })
    pre_gate = gate_market_review_facts(review_payload)
    review_payload["fact_gate"] = pre_gate
    if pre_gate["conclusion_allowed"]:
        review_payload.update(build_review_extras(review_payload, force=force, persist=True))
        review_payload["fact_gate"] = gate_market_review_facts(review_payload)
        review_payload["prior_verification"] = build_review_verification(review_payload)
        review_payload["watchdog"] = audit_market_review(review_payload)
    else:
        log.warning("盘后复盘(%s)前置事实质检未通过，已拦截结论与台账落库: %s", date_str, pre_gate["blocked_reasons"])
        review_payload["etf_flow_summary"] = {"available": False, "quarantined": True}
        review_payload["client_card"] = build_blocked_review_client_card(date_str, pre_gate)
        review_payload["prior_verification"] = None
        review_payload["watchdog"] = pre_gate["watchdog"]

    if is_immutable_day and pre_gate["conclusion_allowed"]:
        review_payload["_artifact_version"] = REVIEW_ARTIFACT_VERSION
    review_payload = clean_json(review_payload)

    ai_rep = None
    if indices and date_str == latest_td and pre_gate["conclusion_allowed"]:
        now_dt = datetime.now()
        today_s = now_dt.strftime("%Y-%m-%d")
        is_closed_final = (date_str < today_s) or (not is_trade_date(today_s)) or ((now_dt.hour * 100 + now_dt.minute) >= 1505)
        review_payload["is_closed"] = bool(is_closed_final)
        review_payload["snapshot_at"] = now_dt.strftime("%Y-%m-%d %H:%M:%S")

        if is_closed_final:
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

            try:
                from .periodic_data_ledger import record_daily_facts_to_duckdb
                record_daily_facts_to_duckdb(date_str, review_payload, ind_df=ind_df)
            except Exception as e:
                log.debug("盘后事实写入 DuckDB 台账跳过: %s", e)

    review_payload["ai_report"] = ai_rep
    review_payload["card_config"] = get_review_card_config()
    if is_immutable_day and indices:
        _set_immutable_review_cached(date_str, review_payload)
    return review_payload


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
