"""全站「结论前置质检门控（Gate Before Conclusion）」统一引擎。

铁律：结论要在质检后（Fail-Closed）。
1. 所有核心行情/盘面模块（盘后复盘、盘前速递、盘中驾驶舱）在生成任何定调、胜率/情景台账、
   对客文案或 AI Prompt 之前，必须先通过 `gate_*_facts()` 门控。
2. 核心事实（如指数、两市成交额、涨跌家数、行业涨跌幅）出现 `error` 级故障时，
   `conclusion_allowed = False`：直接拦截结论、对客文案、AI 生成与台账落库。
3. 辅助指标（如宽基 ETF 份额、港股单点分时）异常时，自动记入 `quarantined_fields` 强熔断隔离，
   严禁进入图表、定调文案和 AI Prompt。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterator

from .fact_guard import verify_numeric_grounding


class NumericGroundingError(ValueError):
    """输出中存在无法追溯的事实数字。"""


def require_numeric_grounding(output: Any, facts: Any = None) -> dict[str, Any]:
    result = verify_numeric_grounding(output, facts)
    if result["issues"]:
        raise NumericGroundingError("无出处数字，已阻止输出：\n" + "\n".join(result["issues"]))
    return result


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


def _build_gate_result(
    module: str,
    checked_items: list[str],
    warnings: list[dict[str, str]],
    quarantined_fields: list[str] | None = None,
) -> dict[str, Any]:
    now_hms = datetime.now().strftime("%H:%M:%S")
    errors = [w for w in warnings if w.get("level") == "error"]
    has_error = len(errors) > 0
    status = "blocked" if has_error else ("warn" if warnings else "ok")
    watchdog_status = "error" if has_error else ("warn" if warnings else "ok")
    blocked_reasons = [
        f"{w.get('title', '核心数据异常')}（{w.get('detail', '')}）".rstrip("（）")
        for w in errors
    ]
    q_fields = list(dict.fromkeys(quarantined_fields or []))
    return {
        "passed": not has_error,
        "conclusion_allowed": not has_error,
        "status": status,
        "module": module,
        "checked_at": now_hms,
        "blocked_reasons": blocked_reasons,
        "quarantined_fields": q_fields,
        "watchdog": {
            "status": watchdog_status,
            "checked_at": now_hms,
            "module": module,
            "checked_count": len(checked_items),
            "checked_items": checked_items,
            "warnings": warnings,
        },
    }


def gate_market_review_facts(data: dict[str, Any]) -> dict[str, Any]:
    """盘后复盘前置事实质检：在生成定调、对客长卡、AI 报告与台账入库前执行。"""
    checked_items = [
        "核心指数收盘数据完整性",
        "沪深京两市总成交额合理性",
        "全市场涨跌家数与涨跌停池非空校验",
        "行业板块涨跌幅非零核验",
        "宽基 ETF 份额熔断隔离检查",
    ]
    warnings: list[dict[str, str]] = []
    quarantined_fields: list[str] = []

    is_open = bool((data.get("market_status") or {}).get("is_market_open"))
    indices = data.get("indices") or []
    if not indices:
        warnings.append({
            "code": "review_indices_empty",
            "level": "error",
            "title": "核心指数数据完全缺失（0/6 个）",
            "detail": "未能拉取任何主要宽基指数快照，已拦截结论与对客长卡生成。",
            "auto_action": "请点击右上角「刷新大盘数据」重新拉取。",
        })
    elif len(indices) < 6:
        warnings.append({
            "code": "review_indices_incomplete",
            "level": "warn",
            "title": f"核心指数数量不足（当前 {len(indices)}/6 个）",
            "detail": "部分宽基指数快照未返回，对客复盘长卡指数栏可能显示不全。",
            "auto_action": "请点击右上角「刷新大盘数据」重新拉取。",
        })

    tot_yi = data.get("total_turnover_yi")
    if tot_yi is None or float(tot_yi) <= 0:
        warnings.append({
            "code": "review_turnover_missing",
            "level": "error",
            "title": "沪深两市总成交额缺失",
            "detail": "未能从指数快照合成有效两市成交额，已拦截结论生成。",
            "auto_action": "请点击「刷新大盘数据」重算。",
        })
    elif not is_open and float(tot_yi) < 3500:
        warnings.append({
            "code": "review_turnover_abnormal_low",
            "level": "warn",
            "title": f"收盘两市成交额偏低（{tot_yi} 亿）",
            "detail": "当前并非盘中早段，但总成交额显著低于常规全天水平，可能是盘中残留快照。",
            "auto_action": "建议点击「刷新大盘数据」同步收盘定格数据。",
        })

    breadth = data.get("breadth") or {}
    up_dn_sum = int(breadth.get("up") or 0) + int(breadth.get("down") or 0)
    if up_dn_sum < 1000:
        warnings.append({
            "code": "review_breadth_missing",
            "level": "error",
            "title": "全市场涨跌家数统计异常",
            "detail": f"当前涨跌合计仅 {up_dn_sum} 家，赚钱效应接口未正常返回，已拦截结论生成。",
            "auto_action": "请点击「刷新大盘数据」重新采集。",
        })

    zt_cnt = int(breadth.get("limit_up") or 0)
    if zt_cnt == 0 and not is_open:
        warnings.append({
            "code": "review_zt_pool_empty",
            "level": "warn",
            "title": "涨停股池与连板阶梯为空（0 家）",
            "detail": "涨停股池接口可能处于限流或指定历史日期暂未归档涨停池。",
            "auto_action": "发送对客长图前请留意连板阶梯栏，或稍后点击刷新重试。",
        })

    ind_top = data.get("industry_top") or []
    if not ind_top or not any(abs(float(x.get("pct") or 0)) > 0.01 for x in ind_top):
        warnings.append({
            "code": "review_industry_zero",
            "level": "error",
            "title": "行业板块涨跌幅为空或全为 0.00%",
            "detail": "同花顺行业汇总未返回有效涨跌幅，主线识别将失真，已拦截结论生成。",
            "auto_action": "请避开 09:15-09:25 竞价重置窗口后点击「刷新大盘数据」。",
        })

    etf_sum = data.get("etf_flow_summary")
    if isinstance(etf_sum, dict) and (not etf_sum.get("available") or etf_sum.get("quarantined")):
        quarantined_fields.append("etf_flow_summary")
        warnings.append({
            "code": "review_etf_quarantined",
            "level": "warn",
            "title": "宽基 ETF 份额已触发强熔断隔离",
            "detail": str(etf_sum.get("message") or "上交所 8 只宽基 ETF 份额未通过完整性或单日突变校验，已从文案与 AI Prompt 中移除。"),
            "auto_action": "其余大盘主干事实正常，待上交所完整披露后自动恢复。",
        })

    return _build_gate_result("market_review", checked_items, warnings, quarantined_fields)


def gate_morning_brief_facts(
    today_str: str,
    overseas_intraday: list[dict[str, Any]],
    yesterday_snapshot: dict[str, Any],
    overnight_news: list[dict[str, Any]],
) -> dict[str, Any]:
    """盘前速递前置事实质检：在合成微信早报、分层话术、AI 定制与台账写入前执行。"""
    checked_items = [
        "外盘与港股分时轨迹完整性",
        "上一交易日行业领涨/领跌非零校验",
        "昨夜今晨资讯数量与时间/来源溯源",
    ]
    warnings: list[dict[str, str]] = []
    quarantined_fields: list[str] = []

    hk_items = [x for x in (overseas_intraday or []) if str(x.get("code") or "").startswith("hk")]
    if len(hk_items) < 2:
        quarantined_fields.append("hk_intraday")
        warnings.append({
            "code": "hk_intraday_missing",
            "level": "warn",
            "title": "港股分时指数数量不足",
            "detail": f"当前仅获取到 {len(hk_items)} 个港股指数（恒指/恒科），可能受网络波动影响。",
            "auto_action": "请稍后点击「刷新外盘分时与要闻」重试。",
        })
    else:
        for hk in hk_items:
            pts = hk.get("points") or []
            s_date = str(hk.get("session_date") or "")
            if len(pts) < 2:
                quarantined_fields.append(f"hk_curve:{hk.get('code')}")
                warnings.append({
                    "code": f"hk_single_point:{hk.get('code')}",
                    "level": "warn",
                    "title": f"{hk.get('name')} 暂无完整分时轨迹",
                    "detail": "当前接口处于盘前竞价切换瞬间且暂无历史缓存走势。",
                    "auto_action": "09:30 港股正式开盘后将自动恢复实时分时曲线。",
                })
            elif s_date and today_str and s_date < today_str and "09:15" <= datetime.now().strftime("%H:%M") < "09:35":
                warnings.append({
                    "code": f"hk_auction_fallback:{hk.get('code')}",
                    "level": "warn",
                    "title": f"{hk.get('name')} 处于盘前竞价切换期",
                    "detail": f"今日新交易日尚未连续成交，当前展示的是 {s_date} 收盘完整走势。",
                    "auto_action": "已自动回退上一交易日有效曲线，09:30 开盘后自动切回今日实时。",
                })

    ind_rank = (yesterday_snapshot or {}).get("industry_rank") or {}
    ind_top = ind_rank.get("top") or []
    ind_bot = ind_rank.get("bottom") or []
    if not ind_top or not any(abs(float(x.get("pct") or 0)) > 0.01 for x in ind_top):
        warnings.append({
            "code": "industry_rank_zero",
            "level": "error",
            "title": "上一交易日行业领涨/领跌数据为空或全为 0.00%",
            "detail": "同花顺实时行业接口处于早盘集合竞价重置期且未命中昨日复盘记录，已拦截盘前结论生成。",
            "auto_action": "请在 09:30 后刷新或先执行一次昨日盘后复盘。",
        })
    elif not ind_bot:
        warnings.append({
            "code": "industry_bottom_missing",
            "level": "warn",
            "title": "回调行业板块列表为空",
            "detail": "未获取到上一交易日领跌前五行业数据。",
            "auto_action": "可点击刷新重试，不影响其余模块使用。",
        })

    if not overnight_news:
        warnings.append({
            "code": "overnight_news_empty",
            "level": "warn",
            "title": "昨夜今晨精选资讯为空",
            "detail": "当前时间窗口内未匹配到符合标准的政策与产业电报。",
            "auto_action": "可点击刷新补拉双源电报，或使用「+ 补充自备线索」手动加入。",
        })
    else:
        missing_trace = [n for n in overnight_news if not n.get("source") or not n.get("pub_time")]
        if missing_trace:
            warnings.append({
                "code": "news_trace_incomplete",
                "level": "warn",
                "title": f"有 {len(missing_trace)} 条资讯缺少时间或来源溯源",
                "detail": "部分条目未携带完整的 pub_time 或 source 字段。",
                "auto_action": "请在发送前核对对应条目出处。",
            })

    return _build_gate_result("morning_brief", checked_items, warnings, quarantined_fields)


def gate_intraday_cockpit_facts(
    curve_date: str,
    latest_hhmm: str,
    indices_bar: list[dict[str, Any]],
    five_gauges: dict[str, Any],
    breadth: dict[str, Any],
    sector_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """盘中驾驶舱前置事实质检：在生成结构定调与盘中即时快报前执行。"""
    checked_items = [
        "主要宽基指数实时快照完整性",
        "盘中实时成交额与全天预估合理性",
        "全市场涨跌家数可用性",
        "行业涨跌分布有效性",
    ]
    warnings: list[dict[str, str]] = []
    quarantined_fields: list[str] = []

    if not indices_bar:
        warnings.append({
            "code": "intraday_indices_missing",
            "level": "error",
            "title": "盘中主要宽基指数快照缺失",
            "detail": "未获取到实时指数点位与涨跌幅，已拦截盘中定调与即时快报生成。",
            "auto_action": "请点击右上角「刷新实时数据」重试。",
        })

    vp = (five_gauges or {}).get("volume_pulse") or {}
    cur_yi = vp.get("current_turnover_yi")
    est_yi = vp.get("est_full_day_yi")
    vol_diff_pct = vp.get("vol_diff_pct")
    if (cur_yi is None or float(cur_yi) <= 0) and est_yi is None:
        warnings.append({
            "code": "intraday_turnover_missing",
            "level": "error",
            "title": "盘中两市实时成交额缺失",
            "detail": "未能合成有效成交额与量能预估，已拦截盘中定调生成。",
            "auto_action": "请稍后刷新实时数据。",
        })
    elif vol_diff_pct is not None and (float(vol_diff_pct) > 65 or float(vol_diff_pct) < -55):
        quarantined_fields.append("volume_est_extreme")
        warnings.append({
            "code": "volume_est_extreme",
            "level": "warn",
            "title": f"盘中量能预估偏离幅度较大（{float(vol_diff_pct):+.1f}%）",
            "detail": f"当前预估全天 {est_yi} 亿，相对昨日变动超过常规波动阈值。",
            "auto_action": "若处于早盘前 15 分钟脉冲期，请结合实际已成交额与昨日同期参考。",
        })

    me = (five_gauges or {}).get("money_effect") or {}
    up_dn = int(me.get("up_count") or 0) + int(me.get("down_count") or 0)
    if up_dn < 1000:
        warnings.append({
            "code": "intraday_breadth_missing",
            "level": "error",
            "title": "盘中全市场涨跌家数异常",
            "detail": f"当前涨跌合计仅 {up_dn} 家（基准日 {curve_date} {latest_hhmm}），已拦截结构定调与快报生成。",
            "auto_action": "请点击「刷新实时数据」重新拉取。",
        })
    elif not (breadth or {}).get("available"):
        quarantined_fields.append("breadth_histogram")
        warnings.append({
            "code": "breadth_unavailable",
            "level": "warn",
            "title": "全市场 11 档涨跌幅分布暂不可用",
            "detail": "全市场实时快照接口处于限流冷却中，已自动降级使用同花顺行业汇总统计涨跌家数。",
            "auto_action": "不影响核心定调，稍后自动恢复。",
        })

    if not sector_rows or not any(abs(float(r.get("pct") or 0)) > 0.01 for r in sector_rows):
        warnings.append({
            "code": "intraday_sector_zero",
            "level": "warn",
            "title": "盘中行业板块涨跌幅暂未就绪或全为 0.00%",
            "detail": "可能处于集合竞价或接口限流期，板块主线分析暂缺。",
            "auto_action": "请避开竞价重置窗口后刷新。",
        })

    return _build_gate_result("intraday_cockpit", checked_items, warnings, quarantined_fields)


def build_blocked_review_client_card(date_str: str, gate: dict[str, Any]) -> dict[str, Any]:
    """盘后复盘质检未通过时的 Fail-Closed 占位长卡（严禁输出未核验结论）。"""
    reasons = gate.get("blocked_reasons") or ["核心行情事实未通过前置质检"]
    reason_line = "；".join(reasons[:3])
    return {
        "gate_blocked": True,
        "headline": f"【质检熔断】{date_str} 核心行情数据未就绪，已拦截结论输出",
        "header_summary_line": f"数据质检拦截 · {reason_line}",
        "subtitle": "结论要在质检后：核心事实未通过校验，暂不生成对客定调与微信文案",
        "card_hero": None,
        "key_points": [],
        "ladder_summary": [],
        "ladder_structure": None,
        "limit_down_stocks": [],
        "broken_stocks": [],
        "zt_sector_top": [],
        "smash_sector_top": [],
        "sector_vane": {},
        "fact_trace": {},
        "money_effect": {},
        "stage_verdict": f"已触发数据强熔断：{reason_line}。请先刷新补齐核心事实后再生成定调与对客文案。",
        "key_variables": "核心事实缺失期间，禁止推导核心变量与仓位建议。",
        "watch_signals": [],
        "counter_thesis": "",
        "falsify_line": "",
        "wechat_text": "",
        "compliance_footer": "数据质检拦截：当前快照未通过完整度核验，禁止直接对客转发。",
    }


def build_blocked_morning_drafts(cfg: dict[str, Any], date_str: str, gate: dict[str, Any]) -> dict[str, Any]:
    """盘前速递质检未通过时的 Fail-Closed 占位草稿。"""
    col_title = str((cfg or {}).get("column_title") or "盘前速递")
    reasons = gate.get("blocked_reasons") or ["核心盘前事实未通过前置质检"]
    reason_line = "；".join(reasons[:3])
    notice = f"【质检熔断】{date_str} {col_title}核心数据未通过校验（{reason_line}），已拦截定调与对客文案生成。"
    return {
        "gate_blocked": True,
        "wechat_short": "",
        "dividend_client_script": notice,
        "growth_client_script": notice,
        "card_spec": {
            "gate_blocked": True,
            "header_title": col_title,
            "subtitle": "核心事实未通过质检，已拦截对客输出",
            "author_tag": (cfg or {}).get("author_tag") or "dakang",
            "date_str": date_str,
            "card_hero": None,
            "anchors": [],
            "facts_bullets": [],
            "news_items": [],
            "stage_verdict": notice,
            "key_variables": "核心事实缺失期间，暂不输出今日核心变量。",
            "watch_signals": [],
            "compliance_footer": "数据质检拦截：当前快照未通过完整度核验，禁止直接对客转发。",
        },
    }


def build_blocked_intraday_verdict(gate: dict[str, Any]) -> dict[str, Any]:
    """盘中驾驶舱质检未通过时的 Fail-Closed 结构定调占位。"""
    reasons = gate.get("blocked_reasons") or ["盘中核心快照未就绪"]
    return {
        "type": "warning",
        "gate_blocked": True,
        "title": "⛔ 数据质检熔断：盘中核心事实未就绪，已拦截定调",
        "detail": f"拦截原因：{'；'.join(reasons[:3])}。请稍后点击「刷新实时数据」重试。",
    }


def build_blocked_intraday_brief(curve_date: str, latest_hhmm: str, gate: dict[str, Any]) -> dict[str, Any]:
    """盘中驾驶舱质检未通过时的 Fail-Closed 即时战报占位。"""
    reasons = gate.get("blocked_reasons") or ["盘中核心快照未就绪"]
    return {
        "gate_blocked": True,
        "curve_date": curve_date,
        "snapshot_time": latest_hhmm,
        "verdict_badge": {"text": "质检熔断·暂缺", "color": "orange"},
        "headline": "核心盘中事实未通过质检，已拦截即时战报",
        "summary": f"拦截原因：{'；'.join(reasons[:3])}。",
        "news_catalysts": [],
        "ai_pending": False,
    }
