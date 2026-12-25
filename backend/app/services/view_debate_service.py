"""观点演进 2.0 · P2：红蓝对抗 + 分歧账本。仅内部使用，不进对客稿。

红蓝对抗：
  1. 确定性规则先从事实锚点中抽取「支持 / 反对当前立场」的证据（数字全部来自锚点）。
  2. 有大模型时用 1 次调用把证据写成更尖锐的蓝方论点、红方反证与认错条件；
     每条产出必须通过数字回溯与去 AI 腔审计，不通过的回退为确定性文案。
  3. 分歧度 = 反方证据权重占比（0-100）；置信度 = 100 - 分歧度，并给出相对上一次的变化。
  4. 结果按 (日期, 时段[, 小时]) 缓存，重复重建不会重复调用模型。

分歧账本：
  记录「你采纳 / 驳回 AI 建议」「你改了立场」的事件，并在后续盘后用实际走势结算谁对了，
  按行情 Regime 汇总，让 AI 学到在哪类行情该听你的。
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime
from threading import Lock
from typing import Any

from ..db import get_setting, set_setting

log = logging.getLogger(__name__)

DEBATE_KEY = "dakang_debate_cache_v1"
DISAGREE_KEY = "dakang_disagreements_v1"
_LOCK = Lock()


def _num(v: Any) -> float | None:
    try:
        if v is None or isinstance(v, bool):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 证据抽取（确定性）

def extract_evidence(anchors: dict[str, Any], stance: dict[str, Any], regime: dict[str, Any]) -> list[dict[str, Any]]:
    """返回 [{side: blue|red, w: 权重, text}]。blue=支持「延续当前行情判断」，red=反对。"""
    ev: list[dict[str, Any]] = []
    line = _num(stance.get("extreme_shrink_yi")) or 13000.0
    lab = str(stance.get("extreme_shrink_label") or "极致缩量线")
    tv = _num(anchors.get("turnover_yi"))
    diff = _num(anchors.get("diff_prev_yi"))
    pct = _num(anchors.get("sh_pct"))
    up, dn = _num(anchors.get("up_count")), _num(anchors.get("down_count"))
    cy = _num(anchors.get("cy_pct"))
    ov = [(o.get("name"), _num(o.get("pct"))) for o in (anchors.get("overseas") or []) if isinstance(o, dict)]
    ov = [(n, p) for n, p in ov if n and p is not None]

    if tv:
        if tv <= line * 1.18:
            ev.append({"side": "blue", "w": 2, "text": f"成交{tv/10000:.2f}万亿，距{lab}不远，缩量格局未变"})
        elif tv >= line * 1.3:
            ev.append({"side": "red", "w": 2, "text": f"成交{tv/10000:.2f}万亿，明显高于{lab}，缩量判断缺乏支撑"})
    if diff is not None and abs(diff) >= 800:
        ev.append({"side": "red" if diff > 0 else "blue", "w": 2,
                   "text": f"成交较前日{'放大' if diff > 0 else '收缩'}{abs(diff):.0f}亿"})
    if pct is not None:
        if abs(pct) <= 0.5:
            ev.append({"side": "blue", "w": 1, "text": f"沪指仅{pct:+.2f}%，指数窄幅波动"})
        elif abs(pct) >= 1.0:
            ev.append({"side": "red", "w": 2, "text": f"沪指{pct:+.2f}%，波动已超出窄幅区间"})
    if up is not None and dn is not None and up + dn > 0:
        if up >= 3400 or dn >= 3400:
            ev.append({"side": "red", "w": 2, "text": f"{int(up)}家上涨、{int(dn)}家下跌，市场广度极端"})
        elif pct is not None and abs(pct) <= 0.5 and dn >= up * 1.6:
            ev.append({"side": "red", "w": 1, "text": f"指数{pct:+.2f}%但{int(dn)}家下跌，体感弱于指数"})
        else:
            ev.append({"side": "blue", "w": 1, "text": f"{int(up)}家上涨、{int(dn)}家下跌，多空力量接近"})
    if cy is not None and pct is not None and abs(cy - pct) >= 1.1:
        ev.append({"side": "red", "w": 1, "text": f"创业板{cy:+.2f}%与沪指{pct:+.2f}%剪刀差扩大，风格可能切换"})
    for name, p in ov[:3]:
        if abs(p) >= 1.5:
            ev.append({"side": "red", "w": 1, "text": f"外盘{name}{p:+.2f}%，外部扰动加大"})
            break
    if not any(e["side"] == "red" for e in ev):
        ev.append({"side": "red", "w": 1, "text": "当前事实未出现反向信号，需防范一致预期下的突发变盘"})
    if not any(e["side"] == "blue" for e in ev):
        ev.append({"side": "blue", "w": 1, "text": f"行情仍归类为{regime.get('label', '当前行情')}"})
    return ev


def break_condition(tree_eval: dict[str, Any] | None, stance: dict[str, Any]) -> str:
    """认错条件：取条件树里“认错”节点的条件，没有则取箱体下沿。"""
    nodes = (tree_eval or {}).get("nodes") or []
    stop = next((n for n in nodes if n["id"] == "stop"), None)
    if stop:
        return "；".join(c["text"].split("（")[0] for c in stop["conditions"])
    box = str(stance.get("box_range") or "")
    return f"沪指收盘跌破箱体{box}下沿" if box else "出现与当前立场相反的放量走势"


# ---------------------------------------------------------------- LLM 润色

def _polish_with_llm(evidence: list[dict[str, Any]], stance: dict[str, Any], regime: dict[str, Any],
                     anchors: dict[str, Any], fallback_break: str) -> dict[str, Any] | None:
    from . import llm
    from .anti_ai_slop import audit_anti_ai_slop
    from .snapshot_precompute_service import verify_numbers_traceable
    if not llm.available("dakang_0"):
        return None
    ev_lines = "\n".join(f"[{e['side']}] {e['text']}" for e in evidence)
    sys_prompt = (
        "你是投研内部的红蓝对抗官，只服务内部复盘。\n"
        "蓝方：为「延续当前行情判断」写最有力的 1-2 条论点；红方：写最有力的 1-2 条反证；再写 1 条认错条件。\n"
        "铁律：只能使用给定证据里的事实和数字，严禁编造任何数字；每条不超过 40 字；\n"
        "不得出现“需关注风险”“值得注意”这类空话，必须带具体数字或条件。\n"
        '只输出 JSON：{"blue":["..."],"red":["..."],"break":"..."}'
    )
    user_prompt = (
        f"当前行情：{regime.get('label')}；当前策略：{stance.get('current_strategy')}；"
        f"箱体：{stance.get('box_range')}；缩量线：{stance.get('extreme_shrink_label')}\n证据：\n{ev_lines}\n"
        f"认错条件参考：{fallback_break}"
    )
    try:
        data, _ = llm.chat_json(
            [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
            scene="dakang_0", max_tokens=500, temperature=0.3,
        )
    except Exception as exc:  # noqa: BLE001
        log.debug("红蓝对抗 LLM 失败，回退确定性: %s", exc)
        return None
    if not isinstance(data, dict):
        return None
    extra = [e["text"] for e in evidence] + [fallback_break] + [
        str(stance.get(k) or "") for k in ("extreme_shrink_label", "box_range", "defense_line", "current_strategy")
    ]

    def _clean(items: Any, n: int) -> list[str]:
        out = []
        for s in (items or [])[:n] if isinstance(items, list) else []:
            s = str(s).strip()
            if s and verify_numbers_traceable(s, anchors, extra_texts=extra)["passed"] and audit_anti_ai_slop(s)["passed"]:
                out.append(s)
        return out

    blue, red = _clean(data.get("blue"), 2), _clean(data.get("red"), 2)
    brk = str(data.get("break") or "").strip()
    if brk and not (verify_numbers_traceable(brk, anchors, extra_texts=extra)["passed"] and audit_anti_ai_slop(brk)["passed"]):
        brk = ""
    return {"blue": blue, "red": red, "break": brk}


# ---------------------------------------------------------------- 入口

def run_debate(phase: str, date_str: str, at_hhmm: str, anchors: dict[str, Any], stance: dict[str, Any],
               regime: dict[str, Any], tree_eval: dict[str, Any] | None) -> dict[str, Any]:
    try:
        return _run_debate(phase, date_str, at_hhmm, anchors, stance, regime, tree_eval)
    except Exception as exc:  # noqa: BLE001
        log.warning("红蓝对抗失败（不影响出稿）: %s", exc)
        return {"error": str(exc)}


def _run_debate(phase, date_str, at_hhmm, anchors, stance, regime, tree_eval) -> dict[str, Any]:
    ev = extract_evidence(anchors, stance, regime)
    brk = break_condition(tree_eval, stance)
    red_w = sum(e["w"] for e in ev if e["side"] == "red")
    blue_w = sum(e["w"] for e in ev if e["side"] == "blue")
    divergence = round(100 * red_w / max(1, red_w + blue_w))
    confidence = 100 - divergence

    today = datetime.now().strftime("%Y-%m-%d")
    live = date_str >= today
    digest = hashlib.md5(json.dumps([e["text"] for e in ev], ensure_ascii=False).encode()).hexdigest()[:8]
    bucket = (at_hhmm or "")[:2] if phase == "intraday" else digest
    ckey = f"{date_str}|{phase}|{bucket}"

    with _LOCK:
        cache = get_setting(DEBATE_KEY, {}) or {}
        hit = cache.get(ckey)
    if hit:
        polished = hit.get("polished")
        prev_conf = hit.get("prev_confidence")
    else:
        polished = _polish_with_llm(ev, stance, regime, anchors, brk) if live else None
        prev_conf = None
        with _LOCK:
            cache = get_setting(DEBATE_KEY, {}) or {}
            # 上一次置信度：缓存里 (date, phase) 排序最近的一条
            prior = sorted((k for k in cache if k < ckey), reverse=True)
            if prior:
                prev_conf = cache[prior[0]].get("confidence")
            if live:
                cache[ckey] = {"polished": polished, "confidence": confidence, "prev_confidence": prev_conf,
                               "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
                for k in sorted(cache)[:-60]:
                    cache.pop(k, None)
                set_setting(DEBATE_KEY, cache)

    blue_txt = [e["text"] for e in ev if e["side"] == "blue"][:2]
    red_txt = [e["text"] for e in ev if e["side"] == "red"][:2]
    use_llm = bool(polished and polished.get("blue") and polished.get("red"))
    return {
        "mode": "llm" if use_llm else "rules",
        "stance": str(stance.get("current_strategy") or ""),
        "blue": polished["blue"] if use_llm else blue_txt,
        "red": polished["red"] if use_llm else red_txt,
        "break_condition": (polished.get("break") if use_llm and polished.get("break") else brk),
        "evidence": ev,
        "divergence": divergence,
        "confidence": confidence,
        "confidence_delta": None if prev_conf is None else confidence - prev_conf,
    }


# ---------------------------------------------------------------- 分歧账本

def _latest_regime_key() -> str:
    try:
        from .stance_evolution_service import _load
        rows = _load()
        return str(rows[-1].get("regime_key") or "") if rows else ""
    except Exception:  # noqa: BLE001
        return ""


def _latest_close() -> float | None:
    try:
        from .stance_evolution_service import _load
        for e in reversed(_load()):
            c = _num((e.get("anchors") or {}).get("sh_close"))
            if c:
                return c
    except Exception:  # noqa: BLE001
        pass
    return None


_EXPECT = {  # AI 建议被采纳后隐含的方向
    ("current_strategy", "cond_tree"): None,
}


def _ai_expect(suggestion: dict[str, Any]) -> str | None:
    key, src, val = suggestion.get("param_key"), suggestion.get("source"), str(suggestion.get("proposed_value", ""))
    rid = str(suggestion.get("id", ""))
    if src == "cond_tree":
        return "down" if "stop" in rid else "up"
    if src == "ai_evolution":
        if key == "box_range":
            return "down" if "跌破" in str(suggestion.get("reason", "")) else "up"
        if key == "current_strategy":
            return "up"
    return None


def record_suggestion_decision(suggestion: dict[str, Any], accepted: bool) -> None:
    """你采纳 / 驳回 AI 来源的建议。其他来源（你自己改稿提炼的建议）不计入。"""
    try:
        if suggestion.get("source") not in ("ai_evolution", "cond_tree"):
            return
        ev = {
            "id": f"dg_{int(time.time() * 1000)}", "date": datetime.now().strftime("%Y-%m-%d"),
            "kind": "accept_ai" if accepted else "reject_ai", "param_key": suggestion.get("param_key"),
            "reason": str(suggestion.get("reason", ""))[:80], "ai_expect": _ai_expect(suggestion),
            "ref_close": _latest_close(), "regime_key": _latest_regime_key(),
            "status": "open" if _ai_expect(suggestion) else "no_rule", "winner": None,
        }
        with _LOCK:
            rows = get_setting(DISAGREE_KEY, []) or []
            rows.insert(0, ev)
            set_setting(DISAGREE_KEY, rows[:300])
    except Exception as exc:  # noqa: BLE001
        log.debug("分歧账本写入失败: %s", exc)


def record_stance_edit(date_str: str, phase: str, regime_key: str, n_suggestions: int) -> None:
    """你改了立场（改稿提炼出新的立场建议）。只计数，没有可机器结算的对错。"""
    if n_suggestions <= 0:
        return
    try:
        ev = {"id": f"dg_{int(time.time() * 1000)}", "date": date_str, "kind": "edit_stance", "phase": phase,
              "reason": f"改稿触发 {n_suggestions} 条立场变化", "regime_key": regime_key,
              "status": "no_rule", "winner": None}
        with _LOCK:
            rows = get_setting(DISAGREE_KEY, []) or []
            rows.insert(0, ev)
            set_setting(DISAGREE_KEY, rows[:300])
    except Exception as exc:  # noqa: BLE001
        log.debug("分歧账本写入失败: %s", exc)


def settle_disagreements(date_str: str, anchors: dict[str, Any]) -> int:
    """盘后：用实际收盘方向结算 AI 预期 vs 你的选择。驳回时，谁的方向对谁赢；采纳时记 agree。"""
    close = _num(anchors.get("sh_close"))
    if close is None or anchors.get("is_closed") is False:
        return 0
    n = 0
    with _LOCK:
        rows = get_setting(DISAGREE_KEY, []) or []
        for r in rows:
            if r.get("status") != "open" or r.get("date", "") >= date_str or not r.get("ref_close"):
                continue
            real = "up" if close > r["ref_close"] else "down"
            ai_right = real == r["ai_expect"]
            r["realized"] = real
            r["settled_on"] = date_str
            r["ai_right"] = ai_right
            r["winner"] = ("agree_right" if ai_right else "agree_wrong") if r["kind"] == "accept_ai" else ("ai" if ai_right else "user")
            r["status"] = "settled"
            n += 1
        if n:
            set_setting(DISAGREE_KEY, rows)
    return n


def disagreement_summary() -> dict[str, Any]:
    rows = get_setting(DISAGREE_KEY, []) or []
    by: dict[str, dict[str, int]] = {}
    for r in rows:
        if r.get("status") != "settled" or r.get("kind") != "reject_ai":
            continue
        b = by.setdefault(r.get("regime_key") or "unknown", {"n": 0, "user": 0, "ai": 0})
        b["n"] += 1
        b[r["winner"]] += 1
    table = []
    for k, b in by.items():
        if b["n"] >= 5 and b["ai"] > b["user"]:
            advice = "AI 在此类行情更准，驳回前建议复核"
        elif b["n"] >= 5 and b["user"] > b["ai"]:
            advice = "你在此类行情判断更准，AI 将降权"
        else:
            advice = "样本不足（<5），仅展示"
        table.append({"regime_key": k, **b, "advice": advice})
    return {
        "total": len(rows),
        "open": sum(1 for r in rows if r.get("status") == "open"),
        "by_regime": table,
        "recent": rows[:20],
    }
