"""投研台账真实命中率计分卡、误判盲区自动诊断与 AI 自治纠偏注入引擎。

核心原则（严格执行『真实算账 · 零虚报 · 闭环进化』）：
1. 绝不伪造或虚增胜率：命题命中率严格按 `hit / (hit + miss)` 计算（`neutral` 单独统计不计入分子分母）；样本不足时返回 `None` 与 `insufficient_sample`。
2. 三源合一真实留痕：
   - 盘前/盘后黄金三段式命题归档（`scenario_signposts_archive_v1`）对照 `Report(kind="market_review")` 收盘实证自动打分；
   - `TimelineBetVerdict`（暗房盘前分支赌注自动验真 + 证伪罪魁行业）；
   - `HumanDeltaLedger`（人工红笔纠偏与立场漂移记录）。
3. 盲区自动暴露与 AI 自校准：
   - 自动扫描各验证维度（量能/广度/指数硬防线/主线延续/盘面基调）、各市场状态（普涨/轮动/承压）与人工高频纠偏场景；
   - 生成简短、硬核的 `ai_calibration_prompt`，直接注入盘前/复盘 AI 系统提示词，让 AI 越用越准，逐步减少人工手工给观点。
"""
from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import desc, select

from ..db import HumanDeltaLedger, Report, SessionLocal, TimelineBetVerdict
from .scenario_tracker_service import (
    _judge_actual_regime,
    _load_archive,
    _normalize_signals,
    extract_verifiable_propositions,
    grade_propositions,
)
from .utils import clean_json

log = logging.getLogger(__name__)

METRIC_LABELS: dict[str, str] = {
    "sh_close": "上证硬防线",
    "cy_close": "创业板防线",
    "turnover_yi": "成交额绝对阈值",
    "turnover_diff_pct": "量能环比放缩",
    "up_count": "上涨家数广度",
    "top_sector": "主线延续性",
    "regime": "盘面总基调",
}

REGIME_LABELS: dict[str, str] = {
    "optimistic": "放量普涨",
    "base": "结构轮动",
    "cautious": "调整承压",
}

METRIC_CORRECTION_HINTS: dict[str, str] = {
    "turnover_yi": "量能阈值预判偏乐观或偏保守：设定成交额观察线时必须锚定近 5 日真实均量，避免用单一高量日线性外推。",
    "turnover_diff_pct": "量能放缩方向易误判：无明确增量催化时默认按存量平量/小幅缩量推演，不轻言次日放量。",
    "up_count": "市场广度预判偏乐观：指数翻红但中位数偏弱时，严禁把权重护盘当成普涨修复。",
    "top_sector": "领涨主线轮动过快：A 股电风扇行情下，避免把单日领涨板块直接当成跨日持续主线，必须补充次日分歧承接条件。",
    "sh_close": "指数点位硬防线易被击穿：防守区间应留出足够缓冲并写明跌破后的应对动作，而非赌单点支撑。",
    "cy_close": "成长指数波动率更高：创业板观察锚需结合成交额与科技主线强度，避免单看点位。",
    "regime": "盘面总基调定性易偏乐观/误判切换：处于调整或缩量震荡期时，坚持右侧量价确认后再切换偏多基调。",
}

REGIME_CORRECTION_HINTS: dict[str, str] = {
    "cautious": "在【调整承压】市况下历史命中率偏低：遇到普跌或缩量阴跌时，优先强调控回撤与观察出清信号，严禁提前喊左侧企稳。",
    "base": "在【结构轮动】市况下历史命中率偏低：轮动市切忌追高单一昨日领涨方向，重点提示缩量高切低与前排承接。",
    "optimistic": "在【放量普涨】市况下历史命中率偏低：放量普涨确认后避免过度防御踏空，及时把观察焦点转向主线持续性与量能维持。",
}


def _safe_rate(hit: int, miss: int) -> float | None:
    decisive = hit + miss
    if decisive <= 0:
        return None
    return round(hit / decisive * 100.0, 1)


def _load_review_reports(dates: list[str]) -> dict[str, dict[str, Any]]:
    review_map: dict[str, dict[str, Any]] = {}
    if not dates:
        return review_map
    try:
        with SessionLocal() as s:
            rows = (
                s.execute(
                    select(Report).where(
                        Report.kind == "market_review",
                        Report.date.in_(dates),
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
    except Exception as e:
        log.debug("读取复盘收盘实证数据失败: %s", e)
    return review_map


def _load_bet_verdicts(limit_rows: int = 120) -> dict[str, Any]:
    hit = 0
    falsified = 0
    pending = 0
    culprit_counter: Counter[str] = Counter()
    recent_falsified: list[dict[str, Any]] = []

    try:
        with SessionLocal() as s:
            rows = (
                s.execute(
                    select(TimelineBetVerdict)
                    .order_by(desc(TimelineBetVerdict.trade_date), desc(TimelineBetVerdict.id))
                    .limit(limit_rows)
                )
                .scalars()
                .all()
            )
            for r in rows:
                st = str(r.verdict_status or "PENDING").upper()
                if st == "HIT":
                    hit += 1
                elif st == "FALSIFIED":
                    falsified += 1
                    culprits: list[str] = []
                    if r.culprit_industries:
                        try:
                            parsed = json.loads(r.culprit_industries)
                            if isinstance(parsed, list):
                                for item in parsed[:3]:
                                    nm = item.get("name") if isinstance(item, dict) else str(item)
                                    if nm:
                                        culprits.append(str(nm))
                                        culprit_counter[str(nm)] += 1
                        except Exception:
                            pass
                    if len(recent_falsified) < 6:
                        recent_falsified.append({
                            "trade_date": str(r.trade_date or ""),
                            "branch_code": str(r.branch_code or ""),
                            "hypothesis": str(r.hypothesis_text or "")[:80],
                            "culprit_industries": culprits,
                        })
                else:
                    pending += 1
    except Exception as e:
        log.debug("读取 TimelineBetVerdict 失败: %s", e)

    return {
        "total": hit + falsified + pending,
        "decisive": hit + falsified,
        "hit": hit,
        "falsified": falsified,
        "pending": pending,
        "hit_rate_pct": _safe_rate(hit, falsified),
        "top_culprit_industries": [
            {"name": k, "count": v} for k, v in culprit_counter.most_common(5)
        ],
        "recent_falsified": recent_falsified,
    }


def _load_human_deltas(limit_rows: int = 80) -> dict[str, Any]:
    total = 0
    shifted = 0
    regime_shifts: Counter[str] = Counter()
    mood_counter: Counter[str] = Counter()
    ret_3d_list: list[float] = []
    shift_direction_counter: Counter[str] = Counter()

    try:
        with SessionLocal() as s:
            rows = (
                s.execute(
                    select(HumanDeltaLedger)
                    .order_by(desc(HumanDeltaLedger.trade_date), desc(HumanDeltaLedger.id))
                    .limit(limit_rows)
                )
                .scalars()
                .all()
            )
            for r in rows:
                total += 1
                is_shifted = bool(r.stance_shifted) or (
                    bool(r.ai_stance) and bool(r.human_stance) and r.ai_stance != r.human_stance
                )
                if is_shifted:
                    shifted += 1
                    reg = str(r.market_regime or "").strip() or "未标注市况"
                    regime_shifts[reg] += 1
                    shift_direction_counter[f"{r.ai_stance or '?'}→{r.human_stance or '?'}"] += 1
                    if r.next_3d_return_pct is not None:
                        try:
                            ret_3d_list.append(float(r.next_3d_return_pct))
                        except (TypeError, ValueError):
                            pass
                mood = str(r.mood_capsule or "").strip()
                if mood:
                    mood_counter[mood] += 1
    except Exception as e:
        log.debug("读取 HumanDeltaLedger 失败: %s", e)

    override_rate = round(shifted / total * 100.0, 1) if total > 0 else None
    avg_3d = round(sum(ret_3d_list) / len(ret_3d_list), 2) if ret_3d_list else None
    return {
        "total_records": total,
        "shifted_count": shifted,
        "override_rate_pct": override_rate,
        "avg_shifted_next_3d_pct": avg_3d,
        "top_override_regimes": [{"regime": k, "count": v} for k, v in regime_shifts.most_common(4)],
        "top_shift_directions": [{"direction": k, "count": v} for k, v in shift_direction_counter.most_common(3)],
        "mood_counts": dict(mood_counter),
    }


def detect_blindspots(
    by_metric: list[dict[str, Any]],
    by_regime: list[dict[str, Any]],
    bet_verdicts: dict[str, Any],
    human_deltas: dict[str, Any],
) -> list[dict[str, Any]]:
    """从真实命中的统计分布中自动诊断高频误判盲区与可执行纠偏规则。"""
    blindspots: list[dict[str, Any]] = []

    for m in by_metric:
        decisive = int(m.get("decisive") or 0)
        rate = m.get("hit_rate_pct")
        if decisive >= 2 and rate is not None and rate < 50.0:
            code = str(m.get("metric") or "")
            label = str(m.get("label") or code)
            blindspots.append({
                "id": f"metric:{code}",
                "category": "metric",
                "severity": "high" if rate < 35.0 else "medium",
                "title": f"【{label}】命中率偏低（{rate:.1f}%，{m['hit']}中/{m['miss']}错）",
                "detail": f"近窗口内共完成 {decisive} 次有效验证，证伪 {m['miss']} 次，属于高发误判维度。",
                "correction_rule": METRIC_CORRECTION_HINTS.get(
                    code,
                    f"输出涉及【{label}】的判断时必须提高证据门槛并附带证伪条件。",
                ),
            })

    for r in by_regime:
        decisive = int(r.get("decisive") or 0)
        rate = r.get("hit_rate_pct")
        if decisive >= 2 and rate is not None and rate < 50.0:
            code = str(r.get("regime") or "")
            label = str(r.get("label") or code)
            blindspots.append({
                "id": f"regime:{code}",
                "category": "regime",
                "severity": "high" if rate < 35.0 else "medium",
                "title": f"【{label}】市况下判断承压（{rate:.1f}%，{r['hit']}中/{r['miss']}错）",
                "detail": f"在该市况下共验证 {decisive} 项命题，错误率达 {round(100.0 - rate, 1)}%。",
                "correction_rule": REGIME_CORRECTION_HINTS.get(
                    code,
                    f"处于【{label}】市况时收紧方向性结论，优先以客观量价防线替代主观预判。",
                ),
            })

    bv_decisive = int(bet_verdicts.get("decisive") or 0)
    bv_rate = bet_verdicts.get("hit_rate_pct")
    if bv_decisive >= 2 and bv_rate is not None and bv_rate < 50.0:
        culprits = [x["name"] for x in (bet_verdicts.get("top_culprit_industries") or [])[:3]]
        culprit_txt = f"；高频证伪拖累板块：{'、'.join(culprits)}" if culprits else ""
        blindspots.append({
            "id": "bet_verdict:falsified",
            "category": "bet_verdict",
            "severity": "high" if bv_rate < 35.0 else "medium",
            "title": f"盘前分支验真证伪偏高（命中 {bv_rate:.1f}%，{bet_verdicts['hit']}中/{bet_verdicts['falsified']}证伪）",
            "detail": f"累计 {bv_decisive} 条盘前分支赌注完成收盘验真{culprit_txt}。",
            "correction_rule": (
                f"盘前分支设定减少单边乐观假设，重点盯防高频证伪板块（{'、'.join(culprits)}）的盘中负反馈。"
                if culprits
                else "盘前分支设定收紧触发条件，优先保留可量化的量能与广度证伪线。"
            ),
        })

    hd_shifted = int(human_deltas.get("shifted_count") or 0)
    hd_rate = human_deltas.get("override_rate_pct")
    if hd_shifted >= 2 and hd_rate is not None and hd_rate >= 40.0:
        top_regs = [f"{x['regime']}({x['count']}次)" for x in (human_deltas.get("top_override_regimes") or [])[:2]]
        dirs = [x["direction"] for x in (human_deltas.get("top_shift_directions") or [])[:2]]
        blindspots.append({
            "id": "human_delta:override",
            "category": "human_override",
            "severity": "medium",
            "title": f"AI 观点被人工高频纠偏（纠偏率 {hd_rate:.1f}%，共 {hd_shifted} 次）",
            "detail": f"高频改写市况：{'、'.join(top_regs) or '多市况'}" + (f"；常见转向：{'、'.join(dirs)}" if dirs else "") + "。",
            "correction_rule": (
                f"在 {'、'.join(top_regs) or '关键市况'} 中主动向用户历史纠偏方向（{'、'.join(dirs) or '更审慎口径'}）收敛，减少情绪化夸大。"
            ),
        })

    severity_rank = {"high": 0, "medium": 1, "low": 2}
    blindspots.sort(key=lambda x: (severity_rank.get(x.get("severity", "medium"), 9), x.get("id", "")))
    return blindspots


def compute_ledger_scorecard(
    days: int = 30,
    archive_override: dict[str, dict[str, Any]] | None = None,
    review_map_override: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """计算近 N 日真实投研命中率计分卡、分维度拆解与盲区清单。"""
    days = max(5, min(90, int(days or 30)))
    arch = archive_override if archive_override is not None else _load_archive()
    all_dates = sorted(arch.keys(), reverse=True)[:days]
    review_map = review_map_override if review_map_override is not None else _load_review_reports(all_dates)

    total_hit = 0
    total_miss = 0
    total_neutral = 0
    verified_days = 0
    tracked_days = 0

    metric_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"hit": 0, "miss": 0, "neutral": 0})
    regime_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"hit": 0, "miss": 0, "neutral": 0})
    source_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"hit": 0, "miss": 0, "neutral": 0})
    daily_records: list[dict[str, Any]] = []

    for dt in all_dates:
        node = arch.get(dt) or {}
        m_node = node.get("morning") if isinstance(node.get("morning"), dict) else None
        r_node = node.get("review") if isinstance(node.get("review"), dict) else None
        prior_node = (
            m_node
            if (m_node and (m_node.get("stage_verdict") or m_node.get("watch_signals")))
            else r_node
        )
        if not prior_node:
            continue
        tracked_days += 1

        s_mode = str(prior_node.get("source_mode") or "rule")
        prior_verdict = str(prior_node.get("stage_verdict") or prior_node.get("interpretation") or "").strip()
        prior_signals = _normalize_signals(prior_node.get("watch_signals"))

        rev_payload = review_map.get(dt)
        if not isinstance(rev_payload, dict):
            daily_records.append({
                "date": dt,
                "verified": False,
                "source_mode": s_mode,
                "actual_branch": "",
                "actual_regime": "待收盘回溯",
                "hit": 0,
                "miss": 0,
                "neutral": 0,
                "hit_rate_pct": None,
                "hit_summary": "待当日收盘实证入库",
                "propositions": [],
            })
            continue

        indices = rev_payload.get("indices") or []
        sh = next((x for x in indices if "上证" in str(x.get("name"))), {})
        cy = next((x for x in indices if "创业板" in str(x.get("name"))), {})
        breadth = rev_payload.get("breadth") or {}
        up_cnt = int(breadth.get("up") or 0)
        down_cnt = int(breadth.get("down") or 0)
        actual_branch, regime_label, _ = _judge_actual_regime(
            sh_pct=sh.get("pct"),
            cy_pct=cy.get("pct"),
            vol_diff_pct=rev_payload.get("turnover_diff_pct"),
            up_cnt=up_cnt,
            down_cnt=down_cnt,
        )

        raw_props = prior_node.get("propositions")
        if not isinstance(raw_props, list) or not raw_props:
            raw_props = extract_verifiable_propositions(
                stage_verdict=prior_verdict,
                watch_signals=prior_signals,
                ref_turnover_yi=prior_node.get("ref_turnover_yi"),
                falsify_line=str(prior_node.get("falsify_line") or ""),
                hard_defenses=prior_node.get("hard_defenses") if isinstance(prior_node.get("hard_defenses"), dict) else None,
            )

        graded, hit_summary = grade_propositions(raw_props, rev_payload, actual_branch)
        d_hit = 0
        d_miss = 0
        d_neu = 0
        for raw_p, gp in zip(raw_props[:4], graded):
            st = str(gp.get("status") or "neutral")
            metric = str(raw_p.get("metric") or gp.get("id") or "other")
            if st == "hit":
                d_hit += 1
                total_hit += 1
                metric_stats[metric]["hit"] += 1
                regime_stats[actual_branch]["hit"] += 1
                source_stats[s_mode]["hit"] += 1
            elif st == "miss":
                d_miss += 1
                total_miss += 1
                metric_stats[metric]["miss"] += 1
                regime_stats[actual_branch]["miss"] += 1
                source_stats[s_mode]["miss"] += 1
            else:
                d_neu += 1
                total_neutral += 1
                metric_stats[metric]["neutral"] += 1
                regime_stats[actual_branch]["neutral"] += 1
                source_stats[s_mode]["neutral"] += 1

        verified_days += 1
        daily_records.append({
            "date": dt,
            "verified": True,
            "source_mode": s_mode,
            "actual_branch": actual_branch,
            "actual_regime": regime_label,
            "hit": d_hit,
            "miss": d_miss,
            "neutral": d_neu,
            "hit_rate_pct": _safe_rate(d_hit, d_miss),
            "hit_summary": hit_summary,
            "propositions": graded,
        })

    # 近 7 个已验证交易日滚动胜率
    verified_recs = [r for r in daily_records if r["verified"]]
    rec7 = verified_recs[:7]
    r7_hit = sum(r["hit"] for r in rec7)
    r7_miss = sum(r["miss"] for r in rec7)

    by_metric = []
    for m_code, cnt in metric_stats.items():
        decisive = cnt["hit"] + cnt["miss"]
        by_metric.append({
            "metric": m_code,
            "label": METRIC_LABELS.get(m_code, m_code),
            "hit": cnt["hit"],
            "miss": cnt["miss"],
            "neutral": cnt["neutral"],
            "decisive": decisive,
            "hit_rate_pct": _safe_rate(cnt["hit"], cnt["miss"]),
        })
    by_metric.sort(key=lambda x: (x["hit_rate_pct"] is None, x["hit_rate_pct"] if x["hit_rate_pct"] is not None else 999.0, -x["decisive"]))

    by_regime = []
    for r_code in ("optimistic", "base", "cautious"):
        cnt = regime_stats.get(r_code) or {"hit": 0, "miss": 0, "neutral": 0}
        decisive = cnt["hit"] + cnt["miss"]
        by_regime.append({
            "regime": r_code,
            "label": REGIME_LABELS.get(r_code, r_code),
            "hit": cnt["hit"],
            "miss": cnt["miss"],
            "neutral": cnt["neutral"],
            "decisive": decisive,
            "hit_rate_pct": _safe_rate(cnt["hit"], cnt["miss"]),
        })

    by_source_mode = []
    for sm in ("ai", "custom", "rule"):
        cnt = source_stats.get(sm) or {"hit": 0, "miss": 0, "neutral": 0}
        decisive = cnt["hit"] + cnt["miss"]
        by_source_mode.append({
            "source_mode": sm,
            "hit": cnt["hit"],
            "miss": cnt["miss"],
            "neutral": cnt["neutral"],
            "decisive": decisive,
            "hit_rate_pct": _safe_rate(cnt["hit"], cnt["miss"]),
        })

    bet_verdicts = _load_bet_verdicts()
    human_deltas = _load_human_deltas()
    blindspots = detect_blindspots(by_metric, by_regime, bet_verdicts, human_deltas)

    decisive_total = total_hit + total_miss
    overall_rate = _safe_rate(total_hit, total_miss)
    status = "ready" if decisive_total > 0 else "insufficient_sample"

    calibration_rules = [b["correction_rule"] for b in blindspots[:4] if b.get("correction_rule")]

    return clean_json({
        "ok": True,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "days": days,
        "status": status,
        "overall": {
            "tracked_days": tracked_days,
            "verified_days": verified_days,
            "propositions_total": total_hit + total_miss + total_neutral,
            "decisive_total": decisive_total,
            "hit": total_hit,
            "miss": total_miss,
            "neutral": total_neutral,
            "hit_rate_pct": overall_rate,
            "recent_7d_verified_days": len(rec7),
            "recent_7d_hit": r7_hit,
            "recent_7d_miss": r7_miss,
            "recent_7d_hit_rate_pct": _safe_rate(r7_hit, r7_miss),
        },
        "by_metric": by_metric,
        "by_regime": by_regime,
        "by_source_mode": by_source_mode,
        "bet_verdicts": bet_verdicts,
        "human_deltas": human_deltas,
        "blindspots": blindspots,
        "calibration_rules": calibration_rules,
        "daily_records": daily_records,
    })


def build_ai_self_calibration_prompt(
    days: int = 30,
    scorecard_override: dict[str, Any] | None = None,
) -> str:
    """将真实台账胜率与高频误判盲区浓缩为 AI 系统自校准指令块（零样本时静默返回空串）。"""
    try:
        sc = scorecard_override if scorecard_override is not None else compute_ledger_scorecard(days=days)
    except Exception as e:
        log.debug("生成 AI 自校准提示词跳过: %s", e)
        return ""

    ov = sc.get("overall") or {}
    blindspots = sc.get("blindspots") or []
    decisive = int(ov.get("decisive_total") or 0)
    if decisive == 0 and not blindspots:
        return ""

    lines: list[str] = [
        "\n【内部投研台账实证胜率与盲区自校准（严禁向客户提及“台账/胜率/自校准”，仅作为你本次下结论的硬约束）】"
    ]
    if decisive > 0 and ov.get("hit_rate_pct") is not None:
        r7 = ov.get("recent_7d_hit_rate_pct")
        r7_txt = f"，近7日 {r7:.1f}%" if r7 is not None else ""
        lines.append(
            f"- 近 {sc.get('days', days)} 日客观收盘命题命中率：{ov['hit_rate_pct']:.1f}%（{ov['hit']}中/{ov['miss']}错，中性{ov['neutral']}不计入{r7_txt}）。"
        )
    if blindspots:
        lines.append("- 系统自动暴露的高发误判盲区（本次必须主动规避）：")
        for idx, b in enumerate(blindspots[:3], 1):
            lines.append(f"  {idx}. {b['title']} -> 纠偏纪律：{b['correction_rule']}")
    else:
        lines.append("- 当前无显著系统性误判盲区，继续保持客观量价锚定与克制措辞。")

    return "\n".join(lines) + "\n"
