"""盘面传导逻辑引擎（0 LLM 延迟，白盒四级因果传导图谱 + 连续化宏观传导评分）。

核心能力：
1. `build_daily_transmission_graph`: 将单日盘面拆解为四级因果传导链：
   宏观/流动性锚 -> 资金与龙虎榜流向 -> 风格与板块轮动 -> 情绪与接力反馈；
2. `compute_continuous_macro_transmission`: 将原二元 if/else 宏观映射升级为连续化评分（-100 ~ +100），
   精确量化利率、ERP分位、美债、PMI、出口、信用剪刀差对红利/科技成长/顺周期/出海制造四类风格的传导强弱。
"""
from __future__ import annotations

from typing import Any

from .utils import clean_json, safe_round


def _clamp(v: float, lo: float = -100.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _score_to_stance(score: float) -> str:
    if score >= 35:
        return "显著顺风"
    if score >= 12:
        return "温和顺风"
    if score <= -35:
        return "显著逆风"
    if score <= -12:
        return "偏弱承压"
    return "中性震荡"


def compute_continuous_macro_transmission(
    cn10y: float | None,
    us10y: float | None,
    erp_pct5: float | None,
    pmi: float | None,
    exports_yoy: float | None,
    m1_m2: float | None,
) -> list[dict[str, Any]]:
    """连续化宏观→A股风格传导矩阵（向后兼容 periodic_data_ledger 的 transmission_matrix Schema）。"""
    # 1. 高股息红利：低国债利率 + 高 ERP 分位 + 偏弱内需时显著占优
    div_score = 0.0
    if cn10y is not None:
        # 2.0% 以下高分，2.8% 以上走弱
        div_score += _clamp((2.5 - cn10y) * 55.0, -45.0, 55.0)
    if erp_pct5 is not None:
        div_score += _clamp((erp_pct5 - 50.0) * 0.7, -30.0, 35.0)
    if pmi is not None and pmi < 50.0:
        div_score += (50.0 - pmi) * 8.0
    div_score = _clamp(div_score)

    # 2. 科技成长与小盘：受美债利率压制，受益于信用剪刀差改善与低国内利率
    tech_score = 0.0
    if us10y is not None:
        # 美债 4.0% 为中性轴，每高 0.5% 扣 22 分
        tech_score += _clamp((4.1 - us10y) * 45.0, -50.0, 45.0)
    if m1_m2 is not None:
        tech_score += _clamp((m1_m2 + 3.0) * 8.0, -30.0, 35.0)
    if cn10y is not None:
        tech_score += _clamp((2.4 - cn10y) * 20.0, -20.0, 20.0)
    tech_score = _clamp(tech_score)

    # 3. 顺周期与内需：高度锚定 PMI 与 M1-M2 信用扩张
    cyc_score = 0.0
    if pmi is not None:
        cyc_score += _clamp((pmi - 50.0) * 32.0, -55.0, 55.0)
    if m1_m2 is not None:
        cyc_score += _clamp((m1_m2 + 2.0) * 9.0, -35.0, 35.0)
    cyc_score = _clamp(cyc_score)

    # 4. 出海与全球制造：锚定出口增速与海外韧性
    exp_score = 0.0
    if exports_yoy is not None:
        exp_score += _clamp((exports_yoy - 2.0) * 6.5, -45.0, 65.0)
    if us10y is not None and 3.5 <= us10y <= 4.7:
        exp_score += 12.0  # 海外需求韧性区间
    exp_score = _clamp(exp_score)

    return [
        {
            "bucket": "高股息红利（水电/银行/运营商）",
            "stance": _score_to_stance(div_score),
            "score": safe_round(div_score, 1),
            "macro_driver": (
                f"国内10Y国债 {cn10y if cn10y is not None else '--'}%、ERP 5年分位 {erp_pct5 if erp_pct5 is not None else '--'}%，"
                + ("无风险利率低位强化股息利差吸引力" if div_score >= 12 else "利率与风险偏好回升阶段弹性让位于进攻主线")
            ),
        },
        {
            "bucket": "科技成长与高端制造",
            "stance": _score_to_stance(tech_score),
            "score": safe_round(tech_score, 1),
            "macro_driver": (
                f"美债10Y {us10y if us10y is not None else '--'}%、M1-M2剪刀差 {m1_m2 if m1_m2 is not None else '--'}%，"
                + ("估值贴现压力缓和，利好成长风格与产业催化定价" if tech_score >= 12 else "海外利率偏高制约长久期估值，需紧盯业绩与产业硬催化")
            ),
        },
        {
            "bucket": "顺周期与内需消费",
            "stance": _score_to_stance(cyc_score),
            "score": safe_round(cyc_score, 1),
            "macro_driver": (
                f"制造业PMI {pmi if pmi is not None else '--'}、M1-M2 {m1_m2 if m1_m2 is not None else '--'}%，"
                + ("景气与信用同步修复，顺周期盈利弹性打开" if cyc_score >= 12 else "实体景气仍在磨底区间，以局部政策/消费景气轮动为主")
            ),
        },
        {
            "bucket": "出海与全球制造链",
            "stance": _score_to_stance(exp_score),
            "score": safe_round(exp_score, 1),
            "macro_driver": (
                f"出口同比 {f'{exports_yoy:+.1f}%' if exports_yoy is not None else '--'}，"
                + ("外需订单韧性提供独立于内需的盈利兑现锚" if exp_score >= 12 else "外需增速边际趋缓，需防范关税与汇率扰动")
            ),
        },
    ]


def build_daily_transmission_graph(
    date_str: str,
    indices: list[dict[str, Any]],
    total_turnover_yi: float | None,
    turnover_diff_pct: float | None,
    breadth: dict[str, Any],
    industry_top: list[dict[str, Any]],
    industry_bottom: list[dict[str, Any]],
    sentiment_temp: int | None = None,
    broken_rate: float | None = None,
    lhb_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建单日盘面四级因果传导图谱（量能/流动性 -> 资金与龙虎榜 -> 风格与板块 -> 情绪接力）。"""
    idx_map = {str(x.get("symbol") or ""): x for x in (indices or []) if isinstance(x, dict)}
    sh_pct = idx_map.get("sh000001", {}).get("pct")
    hs300_pct = idx_map.get("sh000300", {}).get("pct")
    cy_pct = idx_map.get("sz399006", {}).get("pct")
    style_spread = (
        safe_round(float(cy_pct) - float(hs300_pct), 2)
        if (cy_pct is not None and hs300_pct is not None)
        else None
    )

    up_n = int((breadth or {}).get("up") or 0)
    down_n = int((breadth or {}).get("down") or 0)
    up_ratio = safe_round(up_n / (up_n + down_n) * 100.0, 1) if (up_n + down_n) > 0 else None

    # Stage 1: 量能与流动性源头
    tv_txt = f"两市成交 {total_turnover_yi:.0f} 亿" if total_turnover_yi else "成交额待同步"
    if turnover_diff_pct is not None:
        vol_dir = "显著放量" if turnover_diff_pct >= 10 else ("温和放量" if turnover_diff_pct >= 3 else ("显著缩量" if turnover_diff_pct <= -10 else ("温和缩量" if turnover_diff_pct <= -3 else "平量博弈")))
        tv_txt += f"（环比 {turnover_diff_pct:+.1f}%，{vol_dir}）"
    else:
        vol_dir = "量能中性"

    # Stage 2: 龙虎榜与主力流向
    lhb_txt = "龙虎榜尚未披露或当日无显著集中方向"
    lhb_bias = "中性"
    if isinstance(lhb_summary, dict) and lhb_summary.get("available"):
        t_net = float(lhb_summary.get("total_net_yi") or 0.0)
        jg_net = float(lhb_summary.get("jg_net_yi") or 0.0)
        top_lhb_inds = [str(x.get("industry") or "") for x in (lhb_summary.get("industry_rollup") or [])[:2] if x.get("net_yi", 0) > 0]
        lhb_bias = "主力净买" if t_net > 0.5 else ("主力净卖" if t_net < -0.5 else "多空平衡")
        lhb_txt = (
            f"龙虎榜整体净{'买' if t_net >= 0 else '卖'} {abs(t_net):.2f} 亿、机构净{'买' if jg_net >= 0 else '卖'} {abs(jg_net):.2f} 亿"
            + (f"，集中流入 {'/'.join(top_lhb_inds)}" if top_lhb_inds else "")
        )

    # Stage 3: 风格与主线传导
    top_names = [f"{x.get('name')}({x.get('pct', 0):+.2f}%)" for x in (industry_top or [])[:3] if x.get("name")]
    bot_names = [f"{x.get('name')}({x.get('pct', 0):+.2f}%)" for x in (industry_bottom or [])[:2] if x.get("name")]
    if style_spread is not None and style_spread >= 0.6:
        style_tag = f"成长进攻占优（创业板跑赢沪深300 {style_spread:+.2f}%）"
    elif style_spread is not None and style_spread <= -0.6:
        style_tag = f"权重防守占优（沪深300跑赢创业板 {abs(style_spread):.2f}%）"
    else:
        style_tag = "大小盘风格均衡"

    # Stage 4: 情绪与赚钱效应闭环
    temp_v = int(sentiment_temp) if sentiment_temp is not None else 50
    br_txt = f"、炸板率 {broken_rate:.1f}%" if broken_rate is not None else ""
    up_txt = f"上涨占比 {up_ratio}%（{up_n}涨/{down_n}跌）" if up_ratio is not None else ""
    if temp_v >= 72:
        emo_state = "赚钱效应高涨（防次日分歧）"
    elif temp_v <= 35:
        emo_state = "情绪低温出清（等止跌企稳）"
    else:
        emo_state = "结构轮动可控"

    chain = [
        {"stage": "1. 量能与流动性源头", "signal": vol_dir, "detail": tv_txt},
        {"stage": "2. 主力与龙虎榜流向", "signal": lhb_bias, "detail": lhb_txt},
        {
            "stage": "3. 风格与主线定价",
            "signal": style_tag,
            "detail": f"领涨：{'、'.join(top_names) or '--'}；领跌：{'、'.join(bot_names) or '--'}",
        },
        {
            "stage": "4. 情绪与广度反馈",
            "signal": emo_state,
            "detail": f"情绪温度 {temp_v}℃{br_txt}" + (f"，{up_txt}" if up_txt else ""),
        },
    ]

    summary = (
        f"今日传导主脉络：{vol_dir}下呈现「{style_tag}」，"
        f"资金主攻 {'、'.join(top_names[:2]) or '核心轮动方向'}，"
        f"最终落脚于「{emo_state}」（情绪 {temp_v}℃"
        + (f"，上证 {sh_pct:+.2f}%" if sh_pct is not None else "")
        + "）。"
    )

    return clean_json({
        "date": date_str,
        "summary": summary,
        "style_spread_pct": style_spread,
        "chain": chain,
    })
