"""确定性数值与股票代码白盒验真护栏（Zero-Hallucination Guard）。

用于在 AI 生成对客文本后、返回/落库前做 <5ms 的数字与代码交叉核验：
- 提取输入 facts JSON 中的全部数值（自动兼容 亿元 <-> 万亿元 换算与常见四舍五入）与 6 位 A 股代码；
- 扫描生成文本中的百分比、指数点位/成交额/温度/家数及 6 位代码；
- 标记出未在 facts 中出现过的可疑数字或代码，防止大模型幻觉误导客户。
"""
from __future__ import annotations

import re
from typing import Any

_STOCK_CODE_RE = re.compile(r"(?<!\d)((?:00|30|60|68|83|87|43|92)\d{4})(?!\d)")
_PCT_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*%")
_UNIT_NUM_RE = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(万亿元|万亿|亿元|亿|点|℃|连板|板|倍)")


def _collect_facts_numbers_and_codes(obj: Any, nums: set[float], codes: set[str]) -> None:
    if obj is None or isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        v = float(obj)
        nums.add(v)
        nums.add(abs(v))
        if abs(v) >= 1000:
            nums.add(v / 10000.0)
        return
    if isinstance(obj, str):
        for m in _STOCK_CODE_RE.findall(obj):
            codes.add(m)
        for raw_n in re.findall(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?", obj):
            try:
                v = float(raw_n.replace(",", ""))
                nums.add(v)
                nums.add(abs(v))
                if abs(v) >= 1000:
                    nums.add(v / 10000.0)
            except ValueError:
                pass
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _collect_facts_numbers_and_codes(v, nums, codes)
        return
    if isinstance(obj, (list, tuple, set)):
        for it in obj:
            _collect_facts_numbers_and_codes(it, nums, codes)


def _is_number_grounded(val: float, allowed: set[float], tolerance_pct: float) -> bool:
    for ref in allowed:
        tol = max(0.15, abs(ref) * tolerance_pct)
        if abs(val - ref) <= tol or abs(abs(val) - abs(ref)) <= tol:
            return True
    return False


def verify_numeric_grounding(
    draft_text: str,
    facts_payload: Any,
    *,
    tolerance_pct: float = 0.05,
) -> dict[str, Any]:
    """核验 AI 生成文本中的关键数字与股票代码是否均有 facts 依据。"""
    text = str(draft_text or "").strip()
    if not text:
        return {"passed": True, "ungrounded_numbers": [], "ungrounded_codes": [], "checked_count": 0}

    allowed_nums: set[float] = set()
    allowed_codes: set[str] = set()
    _collect_facts_numbers_and_codes(facts_payload, allowed_nums, allowed_codes)
    allowed_nums.update({50.0, 300.0, 500.0, 1000.0, 2000.0})

    ungrounded_numbers: list[str] = []
    ungrounded_codes: list[str] = []
    checked = 0

    for m in _STOCK_CODE_RE.finditer(text):
        code = m.group(1)
        checked += 1
        if code not in allowed_codes and code not in ungrounded_codes:
            ungrounded_codes.append(code)

    for m in _PCT_RE.finditer(text):
        raw_s = m.group(0)
        try:
            val = float(m.group(1))
        except ValueError:
            continue
        checked += 1
        if not _is_number_grounded(val, allowed_nums, tolerance_pct) and raw_s not in ungrounded_numbers:
            ungrounded_numbers.append(raw_s)

    for m in _UNIT_NUM_RE.finditer(text):
        raw_s = m.group(0)
        try:
            val = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        checked += 1
        if not _is_number_grounded(val, allowed_nums, tolerance_pct) and raw_s not in ungrounded_numbers:
            ungrounded_numbers.append(raw_s)

    return {
        "passed": len(ungrounded_numbers) == 0 and len(ungrounded_codes) == 0,
        "ungrounded_numbers": ungrounded_numbers[:8],
        "ungrounded_codes": ungrounded_codes[:8],
        "checked_count": checked,
    }
