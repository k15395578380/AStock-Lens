"""盘面阶段定调与关键观察路标归档及次日客观回溯闭环服务：
1. 归档（黄金三段式：阶段定调 stage_verdict + 核心变量 key_variables + 关键观察信号 watch_signals）：
   - 盘前速递每次展示/生成/修改时，自动按交易日沉淀 `morning` 节点；
   - 盘后复盘每次生成/定调时，自动沉淀当日收盘给出的次日定调与观察信号 `review` 节点。
2. 客观印证回溯：
   - 盘后复盘（`date_str`）：优先回溯当日早间《盘前速递》设定的阶段定调与关键观察信号（若无则回溯上一交易日盘后定调），结合今日真实收盘（指数、两市量能放缩、涨跌比、领涨主线）给出客观印证回溯；
   - 盘前速递（`today_str`）：回溯上一交易日定调与实际收盘印证，保持投研视角的前后连续性。
"""
from __future__ import annotations

import re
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


def extract_verifiable_propositions(
    stage_verdict: str = "",
    watch_signals: list[str] | None = None,
    ref_turnover_yi: float | None = None,
    top_sector: str = "",
    falsify_line: str = "",
    hard_defenses: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """从硬防线数字锚点、当日定调与观察路标中确定性提炼 2~4 条次日可自动打分的核对命题。"""
    verdict = str(stage_verdict or "").strip()
    sigs = [str(x).strip() for x in (watch_signals or []) if str(x or "").strip()]
    joined = "\n".join([verdict, *sigs, str(falsify_line or "")])
    props: list[dict[str, Any]] = []
    anchors = (hard_defenses or {}).get("numeric_anchors") if isinstance(hard_defenses, dict) else None

    # 0. 指数硬防线命题（优先使用白盒计算的精确点位，100% 确定性验真）
    if isinstance(anchors, dict) and anchors.get("sh_defense_line"):
        sh_line = float(anchors["sh_defense_line"])
        props.append({
            "id": "sh_defense",
            "label": f"指数硬防线：上证综指收盘守住 {sh_line:.2f} 点上方",
            "metric": "sh_close",
            "operator": ">=",
            "target": sh_line,
        })

    # 1. 量能命题：优先硬防线量能锚点，其次抓文本亿级阈值，再退回相对基准量能
    m_yi = re.search(r"(?:稳在|站上|放大至|超过|高于)[^\d]{0,6}(\d{4,5}(?:\.\d+)?)\s*亿", joined)
    if isinstance(anchors, dict) and anchors.get("vol_defense_yi"):
        v_def = float(anchors["vol_defense_yi"])
        props.append({
            "id": "turnover",
            "label": f"量能硬防线：两市成交额守住 {v_def:,.0f} 亿上方",
            "metric": "turnover_yi",
            "operator": ">=",
            "target": v_def,
        })
    elif m_yi:
        thr = float(m_yi.group(1))
        props.append({
            "id": "turnover",
            "label": f"量能验证：两市成交额站稳 {thr:,.0f} 亿以上",
            "metric": "turnover_yi",
            "operator": ">=",
            "target": thr,
        })
    elif "放大一成" in joined or "放量" in joined:
        if ref_turnover_yi and float(ref_turnover_yi) > 0:
            thr = round(float(ref_turnover_yi) * (1.10 if "放大一成" in joined else 1.03), 0)
            props.append({
                "id": "turnover",
                "label": f"量能验证：两市成交额放大至 {thr:,.0f} 亿以上",
                "metric": "turnover_yi",
                "operator": ">=",
                "target": thr,
            })
        else:
            props.append({
                "id": "turnover",
                "label": "量能验证：次日两市成交额较前日放量（>+3%）",
                "metric": "turnover_diff_pct",
                "operator": ">=",
                "target": 3.0,
            })
    elif ref_turnover_yi and float(ref_turnover_yi) > 0:
        thr = round(float(ref_turnover_yi) * 0.95, 0)
        props.append({
            "id": "turnover",
            "label": f"量能底线：两市成交额守住 {thr:,.0f} 亿上方",
            "metric": "turnover_yi",
            "operator": ">=",
            "target": thr,
        })

    # 2. 广度命题：抓“上涨家数拉回/回到 XXXX 家以上”
    m_up = re.search(r"上涨家数[^\d]{0,8}(\d{3,4})\s*家", joined)
    if m_up:
        up_thr = int(m_up.group(1))
        props.append({
            "id": "breadth",
            "label": f"广度验证：全市场上涨家数达到 {up_thr} 家以上",
            "metric": "up_count",
            "operator": ">=",
            "target": up_thr,
        })

    # 3. 主线延续命题
    sec = str(top_sector or "").strip()
    if not sec:
        m_sec = re.search(r"【([^】]{2,12})】", joined)
        if m_sec:
            sec = m_sec.group(1).split("、")[0].strip()
    if sec and sec not in ("核心主线", "当日真实领涨主线", "盘面"):
        props.append({
            "id": "sector",
            "label": f"主线验证：{sec} 延续强势（保持领涨前排）",
            "metric": "top_sector",
            "operator": "in_top",
            "target": sec,
        })

    # 4. 盘面总基调命题（防守 / 进攻 / 轮动）
    if any(k in verdict for k in ("防守", "普跌寻底", "控回撤", "明显调整")):
        props.append({
            "id": "regime",
            "label": "基调验证：市场延续偏弱震荡或防守格局（未放量普涨反包）",
            "metric": "regime",
            "operator": "regime_match",
            "target": "cautious_or_base",
        })
    elif any(k in verdict for k in ("做多窗口", "放量普涨", "高位活跃")):
        props.append({
            "id": "regime",
            "label": "基调验证：市场维持偏强或良性轮动（未单边普跌）",
            "metric": "regime",
            "operator": "regime_match",
            "target": "optimistic_or_base",
        })
    elif verdict:
        props.append({
            "id": "regime",
            "label": "基调验证：市场维持存量结构轮动格局",
            "metric": "regime",
            "operator": "regime_match",
            "target": "base",
        })

    return props[:4]


def grade_propositions(
    propositions: list[dict[str, Any]],
    review_data: dict[str, Any],
    actual_branch: str,
) -> tuple[list[dict[str, Any]], str]:
    """按当日真实收盘数据对前序结构化命题自动打分（✅ 兑现 / ❌ 证伪 / ➖ 中性）。"""
    tot_yi = review_data.get("total_turnover_yi")
    diff_pct = review_data.get("turnover_diff_pct")
    breadth = review_data.get("breadth") or {}
    up_cnt = int(breadth.get("up") or 0)
    down_cnt = int(breadth.get("down") or 0)
    top_inds = [str(x.get("name") or "") for x in (review_data.get("industry_top") or [])[:6]]
    bot_inds = [str(x.get("name") or "") for x in (review_data.get("industry_bottom") or [])[:5]]
    idx_map = {str(x.get("symbol") or ""): x for x in (review_data.get("indices") or []) if isinstance(x, dict)}
    sh_close = idx_map.get("sh000001", {}).get("close") or idx_map.get("sh000001", {}).get("price")
    cy_close = idx_map.get("sz399006", {}).get("close") or idx_map.get("sz399006", {}).get("price")

    graded: list[dict[str, Any]] = []
    hit_n = 0
    miss_n = 0

    for p in propositions[:4]:
        metric = str(p.get("metric") or "")
        target = p.get("target")
        status = "neutral"
        actual_val = "--"

        if metric == "sh_close" and sh_close is not None and target is not None:
            actual_val = f"上证收 {float(sh_close):.2f} 点"
            status = "hit" if float(sh_close) >= float(target) else "miss"
        elif metric == "cy_close" and cy_close is not None and target is not None:
            actual_val = f"创业板收 {float(cy_close):.2f} 点"
            status = "hit" if float(cy_close) >= float(target) else "miss"
        elif metric == "turnover_yi" and tot_yi is not None and target is not None:
            actual_val = f"成交 {float(tot_yi):,.0f} 亿" + (f" ({float(diff_pct):+.1f}%)" if diff_pct is not None else "")
            status = "hit" if float(tot_yi) >= float(target) else "miss"
        elif metric == "turnover_diff_pct" and diff_pct is not None and target is not None:
            actual_val = f"量能环比 {float(diff_pct):+.1f}%"
            status = "hit" if float(diff_pct) >= float(target) else "miss"
        elif metric == "up_count" and (up_cnt + down_cnt) > 0 and target is not None:
            actual_val = f"上涨 {up_cnt} 家"
            status = "hit" if up_cnt >= int(target) else "miss"
        elif metric == "top_sector" and target:
            t_sec = str(target)
            if any(t_sec in nm or nm in t_sec for nm in top_inds if nm):
                status = "hit"
                actual_val = f"{t_sec} 位列领涨前排"
            elif any(t_sec in nm or nm in t_sec for nm in bot_inds if nm):
                status = "miss"
                actual_val = f"{t_sec} 转入领跌阵营"
            else:
                status = "neutral"
                actual_val = f"领涨切换至 {'/'.join(top_inds[:2]) or '其他方向'}"
        elif metric == "regime" and actual_branch:
            t_reg = str(target or "")
            regime_cn = {"optimistic": "放量普涨", "base": "结构轮动", "cautious": "调整承压"}.get(actual_branch, actual_branch)
            actual_val = f"实际收盘：{regime_cn}"
            if t_reg == "cautious_or_base":
                status = "hit" if actual_branch in ("cautious", "base") else "miss"
            elif t_reg == "optimistic_or_base":
                status = "hit" if actual_branch in ("optimistic", "base") else "miss"
            elif t_reg == "base":
                status = "hit" if actual_branch == "base" else "neutral"

        if status == "hit":
            hit_n += 1
            badge = "✅ 兑现"
        elif status == "miss":
            miss_n += 1
            badge = "❌ 证伪"
        else:
            badge = "➖ 中性"

        graded.append({
            "id": p.get("id") or metric,
            "label": str(p.get("label") or ""),
            "status": status,
            "badge": badge,
            "actual_value": actual_val,
        })

    if not graded:
        return [], ""
    parts = [f"✅ {hit_n} 兑现"]
    if miss_n > 0:
        parts.append(f"❌ {miss_n} 证伪")
    neu_n = len(graded) - hit_n - miss_n
    if neu_n > 0:
        parts.append(f"➖ {neu_n} 中性")
    return graded, f"{len(graded)} 项命题：" + " · ".join(parts)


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
    ref_turnover_yi: float | None = None,
    top_sector: str = "",
    counter_thesis: str = "",
    falsify_line: str = "",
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

    propositions = extract_verifiable_propositions(
        stage_verdict=verdict,
        watch_signals=sigs[:3],
        ref_turnover_yi=ref_turnover_yi,
        top_sector=top_sector,
        falsify_line=falsify_line,
    )

    day_node["morning"] = {
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source_mode": source_mode,
        "stage_verdict": verdict[:280],
        "key_variables": variables[:260],
        "watch_signals": sigs[:3],
        "counter_thesis": str(counter_thesis or "").strip()[:220],
        "falsify_line": str(falsify_line or "").strip()[:220],
        "propositions": propositions,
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
    headline: str = "",
    stage_verdict: str = "",
    key_variables: str = "",
    watch_signals: list[str] | str | None = None,
    source_mode: str = "rule",
    top_sector: str = "",
    counter_thesis: str = "",
    falsify_line: str = "",
    hard_defenses: dict[str, Any] | None = None,
) -> None:
    verdict = (stage_verdict or interpretation or "").strip()
    variables = (key_variables or "").strip()
    sigs = _normalize_signals(watch_signals)
    if not sigs and scenarios:
        sigs = [str(x.get("desc") or "").strip() for x in scenarios if str(x.get("desc") or "").strip()]
    if not trade_date or not (verdict or sigs or headline):
        return

    arch = _load_archive()
    day_node = dict(arch.get(trade_date) or {})
    existing = day_node.get("review") if isinstance(day_node.get("review"), dict) else {}
    prev_mode = str(existing.get("source_mode") or "rule")
    if source_mode == "rule" and prev_mode in ("custom", "ai") and (existing.get("stage_verdict") or existing.get("watch_signals") or existing.get("optimistic")):
        return
    if source_mode == "ai" and prev_mode == "custom" and (existing.get("stage_verdict") or existing.get("watch_signals")):
        return

    ref_yi = total_turnover_yi if total_turnover_yi is not None else existing.get("ref_turnover_yi")
    eff_defenses = hard_defenses if isinstance(hard_defenses, dict) else existing.get("hard_defenses")
    propositions = extract_verifiable_propositions(
        stage_verdict=verdict,
        watch_signals=sigs[:3],
        ref_turnover_yi=ref_yi,
        top_sector=top_sector,
        falsify_line=falsify_line,
        hard_defenses=eff_defenses,
    )

    eff_headline = str(headline or existing.get("headline") or "").strip()[:60]
    day_node["review"] = {
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source_mode": source_mode,
        "headline": eff_headline,
        "stage_verdict": verdict[:280],
        "key_variables": variables[:260],
        "watch_signals": sigs[:3],
        "counter_thesis": str(counter_thesis or existing.get("counter_thesis") or "").strip()[:220],
        "falsify_line": str(falsify_line or existing.get("falsify_line") or "").strip()[:220],
        "propositions": propositions,
        "hard_defenses": eff_defenses,
        "interpretation": verdict[:260],
        "optimistic": sigs[0] if len(sigs) > 0 else "",
        "base": sigs[1] if len(sigs) > 1 else "",
        "cautious": sigs[2] if len(sigs) > 2 else "",
        "ref_turnover_yi": ref_yi,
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

    raw_props = prior_node.get("propositions")
    if not isinstance(raw_props, list) or not raw_props:
        raw_props = extract_verifiable_propositions(
            stage_verdict=prior_verdict,
            watch_signals=prior_signals,
            ref_turnover_yi=prior_node.get("ref_turnover_yi"),
            falsify_line=str(prior_node.get("falsify_line") or ""),
        )
    graded_props, hit_summary = grade_propositions(raw_props, review_data, branch_key)

    return {
        "available": True,
        "source_label": source_label,
        "hit_branch": branch_key,
        "hit_label": regime_label,
        "hit_color": regime_color,
        "prior_signpost": prior_signpost,
        "prior_signals": prior_signals,
        "prior_falsify_line": str(prior_node.get("falsify_line") or "").strip(),
        "actual_summary": actual_summary,
        "propositions": graded_props,
        "hit_summary": hit_summary,
    }


def build_verification_ledger(days: int = 30) -> dict[str, Any]:
    """Phase 3 模块 B：聚合近 N 日投研阶段定调与客观收盘印证台账 + DeclarativeCardEngine 透明度卡片数据。"""
    import json
    from sqlalchemy import select
    from ..db import Report, SessionLocal
    from .utils import clean_json

    days = max(5, min(60, int(days or 30)))
    arch = _load_archive()
    all_dates = sorted(arch.keys(), reverse=True)[:days]

    review_map: dict[str, dict[str, Any]] = {}
    if all_dates:
        try:
            with SessionLocal() as s:
                rows = (
                    s.execute(
                        select(Report).where(
                            Report.kind == "market_review",
                            Report.date.in_(all_dates),
                        )
                    )
                    .scalars()
                    .all()
                )
                for r in rows:
                    if isinstance(r.data, dict):
                        review_map[str(r.date)] = r.data
                    elif isinstance(r.data, str) and r.data.strip():
                        try:
                            review_map[str(r.date)] = json.loads(r.data)
                        except Exception:
                            pass
        except Exception:
            pass

    morning_days = 0
    review_days = 0
    verified_days = 0
    regime_counts = {"optimistic": 0, "base": 0, "cautious": 0}
    source_mode_counts = {"custom": 0, "ai": 0, "rule": 0}
    timeline: list[dict[str, Any]] = []

    for dt in all_dates:
        node = arch.get(dt) or {}
        m_node = node.get("morning") if isinstance(node.get("morning"), dict) else None
        r_node = node.get("review") if isinstance(node.get("review"), dict) else None
        if m_node and (m_node.get("stage_verdict") or m_node.get("watch_signals")):
            morning_days += 1
        if r_node and (r_node.get("stage_verdict") or r_node.get("watch_signals")):
            review_days += 1

        prior_node = m_node if (m_node and (m_node.get("stage_verdict") or m_node.get("watch_signals"))) else r_node
        if not prior_node:
            continue

        s_mode = str(prior_node.get("source_mode") or "rule")
        if s_mode in source_mode_counts:
            source_mode_counts[s_mode] += 1

        prior_verdict = str(prior_node.get("stage_verdict") or prior_node.get("interpretation") or "").strip()
        prior_signals = _normalize_signals(prior_node.get("watch_signals"))

        rev_payload = review_map.get(dt)
        actual_regime = ""
        actual_color = "#64748b"
        actual_branch = ""
        sh_pct: float | None = None
        turnover_yi: float | None = None
        actual_summary = "待当日收盘数据入库后自动回溯"

        if isinstance(rev_payload, dict):
            indices = rev_payload.get("indices") or []
            sh = next((x for x in indices if "上证" in str(x.get("name"))), {})
            cy = next((x for x in indices if "创业板" in str(x.get("name"))), {})
            breadth = rev_payload.get("breadth") or {}
            up_cnt = int(breadth.get("up") or 0)
            down_cnt = int(breadth.get("down") or 0)
            sh_pct = sh.get("pct")
            turnover_yi = rev_payload.get("total_turnover_yi")
            branch_key, regime_label, regime_color = _judge_actual_regime(
                sh_pct=sh_pct,
                cy_pct=cy.get("pct"),
                vol_diff_pct=rev_payload.get("turnover_diff_pct"),
                up_cnt=up_cnt,
                down_cnt=down_cnt,
            )
            actual_branch = branch_key
            actual_regime = regime_label
            actual_color = regime_color
            regime_counts[branch_key] = regime_counts.get(branch_key, 0) + 1
            verified_days += 1
            vol_txt = f"成交{turnover_yi}亿" if turnover_yi else ""
            actual_summary = f"上证 {float(sh_pct or 0):+.2f}% · {vol_txt} · 涨跌 {up_cnt}:{down_cnt}".strip(" ·")
        elif r_node and (r_node.get("ref_sh_pct") is not None or r_node.get("ref_turnover_yi") is not None):
            sh_pct = r_node.get("ref_sh_pct")
            turnover_yi = r_node.get("ref_turnover_yi")
            actual_regime = "📌 已存档收盘锚"
            actual_summary = (
                f"上证 {float(sh_pct):+.2f}%" if sh_pct is not None else ""
            ) + (f" · 成交 {turnover_yi}亿" if turnover_yi else "")

        timeline.append({
            "date": dt,
            "source_type": "morning" if prior_node is m_node else "review",
            "source_label": "盘前定调" if prior_node is m_node else "盘后定调",
            "source_mode": s_mode,
            "prior_verdict": prior_verdict,
            "watch_signals": prior_signals,
            "actual_branch": actual_branch,
            "actual_regime": actual_regime or "待收盘回溯",
            "actual_color": actual_color,
            "sh_pct": sh_pct,
            "turnover_yi": turnover_yi,
            "actual_summary": actual_summary,
        })

    tracked_days = len(timeline)
    manual_or_ai_ratio = round(
        ((source_mode_counts["custom"] + source_mode_counts["ai"]) / tracked_days * 100.0) if tracked_days else 0.0,
        1,
    )

    table_rows = [
        [
            it["date"][5:],
            it["source_label"],
            (it["prior_verdict"][:22] + ("…" if len(it["prior_verdict"]) > 22 else "")) or "--",
            it["actual_regime"],
            f"{float(it['sh_pct']):+.2f}%" if it.get("sh_pct") is not None else "--",
        ]
        for it in timeline[:8]
    ]
    transparency_card = {
        "title": f"投研定调客观印证台账（近 {days} 日）",
        "subtitle": f"累计留痕 {tracked_days} 个交易日 · 客观收盘印证 {verified_days} 日 · 坚持事前定调、事后不删改",
        "badge": "透明印证",
        "blocks": [
            {
                "type": "kpi_grid",
                "items": [
                    {"label": "留痕交易日", "value": f"{tracked_days} 天", "tone": "neutral"},
                    {"label": "客观收盘印证", "value": f"{verified_days} 天", "tone": "up" if verified_days > 0 else "neutral"},
                    {"label": "投顾精修/AI占比", "value": f"{manual_or_ai_ratio:.0f}%", "tone": "neutral"},
                    {
                        "label": "盘面状态分布",
                        "value": f"涨{regime_counts['optimistic']} / 轮{regime_counts['base']} / 调{regime_counts['cautious']}",
                        "tone": "neutral",
                    },
                ],
            },
            {
                "type": "verdict_box",
                "title": "投研纪律承诺",
                "text": "每个交易日盘前/盘后先写下客观阶段定调与观察信号，收盘后由系统自动对照真实指数涨跌、两市成交量与涨跌家数留痕，不搞事后诸葛亮。",
            },
            {
                "type": "metric_table",
                "title": "近期定调 vs 实际收盘回溯",
                "columns": ["日期", "来源", "事前定调", "实际状态", "上证"],
                "rows": table_rows if table_rows else [["--", "--", "暂无留痕记录", "--", "--"]],
            },
            {
                "type": "callout",
                "tone": "info",
                "text": "以上数据均来自本地数据库自动留痕，仅供投研交流与过程复盘参考，不构成任何收益承诺或买卖建议。",
            },
        ],
    }

    from .ledger_scorecard_service import compute_ledger_scorecard

    scorecard = compute_ledger_scorecard(
        days=days,
        archive_override=arch,
        review_map_override=review_map,
    )
    sc_ov = scorecard.get("overall") or {}
    hit_rate_txt = (
        f"{sc_ov['hit_rate_pct']:.1f}%（{sc_ov['hit']}中/{sc_ov['miss']}错）"
        if sc_ov.get("hit_rate_pct") is not None
        else "样本不足"
    )
    transparency_card["blocks"][0]["items"].append({
        "label": "命题真实命中率",
        "value": hit_rate_txt,
        "tone": "up" if (sc_ov.get("hit_rate_pct") or 0) >= 60 else "neutral",
    })

    return clean_json({
        "ok": True,
        "days": days,
        "stats": {
            "tracked_days": tracked_days,
            "morning_days": morning_days,
            "review_days": review_days,
            "verified_days": verified_days,
            "manual_or_ai_ratio": manual_or_ai_ratio,
            "regime_counts": regime_counts,
            "source_mode_counts": source_mode_counts,
            "proposition_hit_rate_pct": sc_ov.get("hit_rate_pct"),
            "proposition_hit": sc_ov.get("hit", 0),
            "proposition_miss": sc_ov.get("miss", 0),
            "proposition_neutral": sc_ov.get("neutral", 0),
        },
        "scorecard": scorecard,
        "timeline": timeline,
        "transparency_card": transparency_card,
    })

