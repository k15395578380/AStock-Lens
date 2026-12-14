"""Deterministic editorial fallback for the existing editable report contract."""


def narrative(issue, facts, prior, calendar):
    r, q = issue["research"], issue["quality"]
    g = issue["granularity"]
    notes = list(q["limits"])
    observations = []
    indices = [x for x in facts["indices"] if x.get("has_prev_close") and x.get("period_pct") is not None]
    if indices:
        observations.append("核心指数表现：" + "、".join(f"{x['name']} {x['period_pct']:+.2f}%" for x in indices))
    if g == "annual":
        parts = [f"{x['quarter']} {x['hs300_pct']:+.2f}%" for x in facts.get("annual_quarters", [])
                 if x.get("hs300_pct") is not None]
        if parts:
            observations.append("沪深300季度表现：" + "、".join(parts))
    if g == "weekly":
        valid = [x for x in facts.get("weekly_rhythm", []) if x.get("sh_pct") is not None]
        if len(valid) > 1:
            ordered = sorted(valid, key=lambda x: x["sh_pct"])
            observations.append("上证单日波动区间：" + " 至 ".join(
                f"{x['weekday']} {x['sh_pct']:+.2f}%" for x in (ordered[0], ordered[-1])))
    cross = [x for x in facts.get("cross_assets", []) if not x.get("missing_head") and x.get("period_pct") is not None]
    if len(cross) > 1:
        observations.append("全球跨资产首尾：" + "、".join(f"{x['name']} {x['period_pct']:+.2f}%" for x in (cross[0], cross[-1])))
    if facts.get("etf_note"):
        observations.append(facts["etf_note"])
    ind = facts.get("industries") or {}
    directions = []
    if ind.get("can_rank") and ind.get("is_full_window") and not q["estimated"]:
        for x in (ind.get("top") or [])[:2]:
            directions.append({"direction": x["name"], "why": f"区间涨跌 {x['period_pct']:+.2f}%，价格领先仍需验证。",
                               "anchor": "核对行业内上涨范围、订单和回款是否共同改善。"})
        if ind.get("bottom"):
            x = ind["bottom"][0]
            notes.append(f"区间回调靠前的行业为{x['name']}（{x['period_pct']:+.2f}%），需区分盈利下修与估值收缩。")
    macro = facts.get("macro") or {}
    stale = (macro.get("data_quality") or {}).get("stale_indicators") or []
    signals = []
    if stale:
        notes.append("部分宏观序列滞后，本期不据此做即时归因。")
    else:
        for group, key, label, unit in [
            ("erp", "cn10y_yield", "国内十年期国债收益率", "%"),
            ("cycle", "mfg_pmi", "制造业PMI", ""),
            ("liquidity", "margin_balance_yi", "融资余额", "亿元"),
        ]:
            v = (macro.get(group) or {}).get(key)
            if v is not None:
                signals.append(f"{label} {v}{unit}")
    attr = facts.get("attribution") or {}
    if attr.get("available") and not attr.get("is_partial"):
        signals.append(f"沪深300市盈率变化 {attr['pe_contribution_pct']:+.2f}%，隐含每股盈利变化 "
                       f"{attr['eps_contribution_pct']:+.2f}%（按价格与估值反推，需用财报核对）。")
    case = [x[1] for x in r["scenarios"]] or ["当前数据仍在补齐中，暂不急于定方向。", "待连续交易日数据补齐后再做趋势确认。", "若数据缺口或缩量持续，维持偏防守观察。"]
    events = [calendar] if calendar else []
    if (facts.get("ipo_digest") or {}).get("available"):
        events.append(facts["ipo_digest"].get("summary") or "")
    return {
        "executive_summary": r["headline"] + "。" + r["summary"],
        "review": {"headline": r["question"], "recap": "。".join(observations) or r["summary"],
                   "anomalies": notes, "prior_verification": prior},
        "macro_transmission": {
            "headline": {"weekly": "流动性与行情扩散", "monthly": "盈利与估值的相对变化",
                         "annual": "资本回报与周期位置"}[g],
            "analysis": "。".join(signals) or "缺少同步宏观数据，保留多种解释。",
            "transmission_points": [r["verify"]]},
        "outlook": {"headline": "下一期如何检验", "base_case": case[0] + "、".join(events),
                    "upside_catalyst": case[1], "pressure_scenario": case[2]},
        "advice": {"stance_headline": r["question"], "primary_playbook": r["verify"],
                   "focus_directions": directions, "trap_to_avoid": notes[0] if notes else "警惕由价格直接推断经营变化。",
                   "wrong_if": case[2]},
    }
