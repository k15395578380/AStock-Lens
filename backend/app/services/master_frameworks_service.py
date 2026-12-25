"""六位投资研究大师白盒定量体检引擎（零 AI 幻觉、全公式透明）。

将单只标的的财务、估值、现金流与风险红旗，映射到六位投资大师的经典框架：
1. 巴菲特 · 护城河与复利质量（ROE、利润率、现金流含金量、低杠杆、合理估值）
2. 彼得·林奇 · 成长与 PEG 匹配（营收/净利增速、PEG、成长空间与估值匹配度）
3. 格雷厄姆 · 深度安全边际（低 PE/PB、PE*PB 经典乘数、股息保护、资产负债稳健）
4. 霍华德·马克斯 · 周期位置与赔率（历史估值分位、下行红旗数、逆向安全垫）
5. 费雪 · 优质成长与定价权（营收增速、毛利率、利润兑现、ROE）
6. 段永平 · 好生意本分合理价（现金流、低负债、ROE、合理PE）

每项指标均输出明确阈值与 pass/warn/fail 状态，并生成一句客户直接能听懂的「人话结论」。
"""
from __future__ import annotations

from typing import Any


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        s = str(val).replace("%", "").replace(",", "").strip()
        if not s or s in ("-", "--", "nan", "None"):
            return None
        f = float(s)
        if f != f:  # NaN
            return None
        return f
    except Exception:
        return None


def _latest_trend_val(trends: dict[str, Any] | None, keys: list[str]) -> float | None:
    if not isinstance(trends, dict):
        return None
    for k in keys:
        v = trends.get(k)
        if isinstance(v, (int, float, str)):
            f = _to_float(v)
            if f is not None:
                return f
        elif isinstance(v, list) and v:
            for el in reversed(v):
                if isinstance(el, dict):
                    for sub in ("value", "val", "y", "v"):
                        f = _to_float(el.get(sub))
                        if f is not None:
                            return f
                else:
                    f = _to_float(el)
                    if f is not None:
                        return f
    return None


def _extract_metrics(
    item: dict[str, Any],
    val_anchors: dict[str, Any] | None,
    trends: dict[str, Any] | None,
    red_flags: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    va = val_anchors if isinstance(val_anchors, dict) else {}
    tr = trends if isinstance(trends, dict) else {}
    pe = _to_float(item.get("pe") or item.get("pe_ttm") or va.get("pe_ttm"))
    pb = _to_float(item.get("pb") or va.get("pb"))
    div_yield = _to_float(item.get("div_yield_pct") or item.get("dividend_yield") or va.get("div_yield_pct"))
    mkt_cap_yi = _to_float(item.get("mkt_cap_yi"))

    roe = _to_float(item.get("roe") or item.get("roe_pct")) or _latest_trend_val(tr, ["roe", "roe_list", "roe_series"])
    gross_margin = _to_float(item.get("gross_margin") or item.get("gross_margin_pct")) or _latest_trend_val(tr, ["gross_margin", "gross_margin_list"])
    net_margin = _to_float(item.get("net_margin") or item.get("net_margin_pct")) or _latest_trend_val(tr, ["net_margin", "net_margin_list"])
    rev_yoy = _to_float(item.get("rev_yoy") or item.get("revenue_yoy")) or _latest_trend_val(tr, ["rev_yoy", "revenue_yoy", "rev_yoy_list"])
    profit_yoy = _to_float(item.get("profit_yoy") or item.get("net_profit_yoy")) or _latest_trend_val(tr, ["profit_yoy", "net_profit_yoy", "profit_yoy_list"])
    debt_ratio = _to_float(item.get("debt_ratio") or item.get("debt_to_asset")) or _latest_trend_val(tr, ["debt_ratio", "debt_ratio_list"])
    ocf_to_ni = _to_float(item.get("ocf_to_ni") or item.get("cash_profit_ratio")) or _latest_trend_val(tr, ["ocf_to_ni", "cash_profit_ratio"])

    pe_pct = _to_float(va.get("pe_percentile") or va.get("hist_percentile"))
    pb_pct = _to_float(va.get("pb_percentile"))
    watermark = str(va.get("watermark_code") or "")
    peg = None
    if pe is not None and pe > 0 and profit_yoy is not None and profit_yoy > 1.0:
        peg = round(pe / profit_yoy, 2)

    flags = red_flags if isinstance(red_flags, list) else []
    high_flags = sum(1 for f in flags if str(f.get("level") or "").lower() in ("danger", "high", "error"))
    warn_flags = len(flags) - high_flags

    return {
        "pe": pe,
        "pb": pb,
        "div_yield": div_yield,
        "mkt_cap_yi": mkt_cap_yi,
        "roe": roe,
        "gross_margin": gross_margin,
        "net_margin": net_margin,
        "rev_yoy": rev_yoy,
        "profit_yoy": profit_yoy,
        "debt_ratio": debt_ratio,
        "ocf_to_ni": ocf_to_ni,
        "pe_pct": pe_pct,
        "pb_pct": pb_pct,
        "watermark": watermark,
        "peg": peg,
        "high_flags": high_flags,
        "warn_flags": warn_flags,
    }


def _grade(score: int) -> str:
    if score >= 78:
        return "A"
    if score >= 62:
        return "B"
    if score >= 45:
        return "C"
    return "D"


def _score_buffett(m: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    pts = 0.0
    max_pts = 0.0

    # 1. ROE >= 15%
    roe = m["roe"]
    max_pts += 30
    if roe is None:
        pts += 14
        checks.append({"label": "ROE（盈利护城河）", "value": "暂无", "status": "warn", "rule": "巴菲特偏好长期 ROE ≥ 15%"})
    elif roe >= 15:
        pts += 30
        checks.append({"label": "ROE（盈利护城河）", "value": f"{roe:.1f}%", "status": "pass", "rule": "≥ 15% 具备复利护城河"})
    elif roe >= 10:
        pts += 20
        checks.append({"label": "ROE（盈利护城河）", "value": f"{roe:.1f}%", "status": "warn", "rule": "10%–15% 合格但护城河一般"})
    else:
        pts += 6
        checks.append({"label": "ROE（盈利护城河）", "value": f"{roe:.1f}%", "status": "fail", "rule": "< 10% 资本回报偏弱"})

    # 2. 毛利率 / 净利率
    gm = m["gross_margin"]
    nm = m["net_margin"]
    max_pts += 25
    if gm is not None:
        if gm >= 35:
            pts += 25
            checks.append({"label": "毛利率（定价权）", "value": f"{gm:.1f}%", "status": "pass", "rule": "≥ 35% 具备较强产品定价权"})
        elif gm >= 20:
            pts += 16
            checks.append({"label": "毛利率（定价权）", "value": f"{gm:.1f}%", "status": "warn", "rule": "20%–35% 行业中游水平"})
        else:
            pts += 7
            checks.append({"label": "毛利率（定价权）", "value": f"{gm:.1f}%", "status": "fail", "rule": "< 20% 偏重成本竞争"})
    elif nm is not None:
        st = "pass" if nm >= 15 else ("warn" if nm >= 8 else "fail")
        pts += 23 if st == "pass" else (15 if st == "warn" else 7)
        checks.append({"label": "净利率", "value": f"{nm:.1f}%", "status": st, "rule": "≥ 15% 为高盈利质量"})
    else:
        pts += 12
        checks.append({"label": "毛利率（定价权）", "value": "暂无", "status": "warn", "rule": "缺利润率样本，按中性计分"})

    # 3. 现金流含金量或低杠杆
    ocf = m["ocf_to_ni"]
    debt = m["debt_ratio"]
    max_pts += 25
    if ocf is not None:
        if ocf >= 0.85:
            pts += 25
            checks.append({"label": "现金流含金量", "value": f"{ocf:.2f}x", "status": "pass", "rule": "经营现金流/净利润 ≥ 0.85，利润扎实"})
        elif ocf >= 0.5:
            pts += 15
            checks.append({"label": "现金流含金量", "value": f"{ocf:.2f}x", "status": "warn", "rule": "0.5–0.85 需留意应收账款回款"})
        else:
            pts += 5
            checks.append({"label": "现金流含金量", "value": f"{ocf:.2f}x", "status": "fail", "rule": "< 0.5 纸面利润偏多"})
    elif debt is not None:
        if debt <= 50:
            pts += 23
            checks.append({"label": "资产负债率", "value": f"{debt:.1f}%", "status": "pass", "rule": "≤ 50% 财务稳健抗周期"})
        elif debt <= 70:
            pts += 15
            checks.append({"label": "资产负债率", "value": f"{debt:.1f}%", "status": "warn", "rule": "50%–70% 杠杆适中"})
        else:
            pts += 6
            checks.append({"label": "资产负债率", "value": f"{debt:.1f}%", "status": "fail", "rule": "> 70% 杠杆偏高（金融股除外）"})
    else:
        pts += 12
        checks.append({"label": "财务稳健度", "value": "暂无", "status": "warn", "rule": "待补充现金流/负债样本"})

    # 4. 合理买价（PE <= 25）
    pe = m["pe"]
    max_pts += 20
    if pe is not None and pe > 0:
        if pe <= 22:
            pts += 20
            checks.append({"label": "买入估值（PE）", "value": f"{pe:.1f}x", "status": "pass", "rule": "≤ 22x 符合合理价格买好公司"})
        elif pe <= 35:
            pts += 12
            checks.append({"label": "买入估值（PE）", "value": f"{pe:.1f}x", "status": "warn", "rule": "22–35x 略贵，需高 ROE 消化"})
        else:
            pts += 4
            checks.append({"label": "买入估值（PE）", "value": f"{pe:.1f}x", "status": "fail", "rule": "> 35x 估值透支过多"})
    else:
        pts += 6
        checks.append({"label": "买入估值（PE）", "value": "亏损/暂无" if pe is not None else "暂无", "status": "fail", "rule": "巴菲特回避持续亏损或估值不可测标的"})

    score = int(round(pts / max_pts * 100)) if max_pts else 50
    return {
        "id": "buffett",
        "name": "巴菲特",
        "title": "护城河与复利质量",
        "score": score,
        "grade": _grade(score),
        "fit_tag": "高复利护城河" if score >= 75 else ("质量尚可" if score >= 58 else "非巴菲特菜"),
        "summary": "看重长期高 ROE、高定价权与扎实自由现金流，用合理价格买能拿十年的生意。",
        "checks": checks,
    }


def _score_lynch(m: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    pts = 0.0
    max_pts = 0.0

    # 1. 利润增速
    py = m["profit_yoy"]
    max_pts += 35
    if py is None:
        pts += 15
        checks.append({"label": "净利润增速", "value": "暂无", "status": "warn", "rule": "林奇偏好 15%–40% 稳健高增长"})
    elif 15 <= py <= 60:
        pts += 35
        checks.append({"label": "净利润增速", "value": f"{py:+.1f}%", "status": "pass", "rule": "15%–60% 黄金成长区间"})
    elif py > 60:
        pts += 26
        checks.append({"label": "净利润增速", "value": f"{py:+.1f}%", "status": "warn", "rule": "> 60% 爆发强，但需核实是否基数/周期驱动"})
    elif py > 0:
        pts += 18
        checks.append({"label": "净利润增速", "value": f"{py:+.1f}%", "status": "warn", "rule": "0%–15% 稳健慢成长"})
    else:
        pts += 5
        checks.append({"label": "净利润增速", "value": f"{py:+.1f}%", "status": "fail", "rule": "利润负增长，不符合成长股标准"})

    # 2. PEG
    peg = m["peg"]
    max_pts += 40
    if peg is not None:
        if peg <= 1.0:
            pts += 40
            checks.append({"label": "PEG 性价比", "value": f"{peg:.2f}", "status": "pass", "rule": "≤ 1.0 成长被低估（林奇最爱）"})
        elif peg <= 1.6:
            pts += 26
            checks.append({"label": "PEG 性价比", "value": f"{peg:.2f}", "status": "warn", "rule": "1.0–1.6 估值与增速基本匹配"})
        else:
            pts += 8
            checks.append({"label": "PEG 性价比", "value": f"{peg:.2f}", "status": "fail", "rule": "> 1.6 估值跑赢了业绩增速"})
    else:
        pts += 14
        checks.append({"label": "PEG 性价比", "value": "无法计算", "status": "warn", "rule": "PE 或利润增速非正，难以用 PEG 定价"})

    # 3. 营收增速
    ry = m["rev_yoy"]
    max_pts += 25
    if ry is None:
        pts += 11
        checks.append({"label": "营收增速", "value": "暂无", "status": "warn", "rule": "真成长需营收同步扩张"})
    elif ry >= 12:
        pts += 25
        checks.append({"label": "营收增速", "value": f"{ry:+.1f}%", "status": "pass", "rule": "≥ 12% 需求端真实扩张"})
    elif ry >= 0:
        pts += 15
        checks.append({"label": "营收增速", "value": f"{ry:+.1f}%", "status": "warn", "rule": "0%–12% 温和增长"})
    else:
        pts += 4
        checks.append({"label": "营收增速", "value": f"{ry:+.1f}%", "status": "fail", "rule": "营收下滑，需防靠削减成本撑利润"})

    score = int(round(pts / max_pts * 100)) if max_pts else 50
    return {
        "id": "lynch",
        "name": "彼得·林奇",
        "title": "成长与 PEG 匹配",
        "score": score,
        "grade": _grade(score),
        "fit_tag": "高性价比成长" if score >= 75 else ("增速匹配一般" if score >= 55 else "非成长型标的"),
        "summary": "核心盯 PEG（市盈率/利润增速），找业绩真增长且还没被市场炒太贵的标的。",
        "checks": checks,
    }


def _score_graham(m: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    pts = 0.0
    max_pts = 0.0

    # 1. 低 PE
    pe = m["pe"]
    max_pts += 30
    if pe is not None and pe > 0:
        if pe <= 15:
            pts += 30
            checks.append({"label": "低市盈率（PE）", "value": f"{pe:.1f}x", "status": "pass", "rule": "≤ 15x 满足格雷厄姆防御型标准"})
        elif pe <= 22:
            pts += 18
            checks.append({"label": "低市盈率（PE）", "value": f"{pe:.1f}x", "status": "warn", "rule": "15–22x 中性偏稳"})
        else:
            pts += 5
            checks.append({"label": "低市盈率（PE）", "value": f"{pe:.1f}x", "status": "fail", "rule": "> 22x 偏离深度价值安全垫"})
    else:
        pts += 4
        checks.append({"label": "低市盈率（PE）", "value": "亏损/暂无", "status": "fail", "rule": "无盈利安全垫"})

    # 2. PE * PB 经典乘数
    pb = m["pb"]
    max_pts += 35
    if pe is not None and pe > 0 and pb is not None and pb > 0:
        prod = pe * pb
        if prod <= 22.5:
            pts += 35
            checks.append({"label": "PE × PB 乘数", "value": f"{prod:.1f}", "status": "pass", "rule": "≤ 22.5 格雷厄姆黄金安全边际线"})
        elif prod <= 40:
            pts += 21
            checks.append({"label": "PE × PB 乘数", "value": f"{prod:.1f}", "status": "warn", "rule": "22.5–40 适中估值"})
        else:
            pts += 6
            checks.append({"label": "PE × PB 乘数", "value": f"{prod:.1f}", "status": "fail", "rule": "> 40 明显高于深度价值门槛"})
    elif pb is not None and pb > 0:
        st = "pass" if pb <= 1.5 else ("warn" if pb <= 2.5 else "fail")
        pts += 30 if st == "pass" else (18 if st == "warn" else 7)
        checks.append({"label": "市净率（PB）", "value": f"{pb:.2f}x", "status": st, "rule": "≤ 1.5x 资产保护较厚"})
    else:
        pts += 12
        checks.append({"label": "PE × PB 乘数", "value": "暂无", "status": "warn", "rule": "缺 PE/PB 完整样本"})

    # 3. 股息率保护
    dy = m["div_yield"]
    max_pts += 35
    if dy is not None:
        if dy >= 4.0:
            pts += 35
            checks.append({"label": "股息率保护", "value": f"{dy:.2f}%", "status": "pass", "rule": "≥ 4% 现金分红厚实，进可攻退可守"})
        elif dy >= 2.0:
            pts += 22
            checks.append({"label": "股息率保护", "value": f"{dy:.2f}%", "status": "warn", "rule": "2%–4% 有一定分红回报"})
        else:
            pts += 8
            checks.append({"label": "股息率保护", "value": f"{dy:.2f}%", "status": "fail", "rule": "< 2% 缺乏股息防守垫"})
    else:
        pts += 12
        checks.append({"label": "股息率保护", "value": "暂无", "status": "warn", "rule": "未披露或近年分红样本不足"})

    score = int(round(pts / max_pts * 100)) if max_pts else 50
    return {
        "id": "graham",
        "name": "格雷厄姆",
        "title": "深度安全边际",
        "score": score,
        "grade": _grade(score),
        "fit_tag": "高安全边际" if score >= 75 else ("估值中性" if score >= 55 else "安全垫偏薄"),
        "summary": "坚持低估值 + 高股息 + 厚净资产，核心目标是「先保证不亏大钱」。",
        "checks": checks,
    }


def _score_marks(m: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    pts = 0.0
    max_pts = 0.0

    # 1. 历史估值分位（周期温度计）
    pct = m["pe_pct"] if m["pe_pct"] is not None else m["pb_pct"]
    wm = m["watermark"]
    max_pts += 50
    if pct is not None:
        if pct <= 30:
            pts += 50
            checks.append({"label": "历史估值分位", "value": f"{pct:.0f}%", "status": "pass", "rule": "≤ 30% 处于周期低位，赔率占优"})
        elif pct <= 65:
            pts += 30
            checks.append({"label": "历史估值分位", "value": f"{pct:.0f}%", "status": "warn", "rule": "30%–65% 周期中枢，上下空间对称"})
        else:
            pts += 10
            checks.append({"label": "历史估值分位", "value": f"{pct:.0f}%", "status": "fail", "rule": "> 65% 处于拥挤高位，需防均值回归"})
    elif wm == "low":
        pts += 45
        checks.append({"label": "估值水位判断", "value": "低估区", "status": "pass", "rule": "处于历史偏低区间"})
    elif wm == "high":
        pts += 12
        checks.append({"label": "估值水位判断", "value": "偏高区", "status": "fail", "rule": "处于历史偏高区间，赔率下降"})
    else:
        pts += 25
        checks.append({"label": "历史估值分位", "value": "样本有限", "status": "warn", "rule": "按周期中性位置处理"})

    # 2. 风险红旗排查（下行控制）
    hf = m["high_flags"]
    wf = m["warn_flags"]
    max_pts += 50
    if hf == 0 and wf == 0:
        pts += 50
        checks.append({"label": "排雷红旗检查", "value": "0 条异常", "status": "pass", "rule": "未触发重大财务/解禁/估值红旗"})
    elif hf == 0 and wf <= 2:
        pts += 32
        checks.append({"label": "排雷红旗检查", "value": f"{wf} 条提示", "status": "warn", "rule": "存在轻微风险点，买点需留余量"})
    else:
        pts += 10
        checks.append({"label": "排雷红旗检查", "value": f"{hf} 高危 / {wf} 提示", "status": "fail", "rule": "风险点偏多，马克斯强调先防下行再谈收益"})

    score = int(round(pts / max_pts * 100)) if max_pts else 50
    return {
        "id": "marks",
        "name": "霍华德·马克斯",
        "title": "周期位置与赔率",
        "score": score,
        "grade": _grade(score),
        "fit_tag": "逆向高赔率" if score >= 75 else ("周期中枢" if score >= 55 else "高位拥挤/有雷"),
        "summary": "强调「知道自己身处周期的哪一端」，低位控制下行风险比追逐热点更重要。",
        "checks": checks,
    }


def _score_fisher(m: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    pts = 0.0
    max_pts = 0.0

    def add(label, val, status, rule, got, full):
        nonlocal pts, max_pts
        pts += got
        max_pts += full
        checks.append({"label": label, "value": val, "status": status, "rule": rule})

    ry, gm, py = m["rev_yoy"], m["gross_margin"], m["profit_yoy"]
    if ry is None:
        add("营收增速（市场空间）", "暂无", "warn", "费雪要求营收持续高于行业", 12, 30)
    elif ry >= 15:
        add("营收增速（市场空间）", f"{ry:+.1f}%", "pass", "≥ 15% 销售持续扩张", 30, 30)
    elif ry >= 5:
        add("营收增速（市场空间）", f"{ry:+.1f}%", "warn", "5%–15% 增长平淡", 16, 30)
    else:
        add("营收增速（市场空间）", f"{ry:+.1f}%", "fail", "< 5% 缺少成长动能", 4, 30)
    if gm is None:
        add("毛利率（利润空间）", "暂无", "warn", "缺样本，按中性计分", 12, 30)
    elif gm >= 40:
        add("毛利率（利润空间）", f"{gm:.1f}%", "pass", "≥ 40% 产品有定价权", 30, 30)
    elif gm >= 25:
        add("毛利率（利润空间）", f"{gm:.1f}%", "warn", "25%–40% 中等", 17, 30)
    else:
        add("毛利率（利润空间）", f"{gm:.1f}%", "fail", "< 25% 利润空间薄", 6, 30)
    if py is None:
        add("净利润增速（兑现度）", "暂无", "warn", "缺样本，按中性计分", 12, 25)
    elif py >= 15:
        add("净利润增速（兑现度）", f"{py:+.1f}%", "pass", "≥ 15% 增长能落到利润", 25, 25)
    elif py > 0:
        add("净利润增速（兑现度）", f"{py:+.1f}%", "warn", "0%–15% 兑现偏弱", 13, 25)
    else:
        add("净利润增速（兑现度）", f"{py:+.1f}%", "fail", "利润下滑", 3, 25)
    roe = m["roe"]
    if roe is None:
        add("ROE（再投资回报）", "暂无", "warn", "缺样本，按中性计分", 6, 15)
    elif roe >= 15:
        add("ROE（再投资回报）", f"{roe:.1f}%", "pass", "≥ 15% 留存利润回报高", 15, 15)
    elif roe >= 10:
        add("ROE（再投资回报）", f"{roe:.1f}%", "warn", "10%–15% 一般", 9, 15)
    else:
        add("ROE（再投资回报）", f"{roe:.1f}%", "fail", "< 10% 回报偏低", 3, 15)

    score = int(round(pts / max_pts * 100)) if max_pts else 50
    return {
        "id": "fisher", "name": "费雪", "short": "费", "title": "优质成长与定价权",
        "score": score, "grade": _grade(score),
        "fit_tag": "优质成长股" if score >= 75 else ("成长一般" if score >= 55 else "成长质量不足"),
        "summary": "找销售持续扩张、利润空间厚、能把增长兑现成利润的公司，好公司几乎不卖。",
        "checks": checks,
    }


def _score_duan(m: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    pts = 0.0
    max_pts = 0.0

    def add(label, val, status, rule, got, full):
        nonlocal pts, max_pts
        pts += got
        max_pts += full
        checks.append({"label": label, "value": val, "status": status, "rule": rule})

    ocf, debt, roe, pe = m["ocf_to_ni"], m["debt_ratio"], m["roe"], m["pe"]
    if ocf is None:
        add("现金流（本分生意）", "暂无", "warn", "缺样本，按中性计分", 12, 30)
    elif ocf >= 0.9:
        add("现金流（本分生意）", f"{ocf:.2f}x", "pass", "≥ 0.9 赚的是真金白银", 30, 30)
    elif ocf >= 0.6:
        add("现金流（本分生意）", f"{ocf:.2f}x", "warn", "0.6–0.9 回款一般", 17, 30)
    else:
        add("现金流（本分生意）", f"{ocf:.2f}x", "fail", "< 0.6 利润含金量低", 5, 30)
    if debt is None:
        add("负债（不靠借钱）", "暂无", "warn", "缺样本，按中性计分", 11, 20)
    elif debt <= 45:
        add("负债（不靠借钱）", f"{debt:.1f}%", "pass", "≤ 45% 不靠杠杆", 20, 20)
    elif debt <= 65:
        add("负债（不靠借钱）", f"{debt:.1f}%", "warn", "45%–65% 适中", 12, 20)
    else:
        add("负债（不靠借钱）", f"{debt:.1f}%", "fail", "> 65% 杠杆偏高（金融股除外）", 4, 20)
    if roe is None:
        add("ROE（好生意）", "暂无", "warn", "缺样本，按中性计分", 11, 25)
    elif roe >= 15:
        add("ROE（好生意）", f"{roe:.1f}%", "pass", "≥ 15% 生意本身赚钱", 25, 25)
    elif roe >= 10:
        add("ROE（好生意）", f"{roe:.1f}%", "warn", "10%–15% 一般", 15, 25)
    else:
        add("ROE（好生意）", f"{roe:.1f}%", "fail", "< 10% 生意不够好", 5, 25)
    if pe is not None and pe > 0:
        if pe <= 25:
            add("买入价格（PE）", f"{pe:.1f}x", "pass", "≤ 25x 价格不离谱", 25, 25)
        elif pe <= 40:
            add("买入价格（PE）", f"{pe:.1f}x", "warn", "25–40x 偏贵，需耐心", 14, 25)
        else:
            add("买入价格（PE）", f"{pe:.1f}x", "fail", "> 40x 价格太贵", 4, 25)
    else:
        add("买入价格（PE）", "亏损/暂无", "fail", "看不懂、算不清的不碰", 4, 25)

    score = int(round(pts / max_pts * 100)) if max_pts else 50
    return {
        "id": "duan", "name": "段永平", "short": "段", "title": "好生意·本分·合理价",
        "score": score, "grade": _grade(score),
        "fit_tag": "好生意好价格" if score >= 75 else ("可观察" if score >= 55 else "不够本分"),
        "summary": "买股票就是买公司：生意好、现金扎实、不靠借钱，价格合理才出手，不懂不碰。",
        "checks": checks,
    }


def evaluate_master_frameworks(
    item: dict[str, Any],
    val_anchors: dict[str, Any] | None = None,
    trends: dict[str, Any] | None = None,
    red_flags: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """生成单只标的的六位投资研究大师白盒体检矩阵。"""
    m = _extract_metrics(item, val_anchors, trends, red_flags)
    masters = [
        _score_buffett(m),
        _score_lynch(m),
        _score_graham(m),
        _score_marks(m),
        _score_fisher(m),
        _score_duan(m),
    ]
    scores = [x["score"] for x in masters]
    overall = int(round(sum(scores) / len(scores)))
    top_master = max(masters, key=lambda x: x["score"])
    weak_master = min(masters, key=lambda x: x["score"])

    high_cnt = sum(1 for s in scores if s >= 72)
    if high_cnt >= 4 or overall >= 76:
        consensus = "大师高共识 · 质地与赔率兼备"
        consensus_color = "green"
    elif top_master["score"] >= 72:
        consensus = f"风格鲜明 · 偏向{top_master['name']}体系"
        consensus_color = "blue"
    elif overall >= 55:
        consensus = "存在分歧 · 适合等更好买点"
        consensus_color = "gold"
    else:
        consensus = "防守观察 · 暂缺明确安全边际"
        consensus_color = "red"

    name = str(item.get("name") or item.get("code") or "该标的")
    plain_verdict = (
        f"{name}最贴合「{top_master['name']}（{top_master['title']}，{top_master['score']}分）」框架；"
        f"相对短板在「{weak_master['name']}（{weak_master['title']}，{weak_master['score']}分）」维度，"
        + (
            "四维整体均衡，可按计划分批跟踪。"
            if overall >= 72
            else ("更适合按对应风格择机低吸，不建议一把追高。" if top_master["score"] >= 68 else "当前赔率与基本面保护偏弱，建议先看少动。")
        )
    )

    return {
        "overall_score": overall,
        "consensus_label": consensus,
        "consensus_color": consensus_color,
        "best_fit_master": top_master["name"],
        "best_fit_style": f"{top_master['name']} · {top_master['fit_tag']}",
        "plain_verdict": plain_verdict,
        "masters": masters,
    }
