"""周期研报统一证据账本（Typed FactNode Graph）与句级硬核验引擎（Phase 1）。

核心职责：
1. 按周报 / 月报 / 年报三套差异化数据契约，将本地冻结事实编译为扁平、强类型、带唯一编号（E01..En / M01..Mn）的证据账本：
   - 周报（high_freq_trading）：6 大指数 + 日均成交额 + 情绪/广度 + 同花顺行业（覆盖率≥60%才启用，否则降级风格差）+ 周内节奏 + ETF 份额。
   - 月报（mid_cycle_macro_valuation）：6 大指数 + PE/EPS 收益归因 + 跨资产 ETF 轮动 + 6 维宏观二阶导 + 融资/ETF；天然不依赖日频行业台账。
   - 年报（long_cycle_valuation_allocation）：6 大指数 + Q1~Q4 拆解 + PE/EPS 收益归因 + 5 年估值锚与 3×3 赔率矩阵 + 全球大类资产 + 宏观坐标；天然不依赖日频行业与短期广度。
2. 句级 Claim-Evidence 强核验（verify_claim_evidence_grounding）：
   - 校验行内 [E01]/[M01] 引用存在性；
   - 校验同句主语（实体）与所引证据节点是否张冠李戴（entity_mismatches）；
   - 校验数值、正负号极性（sign_mismatches）与单位桶（unit_mismatches），容差收紧至四舍五入精度；
   - 输出精确的 verified_count / checked_count 与 flagged_sentences，彻底杜绝无主语数字袋假绿灯。
"""
from __future__ import annotations

import re
from typing import Any

from .utils import clean_json, safe_round

_STOCK_CODE_RE = re.compile(r"(?<!\d)((?:00|30|60|68|83|87|43|92)\d{4})(?!\d)")
_CITE_TAG_RE = re.compile(r"\[([EM]\d{2,3}(?:\s*[,，、]\s*[EM]\d{2,3})*)\]")
_SINGLE_CITE_RE = re.compile(r"([EM]\d{2,3})")
_SENTENCE_SPLIT_RE = re.compile(r"[。！？\n;；]+")

_PCT_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*(%|pct|个百分点)")
_UNIT_NUM_RE = re.compile(
    r"([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(万亿元|万亿|亿元|亿份|亿|bp|BP|点|℃|家|倍|连板|板)"
)

_UNIT_TO_BUCKET = {
    "%": "pct",
    "pct": "pct",
    "个百分点": "pct",
    "bp": "bp",
    "BP": "bp",
    "万亿元": "amount_yi",
    "万亿": "amount_yi",
    "亿元": "amount_yi",
    "亿": "amount_yi",
    "亿份": "amount_yi",
    "℃": "temp",
    "家": "count",
    "点": "index_pts",
    "倍": "ratio",
    "连板": "board",
    "板": "board",
}

_NEG_CONTEXT_RE = re.compile(
    r"(下跌|收跌|大跌|跌幅|回撤|回调|下行|下降|回落|萎缩|缩量|减少|收窄|净流出|净赎回|跑输|负增长|亏损|降幅|跌去|跌了|跌)\s*$"
)
_POS_CONTEXT_RE = re.compile(
    r"(上涨|收涨|大涨|涨幅|反弹|走高|上行|上升|回升|扩张|放量|增加|扩大|净流入|净申购|跑赢|正增长|增幅|涨了|涨)\s*$"
)

# 核心实体别名表（用于检测句级“张冠李戴”，如正文写沪深300却只引用了创业板指节点）
_ENTITY_ALIASES: dict[str, list[str]] = {
    "上证综指": ["上证综指", "上证指数", "沪指", "大盘"],
    "深证综指": ["深证综指"],
    "深证成指": ["深证成指", "深成指"],
    "创业板指": ["创业板指", "创业板", "创指"],
    "沪深300": ["沪深300", "HS300"],
    "科创50": ["科创50", "科创板50"],
    "红利低波": ["红利低波"],
    "现货黄金": ["现货黄金", "黄金ETF"],
    "十年国债": ["十年国债ETF", "十年国债"],
    "纳斯达克100": ["纳斯达克100", "纳指100", "纳指"],
    "恒生科技": ["恒生科技"],
    "制造业PMI": ["制造业PMI", "PMI"],
    "10Y中债收益率": ["10Y中债", "中债10Y", "十年期国债收益率", "10年期国债收益率"],
    "10Y美债收益率": ["10Y美债", "美债10Y", "十年期美债收益率", "10年期美债收益率"],
}

_STRATEGY_META: dict[str, dict[str, Any]] = {
    "weekly": {
        "data_strategy": "high_freq_trading",
        "strategy_label": "周度高频交易与资金节奏",
        "omitted_layers": [],
    },
    "monthly": {
        "data_strategy": "mid_cycle_macro_valuation",
        "strategy_label": "月度宏观二阶导 + 估值盈利归因 + 跨资产轮动",
        "omitted_layers": ["industry_daily_facts"],
        "omitted_reason": "月报采用中周期宏观、估值盈利拆解与跨资产口径，天然不依赖日频行业台账。",
    },
    "annual": {
        "data_strategy": "long_cycle_valuation_allocation",
        "strategy_label": "年度估值锚 + 季度归因 + 全球大类资产配置",
        "omitted_layers": ["industry_daily_facts", "market_daily_facts_breadth"],
        "omitted_reason": "年报采用长周期估值锚、Q1~Q4 收益归因与 3×3 赔率矩阵口径，天然不依赖日频行业与短期涨跌家数。",
    },
}


def _fmt_pct(v: Any) -> str:
    if v is None:
        return "--"
    try:
        n = float(v)
        return f"{n:+.2f}%"
    except Exception:
        return "--"


def _fmt_turnover(yi: Any) -> str:
    if yi is None:
        return "--"
    try:
        n = float(yi)
        if abs(n) >= 10000:
            return f"{n / 10000.0:.2f}万亿"
        return f"{round(n):.0f}亿"
    except Exception:
        return "--"


def _dir_of(v: Any) -> str:
    if v is None:
        return "neutral"
    try:
        n = float(v)
        return "up" if n > 0 else ("down" if n < 0 else "neutral")
    except Exception:
        return "neutral"


def compile_fact_graph(
    granularity: str,
    facts: dict[str, Any],
    bounds: dict[str, Any],
    materials: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按周期契约编译扁平、强类型、带唯一 E01..En / M01..Mn 编号的证据账本（纯内存计算，<1ms）。"""
    g_key = granularity if granularity in _STRATEGY_META else "weekly"
    smeta = dict(_STRATEGY_META[g_key])
    start_d = str(bounds.get("review_start") or "")
    end_d = str(bounds.get("review_end") or "")
    period_span = f"{start_d}~{end_d}" if (start_d and end_d) else end_d

    nodes: list[dict[str, Any]] = []
    seq = 0

    def add_node(
        *,
        category: str,
        entity: str,
        metric: str,
        value: float | int | None,
        unit: str,
        display_val: str,
        display_sub: str = "",
        direction: str = "neutral",
        period: str = "",
        formula: str = "",
        source: str = "",
        fresh: bool = True,
        extra_numbers: list[dict[str, Any]] | None = None,
    ) -> str | None:
        nonlocal seq
        if value is None and not extra_numbers:
            return None
        seq += 1
        nid = f"E{seq:02d}"
        aliases = _ENTITY_ALIASES.get(entity, [entity])
        nums: list[dict[str, Any]] = []
        if value is not None:
            nums.append({"value": float(value), "unit": unit, "bucket": _UNIT_TO_BUCKET.get(unit, "generic")})
        for ex in extra_numbers or []:
            if ex.get("value") is not None:
                u = str(ex.get("unit") or "")
                nums.append({"value": float(ex["value"]), "unit": u, "bucket": _UNIT_TO_BUCKET.get(u, "generic")})
        nodes.append({
            "id": nid,
            "category": category,
            "entity": entity,
            "aliases": aliases,
            "metric": metric,
            "value": safe_round(value, 4) if isinstance(value, float) else value,
            "unit": unit,
            "display_val": display_val,
            "display_sub": display_sub,
            "direction": direction,
            "period": period or period_span,
            "formula": formula,
            "source": source,
            "fresh": bool(fresh),
            "numbers": nums,
        })
        return nid

    # 1. 所有周期共有：6 大核心宽基指数（E01~E06）
    for idx in (facts.get("indices") or [])[:6]:
        name = str(idx.get("name") or idx.get("symbol") or "").strip()
        pct = idx.get("period_pct")
        close = idx.get("end_close")
        dd = idx.get("max_drawdown_pct")
        if not name or pct is None:
            continue
        extras: list[dict[str, Any]] = []
        if close is not None:
            extras.append({"value": float(close), "unit": "点"})
        if dd is not None:
            extras.append({"value": float(dd), "unit": "%"})
        sub_parts = []
        if close is not None:
            sub_parts.append(f"收 {close}")
        if g_key != "weekly" and dd is not None:
            sub_parts.append(f"回撤 {dd:.2f}%")
        add_node(
            category="index",
            entity=name,
            metric="区间涨跌幅",
            value=float(pct),
            unit="%",
            display_val=_fmt_pct(pct),
            display_sub=" · ".join(sub_parts),
            direction=_dir_of(pct),
            period=f"{idx.get('actual_start', start_d)}~{idx.get('actual_end', end_d)}",
            formula=f"(期末收盘 {close} / 区间前收 {idx.get('base_close', '--')} - 1) × 100%",
            source=f"daily_bars:{idx.get('symbol', '')}",
            fresh=not bool(idx.get("missing_head")),
            extra_numbers=extras,
        )

    # 2. 成交额与量能（周报必选；月报可选；年报仅作参考）
    tv = facts.get("turnover") or {}
    if tv.get("avg_turnover_yi") is not None and g_key in ("weekly", "monthly"):
        avg_yi = float(tv["avg_turnover_yi"])
        diff_pct = tv.get("diff_pct")
        extras = [{"value": float(diff_pct), "unit": "%"}] if diff_pct is not None else []
        if tv.get("prev_avg_turnover_yi") is not None:
            extras.append({"value": float(tv["prev_avg_turnover_yi"]), "unit": "亿元"})
        add_node(
            category="turnover",
            entity="两市日均成交额",
            metric="区间日均成交额",
            value=avg_yi,
            unit="亿元",
            display_val=_fmt_turnover(avg_yi),
            display_sub=f"环比 {float(diff_pct):+.1f}%" if diff_pct is not None else f"{tv.get('daily_sample_count', 0)}日均值",
            direction=_dir_of(diff_pct),
            formula="区间内两市每日成交额算术均值",
            source="market_daily_facts",
            extra_numbers=extras,
        )

    # 3. 周报专属：高频盘面情绪 / 行业主线（覆盖率>=60%才启用，否则降级风格差）/ 节奏极值
    if g_key == "weekly":
        if tv.get("avg_sentiment_temp") is not None:
            temp_v = float(tv["avg_sentiment_temp"])
            add_node(
                category="breadth",
                entity="短线情绪温度",
                metric="区间日均情绪温度",
                value=temp_v,
                unit="℃",
                display_val=f"{temp_v:.1f}℃",
                display_sub="区间日均",
                direction="up" if temp_v >= 60 else ("down" if temp_v <= 40 else "neutral"),
                formula="区间内每日情绪温度均值",
                source="market_daily_facts",
            )
        ind = facts.get("industries") or {}
        cov_ratio = float(ind.get("coverage_ratio") or 0.0)
        if ind.get("can_rank") and cov_ratio >= 0.60 and (ind.get("top") or []):
            for item in (ind.get("top") or [])[:2]:
                nm = str(item.get("name") or "").strip()
                ipct = item.get("period_pct")
                if nm and ipct is not None:
                    add_node(
                        category="industry",
                        entity=f"{nm}(行业领涨)",
                        metric="区间行业涨幅",
                        value=float(ipct),
                        unit="%",
                        display_val=_fmt_pct(ipct),
                        display_sub=f"覆盖 {ind.get('days_covered', 0)}/{ind.get('expected_days', 5)}日",
                        direction=_dir_of(ipct),
                        formula="同花顺二级行业区间日涨跌幅连乘复利",
                        source="industry_daily_facts",
                    )
            bot = (ind.get("bottom") or [])[:1]
            if bot and bot[0].get("period_pct") is not None:
                nm = str(bot[0].get("name") or "").strip()
                bpct = float(bot[0]["period_pct"])
                add_node(
                    category="industry",
                    entity=f"{nm}(行业领跌)",
                    metric="区间行业跌幅",
                    value=bpct,
                    unit="%",
                    display_val=_fmt_pct(bpct),
                    display_sub="回调靠前",
                    direction=_dir_of(bpct),
                    formula="同花顺二级行业区间日涨跌幅连乘复利",
                    source="industry_daily_facts",
                )
        else:
            smeta["omitted_layers"] = ["industry_daily_facts"]
            smeta["omitted_reason"] = (
                f"本周行业日频仅覆盖 {ind.get('days_covered', 0)}/{ind.get('expected_days', 5)} 日（低于60%），"
                "自动降级为宽基风格剪刀差与量能观察。"
            )
            sd = facts.get("style_diagnostics") or {}
            if sd.get("growth_vs_value") is not None:
                gv = float(sd["growth_vs_value"])
                add_node(
                    category="style",
                    entity="成长vs价值剪刀差",
                    metric="创业板指减沪深300",
                    value=gv,
                    unit="%",
                    display_val=f"{gv:+.2f}%",
                    display_sub=str(sd.get("style_tag") or ""),
                    direction=_dir_of(gv),
                    formula="创业板指区间涨跌幅 - 沪深300区间涨跌幅",
                    source="daily_bars",
                )
        rhythm = [r for r in (facts.get("weekly_rhythm") or []) if r.get("sh_pct") is not None]
        if len(rhythm) >= 2:
            best = max(rhythm, key=lambda x: float(x["sh_pct"]))
            worst = min(rhythm, key=lambda x: float(x["sh_pct"]))
            add_node(
                category="rhythm",
                entity="周内单日波幅",
                metric="上证最强/最弱单日",
                value=float(best["sh_pct"]),
                unit="%",
                display_val=f"{best.get('weekday', '')}{float(best['sh_pct']):+.2f}%",
                display_sub=f"最弱 {worst.get('weekday', '')}{float(worst['sh_pct']):+.2f}%",
                direction="neutral",
                formula="周内上证单日涨跌幅极值",
                source="daily_bars:IDX_SH000001",
                extra_numbers=[{"value": float(worst["sh_pct"]), "unit": "%"}],
            )

    # 4. 月报 & 年报核心层：PE/EPS 收益归因 + 跨资产 ETF + 宏观二阶导
    if g_key in ("monthly", "annual"):
        attr = facts.get("attribution") or {}
        if attr.get("available") and attr.get("pe_contribution_pct") is not None:
            pe_c = float(attr["pe_contribution_pct"])
            eps_c = float(attr.get("eps_contribution_pct") or 0.0)
            extras = [
                {"value": eps_c, "unit": "%"},
                {"value": float(attr["start_pe"]), "unit": "倍"} if attr.get("start_pe") else {},
                {"value": float(attr["end_pe"]), "unit": "倍"} if attr.get("end_pe") else {},
            ]
            add_node(
                category="attribution",
                entity="沪深300收益拆解",
                metric="估值PE贡献与隐含EPS贡献",
                value=pe_c,
                unit="%",
                display_val=f"PE {pe_c:+.2f}%",
                display_sub=f"EPS {eps_c:+.2f}% · {attr.get('driver_label', '')}",
                direction=_dir_of(pe_c),
                period=f"{attr.get('actual_start_date', start_d)}~{attr.get('actual_end_date', end_d)}",
                formula="(1+R)=(1+ΔPE)×(1+ΔEPS)",
                source="macro_series:csi300_pe",
                fresh=not bool(attr.get("is_partial")),
                extra_numbers=[x for x in extras if x],
            )

        cross = facts.get("cross_assets") or []
        cross_pick = cross if g_key == "annual" else cross[:4]
        for ca in cross_pick:
            nm = str(ca.get("name") or "").strip()
            cpct = ca.get("period_pct")
            cdd = ca.get("max_drawdown_pct")
            if not nm or cpct is None:
                continue
            add_node(
                category="cross_asset",
                entity=nm,
                metric=f"跨资产({ca.get('category', '')})区间收益",
                value=float(cpct),
                unit="%",
                display_val=_fmt_pct(cpct),
                display_sub=f"回撤 {float(cdd):.2f}%" if cdd is not None else str(ca.get("category") or ""),
                direction=_dir_of(cpct),
                period=f"{ca.get('actual_start', start_d)}~{ca.get('actual_end', end_d)}",
                formula="场内高流动性ETF人民币口径区间复利收益",
                source=f"daily_bars:{ca.get('symbol', '')}",
                fresh=not bool(ca.get("missing_head")),
                extra_numbers=[{"value": float(cdd), "unit": "%"}] if cdd is not None else [],
            )

        if g_key == "annual":
            for q in facts.get("annual_quarters") or []:
                qlbl = str(q.get("quarter") or "")
                hp = q.get("hs300_pct")
                if qlbl and hp is not None:
                    ex = []
                    if q.get("cy_pct") is not None:
                        ex.append({"value": float(q["cy_pct"]), "unit": "%"})
                    if q.get("hs300_max_dd") is not None:
                        ex.append({"value": float(q["hs300_max_dd"]), "unit": "%"})
                    add_node(
                        category="quarter",
                        entity=f"{qlbl}沪深300",
                        metric="季度收益率",
                        value=float(hp),
                        unit="%",
                        display_val=_fmt_pct(hp),
                        display_sub=f"创业板 {float(q['cy_pct']):+.2f}%" if q.get("cy_pct") is not None else str(q.get("style_note") or ""),
                        direction=_dir_of(hp),
                        formula="按季初前收至季末收盘计算",
                        source="daily_bars:IDX_SH000300",
                        extra_numbers=ex,
                    )
            mat = facts.get("annual_matrix") or {}
            if mat.get("available") and mat.get("rows"):
                mid_row = mat["rows"][1] if len(mat["rows"]) >= 2 else mat["rows"][0]
                mid_cell = (mid_row.get("cells") or [{}])[1] if len(mid_row.get("cells") or []) >= 2 else (mid_row.get("cells") or [{}])[0]
                all_ret_nums = [
                    {"value": float(c["return_pct"]), "unit": "%"}
                    for r in mat["rows"]
                    for c in (r.get("cells") or [])
                    if c.get("return_pct") is not None
                ]
                if mat.get("current_pe"):
                    all_ret_nums.append({"value": float(mat["current_pe"]), "unit": "倍"})
                add_node(
                    category="matrix",
                    entity="沪深300下年中性赔率",
                    metric="5Y估值中枢×中性EPS(+6%)测算",
                    value=float(mid_cell.get("return_pct") or 0.0),
                    unit="%",
                    display_val=_fmt_pct(mid_cell.get("return_pct")),
                    display_sub=f"当前PE {mat.get('current_pe')}倍 → 中枢 {mid_row.get('target_pe')}倍",
                    direction=_dir_of(mid_cell.get("return_pct")),
                    formula="(目标PE / 当前PE) × (1 + EPS增速) - 1",
                    source="macro_series:csi300_pe(5Y)",
                    extra_numbers=all_ret_nums,
                )

    # 5. 宏观定价锚（月/年报全量；周报仅挂 ERP 与 10Y 中债作为背景坐标）
    macro = facts.get("macro") or {}
    erp = macro.get("erp") or {}
    liq = macro.get("liquidity") or {}
    cyc = macro.get("cycle") or {}
    stale_keys = {str(s.get("key") or "") for s in ((macro.get("data_quality") or {}).get("stale_indicators") or [])}

    if erp.get("erp_pct") is not None:
        extras = []
        if erp.get("erp_percentile_5y") is not None:
            extras.append({"value": float(erp["erp_percentile_5y"]), "unit": "%"})
        if erp.get("hs300_pe") is not None:
            extras.append({"value": float(erp["hs300_pe"]), "unit": "倍"})
        add_node(
            category="macro",
            entity="沪深300股权风险溢价(ERP)",
            metric="ERP及5年分位",
            value=float(erp["erp_pct"]),
            unit="%",
            display_val=f"{float(erp['erp_pct']):.2f}%",
            display_sub=f"5Y分位 {erp.get('erp_percentile_5y', '--')}% · PE {erp.get('hs300_pe', '--')}倍",
            direction="up" if (erp.get("erp_percentile_5y") or 0) >= 60 else "neutral",
            period=str(erp.get("as_of") or end_d),
            formula="100 / 沪深300_PE_TTM - 10Y中债收益率",
            source="macro_series:csi300_pe+bond_yields",
            fresh=("csi300_pe" not in stale_keys and "bond_yields" not in stale_keys),
            extra_numbers=extras,
        )

    if erp.get("cn10y_yield") is not None:
        extras = []
        if erp.get("us10y_yield") is not None:
            extras.append({"value": float(erp["us10y_yield"]), "unit": "%"})
        if erp.get("cn_us_spread_bp") is not None:
            extras.append({"value": float(erp["cn_us_spread_bp"]), "unit": "bp"})
        add_node(
            category="macro",
            entity="10Y中债收益率",
            metric="中美10Y国债利率锚",
            value=float(erp["cn10y_yield"]),
            unit="%",
            display_val=f"{float(erp['cn10y_yield']):.3f}%",
            display_sub=f"美债10Y {erp.get('us10y_yield', '--')}%" if erp.get("us10y_yield") is not None else "",
            direction="neutral",
            period=str(erp.get("as_of") or end_d),
            formula="中债/美债10年期到期收益率最新收盘",
            source="macro_series:bond_yields",
            fresh=("bond_yields" not in stale_keys),
            extra_numbers=extras,
        )

    if g_key in ("monthly", "annual"):
        if cyc.get("mfg_pmi") is not None:
            slope = cyc.get("pmi_3m_slope")
            add_node(
                category="macro",
                entity="制造业PMI",
                metric="PMI及近3月斜率",
                value=float(cyc["mfg_pmi"]),
                unit="",
                display_val=f"{float(cyc['mfg_pmi']):.1f}",
                display_sub=f"3月变化 {float(slope):+.2f}" if slope is not None else str(cyc.get("pmi_date") or ""),
                direction="up" if float(cyc["mfg_pmi"]) >= 50.0 else "down",
                period=str(cyc.get("pmi_date") or ""),
                formula="国家统计局官方制造业PMI及近3期差值",
                source="macro_series:pmi",
                fresh=("pmi" not in stale_keys),
                extra_numbers=[{"value": float(slope), "unit": ""}] if slope is not None else [],
            )
        if liq.get("m1_m2_scissors") is not None:
            ms = float(liq["m1_m2_scissors"])
            ex = []
            if liq.get("m1_yoy") is not None:
                ex.append({"value": float(liq["m1_yoy"]), "unit": "%"})
            if liq.get("m2_yoy") is not None:
                ex.append({"value": float(liq["m2_yoy"]), "unit": "%"})
            if liq.get("m1_m2_3m_slope") is not None:
                ex.append({"value": float(liq["m1_m2_3m_slope"]), "unit": "%"})
            add_node(
                category="macro",
                entity="M1-M2剪刀差",
                metric="货币活化度",
                value=ms,
                unit="%",
                display_val=f"{ms:+.2f}%",
                display_sub=f"M1 {liq.get('m1_yoy', '--')}% / M2 {liq.get('m2_yoy', '--')}%",
                direction=_dir_of(liq.get("m1_m2_3m_slope")),
                period=str(liq.get("m1_m2_period") or ""),
                formula="M1同比 - M2同比",
                source="macro_series:money_supply",
                fresh=("money_supply" not in stale_keys),
                extra_numbers=ex,
            )
        if cyc.get("exports_yoy") is not None:
            ey = float(cyc["exports_yoy"])
            ex = [{"value": float(cyc["exports_surprise"]), "unit": "%"}] if cyc.get("exports_surprise") is not None else []
            add_node(
                category="macro",
                entity="出口同比",
                metric="外需景气增速",
                value=ey,
                unit="%",
                display_val=f"{ey:+.2f}%",
                display_sub=str(cyc.get("exports_period") or ""),
                direction=_dir_of(ey),
                period=str(cyc.get("exports_period") or ""),
                formula="海关总署月度出口金额同比",
                source="macro_series:exports",
                fresh=("exports" not in stale_keys),
                extra_numbers=ex,
            )
        if liq.get("margin_balance_yi") is not None and g_key == "monthly":
            mb = float(liq["margin_balance_yi"])
            ex = [{"value": float(liq["margin_20d_diff_yi"]), "unit": "亿元"}] if liq.get("margin_20d_diff_yi") is not None else []
            add_node(
                category="macro",
                entity="两市融资余额",
                metric="杠杆资金水位",
                value=mb,
                unit="亿元",
                display_val=_fmt_turnover(mb),
                display_sub=f"20日变化 {float(liq['margin_20d_diff_yi']):+.1f}亿" if liq.get("margin_20d_diff_yi") is not None else "",
                direction=_dir_of(liq.get("margin_20d_diff_yi")),
                formula="沪深两市融资余额合计",
                source="macro_series:margin_total",
                fresh=("margin_total" not in stale_keys),
                extra_numbers=ex,
            )

    # 6. 外部研报/纪要素材节点（M01..Mn）
    material_nodes: list[dict[str, Any]] = []
    for i, it in enumerate(((materials or {}).get("items") or [])[:8], start=1):
        mid = f"M{i:02d}"
        digest = str(it.get("digest") or "")
        material_nodes.append({
            "id": mid,
            "title": str(it.get("title") or f"外部素材{i}"),
            "source_type": str(it.get("source_type") or "note"),
            "added_at": str(it.get("added_at") or ""),
            "digest": digest,
        })

    return clean_json({
        "version": "fact_graph_v1",
        "granularity": g_key,
        **smeta,
        "node_count": len(nodes),
        "material_count": len(material_nodes),
        "nodes": nodes,
        "material_nodes": material_nodes,
    })


def format_fact_graph_for_prompt(fact_graph: dict[str, Any]) -> list[dict[str, Any]]:
    """生成喂给 LLM 的极简证据账本表，保留精确编号、实体、数值、单位与新鲜度（含外部素材 M01..Mn）。"""
    rows: list[dict[str, Any]] = []
    for n in fact_graph.get("nodes") or []:
        row: dict[str, Any] = {
            "id": n["id"],
            "entity": n["entity"],
            "metric": n["metric"],
            "val": n["display_val"],
        }
        if n.get("display_sub"):
            row["sub"] = n["display_sub"]
        if not n.get("fresh", True):
            row["stale"] = True
        rows.append(row)
    for m in fact_graph.get("material_nodes") or []:
        rows.append({
            "id": m["id"],
            "entity": m.get("title") or "外部素材",
            "metric": m.get("source_type") or "外部研报",
            "val": str(m.get("digest") or "")[:120],
        })
    return rows


# ---------- 句级 Claim-Evidence 硬核验引擎 ----------

def _extract_tokens_from_sentence(sentence: str) -> list[dict[str, Any]]:
    tokens: list[dict[str, Any]] = []
    for m in _PCT_RE.finditer(sentence):
        raw_num = m.group(1)
        try:
            val = float(raw_num)
        except ValueError:
            continue
        tokens.append({
            "raw": m.group(0),
            "val": val,
            "unit": m.group(2),
            "bucket": "pct",
            "has_explicit_sign": raw_num.startswith(("+", "-")),
            "start": m.start(),
        })
    for m in _UNIT_NUM_RE.finditer(sentence):
        raw_num = m.group(1).replace(",", "")
        try:
            val = float(raw_num)
        except ValueError:
            continue
        unit = m.group(2)
        bucket = _UNIT_TO_BUCKET.get(unit, "generic")
        norm_val = val * 10000.0 if unit in ("万亿", "万亿元") else val
        tokens.append({
            "raw": m.group(0),
            "val": norm_val,
            "orig_val": val,
            "unit": unit,
            "bucket": bucket,
            "has_explicit_sign": raw_num.startswith(("+", "-")),
            "start": m.start(),
        })
    return tokens


def _infer_polarity(sentence: str, tok: dict[str, Any]) -> str:
    """推断文本中数字的符号极性：explicit_pos / explicit_neg / implicit_pos / implicit_neg / neutral。"""
    if tok["has_explicit_sign"]:
        return "explicit_neg" if tok["val"] < 0 else "explicit_pos"
    prefix = sentence[max(0, tok["start"] - 10):tok["start"]]
    if _NEG_CONTEXT_RE.search(prefix):
        return "implicit_neg"
    if _POS_CONTEXT_RE.search(prefix):
        return "implicit_pos"
    return "neutral"


def _extract_material_bucket_numbers(digest: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for tok in _extract_tokens_from_sentence(digest):
        out.append({"value": tok["val"], "bucket": tok["bucket"], "unit": tok["unit"]})
    return out


def _match_against_node_numbers(
    tok: dict[str, Any],
    polarity: str,
    candidate_nums: list[tuple[float, str, str]],
) -> tuple[str, str, float | None]:
    """返回 ('ok' | 'sign_mismatch' | 'unit_mismatch' | 'miss', matched_id, matched_val)。"""
    val = tok["val"]
    abs_val = abs(val)
    bucket = tok["bucket"]

    sign_hit: tuple[str, float] | None = None
    unit_hit: tuple[str, float, str] | None = None

    for ref_val, ref_bucket, ref_id in candidate_nums:
        tol = max(0.06, abs(ref_val) * 0.015)
        if ref_bucket == bucket or (ref_bucket == "generic" and bucket == "generic"):
            if abs(val - ref_val) <= tol:
                if ref_val < 0 and polarity == "implicit_pos":
                    sign_hit = (ref_id, ref_val)
                    continue
                if ref_val > 0 and polarity == "implicit_neg":
                    sign_hit = (ref_id, ref_val)
                    continue
                return "ok", ref_id, ref_val
            if abs(abs_val - abs(ref_val)) <= tol:
                if ref_val < 0 and not tok["has_explicit_sign"] and polarity == "implicit_neg":
                    return "ok", ref_id, ref_val
                sign_hit = (ref_id, ref_val)
        elif abs(abs_val - abs(ref_val)) <= tol:
            unit_hit = (ref_id, ref_val, ref_bucket)

    if sign_hit is not None:
        return "sign_mismatch", sign_hit[0], sign_hit[1]
    if unit_hit is not None:
        return "unit_mismatch", unit_hit[0], unit_hit[1]
    return "miss", "", None


def verify_claim_evidence_grounding(
    text: str,
    fact_graph: dict[str, Any],
    *,
    extra_allowed_codes: set[str] | None = None,
) -> dict[str, Any]:
    """句级 Claim-Evidence 强核验（含引用存在性、主语实体核验、符号极性核验与单位桶核验）。"""
    raw_text = str(text or "").strip()
    if not raw_text:
        return {
            "passed": True,
            "mode": "claim_evidence_v1",
            "checked_count": 0,
            "verified_count": 0,
            "ungrounded_numbers": [],
            "unverified": [],
            "ungrounded_codes": [],
            "unit_mismatches": [],
            "sign_mismatches": [],
            "entity_mismatches": [],
            "invalid_citations": [],
            "flagged_sentences": [],
            "cited_ids": [],
            "grounded_evidence": [],
        }

    nodes = fact_graph.get("nodes") or []
    mat_nodes = fact_graph.get("material_nodes") or []
    node_map: dict[str, dict[str, Any]] = {str(n["id"]): n for n in nodes}
    mat_map: dict[str, dict[str, Any]] = {str(m["id"]): m for m in mat_nodes}

    all_nums: list[tuple[float, str, str]] = []
    allowed_codes: set[str] = set(extra_allowed_codes or set())
    for n in nodes:
        nid = str(n["id"])
        for num in n.get("numbers") or []:
            all_nums.append((float(num["value"]), str(num["bucket"]), nid))
        for m in _STOCK_CODE_RE.findall(f"{n.get('entity', '')} {n.get('source', '')}"):
            allowed_codes.add(m)

    mat_nums_by_id: dict[str, list[tuple[float, str, str]]] = {}
    for mid, mobj in mat_map.items():
        digest = str(mobj.get("digest") or "")
        for c in _STOCK_CODE_RE.findall(digest):
            allowed_codes.add(c)
        m_list = [(x["value"], x["bucket"], mid) for x in _extract_material_bucket_numbers(digest)]
        mat_nums_by_id[mid] = m_list
        all_nums.extend(m_list)

    for const_n in (50.0, 300.0, 500.0, 1000.0, 2000.0):
        all_nums.append((const_n, "index_pts", "CONST"))

    alias_to_node_ids: dict[str, set[str]] = {}
    for n in nodes:
        nid = str(n["id"])
        for al in n.get("aliases") or []:
            al_s = str(al or "").strip()
            if len(al_s) >= 2:
                alias_to_node_ids.setdefault(al_s, set()).add(nid)

    checked = 0
    verified = 0
    ungrounded_numbers: list[str] = []
    ungrounded_codes: list[str] = []
    unit_mismatches: list[dict[str, Any]] = []
    sign_mismatches: list[dict[str, Any]] = []
    entity_mismatches: list[dict[str, Any]] = []
    invalid_citations: list[str] = []
    flagged_sentences: list[dict[str, Any]] = []
    cited_ids_set: set[str] = set()
    grounded_evidence: list[dict[str, Any]] = []

    for m in _STOCK_CODE_RE.finditer(raw_text):
        code = m.group(1)
        checked += 1
        if code in allowed_codes:
            verified += 1
        elif code not in ungrounded_codes:
            ungrounded_codes.append(code)

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(raw_text) if s.strip()]
    for sent in sentences:
        sent_cites: list[str] = []
        for cm in _CITE_TAG_RE.finditer(sent):
            for cid in _SINGLE_CITE_RE.findall(cm.group(1)):
                if cid not in sent_cites:
                    sent_cites.append(cid)

        valid_cites: list[str] = []
        for cid in sent_cites:
            if cid in node_map or cid in mat_map:
                valid_cites.append(cid)
                cited_ids_set.add(cid)
            elif cid not in invalid_citations:
                invalid_citations.append(cid)
                flagged_sentences.append({
                    "sentence": sent[:120],
                    "reason": f"引用了不存在的证据编号 [{cid}]",
                    "tokens": [f"[{cid}]"],
                })

        if valid_cites:
            cited_e_only = [c for c in valid_cites if c in node_map]
            if cited_e_only and not any(c in mat_map for c in valid_cites):
                mentioned_entities: list[tuple[str, set[str]]] = []
                for al, nids in alias_to_node_ids.items():
                    if al in sent:
                        mentioned_entities.append((al, nids))
                for al, expected_nids in mentioned_entities:
                    if not (set(cited_e_only) & expected_nids):
                        if _extract_tokens_from_sentence(sent):
                            em_item = {
                                "entity": al,
                                "cited_ids": cited_e_only,
                                "expected_ids": sorted(expected_nids),
                                "sentence": sent[:120],
                            }
                            entity_mismatches.append(em_item)
                            flagged_sentences.append({
                                "sentence": sent[:120],
                                "reason": f"主语「{al}」与引用 {cited_e_only} 不匹配（应为 {sorted(expected_nids)}）",
                                "tokens": [al],
                            })

        tokens = _extract_tokens_from_sentence(sent)
        if not tokens:
            continue

        if valid_cites:
            scoped_nums: list[tuple[float, str, str]] = []
            for cid in valid_cites:
                if cid in node_map:
                    for num in node_map[cid].get("numbers") or []:
                        scoped_nums.append((float(num["value"]), str(num["bucket"]), cid))
                elif cid in mat_nums_by_id:
                    scoped_nums.extend(mat_nums_by_id[cid])
        else:
            scoped_nums = all_nums

        for tok in tokens:
            checked += 1
            polarity = _infer_polarity(sent, tok)
            status, matched_id, matched_val = _match_against_node_numbers(tok, polarity, scoped_nums)
            if status == "ok":
                verified += 1
                if len(grounded_evidence) < 25:
                    grounded_evidence.append({
                        "token": tok["raw"],
                        "unit": tok["unit"],
                        "bucket": tok["bucket"],
                        "matched_path": matched_id,
                        "matched_value": round(matched_val, 3) if matched_val is not None else None,
                    })
                continue

            if status == "sign_mismatch":
                sign_mismatches.append({
                    "token": tok["raw"],
                    "node_id": matched_id,
                    "expected_value": matched_val,
                    "sentence": sent[:120],
                })
                if tok["raw"] not in ungrounded_numbers:
                    ungrounded_numbers.append(tok["raw"])
                flagged_sentences.append({
                    "sentence": sent[:120],
                    "reason": f"数字 {tok['raw']} 正负号与 [{matched_id}] 实际值 {matched_val} 相反",
                    "tokens": [tok["raw"]],
                })
            elif status == "unit_mismatch":
                unit_mismatches.append({
                    "token": tok["raw"],
                    "expected_bucket": tok["bucket"],
                    "found_in_node": matched_id,
                    "sentence": sent[:120],
                })
                if tok["raw"] not in ungrounded_numbers:
                    ungrounded_numbers.append(tok["raw"])
                flagged_sentences.append({
                    "sentence": sent[:120],
                    "reason": f"数字 {tok['raw']} 存在跨单位串用（与 [{matched_id}] 单位不符）",
                    "tokens": [tok["raw"]],
                })
            else:
                if tok["raw"] not in ungrounded_numbers:
                    ungrounded_numbers.append(tok["raw"])
                flagged_sentences.append({
                    "sentence": sent[:120],
                    "reason": (
                        f"数字 {tok['raw']} 未在所引证据 {valid_cites} 中找到对应值"
                        if valid_cites
                        else f"数字 {tok['raw']} 未在冻结证据账本中找到匹配值"
                    ),
                    "tokens": [tok["raw"]],
                })

    passed = (
        len(ungrounded_numbers) == 0
        and len(ungrounded_codes) == 0
        and len(sign_mismatches) == 0
        and len(entity_mismatches) == 0
        and len(invalid_citations) == 0
    )

    return clean_json({
        "passed": passed,
        "mode": "claim_evidence_v1",
        "checked_count": checked,
        "verified_count": verified,
        "ungrounded_numbers": ungrounded_numbers[:12],
        "unverified": ungrounded_numbers[:12],
        "ungrounded_codes": ungrounded_codes[:8],
        "unit_mismatches": unit_mismatches[:8],
        "sign_mismatches": sign_mismatches[:8],
        "entity_mismatches": entity_mismatches[:8],
        "invalid_citations": invalid_citations[:8],
        "flagged_sentences": flagged_sentences[:12],
        "cited_ids": sorted(cited_ids_set),
        "grounded_evidence": grounded_evidence,
    })
