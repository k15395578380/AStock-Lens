"""确定性数值与股票代码白盒验真护栏（Unit-Bucketed Zero-Hallucination Guard + Provenance Trace）。

核心能力：
1. 分单位分桶验真（`pct` / `amount_yi` / `temp` / `count` / `index_pts` / `board`）：
   - 防止跨单位误判（例如 `temperature=50℃` 不会误给文本中的 `50%` 背书）；
   - 自动兼容 `亿元 <-> 万亿元` 换算与合理四舍五入容差；
   - 保留每条核验数字的 JSON 路径出处（`matched_path`）与跨单位告警（`unit_mismatches`）。
2. 纯代码指标出处与计算过程留痕（`build_review_fact_trace`）：
   - 为复盘核心指标（两市成交额、上涨占比、封板率、连板晋级率、昨涨停今溢价、情绪温度、连板结构）
     生成 `metric / value / formula / source / as_of` 结构化留痕台账。
"""
from __future__ import annotations

import re
from bisect import bisect_left
from decimal import Decimal
from typing import Any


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
    "fact_gate",
    "prior_verification",
    "前序观察路标客观验真",
    "来源",
    "时间",
}


def _bucket(key: str) -> str:
    if key.endswith("_yi") and not re.search("shares|volume|latest_diff", key):
        return "amount_yi"
    if key.startswith(("target_", "falsify_")) or key.endswith(("_threshold", "_limit", "_config")):
        return ""
    if key.endswith(("_pct", "_rate")):
        return "pct"
    if key == "tv":
        return "amount_yi"
    if key in ("仓位", "position_ratio", "up_ratio", "dd", "sh", "cy", "crowd", "cn10y", "us10y", "cpi", "ppi"):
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
        if facts and (obj.get("quarantined") or obj.get("available") is False):
            return
        if facts and obj.get("is_custom") and not has_explicit_source(obj.get("source")):
            return
        if facts and "metric" in obj and "value" in obj and not has_explicit_source(obj.get("source")):
            return
        gate = obj.get("fact_gate") if facts else None
        quarantined = gate.get("quarantined_fields") or [] if isinstance(gate, dict) else []
        for name, value in obj.items():
            if name in quarantined:
                continue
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
            if key in ("price", "close", "open", "high", "low", "end_close") and re.search(
                r"indic|index|指数", path, re.I
            ):
                bucket = "index_pts"
            buckets.setdefault(bucket, []).append((_decimal(text), path))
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
    draft_text: Any, facts_payload: Any, *, tolerance_pct: float = 0, allow_rounding: bool = True
) -> dict[str, Any]:
    """按同单位事实核验数字；作为下游出处的中间文本可禁用舍入。"""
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
            if not allow_rounding or bucket in ("code", "count", "board", "volume", "lots"):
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
