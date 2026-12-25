"""观点演进引擎（View Evolution Ledger）。

解决：早报 / 盘中 / 盘后的观点全靠人工写入、永远不随时间变化，AI 既不学习也无产出。

机制（全部确定性，零 LLM 成本，数字 100% 可回溯到事实锚点）：
1. **观点账本**：每次生成某时段的稿件，都把「当时的事实快照 + 当时做出的可验证判断（claims）」落账。
2. **回看验证**：后一个时段生成时，自动取前一个不同时段的判断，用最新事实判定 验证 / 证伪，写入账本。
3. **演进句**：把「前判回看 + 与上一时段的变化」凝成一句话插入对客稿，没有变化时明确写「立场沿用」及原因，而不是沉默。
4. **立场建议**：判断被证伪（破箱体、触极致缩量线等）时，向「待你确认的参数建议」队列追加建议（source=ai_evolution）。
   AI 只提建议，不直接改你的立场参数。
5. **成绩单**：按日 / 按判断类型汇总命中率，让进步可见。

账本按 (date, phase, at) upsert，重复重建幂等。
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from threading import Lock
from typing import Any

from ..db import get_setting, set_setting

log = logging.getLogger(__name__)

LEDGER_KEY = "dakang_view_ledger_v1"
MAX_ENTRIES = 400
_LOCK = Lock()

PHASE_RANK = {"morning": 0, "intraday": 1, "review": 2}
PHASE_LABEL = {"morning": "早报", "intraday": "盘中", "review": "盘后"}
KIND_LABEL = {
    "volume_converge": "量能收敛",
    "box_hold": "箱体守位",
    "regime_persist": "行情延续",
}

_SNAP_KEYS = (
    "sh_close", "sh_int", "sh_pct", "turnover_yi", "up_count", "down_count",
    "diff_prev_yi", "limit_up", "limit_down", "is_closed",
)


def _num(v: Any) -> float | None:
    try:
        if v is None or isinstance(v, bool):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _order_key(date_str: str, phase: str, at: str) -> str:
    return f"{date_str}|{PHASE_RANK.get(phase, 1)}|{at or '00:00'}"


def _group_key(e: dict[str, Any]) -> tuple[str, str]:
    return (e.get("date", ""), e.get("phase", ""))


def _load() -> list[dict[str, Any]]:
    rows = get_setting(LEDGER_KEY, []) or []
    return [r for r in rows if isinstance(r, dict) and r.get("order")]


def _parse_box(box: str) -> tuple[float, float] | None:
    m = re.search(r"(\d{3,4})\s*[至~-]\s*(\d{3,4})", str(box or ""))
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    return (min(a, b), max(a, b))


def _make_claims(phase: str, anchors: dict[str, Any], stance: dict[str, Any], regime: dict[str, Any]) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    tv = _num(anchors.get("turnover_yi"))
    line = _num(stance.get("extreme_shrink_yi")) or 13000.0
    label = str(stance.get("extreme_shrink_label") or "极致缩量线")
    if tv and tv > line:
        claims.append({
            "id": "volume_converge", "kind": "volume_converge",
            "text": f"成交继续向{label}收敛", "base": tv,
        })
    box = _parse_box(str(stance.get("box_range") or ""))
    sh = _num(anchors.get("sh_close")) or _num(anchors.get("sh_int"))
    if box and sh:
        claims.append({
            "id": "box_hold", "kind": "box_hold",
            "text": f"沪指守在{box[0]:.0f}至{box[1]:.0f}箱体内", "low": box[0], "high": box[1],
        })
    if regime.get("label"):
        claims.append({
            "id": "regime_persist", "kind": "regime_persist",
            "text": f"行情延续{regime['label']}", "regime_key": regime.get("regime_key"),
        })
    return claims


def _judge(claim: dict[str, Any], succ_phase: str, succ_anchors: dict[str, Any],
           succ_regime: dict[str, Any], stance: dict[str, Any]) -> dict[str, Any] | None:
    """用后一时段的事实判定前一时段的判断。早报的事实就是前一日收盘，没有新信息，跳过。"""
    if succ_phase == "morning":
        return None
    kind = claim.get("kind")
    if kind == "volume_converge":
        tv = _num(succ_anchors.get("turnover_yi"))
        base = _num(claim.get("base"))
        line = _num(stance.get("extreme_shrink_yi")) or 13000.0
        if not tv or not base:
            return None
        if tv <= line:
            return {"verdict": "verified", "evidence": f"成交{tv/10000:.2f}万亿已触及{line/10000:g}万亿线"}
        if tv < base:
            return {"verdict": "verified", "evidence": f"成交由{base/10000:.2f}万亿降至{tv/10000:.2f}万亿"}
        return {"verdict": "falsified", "evidence": f"成交由{base/10000:.2f}万亿升至{tv/10000:.2f}万亿，缩量未延续"}
    if kind == "box_hold":
        sh = _num(succ_anchors.get("sh_close")) or _num(succ_anchors.get("sh_int"))
        low, high = _num(claim.get("low")), _num(claim.get("high"))
        if not sh or low is None or high is None:
            return None
        if sh < low:
            return {"verdict": "falsified", "evidence": f"沪指{sh:.0f}点跌破箱体下沿{low:.0f}", "break": "down", "sh": sh}
        if sh > high:
            return {"verdict": "falsified", "evidence": f"沪指{sh:.0f}点突破箱体上沿{high:.0f}", "break": "up", "sh": sh}
        return {"verdict": "verified", "evidence": f"沪指{sh:.0f}点仍在箱体内"}
    if kind == "regime_persist":
        if not succ_regime.get("regime_key"):
            return None
        if succ_regime["regime_key"] == claim.get("regime_key"):
            return {"verdict": "verified", "evidence": f"行情仍为{succ_regime.get('label')}"}
        return {"verdict": "falsified", "evidence": f"行情已切换为{succ_regime.get('label')}"}
    return None


def _delta_clause(prev: dict[str, Any], cur_phase: str, anchors: dict[str, Any], skip_volume: bool = False) -> str:
    """相对上一时段的变化。早报没有新行情，不比较。"""
    if cur_phase == "morning":
        return ""
    parts: list[str] = []
    p_snap = prev.get("anchors") or {}
    tv, ptv = _num(anchors.get("turnover_yi")), _num(p_snap.get("turnover_yi"))
    if not skip_volume and tv and ptv and abs(tv - ptv) >= 300:
        parts.append(f"成交{'放大' if tv > ptv else '收缩'}{abs(tv - ptv):.0f}亿")
    up, dn = anchors.get("up_count"), anchors.get("down_count")
    pu, pd_ = p_snap.get("up_count"), p_snap.get("down_count")
    if None not in (up, dn, pu, pd_) and ((up - dn) * (pu - pd_) < 0):
        parts.append(f"涨跌家数由{pu}/{pd_}转为{up}/{dn}")
    return "，".join(parts)


def _suggestions_from_verdicts(verdicts: list[dict[str, Any]], stance: dict[str, Any],
                               anchors: dict[str, Any], date_str: str, phase: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for v in verdicts:
        if v.get("verdict") != "falsified" or v.get("kind") != "box_hold" or not v.get("break"):
            continue
        box = _parse_box(str(stance.get("box_range") or ""))
        sh = _num(v.get("sh"))
        if not box or not sh:
            continue
        if v["break"] == "down":
            new_box = f"{int(sh // 50 * 50)}至{int(box[0])}"
            why = f"沪指跌破箱体下沿{box[0]:.0f}，原下沿转压力位；建议箱体下移为{new_box}。"
        else:
            new_box = f"{int(box[1])}至{int(-(-sh // 50) * 50)}"
            why = f"沪指突破箱体上沿{box[1]:.0f}，原上沿转支撑位；建议箱体上移为{new_box}。"
        out.append({
            "id": f"sug_evo_box_{int(time.time() * 1000)}",
            "param_key": "box_range", "proposed_value": new_box,
            "reason": f"【AI演进建议】{why}（来自{PHASE_LABEL.get(phase, phase)}回看，由你确认后才生效）",
            "source": "ai_evolution", "date": date_str, "phase": phase, "status": "pending",
        })
    tv = _num(anchors.get("turnover_yi"))
    line = _num(stance.get("extreme_shrink_yi")) or 13000.0
    if tv and tv <= line and phase != "morning":
        out.append({
            "id": f"sug_evo_strat_{int(time.time() * 1000)}",
            "param_key": "current_strategy", "proposed_value": "极致缩量线已触及，诱空可分批试探，不追涨",
            "reason": f"【AI演进建议】成交{tv/10000:.2f}万亿已触及你设定的{line/10000:g}万亿线，建议确认是否把策略从观望切到分批试探。",
            "source": "ai_evolution", "date": date_str, "phase": phase, "status": "pending",
        })
    return out


def _push_suggestions(sugs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not sugs:
        return []
    from .unified_memory_service import PENDING_SUGGESTIONS_KEY
    rows = get_setting(PENDING_SUGGESTIONS_KEY, []) or []
    seen = {(r.get("param_key"), str(r.get("proposed_value"))) for r in rows if r.get("status") in ("pending", "accepted")}
    added = []
    for s in sugs:
        sig = (s["param_key"], str(s["proposed_value"]))
        if sig in seen:
            continue
        rows.insert(0, s)
        seen.add(sig)
        added.append(s)
    if added:
        set_setting(PENDING_SUGGESTIONS_KEY, rows[:20])
    return added


def scorecard(entries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    entries = entries if entries is not None else _load()
    total = hit = 0
    by_kind: dict[str, dict[str, int]] = {}
    by_day: dict[str, dict[str, int]] = {}
    for e in entries:
        for v in e.get("verdicts") or []:
            if v.get("verdict") not in ("verified", "falsified"):
                continue
            total += 1
            ok = v["verdict"] == "verified"
            hit += ok
            k = by_kind.setdefault(v.get("kind", "?"), {"total": 0, "hit": 0})
            k["total"] += 1
            k["hit"] += ok
            d = by_day.setdefault(e.get("date", ""), {"total": 0, "hit": 0})
            d["total"] += 1
            d["hit"] += ok
    return {
        "total": total, "hit": hit,
        "hit_rate": round(hit / total, 3) if total else None,
        "by_kind": [{"kind": k, "label": KIND_LABEL.get(k, k), **v, "hit_rate": round(v["hit"] / v["total"], 3)} for k, v in by_kind.items()],
        "by_day": [{"date": d, **v} for d, v in sorted(by_day.items())[-14:]],
    }


def evolve(phase: str, date_str: str, at_hhmm: str, anchors: dict[str, Any],
           stance: dict[str, Any], regime: dict[str, Any]) -> dict[str, Any]:
    """生成本时段的演进结果并落账。永不抛错，失败返回空演进。"""
    try:
        return _evolve(phase, date_str, at_hhmm, anchors, stance, regime)
    except Exception as exc:  # noqa: BLE001
        log.warning("观点演进失败（不影响出稿）: %s", exc)
        return {"sentence": "", "status": "error", "verdicts": [], "prev_facts_text": ""}


def _evolve(phase, date_str, at_hhmm, anchors, stance, regime) -> dict[str, Any]:
    order = _order_key(date_str, phase, at_hhmm)
    snap = {k: anchors.get(k) for k in _SNAP_KEYS if anchors.get(k) is not None}
    claims = _make_claims(phase, anchors, stance, regime)

    with _LOCK:
        entries = _load()
        prevs = [e for e in entries if e["order"] < order and _group_key(e) != (date_str, phase)]
        prev = max(prevs, key=lambda e: e["order"]) if prevs else None

        verdicts: list[dict[str, Any]] = []
        if prev:
            for c in prev.get("claims") or []:
                j = _judge(c, phase, anchors, regime, stance)
                if j:
                    verdicts.append({
                        "kind": c["kind"], "claim": c["text"], "from": f"{prev['date']} {PHASE_LABEL.get(prev['phase'], prev['phase'])}",
                        **j,
                    })

        entry = {
            "order": order, "date": date_str, "phase": phase, "at": at_hhmm or "",
            "regime_key": regime.get("regime_key"), "regime_label": regime.get("label"),
            "anchors": snap, "claims": claims, "verdicts": verdicts,
            "stance_updated_at": stance.get("updated_at"),
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        entries = [e for e in entries if e["order"] != order]
        entries.append(entry)
        entries.sort(key=lambda e: e["order"])
        set_setting(LEDGER_KEY, entries[-MAX_ENTRIES:])

    if not prev:
        return {"sentence": "", "status": "baseline", "verdicts": [], "claims": claims,
                "note": "账本首条记录，已建立基线，下一时段起开始回看验证。", "prev_facts_text": ""}

    sentence = ""
    note = ""
    prev_label = PHASE_LABEL.get(prev["phase"], prev["phase"])
    prev_snap = prev.get("anchors") or {}
    prev_facts_text = " ".join(f"{v}" for v in prev_snap.values())

    falsified = [v for v in verdicts if v["verdict"] == "falsified"]
    verified = [v for v in verdicts if v["verdict"] == "verified"]
    delta = _delta_clause(prev, phase, anchors, skip_volume=any(v["kind"] == "volume_converge" for v in verdicts))
    prev_facts_text += " " + delta

    if phase == "morning":
        # 早报没有新行情，回看昨日全天判断的成绩
        day_entries = [e for e in entries if e.get("date") == prev["date"]]
        sc = scorecard(day_entries)
        if sc["total"]:
            miss = sc["total"] - sc["hit"]
            sentence = f"昨日回看：{sc['total']}条判断兑现{sc['hit']}条" + (f"，{miss}条未兑现，今天重点复核。" if miss else "，立场无需调整。")
            prev_facts_text += f" {sc['total']} {sc['hit']} {miss}"
        else:
            note = "昨日无可回看的判断（缺少前序时段）。"
    elif falsified:
        v = falsified[0]
        sentence = f"{prev_label}判断“{v['claim']}”未兑现（{v['evidence']}），立场需要重估。"
    elif verified:
        v = verified[0]
        sentence = f"{prev_label}判断“{v['claim']}”获验证（{v['evidence']}）" + (f"，{delta}。" if delta else "，立场沿用。")
    elif delta:
        sentence = f"较{prev_label}，{delta}。"
    else:
        note = f"较{prev_label}无显著变化，立场沿用。"

    added = _push_suggestions(_suggestions_from_verdicts(verdicts, stance, anchors, date_str, phase))
    return {
        "sentence": sentence, "status": "evolved" if sentence else "unchanged",
        "note": note, "compared_with": {"date": prev["date"], "phase": prev["phase"], "label": prev_label},
        "verdicts": verdicts, "claims": claims, "new_suggestions": added,
        "prev_facts_text": prev_facts_text,
    }


def get_evolution_overview(limit: int = 30) -> dict[str, Any]:
    entries = _load()
    return {
        "scorecard": scorecard(entries),
        "timeline": [
            {k: e.get(k) for k in ("date", "phase", "at", "regime_label", "claims", "verdicts", "ts")}
            for e in entries[-limit:][::-1]
        ],
        "open_claims": (entries[-1].get("claims") or []) if entries else [],
    }
