"""JSON 安全清洗与容错提取工具：
- clean_json: 消除 pandas/numpy 的 NaN、Inf 与非原生标量导致的序列化报错。
- extract_json_safely: 使用 JSONDecoder.raw_decode 安全提取模型输出中的首个完整 JSON，
  彻底避免模型附带前后解释文字导致的 `Extra data: line X column Y` 解析崩溃。
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd


def clean_json(obj: Any) -> Any:
    # Native scalars dominate daily series. Keep numpy subclasses on the conversion path.
    t = type(obj)
    if obj is None or t is str or t is int or t is bool:
        return obj
    if t is float:
        return obj if math.isfinite(obj) else None
    if t is list:
        return [clean_json(x) for x in obj]
    if t is dict:
        return {str(k): clean_json(v) for k, v in obj.items()}
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        val = float(obj)
        if math.isnan(val) or math.isinf(val):
            return None
        return val
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return {str(k): clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [clean_json(x) for x in obj]
    try:
        if pd.isna(obj):
            return None
    except Exception:
        pass
    return str(obj)


def safe_round(val: Any, digits: int = 2) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, digits)
    except (TypeError, ValueError):
        return None


def _repair_truncated_json(raw: str) -> Any:
    """对因 finish_reason=length 截断的残缺 JSON 尝试零成本闭合修复，仅在标准解析失败后兜底调用。"""
    s = raw.strip()
    if not s:
        return None
    m = re.search(r"[\{\[]", s)
    if not m:
        return None
    s = s[m.start():].rstrip()

    # 追踪字符串状态与括号栈
    stack: list[str] = []
    in_str = False
    escaped = False
    for ch in s:
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch in "{[":
                stack.append("}" if ch == "{" else "]")
            elif ch in "}]":
                if stack and stack[-1] == ch:
                    stack.pop()

    if not stack and not in_str:
        return None

    candidate = s
    if in_str:
        if escaped:
            candidate = candidate[:-1]
        candidate += '"'

    # 剥离尾部悬挂的逗号、冒号或未赋值的孤立键名（如 `,"key":` 或 `,"key"`）
    for _ in range(4):
        trimmed = re.sub(r",\s*$", "", candidate)
        trimmed = re.sub(r",\s*\"[^\"]*\"\s*:\s*$", "", trimmed)
        trimmed = re.sub(r",\s*\"[^\"]*\"\s*$", "", trimmed)
        trimmed = re.sub(r":\s*$", ": null", trimmed)
        if trimmed == candidate:
            break
        candidate = trimmed

    # 重新计算闭合栈并补齐右括号
    close_stack: list[str] = []
    in_s = False
    esc = False
    for ch in candidate:
        if in_s:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_s = False
        else:
            if ch == '"':
                in_s = True
            elif ch in "{[":
                close_stack.append("}" if ch == "{" else "]")
            elif ch in "}]":
                if close_stack and close_stack[-1] == ch:
                    close_stack.pop()

    repaired = candidate + "".join(reversed(close_stack))
    try:
        obj = json.loads(repaired)
        return obj if isinstance(obj, (dict, list)) else None
    except Exception:
        return None


def extract_json_safely(text: Any) -> Any:
    """从大模型文本回复中安全提取首个合法 JSON 对象或数组，容忍 Markdown 代码块、尾随文本与尾部截断。"""
    raw = str(text or "").strip()
    if not raw:
        return None

    # 优先提取 Markdown 代码块中的内容（含未闭合的代码块）
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, flags=re.IGNORECASE)
    if fenced:
        candidates = [fenced.group(1).strip(), raw]
    else:
        open_fence = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE).strip()
        candidates = [open_fence, raw] if open_fence != raw else [raw]

    decoder = json.JSONDecoder()
    for cand in candidates:
        if not cand:
            continue
        try:
            return json.loads(cand)
        except Exception:
            pass
        # 优先尝试首个外层 '{' 或 '['：若外层完整则直接返回；若外层被截断，先做外层闭合修复，避免误提取内部子数组/子对象导致「期望 dict 却返 list」
        first_m = re.search(r"[\{\[]", cand)
        if first_m:
            try:
                obj, _ = decoder.raw_decode(cand[first_m.start():])
                if isinstance(obj, (dict, list)):
                    return obj
            except Exception:
                repaired = _repair_truncated_json(cand[first_m.start():])
                if repaired is not None:
                    return repaired
        # 若外层首括号并非 JSON 起点（例如前面有自然语言带花括号），再逐个扫描后续起点
        for m in re.finditer(r"[\{\[]", cand):
            start = m.start()
            if first_m and start == first_m.start():
                continue
            try:
                obj, _ = decoder.raw_decode(cand[start:])
                if isinstance(obj, (dict, list)):
                    return obj
            except Exception:
                continue
    return None
