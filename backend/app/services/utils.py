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


def extract_json_safely(text: Any) -> Any:
    """从大模型文本回复中安全提取首个合法 JSON 对象或数组，容忍 Markdown 代码块与尾随解释文本。"""
    raw = str(text or "").strip()
    if not raw:
        return None

    # 优先提取 Markdown 代码块中的内容
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, flags=re.IGNORECASE)
    candidates = [fenced.group(1).strip(), raw] if fenced else [raw]

    decoder = json.JSONDecoder()
    for cand in candidates:
        if not cand:
            continue
        try:
            return json.loads(cand)
        except Exception:
            pass
        # 逐个尝试从 '{' 或 '[' 位置 raw_decode，自动忽略尾部多余解释文本 (Extra data)
        for m in re.finditer(r"[\{\[]", cand):
            start = m.start()
            try:
                obj, _ = decoder.raw_decode(cand[start:])
                if isinstance(obj, (dict, list)):
                    return obj
            except json.JSONDecodeError as exc:
                # Only repair an unterminated final string at the outer level.
                if exc.msg.startswith("Unterminated string"):
                    try:
                        return json.loads(cand[start:] + '"' + ("}" if m.group() == "{" else "]"))
                    except json.JSONDecodeError:
                        pass
    return None
