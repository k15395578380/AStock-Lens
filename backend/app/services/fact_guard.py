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

import json
from typing import Any, Iterator

from cloud_kit.numeric_guard import (
    NumericGroundingError,
    has_explicit_source as has_explicit_source,
    require_numeric_grounding,
    verify_numeric_grounding as verify_numeric_grounding,
)


def grounded_stream(events: Iterator[str], facts: Any, on_complete=None) -> Iterator[str]:
    """同一数字可能跨 delta。收到 done 后才允许持久化和发出正文。"""
    chunks = []
    for event in events:
        payload = json.loads(event.removeprefix("data: "))
        kind = payload.get("type")
        if kind == "delta":
            chunks.append(payload["text"])
            continue
        if kind == "done":
            text = "".join(chunks)
            try:
                require_numeric_grounding(text, facts)
                if on_complete:
                    on_complete(text, payload.get("model", ""))
            except NumericGroundingError as exc:
                error = {"type": "error", "message": str(exc)}
                yield f"data: {json.dumps(error, ensure_ascii=False)}\n\n"
                return
            yield f"data: {json.dumps({'type': 'delta', 'text': text}, ensure_ascii=False)}\n\n"
        yield event
        if kind in ("done", "error"):
            return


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
