"""本地和离机推送共用的数字核验。仅依赖标准库，随 cloud_kit 一起部署。"""

from __future__ import annotations

import re
from bisect import bisect_left
from decimal import Decimal
from typing import Any


class NumericGroundingError(ValueError):
    """输出中存在无法追溯的事实数字。"""


_UNITS = {
    "%": "pct",
    "％": "pct",
    "个百分点": "pct",
    "基点": "bps",
    "BP": "bps",
    "万亿元": "amount_yi",
    "万亿": "amount_yi",
    "亿元": "amount_yi",
    "亿": "amount_yi",
    "万元": "wan",
    "元": "yuan",
    "港元": "hkd",
    "美元": "usd",
    "亿份": "shares_yi",
    "万份": "shares_wan",
    "亿股": "volume_yi",
    "万股": "volume_wan",
    "股": "volume",
    "万手": "lots_wan",
    "手": "lots",
    "℃": "temp",
    "点": "index_pts",
    "家": "count",
    "只": "count",
    "连板": "board",
    "板": "board",
    "倍": "ratio",
    "x": "ratio",
}
_HINTS = {
    "pct": r"%|pct|percent|(?:^|_)rate|roe|yoy|(?:gross|net)_margin|premium|yield|manual_or_ai_ratio|^turnover$|avg_turnover$|涨跌幅|涨幅|跌幅|占比|溢价|率|增速|换手",
    "ratio": r"(?:^|_)(?:pe|pb|peg)(?:_|$)|multiple|vol_ratio|市盈率|市净率|量比",
    "bps": r"bps|基点",
    "wan": r"amount_wan|amt_wan|万元",
    "hkd": r"hkd|港元",
    "usd": r"usd_price|美元",
    "volume_wan": r"volume_wan|万股",
    "volume_yi": r"volume_yi|亿股",
    "shares_wan": r"shares_wan|万份",
    "lots_wan": r"lots_wan|万手",
    "volume": r"^shares$|volume|成交量|holding|持股|持仓",
    "lots": r"lots|手数",
    "shares_yi": r"shares_yi|latest_diff_yi|份额",
    "amount_yi": r"_yi|turnover|成交额|亿元|万亿|市值|资金|流入|流出",
    "temp": r"temp|温度",
    "board": r"max_board|streak|连板|高度",
    "count": r"^up_total$|^down_total$|^up$|^down$|limit_up|limit_down|broken|count|家数|涨停|跌停|炸板",
    "index_pts": r"点位|index_pts",
    "macro": r"pmi|汇率|usd_cny",
    "yuan": r"price|cash|assets|^amount$|market_value|pnl|(?:^|_)(?:close|open|high|low)$|yuan|eps|revenue|profit|现价|股价|收盘|开盘|营收|利润|每股收益|余额|资产|净值",
}
_NUMBER = r"[+＋−-]?\d+(?:,\d{3})*(?:\.\d+)?"
_UNIT = "|".join(sorted(_UNITS, key=len, reverse=True))
_TOKEN = re.compile(rf"({_NUMBER})[ \t]*({_UNIT})?", re.I)
_LABEL = re.compile(
    r"(PE(?:G)?|PB|ROE|EPS|市盈率|市净率|股息率|毛利率|净利率|换手率|量比|"
    r"成交量|成交额|持仓|持股|资金|流入|流出|营收|营业收入|净利润|利润|市值|每股收益|股息|余额|"
    r"现价|股价|价格|最高价|最低价|收于|报收|收盘价?|开盘价?|最新价|报价|点位|沪指|上证指数|深成指|创业板指|"
    r"涨停家数|跌停家数|上涨家数|下跌家数|上涨|下跌|涨幅|跌幅|涨跌幅|仓位|实时价|成本价|资金余额|总资产|净资产|总市值|净值|估值|PMI|汇率|HK\$|¥|￥)"
    r"(?:\s|[:：=约为达到至报收于在近]|同比|环比|增长|下降|TTM|[()（）])*$",
    re.I,
)
_PARAMETER = re.compile(
    r"(?:阈值|配置(?:参数)?|参数|常量|风控线|目标位|观察位|止损线|能否守住)(?:设为|设置为|[ :：=<>≥≤约为])*?$"
)
_CODE = re.compile(r"(?:00|30|60|68|83|87|43|92)\d{4}")
_SKIP = {
    "config",
    "custom_focus",
    "threshold",
    "ai_report",
    "drafts",
    "grounding",
    "wechat_copy",
    "stage_verdict",
    "key_variables",
    "watch_signals",
    "ai_text",
    "wechat_report",
    "wechat_text",
    "wechat_brief",
    "wechat_flash_text",
    "weekly_wechat_copy",
    "core_thesis",
    "target_price",
    "falsify_price",
    "client_card",
    "wechat_draft",
    "brief_text",
    "counter_thesis",
    "falsify_line",
    "followup_copy",
    "philosophy",
    "reason",
    "ai_summary",
    "report",
    "scenarios",
    "card_hero",
    "style_audit",
    "compliance",
    "watchdog",
}


def _bucket(key: str) -> str:
    if key.endswith("_yi") and not re.search("shares|volume|latest_diff", key):
        return "amount_yi"
    if key.startswith(("target_", "falsify_")) or key.endswith(("_threshold", "_limit", "_config")):
        return ""
    if key.endswith(("_pct", "_rate")):
        return "pct"
    if key in ("仓位", "position_ratio", "up_ratio"):
        return "pct"
    if key in ("missing_tiers", "max_board"):
        return "board"
    if key in ("估值", "市盈率", "市净率", "量比"):
        return "ratio"
    for bucket, pattern in _HINTS.items():
        if re.search(pattern, key, re.I):
            return bucket
    return ""


def _tokens(text: str):
    # 保留字符位置，兼容 Markdown 加粗和数字、单位之间的空白。
    text = text.replace("**", "  ").replace("__", "  ").replace("`", " ")
    for match in _TOKEN.finditer(text):
        number, unit = match.groups()
        unit = unit or ""
        before = text[max(0, match.start() - 36) : match.start()]
        after = text[match.end() : match.end() + 20]
        if re.search(r"(?:\bconst\s+\w+|\b[A-Z][A-Z0-9_]{2,})\s*=\s*$", before) and not _LABEL.search(before):
            continue
        if _PARAMETER.search(before) or (unit == "点" and after.startswith(("分", "钟"))):
            continue
        if unit == "只" and number == "8" and re.match(r"\s*核心宽基\s*ETF", after):
            continue
        if re.search(
            r"(?:认错线：明天(?:两市)?(?:成交额(?:放大至|缩回|放量站上)|封板率回到)|"
            r"能不能带量把上涨家数拉回|(?:以上|以下)且上涨家数(?:拉回|跌破))\s*$",
            before,
        ):
            continue
        if unit.lower() == "x" and after[:1].isdigit():
            continue
        label = _LABEL.search(before)
        if not unit and re.search(r"(?:涨跌家数|涨跌比)\s*\d*[:：]?\s*$", before):
            yield match, number, "", "count"
            continue
        if not unit and not label:
            if _CODE.fullmatch(number):
                yield match, number, "", "code"
            continue
        if not unit and re.match(r"(?:年|月|日|时|分钟|季度|[/-]\d+[/-]\d|:\d\d\b)", after):
            continue
        if unit:
            bucket = _UNITS.get(unit, "ratio" if unit.lower() == "x" else "bps")
        else:
            key = label[1].lower()
            bucket = {
                "沪指": "index_pts",
                "上证指数": "index_pts",
                "深成指": "index_pts",
                "创业板指": "index_pts",
                "上涨": "pct",
                "下跌": "pct",
                "hk$": "hkd",
            }.get(key)
            bucket = bucket or _bucket(key) or "yuan"
        yield match, number, unit, bucket


def _decimal(raw: str) -> Decimal:
    return Decimal(raw.replace(",", "").replace("−", "-").replace("＋", "+"))


def _signed_value(text: str, start: int, number: str, bucket: str) -> Decimal:
    value = _decimal(number)
    if bucket in ("pct", "amount_yi", "shares_yi") and re.search(
        r"(?:(?<!涨)跌|下降|减少|缩量|流出|净卖|回落|回调|下滑)(?:幅|了|达|约)?\s*$", text[max(0, start - 36):start]
    ):
        return -abs(value)
    return value


def has_explicit_source(source: Any) -> bool:
    """历史表单自动填写过这些占位文本，不能据此认定手工资讯有来源。"""
    return isinstance(source, str) and source.strip() not in {
        "",
        "手工补充线索",
        "外媒快讯",
        "纪要/研报脱水",
        "早报/纪要脱水",
        "未知",
        "--",
    }


def _leaves(obj: Any, path: str, key: str = "", *, facts: bool = False):
    if isinstance(obj, dict):
        if facts and obj.get("is_custom") and not has_explicit_source(obj.get("source")):
            return
        if facts and "metric" in obj and "value" in obj and not has_explicit_source(obj.get("source")):
            return
        for name, value in obj.items():
            if name in ("config", "threshold", "parameters", "constants") or str(name).startswith(
                ("threshold_", "config_")
            ):
                continue
            if facts and (name in _SKIP or name in ("source", "as_of", "pub_time", "formula_source")):
                continue
            hint = str(name)
            if facts and name == "value" and "metric" in obj:
                hint = str(obj["metric"])
            yield from _leaves(value, f"{path}.{name}" if path else str(name), hint, facts=facts)
    elif isinstance(obj, (list, tuple, set)):
        for i, value in enumerate(obj):
            yield from _leaves(value, f"{path}[{i}]", key, facts=facts)
    elif isinstance(obj, (str, int, float)) and not isinstance(obj, bool):
        yield path or "root", key, str(obj)


def _collect_facts_bucketed(facts: Any):
    buckets = {}
    for path, key, text in _leaves(facts, "", facts=True):
        bucket = _bucket(key)
        if bucket and re.fullmatch(_NUMBER, text):
            buckets.setdefault(bucket, []).append((_decimal(text), path))
            if key in ("price", "close", "open", "high", "low") and re.search(
                r"indic|index|指数", path, re.I
            ):
                buckets.setdefault("index_pts", []).append((_decimal(text), path))
            continue
        for match, number, unit, bucket in _tokens(text):
            value = _signed_value(text, match.start(), number, bucket) * (
                10000 if unit in ("万亿", "万亿元") else 1
            )
            buckets.setdefault(bucket, []).append((value, path))
    for entries in buckets.values():
        entries.sort()
    return buckets


def verify_numeric_grounding(
    draft_text: Any, facts_payload: Any, *, tolerance_pct: float = 0
) -> dict[str, Any]:
    """只允许同单位事实路径与显示精度内的四舍五入，按出现位置保留全部问题。"""
    buckets = _collect_facts_bucketed(facts_payload)
    evidence, issues, missing, codes, mismatches = [], [], [], [], []
    for path, key, text in _leaves(draft_text, "output"):
        line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
        tokens = _tokens(text)
        if _bucket(key) and re.fullmatch(_NUMBER, text):
            tokens = [(re.fullmatch(_NUMBER, text), text, "", _bucket(key))]
        for match, number, unit, bucket in tokens:
            token = match[0].strip()
            value = _signed_value(text, match.start(), number, bucket)
            scale = 10000 if unit in ("万亿", "万亿元") else 1
            tolerance = Decimal("0.5").scaleb(value.as_tuple().exponent) * scale
            value *= scale
            if bucket in ("code", "count", "board", "volume", "lots"):
                tolerance = Decimal(0)
            entries = buckets.get(bucket, [])
            pos = bisect_left(entries, (value,))
            for ref, ref_path in entries[max(0, pos - 1):pos + 1][::-1]:
                if value == ref or (value * ref > 0 and abs(value - ref) <= tolerance):
                    evidence.append(
                        {
                            "token": token,
                            "unit": unit,
                            "bucket": bucket,
                            "matched_path": ref_path,
                            "matched_value": float(ref),
                        }
                    )
                    break
            else:
                (codes if bucket == "code" else missing).append(token)
                line = bisect_left(line_starts, match.start() + 1)
                column = match.start() - line_starts[line - 1] + 1
                issues.append(f"{path} 第{line}行第{column}列「{token}」缺少同单位事实出处（{bucket}）")
                for other, entries in buckets.items():
                    pos = bisect_left(entries, (value,))
                    if pos < len(entries) and entries[pos][0] == value:
                        cross = entries[pos][1]
                        mismatches.append(
                            {
                                "token": token,
                                "expected_bucket": bucket,
                                "found_in_bucket": other,
                                "found_path": cross,
                            }
                        )
                        break
    return {
        "passed": not issues,
        "ungrounded_numbers": missing,
        "ungrounded_codes": codes,
        "unit_mismatches": mismatches,
        "grounded_evidence": evidence,
        "checked_count": len(issues) + len(evidence),
        "issues": issues,
    }


def require_numeric_grounding(output: Any, facts: Any = None) -> dict[str, Any]:
    result = verify_numeric_grounding(output, facts)
    if result["issues"]:
        raise NumericGroundingError("无出处数字，已阻止输出：\n" + "\n".join(result["issues"]))
    return result
