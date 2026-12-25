"""观点演进 2.0 · P1：概率预测 + 校准结算 + 条件树。仅内部使用，不进入对客稿。

- 预测题库：每个时段确定性出题（含「明日涨跌」类），给出概率 p，收盘后自动结算。
- 概率：历史命中率基线 w 与特征估计 (1-w) 加权，w = n/(n+10)。样本少时主要靠特征，样本多时靠历史。
- 评分：Brier、基线 Brier、技能分 = 1 - Brier/基线Brier、10 档校准曲线。
- 条件树：由立场参数自动生成，可编辑；每个时段求值，给出当前分支与触发进度，分支被激活时向建议队列追加建议。
- 不回填历史：只登记日期 >= 今天的题，避免事后诸葛。
"""
from __future__ import annotations

import logging
import time
from datetime import date as _date, datetime, timedelta
from threading import Lock
from typing import Any

from ..db import get_setting, set_setting

log = logging.getLogger(__name__)

PRED_KEY = "dakang_predictions_v1"
TREE_KEY = "dakang_cond_tree_v1"
TREE_STATE_KEY = "dakang_cond_tree_state_v1"
MAX_PRED = 1500
_LOCK = Lock()


def _num(v: Any) -> float | None:
    try:
        if v is None or isinstance(v, bool):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _parse_box(box: str) -> tuple[float, float] | None:
    import re
    m = re.search(r"(\d{3,4})\s*[至~-]\s*(\d{3,4})", str(box or ""))
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    return (min(a, b), max(a, b))


# ---------------------------------------------------------------- 概率预测

def _history_base(preds: list[dict[str, Any]], qkey: str) -> tuple[float, int]:
    done = [p for p in preds if p["qkey"] == qkey and p.get("status") == "settled"]
    n = len(done)
    hit = sum(1 for p in done if p.get("outcome") == 1)
    return (hit + 1) / (n + 2), n


def _breadth(anchors: dict[str, Any]) -> float:
    up, dn = _num(anchors.get("up_count")), _num(anchors.get("down_count"))
    if up is None or dn is None or up + dn <= 0:
        return 0.0
    return (up - dn) / (up + dn)


def _questions(phase: str, anchors: dict[str, Any], stance: dict[str, Any], analog_up_rate: float | None = None) -> list[dict[str, Any]]:
    """确定性出题：qkey、题干、结算规则、特征概率 p_feat。"""
    qs: list[dict[str, Any]] = []
    sh = _num(anchors.get("sh_close")) or _num(anchors.get("sh_int"))
    tv = _num(anchors.get("turnover_yi"))
    line = _num(stance.get("extreme_shrink_yi")) or 13000.0
    box = _parse_box(str(stance.get("box_range") or ""))
    br = _breadth(anchors)
    ov = [_num(o.get("pct")) for o in (anchors.get("overseas") or []) if isinstance(o, dict)]
    ov = [x for x in ov if x is not None]
    ov_avg = sum(ov) / len(ov) if ov else 0.0

    # 计算历史同温层经验胜率（1000+ 交易日基线校准，终结 n_hist=0 盲猜）
    regime_up_rate: float | None = None
    try:
        from .signal_backtest_service import compute_sentiment_backtest_evidence
        temp_hint = _num(anchors.get("sentiment_temp")) or _num(anchors.get("temperature"))
        if temp_hint is None and _num(anchors.get("up_count")) is not None:
            regime_up_rate = None
        else:
            ev = compute_sentiment_backtest_evidence(
                as_of_date=str(anchors.get("date") or datetime.now().strftime("%Y-%m-%d")),
                temperature=temp_hint if temp_hint is not None else (50.0 + br * 35.0),
                turnover_yi=tv,
            )
            if ev.get("available") and (ev.get("sample_days") or 0) >= 30:
                w_rate = (ev.get("sh_1d") or {}).get("win_rate_pct")
                if w_rate is not None:
                    regime_up_rate = float(w_rate) / 100.0
    except Exception:
        regime_up_rate = None

    eff_analog_rate = analog_up_rate
    if eff_analog_rate is not None and regime_up_rate is not None:
        eff_analog_rate = round(0.6 * eff_analog_rate + 0.4 * regime_up_rate, 3)
    elif eff_analog_rate is None and regime_up_rate is not None:
        eff_analog_rate = round(regime_up_rate, 3)

    an_adj = 0.0 if eff_analog_rate is None else _clip((eff_analog_rate - 0.5) * 0.45, -0.10, 0.10)
    an_feat = {} if eff_analog_rate is None else {"analog_up_rate": eff_analog_rate}
    if phase == "morning":
        if sh:
            qs.append({"qkey": "morning.close_up", "text": "今日沪指收盘高于昨收", "target": "same_day",
                       "rule": {"type": "gt", "field": "sh_close", "ref": sh},
                       "p_feat": _clip(0.5 + ov_avg * 0.04 + br * 0.05 + an_adj, 0.3, 0.7),
                       "features": {"overseas_avg_pct": round(ov_avg, 2), "breadth": round(br, 3), **an_feat}})
        if tv:
            gap = (tv - line) / line
            qs.append({"qkey": "morning.vol_below_line", "text": "今日成交不高于极致缩量线", "target": "same_day",
                       "rule": {"type": "le", "field": "turnover_yi", "ref": line},
                       "p_feat": _clip(0.5 - gap * 2.0, 0.03, 0.9),
                       "features": {"prev_turnover_yi": tv, "line": line}})
        if _num(anchors.get("up_count")) is not None:
            qs.append({"qkey": "morning.red_gt_green", "text": "今日红盘家数多于绿盘", "target": "same_day",
                       "rule": {"type": "cmp_gt", "a": "up_count", "b": "down_count"},
                       "p_feat": _clip(0.5 + br * 0.15 + ov_avg * 0.03, 0.2, 0.8),
                       "features": {"breadth": round(br, 3), "overseas_avg_pct": round(ov_avg, 2)}})
    elif phase == "intraday":
        if sh:
            qs.append({"qkey": "intraday.close_above_now", "text": "收盘高于当前点位", "target": "same_day",
                       "rule": {"type": "gt", "field": "sh_close", "ref": sh},
                       "p_feat": _clip(0.5 + br * 0.1, 0.3, 0.7), "features": {"breadth": round(br, 3)}})
        if sh and box:
            d = (sh - box[0]) / sh * 100
            qs.append({"qkey": "intraday.hold_box_low", "text": "收盘不低于箱体下沿", "target": "same_day",
                       "rule": {"type": "ge", "field": "sh_close", "ref": box[0]},
                       "p_feat": _clip(0.5 + d * 0.35, 0.05, 0.95), "features": {"dist_to_low_pct": round(d, 2)}})
    elif phase == "review":
        if sh:
            qs.append({"qkey": "review.next_up", "text": "明日沪指收盘高于今日收盘", "target": "next",
                       "rule": {"type": "gt", "field": "sh_close", "ref": sh},
                       "p_feat": _clip(0.5 + br * 0.08 + an_adj, 0.35, 0.65), "features": {"breadth": round(br, 3), **an_feat}})
        if tv:
            diff = _num(anchors.get("diff_prev_yi")) or 0.0
            qs.append({"qkey": "review.next_vol_up", "text": "明日成交额高于今日", "target": "next",
                       "rule": {"type": "gt", "field": "turnover_yi", "ref": tv},
                       "p_feat": _clip(0.5 - (tv - line) / line * 0.8 + (0.03 if diff < 0 else -0.03), 0.2, 0.8),
                       "features": {"turnover_yi": tv, "line": line}})
        if sh and box:
            d = (sh - box[0]) / sh * 100
            qs.append({"qkey": "review.next_break_low", "text": "明日沪指收盘跌破箱体下沿", "target": "next",
                       "rule": {"type": "lt", "field": "sh_close", "ref": box[0]},
                       "p_feat": _clip(0.5 - d * 0.3, 0.03, 0.9), "features": {"dist_to_low_pct": round(d, 2)}})
    return qs


def _eval_rule(rule: dict[str, Any], anchors: dict[str, Any]) -> int | None:
    t = rule.get("type")
    if t == "cmp_gt":
        a, b = _num(anchors.get(rule["a"])), _num(anchors.get(rule["b"]))
        return None if a is None or b is None else int(a > b)
    v, ref = _num(anchors.get(rule.get("field"))), _num(rule.get("ref"))
    if v is None or ref is None:
        return None
    return int({"gt": v > ref, "ge": v >= ref, "lt": v < ref, "le": v <= ref}.get(t, False))


def _settle(preds: list[dict[str, Any]], date_str: str, anchors: dict[str, Any]) -> int:
    """盘后结算：当日题 + 所有更早日期的「明日」题。超过 7 天未结算的作废。"""
    if anchors.get("is_closed") is False:
        return 0
    n = 0
    for p in preds:
        if p.get("status") != "open":
            continue
        same = p["target"] == "same_day" and p["date"] == date_str
        nxt = p["target"] == "next" and p["date"] < date_str
        if not (same or nxt):
            continue
        out = _eval_rule(p["rule"], anchors)
        if out is None:
            continue
        p["outcome"] = out
        p["settled_on"] = date_str
        p["brier"] = round((p["p"] - out) ** 2, 4)
        p["base_brier"] = round((p["base_p"] - out) ** 2, 4)
        p["status"] = "settled"
        n += 1
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    for p in preds:
        if p.get("status") == "open" and p["date"] < cutoff:
            p["status"] = "void"
    return n


def scorecard(preds: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    preds = preds if preds is not None else (get_setting(PRED_KEY, []) or [])
    done = [p for p in preds if p.get("status") == "settled"]
    n = len(done)
    out: dict[str, Any] = {"settled": n, "open": sum(1 for p in preds if p.get("status") == "open")}
    if not n:
        return {**out, "brier": None, "base_brier": None, "skill": None, "calibration": [], "by_qkey": [], "trusted": False}
    b = sum(p["brier"] for p in done) / n
    bb = sum(p["base_brier"] for p in done) / n
    bins: dict[int, list[dict[str, Any]]] = {}
    for p in done:
        bins.setdefault(min(9, int(p["p"] * 10)), []).append(p)
    calib = [{"bin": f"{k*10}-{k*10+10}%", "n": len(v), "avg_p": round(sum(x["p"] for x in v) / len(v), 3),
              "hit_rate": round(sum(x["outcome"] for x in v) / len(v), 3)} for k, v in sorted(bins.items())]
    by: dict[str, list[dict[str, Any]]] = {}
    for p in done:
        by.setdefault(p["qkey"], []).append(p)
    by_q = []
    for k, v in by.items():
        qb = sum(x["brier"] for x in v) / len(v)
        qbb = sum(x["base_brier"] for x in v) / len(v)
        by_q.append({"qkey": k, "n": len(v), "brier": round(qb, 4), "skill": round(1 - qb / qbb, 3) if qbb else None,
                     "trusted": len(v) >= 20 and qb < qbb})
    return {**out, "brier": round(b, 4), "base_brier": round(bb, 4), "skill": round(1 - b / bb, 3) if bb else None,
            "calibration": calib, "by_qkey": by_q, "trusted": n >= 20 and b < bb}


def _register(preds: list[dict[str, Any]], phase: str, date_str: str, at: str,
              anchors: dict[str, Any], stance: dict[str, Any], analog_up_rate: float | None = None) -> list[dict[str, Any]]:
    mine: list[dict[str, Any]] = []
    scores = {s["qkey"]: s for s in scorecard(preds)["by_qkey"]}
    for q in _questions(phase, anchors, stance, analog_up_rate):
        pid = f"{date_str}|{phase}|{q['qkey']}"
        base, n = _history_base(preds, q["qkey"])
        w = n / (n + 10)
        p = _clip(w * base + (1 - w) * q["p_feat"], 0.05, 0.95)
        sc = scores.get(q["qkey"])
        distrust = bool(sc and sc["n"] >= 20 and sc["skill"] is not None and sc["skill"] < 0)
        if distrust:
            p = _clip(base, 0.05, 0.95)  # 技能分为负：退回历史基线
        old = next((x for x in preds if x["id"] == pid), None)
        if old and old.get("status") != "open":
            mine.append(old)
            continue
        rec = {
            "id": pid, "date": date_str, "phase": phase, "at": at or "", "qkey": q["qkey"], "text": q["text"],
            "target": q["target"], "rule": q["rule"], "p": round(p, 3), "base_p": round(base, 3), "n_hist": n,
            "p_feat": round(q["p_feat"], 3), "features": q["features"], "distrust_ai": distrust,
            "status": "open", "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        if old:
            preds[preds.index(old)] = rec
        else:
            preds.append(rec)
        mine.append(rec)
    return mine


# ---------------------------------------------------------------- 条件树

def default_tree(stance: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": "缩量磨底策略（由立场参数自动生成，可编辑）",
        "auto": True,
        "nodes": [
            {"id": "wait_shrink", "label": "观望：等极致缩量", "action": str(stance.get("current_strategy") or "观望"),
             "all": [{"field": "turnover_yi", "op": ">", "ref": "shrink_line"}]},
            {"id": "probe", "label": "试探：缩量到位且不破位", "action": "分批试探加仓（需你确认）",
             "all": [{"field": "turnover_yi", "op": "<=", "ref": "shrink_line"},
                     {"field": "sh_close", "op": ">=", "ref": "box_low"}]},
            {"id": "stop", "label": "认错：破箱体下沿", "action": "停止加仓，重估箱体",
             "all": [{"field": "sh_close", "op": "<", "ref": "box_low"}]},
            {"id": "month_end", "label": "加仓窗口：临近月底", "action": str(stance.get("add_position_node") or "月底窗口"),
             "all": [{"field": "days_to_month_end", "op": "<=", "ref": 4}]},
        ],
    }


def get_tree(stance: dict[str, Any]) -> dict[str, Any]:
    t = get_setting(TREE_KEY, None)
    return t if isinstance(t, dict) and t.get("nodes") else default_tree(stance)


def save_tree(tree: dict[str, Any]) -> dict[str, Any]:
    nodes = tree.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("条件树至少需要一个节点")
    for nd in nodes:
        if not nd.get("id") or not isinstance(nd.get("all"), list) or not nd["all"]:
            raise ValueError("每个节点需要 id 与非空的 all 条件列表")
        for c in nd["all"]:
            if c.get("op") not in (">", ">=", "<", "<=") or not c.get("field"):
                raise ValueError("条件需要 field 与 op（> >= < <=）")
    tree = {**tree, "auto": False}
    set_setting(TREE_KEY, tree)
    return tree


def _days_to_month_end(date_str: str) -> int:
    d = _date.fromisoformat(date_str)
    nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return (nxt - d).days - 1


def _resolve_ref(ref: Any, stance: dict[str, Any]) -> float | None:
    box = _parse_box(str(stance.get("box_range") or ""))
    named = {
        "shrink_line": _num(stance.get("extreme_shrink_yi")) or 13000.0,
        "box_low": box[0] if box else None,
        "box_high": box[1] if box else None,
    }
    return named.get(ref) if isinstance(ref, str) else _num(ref)


def _cond_progress(c: dict[str, Any], val: float | None, ref: float | None) -> dict[str, Any]:
    if val is None or ref is None:
        return {"ok": False, "gap": None, "text": "数据缺失"}
    op = c["op"]
    ok = {">": val > ref, ">=": val >= ref, "<": val < ref, "<=": val <= ref}[op]
    gap = None if ok else abs(val - ref)
    name = {"sh_close": "沪指收盘", "turnover_yi": "成交额(亿)", "days_to_month_end": "距月底(天)"}.get(c["field"], c["field"])
    return {"ok": ok, "gap": round(gap, 1) if gap is not None else None,
            "text": f"{name}={val:g} {op} {ref:g}" + ("（已满足）" if ok else f"（还差 {gap:g}）")}


def evaluate_tree(date_str: str, anchors: dict[str, Any], stance: dict[str, Any]) -> dict[str, Any]:
    tree = get_tree(stance)
    vals = dict(anchors)
    vals["days_to_month_end"] = _days_to_month_end(date_str)
    out_nodes = []
    for nd in tree["nodes"]:
        conds = [{**c, **_cond_progress(c, _num(vals.get(c["field"])), _resolve_ref(c.get("ref"), stance))} for c in nd["all"]]
        okn = sum(1 for c in conds if c["ok"])
        out_nodes.append({"id": nd["id"], "label": nd.get("label", nd["id"]), "action": nd.get("action", ""),
                          "active": okn == len(conds), "progress": round(okn / len(conds), 2), "conditions": conds})
    active = [n["id"] for n in out_nodes if n["active"]]
    return {"name": tree.get("name"), "auto": tree.get("auto", False), "nodes": out_nodes, "active_ids": active}


def _tree_transition(date_str: str, phase: str, tree_eval: dict[str, Any]) -> list[dict[str, Any]]:
    """分支新激活 -> 追加待确认建议。"""
    prev = set(get_setting(TREE_STATE_KEY, []) or [])
    cur = set(tree_eval["active_ids"])
    new = cur - prev
    set_setting(TREE_STATE_KEY, sorted(cur))
    sugs = []
    for nd in tree_eval["nodes"]:
        if nd["id"] in new and nd["id"] in ("probe", "stop"):
            sugs.append({
                "id": f"sug_tree_{nd['id']}_{int(time.time() * 1000)}",
                "param_key": "current_strategy", "proposed_value": nd["action"],
                "reason": f"【条件树】分支「{nd['label']}」刚被激活，建议确认是否把当前策略改为：{nd['action']}。",
                "source": "cond_tree", "date": date_str, "phase": phase, "status": "pending",
            })
    return sugs


# ---------------------------------------------------------------- 入口

def run_cognition(phase: str, date_str: str, at_hhmm: str, anchors: dict[str, Any],
                  stance: dict[str, Any]) -> dict[str, Any]:
    """每次生成 pack 调用。永不抛错。"""
    try:
        today = datetime.now().strftime("%Y-%m-%d")
        live = date_str >= today
        out: dict[str, Any] = {"live": live, "predictions": [], "settled_now": 0}
        from .view_analog_service import find_analogs
        analog = find_analogs(phase, date_str, anchors) if live else None
        out["analog"] = analog
        with _LOCK:
            preds = get_setting(PRED_KEY, []) or []
            if live:
                if phase == "review":
                    out["settled_now"] = _settle(preds, date_str, anchors)
                out["predictions"] = _register(preds, phase, date_str, at_hhmm, anchors, stance, (analog or {}).get("neighbor_up_rate"))
                set_setting(PRED_KEY, preds[-MAX_PRED:])
            out["scorecard"] = scorecard(preds)
        tree_eval = evaluate_tree(date_str, anchors, stance)
        out["tree"] = tree_eval
        from .unified_memory_service import classify_market_regime
        from .view_debate_service import run_debate, settle_disagreements
        out["debate"] = run_debate(phase, date_str, at_hhmm, anchors, stance, classify_market_regime(anchors, stance), tree_eval)
        if live and phase == "review":
            settle_disagreements(date_str, anchors)
        if live:
            from .stance_evolution_service import _push_suggestions
            _push_suggestions(_tree_transition(date_str, phase, tree_eval))
        return out
    except Exception as exc:  # noqa: BLE001
        log.warning("认知层失败（不影响出稿）: %s", exc)
        return {"live": False, "predictions": [], "error": str(exc)}


def get_cognition_overview() -> dict[str, Any]:
    from .unified_memory_service import get_stance_params
    preds = get_setting(PRED_KEY, []) or []
    stance = get_stance_params()
    return {
        "scorecard": scorecard(preds),
        "open": [p for p in preds if p.get("status") == "open"][-30:],
        "recent_settled": [p for p in preds if p.get("status") == "settled"][-30:][::-1],
        "tree": get_tree(stance),
    }
