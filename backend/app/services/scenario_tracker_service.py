"""盘面阶段定调与关键观察路标归档及次日客观回溯闭环服务：
1. 归档（黄金三段式：阶段定调 stage_verdict + 核心变量 key_variables + 关键观察信号 watch_signals）：
   - 盘前速递每次展示/生成/修改时，自动按交易日沉淀 `morning` 节点；
   - 盘后复盘每次生成/定调时，自动沉淀当日收盘给出的次日定调与观察信号 `review` 节点。
2. 客观印证回溯：
   - 盘后复盘（`date_str`）：优先回溯当日早间《盘前速递》设定的阶段定调与关键观察信号（若无则回溯上一交易日盘后定调），结合今日真实收盘（指数、两市量能放缩、涨跌比、领涨主线）给出客观印证回溯；
   - 盘前速递（`today_str`）：回溯上一交易日定调与实际收盘印证，保持投研视角的前后连续性。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from ..db import get_setting, set_setting
from .market_calendar import is_trade_date

SCENARIO_ARCHIVE_KEY = "scenario_signposts_archive_v1"
MAX_ARCHIVE_DAYS = 45


def _load_archive() -> dict[str, dict[str, Any]]:
    data = get_setting(SCENARIO_ARCHIVE_KEY, {}) or {}
    return data if isinstance(data, dict) else {}


def _save_archive(data: dict[str, dict[str, Any]]) -> None:
    keys = sorted(data.keys())[-MAX_ARCHIVE_DAYS:]
    trimmed = {k: data[k] for k in keys}
    set_setting(SCENARIO_ARCHIVE_KEY, trimmed)


def prev_trade_date_of(ref_date: str) -> str:
    try:
        dt = datetime.strptime(ref_date[:10], "%Y-%m-%d")
    except Exception:
        return ""
    for offset in range(1, 25):
        cand = (dt - timedelta(days=offset)).strftime("%Y-%m-%d")
        if is_trade_date(cand):
            return cand
    return ""


def _normalize_signals(signals: Any) -> list[str]:
    if isinstance(signals, list):
        return [str(x).strip()[:200] for x in signals if str(x or "").strip()][:4]
    if isinstance(signals, str) and signals.strip():
        lines = [ln.strip(" •·1234567890.、①②③") for ln in signals.splitlines() if ln.strip()]
        return [x[:200] for x in lines if x][:4]
    return []


def record_morning_scenarios(
    trade_date: str,
    interpretation: str = "",
    optimistic: str = "",
    base: str = "",
    cautious: str = "",
    stage_verdict: str = "",
    key_variables: str = "",
    watch_signals: list[str] | str | None = None,
    source_mode: str = "rule",
) -> None:
    verdict = (stage_verdict or interpretation or "").strip()
    variables = (key_variables or "").strip()
    sigs = _normalize_signals(watch_signals)
    if not sigs and any((optimistic, base, cautious)):
        sigs = [x.strip() for x in (optimistic, base, cautious) if x and x.strip()]
    if not trade_date or not (verdict or sigs):
        return

    arch = _load_archive()
    day_node = dict(arch.get(trade_date) or {})
    existing = day_node.get("morning") if isinstance(day_node.get("morning"), dict) else {}
    prev_mode = str(existing.get("source_mode") or "rule")
    if source_mode == "rule" and prev_mode in ("custom", "ai") and (existing.get("stage_verdict") or existing.get("watch_signals")):
        return

    day_node["morning"] = {
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source_mode": source_mode,
        "stage_verdict": verdict[:280],
        "key_variables": variables[:260],
        "watch_signals": sigs[:3],
        # 兼容字段
        "interpretation": verdict[:260],
        "optimistic": sigs[0] if len(sigs) > 0 else "",
        "base": sigs[1] if len(sigs) > 1 else "",
        "cautious": sigs[2] if len(sigs) > 2 else "",
    }
    arch[trade_date] = day_node
    _save_archive(arch)


def get_saved_morning_scenarios(trade_date: str) -> dict[str, Any] | None:
    if not trade_date:
        return None
    arch = _load_archive()
    node = (arch.get(trade_date) or {}).get("morning")
    return node if isinstance(node, dict) else None


def get_saved_review_scenarios(trade_date: str) -> dict[str, Any] | None:
    if not trade_date:
        return None
    arch = _load_archive()
    node = (arch.get(trade_date) or {}).get("review")
    return node if isinstance(node, dict) else None


def record_review_scenarios(
    trade_date: str,
    scenarios: list[dict[str, Any]] | None = None,
    total_turnover_yi: float | None = None,
    sh_pct: float | None = None,
    interpretation: str = "",
    stage_verdict: str = "",
    key_variables: str = "",
    watch_signals: list[str] | str | None = None,
    source_mode: str = "rule",
) -> None:
    verdict = (stage_verdict or interpretation or "").strip()
    variables = (key_variables or "").strip()
    sigs = _normalize_signals(watch_signals)
    if not sigs and scenarios:
        sigs = [str(x.get("desc") or "").strip() for x in scenarios if str(x.get("desc") or "").strip()]
    if not trade_date or not (verdict or sigs):
        return

    arch = _load_archive()
    day_node = dict(arch.get(trade_date) or {})
    existing = day_node.get("review") if isinstance(day_node.get("review"), dict) else {}
    prev_mode = str(existing.get("source_mode") or "rule")
    if source_mode == "rule" and prev_mode in ("custom", "ai") and (existing.get("stage_verdict") or existing.get("watch_signals") or existing.get("optimistic")):
        return
    if source_mode == "ai" and prev_mode == "custom" and (existing.get("stage_verdict") or existing.get("watch_signals")):
        return

    day_node["review"] = {
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source_mode": source_mode,
        "stage_verdict": verdict[:280],
        "key_variables": variables[:260],
        "watch_signals": sigs[:3],
        "interpretation": verdict[:260],
        "optimistic": sigs[0] if len(sigs) > 0 else "",
        "base": sigs[1] if len(sigs) > 1 else "",
        "cautious": sigs[2] if len(sigs) > 2 else "",
        "ref_turnover_yi": total_turnover_yi if total_turnover_yi is not None else existing.get("ref_turnover_yi"),
        "ref_sh_pct": sh_pct if sh_pct is not None else existing.get("ref_sh_pct"),
    }
    arch[trade_date] = day_node
    _save_archive(arch)


def _judge_actual_regime(
    sh_pct: float | None,
    cy_pct: float | None,
    vol_diff_pct: float | None,
    up_cnt: int,
    down_cnt: int,
) -> tuple[str, str, str]:
    """基于客观量价与广度判定今日实际盘面状态标签。"""
    sh = float(sh_pct or 0.0)
    cy = float(cy_pct or 0.0)
    vd = float(vol_diff_pct or 0.0)
    tot = max(1, up_cnt + down_cnt)
    up_ratio = up_cnt / tot
    avg_idx = (sh + cy) / 2.0

    vol_tag = "放量" if vd >= 6.0 else ("缩量" if vd <= -6.0 else "平量")
    if (sh >= 0.45 or avg_idx >= 0.6) and up_ratio >= 0.58:
        return "optimistic", f"📈 {vol_tag}普涨修复", "#cf1322"
    if (sh <= -0.55 or avg_idx <= -0.75) or up_ratio <= 0.36:
        return "cautious", f"🛡️ {vol_tag}调整承压", "#15803d"
    return "base", f"⚖️ {vol_tag}结构轮动", "#0284c7"


def build_review_verification(review_data: dict[str, Any]) -> dict[str, Any] | None:
    """为 `date_str` 构建『前序阶段定调与观察信号 vs 今日实际收盘』客观印证回溯卡片。"""
    date_str = str(review_data.get("date") or "")
    if not date_str:
        return None

    arch = _load_archive()
    today_morning = (arch.get(date_str) or {}).get("morning")
    prev_td = prev_trade_date_of(date_str)
    prev_review = (arch.get(prev_td) or {}).get("review") if prev_td else None

    source_label = ""
    prior_node: dict[str, Any] | None = None
    if today_morning and (today_morning.get("stage_verdict") or today_morning.get("watch_signals") or today_morning.get("optimistic")):
        source_label = f"{date_str} 早间《盘前速递》定调回溯"
        prior_node = today_morning
    elif prev_review and (prev_review.get("stage_verdict") or prev_review.get("watch_signals") or prev_review.get("optimistic")):
        source_label = f"上一交易日（{prev_td}）盘后定调回溯"
        prior_node = prev_review

    if not prior_node:
        return None

    indices = review_data.get("indices") or []
    sh = next((x for x in indices if "上证" in str(x.get("name"))), {})
    cy = next((x for x in indices if "创业板" in str(x.get("name"))), {})
    breadth = review_data.get("breadth") or {}
    up_cnt = int(breadth.get("up") or 0)
    down_cnt = int(breadth.get("down") or 0)
    tot_yi = review_data.get("total_turnover_yi")
    diff_yi = review_data.get("turnover_diff_yi")
    diff_pct = review_data.get("turnover_diff_pct")
    ind_top = [x.get("name") for x in (review_data.get("industry_top") or [])[:3] if x.get("name")]

    branch_key, regime_label, regime_color = _judge_actual_regime(
        sh_pct=sh.get("pct"),
        cy_pct=cy.get("pct"),
        vol_diff_pct=diff_pct,
        up_cnt=up_cnt,
        down_cnt=down_cnt,
    )

    prior_verdict = str(prior_node.get("stage_verdict") or prior_node.get("interpretation") or "").strip()
    prior_signals = _normalize_signals(prior_node.get("watch_signals"))
    if prior_verdict:
        prior_signpost = prior_verdict
        if prior_signals:
            prior_signpost += f"（重点盯：{prior_signals[0]}）"
    else:
        prior_signpost = str(prior_node.get(branch_key) or prior_node.get("base") or "").strip()

    vol_phrase = f"成交 {tot_yi} 亿" if tot_yi else "成交待定"
    if diff_yi is not None and diff_pct is not None:
        vol_phrase += f"（较昨{'+' if diff_yi >= 0 else ''}{diff_yi}亿 / {diff_pct:+.1f}%）"

    actual_summary = (
        f"实际收盘：上证 {sh.get('pct', 0):+.2f}%、创业板 {cy.get('pct', 0):+.2f}%，{vol_phrase}，"
        f"涨跌家数 {up_cnt}:{down_cnt}"
        + (f"，活跃主线为 {'/'.join(ind_top)}" if ind_top else "")
        + "。"
    )

    return {
        "available": True,
        "source_label": source_label,
        "hit_branch": branch_key,
        "hit_label": regime_label,
        "hit_color": regime_color,
        "prior_signpost": prior_signpost,
        "prior_signals": prior_signals,
        "actual_summary": actual_summary,
    }
