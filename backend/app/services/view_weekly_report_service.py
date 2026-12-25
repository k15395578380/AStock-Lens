"""观点演进 2.0 · P4：周末学习周报（反思产出 + 错题本 + 吸收清单 + 参数调整建议）。仅内部使用。

固定结构：
1. **成绩单**：周期内已结算概率题 Brier、基线 Brier、技能分、校准偏差（过度自信 / 偏保守 / 均衡）、观点账本命中率。
2. **错题本**：高置信失误题（|p - outcome| >= 0.55）与被证伪判断，确定性归因到：
   量能误判 / 风格切换 / 涨跌广度背离 / 外盘传导 / 箱体破位 / 其他。
3. **吸收清单**：周期内用户确认定稿中提炼出的措辞偏好（保留金句 / 删掉套话）、分歧账本表现。
4. **下周调整**：基于错题分布与分歧胜率生成待确认的立场或条件树建议（写进建议队列，需你确认才生效）。
5. **一句话进步声明**：仅当已结算样本 >= 10 且技能分 > 0 时才写正向进步声明，否则诚实写“样本积累中 / 证据不足”。
"""
from __future__ import annotations

import logging
import time
from datetime import date as _date, datetime, timedelta
from threading import Lock
from typing import Any

from ..db import get_setting, set_setting

log = logging.getLogger(__name__)

WEEKLY_REPORTS_KEY = "dakang_weekly_learning_v1"
_LOCK = Lock()


def _week_bounds(as_of: str | None = None) -> tuple[str, str, str]:
    d = _date.fromisoformat(as_of) if as_of else datetime.now().date()
    start = d - timedelta(days=6)
    iso_y, iso_w, _ = d.isocalendar()
    week_id = f"{iso_y}-W{iso_w:02d}"
    return week_id, start.isoformat(), d.isoformat()


def _classify_mistake(pred: dict[str, Any]) -> tuple[str, str]:
    qkey = str(pred.get("qkey") or "")
    feats = pred.get("features") or {}
    p = float(pred.get("p") or 0.5)
    out = int(pred.get("outcome") or 0)
    if "vol" in qkey:
        return "量能误判", f"预测概率 {p:.0%} 但实际{'成立' if out else '未成立'}（参考量能特征 {feats}）"
    if "break_low" in qkey or "hold_box" in qkey:
        return "箱体破位/守位误判", f"距下沿特征 {feats.get('dist_to_low_pct', '--')}% 下给出 {p:.0%}，实际{'触发' if out else '未触发'}"
    ov = feats.get("overseas_avg_pct")
    if ov is not None and abs(float(ov)) >= 1.0:
        return "外盘传导误判", f"隔夜外盘均值 {ov:+.2f}% 未按预期传导至 A 股收盘"
    br = feats.get("breadth")
    if br is not None and ((float(br) > 0.15 and out == 0) or (float(br) < -0.15 and out == 1)):
        return "广度与指数背离", f"涨跌广度 {br:+.2f} 与次段收盘方向发生均值回归/背离"
    return "风格轮动与日内反转", f"预测 {p:.0%} vs 结果 {out}，盘中资金流向切换"


def build_weekly_learning_report(as_of: str | None = None, persist: bool = True) -> dict[str, Any]:
    from .stance_evolution_service import LEDGER_KEY, _push_suggestions, scorecard as ledger_scorecard
    from .unified_memory_service import AB_CHOICE_LOG_KEY, list_unified_memories
    from .view_cognition_service import PRED_KEY, scorecard as pred_scorecard
    from .view_debate_service import DISAGREE_KEY

    week_id, start_d, end_d = _week_bounds(as_of)

    all_preds = [p for p in (get_setting(PRED_KEY, []) or []) if isinstance(p, dict)]
    week_preds = [
        p for p in all_preds
        if start_d <= str(p.get("settled_on") or p.get("date") or "") <= end_d
    ]
    sc = pred_scorecard(week_preds)
    settled = [p for p in week_preds if p.get("status") == "settled"]

    # 校准偏差：平均预测概率 vs 平均实际发生率（> +0.08 过度自信偏多，< -0.08 偏保守）
    calib_bias = None
    calib_tag = "样本不足"
    if settled:
        avg_p = sum(float(p["p"]) for p in settled) / len(settled)
        avg_y = sum(int(p["outcome"]) for p in settled) / len(settled)
        calib_bias = round(avg_p - avg_y, 3)
        if len(settled) >= 6:
            if calib_bias > 0.08:
                calib_tag = f"偏乐观（平均高估 {calib_bias:+.1%}）"
            elif calib_bias < -0.08:
                calib_tag = f"偏保守（平均低估 {calib_bias:+.1%}）"
            else:
                calib_tag = f"校准均衡（偏差 {calib_bias:+.1%}）"

    # 观点账本本周表现
    ledger_all = [e for e in (get_setting(LEDGER_KEY, []) or []) if isinstance(e, dict)]
    ledger_week = [e for e in ledger_all if start_d <= str(e.get("date") or "") <= end_d]
    l_sc = ledger_scorecard(ledger_week)

    # 错题本：|p - outcome| >= 0.55 的概率错题 + 账本中被证伪的判断
    mistakes: list[dict[str, Any]] = []
    cause_counts: dict[str, int] = {}
    for p in sorted(settled, key=lambda x: abs(float(x["p"]) - int(x["outcome"])), reverse=True):
        err = abs(float(p["p"]) - int(p["outcome"]))
        if err < 0.55:
            continue
        cause, detail = _classify_mistake(p)
        cause_counts[cause] = cause_counts.get(cause, 0) + 1
        mistakes.append({
            "date": p.get("date"),
            "phase": p.get("phase"),
            "item": p.get("text"),
            "error": round(err, 3),
            "cause": cause,
            "detail": detail,
        })
    for e in ledger_week:
        for v in e.get("verdicts") or []:
            if v.get("verdict") == "falsified":
                cause = "量能误判" if v.get("kind") == "volume_converge" else (
                    "箱体破位/守位误判" if v.get("kind") == "box_hold" else "风格轮动与日内反转"
                )
                cause_counts[cause] = cause_counts.get(cause, 0) + 1
                mistakes.append({
                    "date": e.get("date"),
                    "phase": e.get("phase"),
                    "item": v.get("claim"),
                    "error": 1.0,
                    "cause": cause,
                    "detail": str(v.get("evidence") or ""),
                })

    # 吸收清单：本周确认稿里的措辞正负样本 + A/B 偏好 + 分歧账本
    mems = [
        m for m in list_unified_memories()
        if m.get("source") == "dakang_confirmed" and start_d <= str(m.get("date") or "") <= end_d
    ]
    pos_words: list[str] = []
    neg_words: list[str] = []
    for m in mems:
        for w in m.get("wording_positives") or []:
            if w not in pos_words:
                pos_words.append(w)
        for w in m.get("wording_negatives") or []:
            if w not in neg_words:
                neg_words.append(w)
    ab_logs = [
        r for r in (get_setting(AB_CHOICE_LOG_KEY, []) or [])
        if isinstance(r, dict) and start_d <= str(r.get("date") or "") <= end_d
    ]
    a_cnt = sum(1 for r in ab_logs if r.get("chosen") == "A")
    b_cnt = sum(1 for r in ab_logs if r.get("chosen") == "B")

    dis_rows = [
        r for r in (get_setting(DISAGREE_KEY, []) or [])
        if isinstance(r, dict) and start_d <= str(r.get("date") or "") <= end_d
    ]
    user_wins = sum(1 for r in dis_rows if r.get("winner") == "user")
    ai_wins = sum(1 for r in dis_rows if r.get("winner") == "ai")

    absorbed: list[str] = []
    if pos_words:
        absorbed.append(f"吸收你保留/新增的高频表达：{ '；'.join(pos_words[:3]) }")
    if neg_words:
        absorbed.append(f"拉黑你亲手删掉的套话：{ '；'.join(neg_words[:3]) }")
    if a_cnt + b_cnt > 0:
        pref = "B稿（实战鲜明风）" if b_cnt > a_cnt else ("A稿（克制简报风）" if a_cnt > b_cnt else "A/B 均衡")
        absorbed.append(f"本周定稿偏好：{pref}（A:{a_cnt} / B:{b_cnt}）")
    if user_wins + ai_wins > 0:
        absorbed.append(f"分歧结算：你胜 {user_wins} 次 vs AI 胜 {ai_wins} 次")
    if not absorbed:
        absorbed.append("本周暂无新增改稿或分歧结算样本，继续沿用既有母本与阈值。")

    # 下周调整建议
    next_actions: list[str] = []
    proposed_sugs: list[dict[str, Any]] = []
    top_cause = max(cause_counts.items(), key=lambda kv: kv[1])[0] if cause_counts else None
    if top_cause == "量能误判" and cause_counts[top_cause] >= 2:
        next_actions.append("本周量能相关判断失误偏多，建议复核『极致缩量线』阈值是否需要随换手率中枢微调。")
    elif top_cause == "箱体破位/守位误判" and cause_counts[top_cause] >= 2:
        next_actions.append("箱体边界多次被试探/刺破，建议复核箱体区间与防守线。")
    for q in sc.get("by_qkey") or []:
        if q["n"] >= 20 and (q.get("skill") or 0) < 0:
            next_actions.append(f"题型 {q['qkey']} 累计 {q['n']} 题技能分为负（{q['skill']}），已自动降权退回历史基线。")
    if user_wins >= 3 and user_wins > ai_wins:
        next_actions.append("分歧事件中你的直觉胜率高于 AI，后续同类行情建议优先保留你的原立场。")
    if not next_actions:
        next_actions.append("各项指标平稳，下周维持当前条件树与特征权重，继续积累结算样本。")

    # 一句话进步声明（严守诚实边界）
    skill = sc.get("skill")
    if sc["settled"] >= 10 and skill is not None and skill > 0:
        statement = f"本周已结算 {sc['settled']} 题，Brier {sc['brier']} 优于历史基线 {sc['base_brier']}（技能分 {skill:+.3f}），预测校准有效。"
    elif sc["settled"] >= 10 and skill is not None:
        statement = f"本周已结算 {sc['settled']} 题，技能分 {skill:+.3f} 未跑赢基线，低分题型将自动退回历史频率。"
    else:
        statement = f"证据不足：本周已结算 {sc['settled']} 题（需 >=10 题才评定技能进步），当前仅作客观记录。"

    report = {
        "week_id": week_id,
        "period": f"{start_d} ~ {end_d}",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "statement": statement,
        "scorecard": {
            "pred_settled": sc["settled"],
            "pred_open": sc["open"],
            "brier": sc["brier"],
            "base_brier": sc["base_brier"],
            "skill": skill,
            "calibration_tag": calib_tag,
            "calibration_bias": calib_bias,
            "ledger_total": l_sc["total"],
            "ledger_hit": l_sc["hit"],
            "ledger_hit_rate": l_sc["hit_rate"],
        },
        "mistakes": mistakes[:8],
        "cause_summary": [{"cause": k, "count": v} for k, v in sorted(cause_counts.items(), key=lambda x: -x[1])],
        "absorbed": absorbed,
        "next_actions": next_actions,
    }

    if persist:
        if proposed_sugs:
            _push_suggestions(proposed_sugs)
        with _LOCK:
            history = [r for r in (get_setting(WEEKLY_REPORTS_KEY, []) or []) if isinstance(r, dict)]
            history = [r for r in history if r.get("week_id") != week_id]
            history.insert(0, report)
            set_setting(WEEKLY_REPORTS_KEY, history[:26])
    return report


def list_weekly_learning_reports(ensure_latest: bool = True) -> dict[str, Any]:
    rows = [r for r in (get_setting(WEEKLY_REPORTS_KEY, []) or []) if isinstance(r, dict)]
    latest = build_weekly_learning_report(persist=False) if ensure_latest else (rows[0] if rows else None)
    return {
        "latest": latest,
        "history": rows[:12],
    }
