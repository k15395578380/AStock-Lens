"""确定性数值与股票代码白盒验真护栏（Unit-Bucketed Zero-Hallucination Guard + Provenance Trace）。

核心能力：
1. 分单位分桶验真（`pct` / `amount_yi` / `temp` / `count` / `index_pts` / `board` / `generic`）：
   - 防止跨单位误判（例如 `temperature=50℃` 不会误给文本中的 `50%` 背书）；
   - 自动兼容 `亿元 <-> 万亿元` 换算与合理四舍五入容差；
   - 保留每条核验数字的 JSON 路径出处（`matched_path`）与跨单位告警（`unit_mismatches`）。
2. 纯代码指标出处与计算过程留痕（`build_review_fact_trace`）：
   - 为复盘核心指标（两市成交额、上涨占比、封板率、连板晋级率、昨涨停今溢价、情绪温度、连板结构）
     生成 `metric / value / formula / source / as_of` 结构化留痕台账。
"""
from __future__ import annotations

import re
from typing import Any

_STOCK_CODE_RE = re.compile(r"(?<!\d)((?:00|30|60|68|83|87|43|92)\d{4})(?!\d)")
_PCT_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*%")
_UNIT_NUM_RE = re.compile(r"([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(万亿元|万亿|亿元|亿份|亿|点|℃|家|连板|板|倍)")

_UNIT_TO_BUCKET = {
    "%": "pct",
    "万亿元": "amount_yi",
    "万亿": "amount_yi",
    "亿元": "amount_yi",
    "亿": "amount_yi",
    "亿份": "amount_yi",
    "℃": "temp",
    "家": "count",
    "点": "index_pts",
    "连板": "board",
    "板": "board",
    "倍": "ratio",
}

# 根据 facts JSON 的 key 名推断数值语义桶，避免跨单位混淆
_KEY_BUCKET_HINTS: list[tuple[tuple[str, ...], str]] = [
    (("pct", "rate", "ratio", "premium", "change_pct", "涨跌幅", "封板率", "晋级率", "溢价", "占比", "红盘率"), "pct"),
    (("turnover", "amount", "shares_yi", "diff_yi", "成交额", "份额", "亿元", "万亿"), "amount_yi"),
    (("temp", "temperature", "温度"), "temp"),
    (("max_board", "streak", "连板", "高度"), "board"),
    (("up", "down", "limit_up", "limit_down", "broken", "count", "家数", "涨停", "跌停", "炸板"), "count"),
    (("price", "close", "open", "high", "low", "点位", "收盘"), "index_pts"),
]


def _infer_bucket_from_key(key: str) -> str:
    k = str(key or "").lower()
    for hints, bucket in _KEY_BUCKET_HINTS:
        if any(h in k for h in hints):
            return bucket
    return "generic"


def _add_bucket_val(
    buckets: dict[str, list[tuple[float, str]]],
    bucket: str,
    val: float,
    path: str,
) -> None:
    arr = buckets.setdefault(bucket, [])
    arr.append((val, path))
    if val < 0:
        arr.append((abs(val), path))
    if bucket in ("amount_yi", "generic") and abs(val) >= 1000:
        arr.append((val / 10000.0, f"{path}(万亿换算)"))


def _collect_facts_bucketed(
    obj: Any,
    buckets: dict[str, list[tuple[float, str]]],
    codes: set[str],
    path: str = "",
    key_hint: str = "",
) -> None:
    if obj is None or isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        v = float(obj)
        b = _infer_bucket_from_key(key_hint)
        _add_bucket_val(buckets, b, v, path or key_hint or "root")
        return
    if isinstance(obj, str):
        for m in _STOCK_CODE_RE.findall(obj):
            codes.add(m)
        for m in _PCT_RE.finditer(obj):
            try:
                _add_bucket_val(buckets, "pct", float(m.group(1)), path or key_hint or "text")
            except ValueError:
                pass
        for m in _UNIT_NUM_RE.finditer(obj):
            try:
                raw_v = float(m.group(1).replace(",", ""))
                unit = m.group(2)
                b = _UNIT_TO_BUCKET.get(unit, "generic")
                norm_v = raw_v * 10000.0 if unit in ("万亿", "万亿元") else raw_v
                _add_bucket_val(buckets, b, norm_v, path or key_hint or "text")
                if unit in ("万亿", "万亿元"):
                    _add_bucket_val(buckets, b, raw_v, path or key_hint or "text")
            except ValueError:
                pass
        # 兜底提取纯数字到 generic（避免普通字符串里的无单位数字丢失）
        for raw_n in re.findall(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?", obj):
            try:
                v = float(raw_n.replace(",", ""))
                _add_bucket_val(buckets, "generic", v, path or key_hint or "text")
            except ValueError:
                pass
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            sub_path = f"{path}.{k}" if path else str(k)
            _collect_facts_bucketed(v, buckets, codes, path=sub_path, key_hint=str(k))
        return
    if isinstance(obj, (list, tuple, set)):
        for idx, it in enumerate(obj):
            sub_path = f"{path}[{idx}]" if path else f"[{idx}]"
            _collect_facts_bucketed(it, buckets, codes, path=sub_path, key_hint=key_hint)


def _match_in_entries(
    val: float,
    entries: list[tuple[float, str]],
    tolerance_pct: float,
) -> tuple[bool, str, float | None]:
    for ref, ref_path in entries:
        tol = max(0.15, abs(ref) * tolerance_pct)
        if abs(val - ref) <= tol or abs(abs(val) - abs(ref)) <= tol:
            return True, ref_path, ref
    return False, "", None


def verify_numeric_grounding(
    draft_text: str,
    facts_payload: Any,
    *,
    tolerance_pct: float = 0.05,
) -> dict[str, Any]:
    """分单位分桶核验 AI 生成文本中的关键数字与股票代码，并输出出处路径留痕。"""
    text = str(draft_text or "").strip()
    if not text:
        return {
            "passed": True,
            "ungrounded_numbers": [],
            "ungrounded_codes": [],
            "unit_mismatches": [],
            "grounded_evidence": [],
            "checked_count": 0,
        }

    buckets: dict[str, list[tuple[float, str]]] = {}
    allowed_codes: set[str] = set()
    _collect_facts_bucketed(facts_payload, buckets, allowed_codes)

    # 常见指数名中的数字常量（如 科创50 / 沪深300 / 中证500 / 中证1000 / 中证2000）仅放行 generic/index_pts
    for const_n in (50.0, 300.0, 500.0, 1000.0, 2000.0):
        _add_bucket_val(buckets, "index_pts", const_n, "index_constant")

    ungrounded_numbers: list[str] = []
    ungrounded_codes: list[str] = []
    unit_mismatches: list[dict[str, str]] = []
    grounded_evidence: list[dict[str, Any]] = []
    checked = 0

    for m in _STOCK_CODE_RE.finditer(text):
        code = m.group(1)
        checked += 1
        if code not in allowed_codes and code not in ungrounded_codes:
            ungrounded_codes.append(code)

    def _check_token(raw_s: str, val: float, unit: str, bucket: str) -> None:
        nonlocal checked
        checked += 1
        norm_val = val * 10000.0 if unit in ("万亿", "万亿元") else val

        # 1) 优先在同语义单位桶中核验
        ok, matched_path, matched_val = _match_in_entries(norm_val, buckets.get(bucket, []), tolerance_pct)
        if not ok and unit in ("万亿", "万亿元"):
            ok, matched_path, matched_val = _match_in_entries(val, buckets.get(bucket, []), tolerance_pct)
        # 2) 若该桶无命中，允许在无明确单位标注的 generic 桶兜底（不跨已明确标注的异类单位桶）
        if not ok:
            ok, matched_path, matched_val = _match_in_entries(norm_val, buckets.get("generic", []), tolerance_pct)

        if ok:
            if len(grounded_evidence) < 20:
                grounded_evidence.append({
                    "token": raw_s,
                    "unit": unit,
                    "bucket": bucket,
                    "matched_path": matched_path,
                    "matched_value": round(matched_val, 3) if matched_val is not None else None,
                })
            return

        # 3) 检查是否属于「跨单位串用」（数字存在于其他单位桶但单位不对）
        for other_b, entries in buckets.items():
            if other_b in (bucket, "generic"):
                continue
            cross_ok, cross_path, _ = _match_in_entries(val, entries, tolerance_pct)
            if cross_ok:
                unit_mismatches.append({
                    "token": raw_s,
                    "expected_bucket": bucket,
                    "found_in_bucket": other_b,
                    "found_path": cross_path,
                })
                break

        if raw_s not in ungrounded_numbers:
            ungrounded_numbers.append(raw_s)

    for m in _PCT_RE.finditer(text):
        try:
            val = float(m.group(1))
        except ValueError:
            continue
        _check_token(m.group(0), val, "%", "pct")

    for m in _UNIT_NUM_RE.finditer(text):
        try:
            val = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        unit = m.group(2)
        bucket = _UNIT_TO_BUCKET.get(unit, "generic")
        _check_token(m.group(0), val, unit, bucket)

    return {
        "passed": len(ungrounded_numbers) == 0 and len(ungrounded_codes) == 0,
        "ungrounded_numbers": ungrounded_numbers[:8],
        "ungrounded_codes": ungrounded_codes[:8],
        "unit_mismatches": unit_mismatches[:6],
        "grounded_evidence": grounded_evidence,
        "checked_count": checked,
    }


def build_review_fact_trace(review_data: dict[str, Any]) -> list[dict[str, str]]:
    """生成盘后复盘核心指标的纯代码计算过程与数据出处留痕台账（供前端溯源与合规审计）。"""
    date_str = str(review_data.get("date") or "")
    tot_yi = review_data.get("total_turnover_yi")
    prev_yi = review_data.get("prev_turnover_yi")
    diff_yi = review_data.get("turnover_diff_yi")
    diff_pct = review_data.get("turnover_diff_pct")
    breadth = review_data.get("breadth") or {}
    sentiment = review_data.get("sentiment") or {}
    ladder_struct = review_data.get("ladder_structure") or {}

    trace: list[dict[str, str]] = []

    if tot_yi is not None:
        formula = (
            f"沪深两市当日合计 {tot_yi:,.1f}亿"
            + (f" - 昨日 {prev_yi:,.1f}亿 = {diff_yi:+,.1f}亿 ({diff_pct:+.1f}%)" if prev_yi and diff_yi is not None and diff_pct is not None else "")
        )
        trace.append({
            "metric": "两市总成交额",
            "value": f"{tot_yi:,.1f} 亿元",
            "formula": formula,
            "source": "沪深指数收盘快照合成",
            "as_of": date_str,
        })

    up_cnt = int(breadth.get("up") or 0)
    down_cnt = int(breadth.get("down") or 0)
    if up_cnt + down_cnt > 0:
        up_ratio = up_cnt / (up_cnt + down_cnt) * 100.0
        trace.append({
            "metric": "全市场上涨占比",
            "value": f"{up_ratio:.1f}%",
            "formula": f"上涨 {up_cnt} / (上涨 {up_cnt} + 下跌 {down_cnt}) = {up_ratio:.1f}%",
            "source": "全市场涨跌家数快照",
            "as_of": date_str,
        })

    zt_cnt = int(breadth.get("limit_up") or 0)
    zb_cnt = int(breadth.get("broken") or 0)
    seal_rate = breadth.get("seal_rate_pct")
    if seal_rate is not None and (zt_cnt + zb_cnt) > 0:
        trace.append({
            "metric": "涨停封板率",
            "value": f"{seal_rate}%",
            "formula": f"涨停 {zt_cnt} / (涨停 {zt_cnt} + 炸板 {zb_cnt}) = {seal_rate}%",
            "source": "东财涨停池与炸板池",
            "as_of": date_str,
        })

    promo_rate = breadth.get("promotion_rate_pct")
    if promo_rate is not None:
        trace.append({
            "metric": "连板晋级率",
            "value": f"{promo_rate:.1f}%",
            "formula": "今日2板及以上家数 / 昨日涨停总数（纯代码统计）",
            "source": "涨停池与昨涨停池交叉统计",
            "as_of": date_str,
        })

    prem = breadth.get("prev_zt_premium_pct")
    red_rate = breadth.get("prev_zt_red_rate_pct")
    if prem is not None:
        trace.append({
            "metric": "昨涨停今溢价",
            "value": f"{prem:+.2f}%",
            "formula": f"昨日涨停股今日收盘均涨幅 {prem:+.2f}%" + (f"（红盘率 {red_rate:.0f}%）" if isinstance(red_rate, (int, float)) else ""),
            "source": "昨日涨停股今日表现池",
            "as_of": date_str,
        })

    temp = sentiment.get("temperature")
    if temp is not None:
        trace.append({
            "metric": "情绪温度",
            "value": f"{temp}℃",
            "formula": f"由涨跌比、封板率、涨跌停差、昨涨停溢价加权合成（阶段：{sentiment.get('stage') or '--'}）",
            "source": "本地纯代码情绪温度计模型",
            "as_of": date_str,
        })

    if ladder_struct.get("structure_label"):
        missing = ladder_struct.get("missing_tiers") or []
        trace.append({
            "metric": "连板梯队结构",
            "value": str(ladder_struct["structure_label"]),
            "formula": f"最高 {ladder_struct.get('max_board', 1)} 板，断层检查：{'缺失 ' + '/'.join(f'{b}板' for b in missing) if missing else '无断层'}",
            "source": "涨停连板高度纯代码扫描",
            "as_of": date_str,
        })

    return trace
