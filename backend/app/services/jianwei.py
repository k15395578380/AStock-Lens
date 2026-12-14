"""见微：只读研究投影。公开内容仅从行情字段重建，不接收私人文案。"""
from datetime import date, timedelta
from statistics import mean, median

from sqlalchemy import select

from ..db import NewsItem, SessionLocal, WatchItem, SimPosition, SimAccount
from ..market_store import market_store
from .research_observations import company_facts

TITLES = {"weekly": "投资周刊", "monthly": "研究月刊", "annual": "年度投资观察"}
QUESTIONS = {
    "weekly": ("行情的参与面扩大了吗？", "下一交易周，观察上涨家数能否连续超过下跌家数。"),
    "monthly": ("价格变化有盈利支撑吗？", "对照同一预测年度的盈利修正与随后披露的利润、回款。"),
    "annual": ("长期回报来自哪里？", "用下一份年报核对资本开支、自由现金流与分红，区分经营改善和估值变化。"),
}


def personal(start, end):
    next_day = date.fromisoformat(end) + timedelta(days=1)
    with SessionLocal() as s:
        codes = list(s.scalars(select(WatchItem.code).where(
            WatchItem.user_id == 1, WatchItem.added_at < next_day).distinct().limit(100)))
        if end == date.today().isoformat():
            held = s.scalars(select(SimPosition.code).join(SimAccount, SimAccount.id == SimPosition.account_id)
                             .where(SimAccount.user_id == 1, SimPosition.shares > 0))
            codes = list(dict.fromkeys([*held, *codes]))[:100]
        if not codes:
            return [], []
        announcements = s.execute(select(NewsItem.code, NewsItem.title, NewsItem.pub_time, NewsItem.source)
            .where(NewsItem.kind == "announcement", NewsItem.code.in_(codes),
                   NewsItem.pub_time >= start, NewsItem.pub_time < next_day.isoformat(),
                   NewsItem.created_at < next_day).order_by(NewsItem.pub_time.desc()).limit(8)).all()
    companies = company_facts(end, codes)
    companies.sort(key=lambda x: (any("revision" in f for f in x["facts"]),
                                  max(f["at"] for f in x["facts"])), reverse=True)
    for item in companies:
        kinds = {f["kind"] for f in item["facts"]}
        checks = []
        if "dividend" in kinds:
            checks.append("红利 · 检查同年度每股经营现金流能否覆盖已实施派息，再扣除维持性资本开支。")
        if "finance" in kinds:
            checks.append("成长 · 将同年盈利预测修正与收入、利润、现金回款交叉验证。")
        if "fcf" in kinds:
            checks.append("现金流 · 拆分经营净流入与资本开支，核实现金变化是否可持续。")
        if "contract_liab" in kinds:
            checks.append("合同负债 · 对照下一期收入确认与退款情况，预收款增加不能直接推算新增订单。")
        if "rd_intensity" in kinds:
            checks.append("研发 · 核对新产品收入及毛利率，费用上升能否转化成经营回报？")
        if "net_cash" in kinds:
            checks.append("偿债 · 从货币资金中剔除受限资金，再核对一年内到期债务。")
        if "valuation" in kinds:
            checks.append("定价 · 对照历史估值分位，检查盈利下修能否抵消估值折价。")
        for f in item["facts"]:
            if f["kind"] == "fcf" and all(isinstance(f.get(k), (int, float)) for k in ("ocf_yi", "capex_yi")):
                ocf, capex = f["ocf_yi"], f["capex_yi"]
                if ocf > 0 and capex >= 0 and abs(ocf - capex - f["fcf_yi"]) <= .02:
                    f["sensitivity"] = [round(ocf * scale - capex, 2) for scale in (.9, 1, 1.1)]
        item["checks"] = checks
    return companies, [dict(x._mapping) for x in announcements]


def issue(g, start, end, rows, industry_days, expected, edition="internal", estimated=False, indices=()):
    """Rows are trading-day observations. Retain real zero values, never impute."""
    rows = [r for r in rows if start <= r["date"] <= end]
    breadth = [r for r in rows if r.get("up_count") is not None and r.get("down_count") is not None]
    tv = [r for r in rows if r.get("total_turnover_yi") is not None]
    evidence = []
    def add(label, value, unit, sample, formula):
        evidence.append(dict(label=label, value=value, unit=unit, source="market_daily_facts",
                             start=sample[0]["date"], end=sample[-1]["date"], count=len(sample), formula=formula))

    question, verify = QUESTIONS[g]
    headline = "缺少可比较的上涨与下跌家数"
    summary = "当前交易日数据不足，暂不推断市场参与面。"
    scenarios = []
    if breadth:
        n = sum(x["up_count"] > x["down_count"] for x in breadth)
        add("上涨家数占优", n, "日", breadth, "计数(up_count > down_count)")
        headline = f"本期 {len(breadth)} 个交易日中，有 {n} 天上涨家数占优"
        if len(breadth) >= 2:
            first, last = breadth[0], breadth[-1]
            delta = last["up_count"] - first["up_count"]
            add("首尾上涨家数变化", delta, "家", breadth, f'{last["up_count"]} − {first["up_count"]}')
            summary = f'区间首尾（{first["date"][5:]} 至 {last["date"][5:]}），上涨家数由 {first["up_count"]:,} 家变为 {last["up_count"]:,} 家，单日波动较大，仍需观察连续性。'
            scenarios = [
                ["延续", "上涨占优的交易日占比维持在当前水平附近。"],
                ["改善", "下期上涨占优天数增加且日均成交额放大，支持参与面进一步扩散。"],
                ["反证", "下期上涨占优天数回落，即使指数走高，也需警惕行情集中在少数权重股。"],
            ]
    if tv:
        add("日均成交额", round(mean(r["total_turnover_yi"] for r in tv), 2), "亿元", tv, "均值(total_turnover_yi)")
    for key, label, unit in (("hs300_pe", "沪深300市盈率", "倍"), ("erp_pct", "股权风险溢价", "%")):
        valid = [r for r in rows if r.get(key) is not None]
        if valid and g != "weekly":
            add(label, valid[-1][key], unit, valid[-1:], key)
    limits = []
    benchmark = next((x for x in indices if x.get("symbol") == "sh000300"), None)
    if benchmark and benchmark.get("has_prev_close") and benchmark.get("base_close"):
        x = benchmark
        evidence.insert(0, dict(label="沪深300区间收益", value=x["period_pct"], unit="%", source="daily_bars · IDX_SH000300",
                                start=x["actual_start"], end=x["actual_end"], count=x["trading_days"],
                                formula=f"({x['end_close']} ÷ {x['base_close']} − 1) × 100"))
        if x["trading_days"] != expected:
            limits.append("指数仅按已入库行情的起止交易日计算。")
        if g != "weekly":
            tag = "月内" if g == "monthly" else "年内"
            headline = f"沪深300{tag}涨跌 {x['period_pct']:+.2f}%，最大回撤 {x['max_drawdown_pct']:.2f}%"
            evidence.insert(1, dict(label="区间最大回撤", value=x["max_drawdown_pct"], unit="%", source="daily_bars · IDX_SH000300",
                                    start=x["actual_start"], end=x["actual_end"], count=x["trading_days"],
                                    formula="期内每日收盘相对截至当日最高收盘的跌幅最小值"))
            if g == "monthly":
                summary = "把价格变化拆为盈利和估值两个问题。先核对同年盈利预期是否修正，再用最新经营数据检验。" + summary
                scenarios = [["基准", "盈利不变时，价格变化需由估值倍数解释。"],
                             ["改善", "盈利上修且回款同步改善，经营支撑增强。"],
                             ["反证", "利润增长但回款转弱，需要排查应收账款与一次性收益。"]]
            else:
                summary = "指数收益描述价格路径，未计入分红再投资。长期判断还需检验盈利、资本开支与股东回报。" + summary
                scenarios = [["基准", "估值不变时，长期价格回报取决于每股盈利增长。"],
                             ["改善", "再投资回报提升且现金转换率稳定，支持持续增长。"],
                             ["反证", "盈利增长依赖举债扩张且自由现金流持续下降，削弱增长质量判断。"]]
    else:
        limits.append("缺少沪深300起点前收或可复算数据，暂不列区间收益。")
    if estimated:
        limits.append("交易日历未获确认，分母按工作日估算。")
    if not expected or len(breadth) != expected or len(tv) != expected:
        limits.append("部分交易日盘面数据暂缺，统计仅涵盖已入库交易日。")
    if not expected or industry_days != expected:
        limits.append("行业日频数据未覆盖全期，本期暂不做行业主线排名。")
    if g != "weekly":
        limits.append("市场广度无法代替企业盈利与现金流证据。")
    participation = None
    matched = [r for r in breadth if r.get("total_turnover_yi") is not None
               and r["total_turnover_yi"] > 0 and r["up_count"] != r["down_count"]]
    groups = [[r["total_turnover_yi"] for r in matched
               if (r["up_count"] > r["down_count"]) == up] for up in (True, False)]
    if min(map(len, groups)) >= 2:
        up, down = map(median, groups)
        gap = round((up / down - 1) * 100, 2)
        add("两组成交额中位数差异", gap, "%", matched,
            f"上涨占优 {len(groups[0])} 日与下跌占优 {len(groups[1])} 日，剔除平局及无有效成交额日。"
            f"({up} ÷ {down} − 1) × 100")
        peak = max(r["total_turnover_yi"] for r in matched)
        trimmed = [[v for v in group if v < peak] for group in groups]
        robustness = "剔除最高成交额日后样本不足，无法判断结果是否稳健。"
        if min(map(len, trimmed)) >= 2:
            a, b = map(median, trimmed)
            diff = round((a / b - 1) * 100, 2)
            robustness = f"剔除最高成交额日（含并列）后，差异为 {diff:+.2f}%。"
            add("剔除峰值后差异", diff, "%", [r for r in matched if r["total_turnover_yi"] < peak],
                f"两组分别剔除全样本峰值 {peak} 亿元后，({a} ÷ {b} − 1) × 100")
        participation = dict(gap=gap, up=len(groups[0]), down=len(groups[1]),
            start=matched[0]["date"], end=matched[-1]["date"],
            conclusion=("上涨占优时交易更活跃" if gap > 0 else
                        "下跌占优时交易更活跃" if gap < 0 else "两组交易活跃度接近"),
            challenge=robustness + "成交放大也可能来自少数权重股。下期应复核行业成交集中度。")
    short = edition == "brief"
    public = dict(schema_version=3, granularity=g, edition=edition, as_of=end, period_start=start,
                  quality=dict(expected=expected, breadth=len(breadth), turnover=len(tv), industries=industry_days,
                               limits=limits, estimated=estimated),
                  evidence=evidence[:2] if short else evidence, thesis_updates=[],
                  research=dict(participation=None if short else participation, title=TITLES[g], headline=headline, question=question, summary=summary,
                                verify=verify, scenarios=[] if short else scenarios,
                                series=[[r["date"], r["up_count"], r["down_count"]] for r in breadth]))
    if edition == "internal":
        companies, announcements = personal(start, end)
        public["research"].update(companies=companies, announcements=announcements)
    return public


def historical(g, cutoff, edition):
    """Explicit as_of is a day-close research projection, never a saved later report."""
    from .periodic_data_ledger import get_industry_period_ranking, get_index_period_performance
    d = date.fromisoformat(cutoff)
    if d > date.today() or cutoff != d.isoformat():
        raise ValueError("研究截止日应为不晚于今天的 YYYY-MM-DD")
    start = {"weekly": d - timedelta(days=d.weekday()), "monthly": d.replace(day=1),
             "annual": d.replace(month=1, day=1)}[g].isoformat()
    rows = market_store.get_market_daily_facts(start, cutoff)
    ind = get_industry_period_ranking(start, cutoff, allow_network=False)
    expected, estimated = sessions(start, cutoff)
    indices = get_index_period_performance(start, cutoff, allow_network=False)["indices"]
    return issue(g, start, cutoff, rows, ind["days_covered"], expected, edition, estimated, indices)


def sessions(start, end):
    from .market_calendar import local_dates
    from bisect import bisect_left, bisect_right
    dates = local_dates()
    if dates and dates[0] <= start and dates[-1] >= end:
        return bisect_right(dates, end) - bisect_left(dates, start), False
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    weeks, tail = divmod(max(0, (b-a).days + 1), 7)
    return weeks * 5 + sum((a.weekday()+j) % 7 < 5 for j in range(tail)), True


def complete(facts, bounds):
    n = bounds["expected_days"]
    indices = facts.get("indices") or []
    return bool(n and bounds.get("is_period_closed") and len(indices) == 6
                and all(x.get("has_prev_close") and x.get("trading_days") == n for x in indices)
                and (facts.get("industries") or {}).get("days_covered") == n
                and len(facts.get("daily_observations", [])) == n
                and not sessions(bounds["review_start"], bounds["review_end"])[1])


def review_signal(signal, start, end, cutoff, recorded):
    """Evaluate only a named, ex-ante benchmark sign. Never infer a thesis from a return."""
    pending = {"verified": False, "status": "待验证" if end >= cutoff else "到期待复核"}
    if signal not in ("more_up", "more_down") or not recorded or recorded >= start:
        return pending
    pending["criterion"] = "下期上涨家数占优的天数" + ("超过" if signal == "more_up" else "少于") + "半数"
    if end >= cutoff:
        return pending
    count, estimated = sessions(start, end)
    rows = market_store.get_market_daily_facts(start, end)
    if estimated or not count or len(rows) != count or any(
        x.get("up_count") is None or x.get("down_count") is None for x in rows
    ):
        return {**pending, "status": "证据不足"}
    up = sum(x["up_count"] > x["down_count"] for x in rows)
    supported = up * 2 > count if signal == "more_up" else up * 2 < count
    return {**pending, "verified": True, "status": "信号获支持" if supported else "信号被证伪",
            "outcome": f"{up}/{count} 日"}
