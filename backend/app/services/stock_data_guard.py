"""跨市场个股客观数据防出错守卫（6 层防线中的第 1~4 层核心实现）。

职责：
1. 物理合理区间硬拦截（PE / PB / 股息率 / ROE / 毛利率 / 增速），杜绝错位脏数流向对客长图。
2. 会计口径标准化：
   - A 股 Q1/H1/Q3 未年化 ROE 自动切换为最近完整年报（12-31）ROE 参与 PB-ROE 与排雷；
   - 金融股（银行/保险/券商）自动豁免“净现比”排雷与评分；
   - 港股多源 PE 交叉校验（腾讯 r_hk vs 东财 TTM），偏差 >30% 自动告警并择优。
3. 残缺数据不入长缓存判定（Negative-Cache Isolation）。
4. AI 生成微信底稿“客观数字回扫校验”（Anti-Hallucination Number Guard）。
"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

from typing import Any

from .utils import safe_round


def _in_range(val: Any, lo: float, hi: float) -> bool:
    if val is None:
        return True
    try:
        v = float(val)
        return lo <= v <= hi
    except (TypeError, ValueError):
        return False


def sanitize_and_audit_stock_item(
    item: dict[str, Any],
    paradigm: dict[str, Any],
    val_hist: dict[str, Any],
    trends: dict[str, Any],
    pe_alt_em: float | None = None,
) -> dict[str, Any]:
    """对单只个股的客观财务/估值字段执行物理边界拦截、口径对齐与血缘标注（原地清洗并返回 data_audit）。"""
    warnings: list[str] = []
    market = item.get("market") or "A"
    primary = paradigm.get("primary_anchor") or "pe"
    is_financial = (
        primary == "pb"
        or paradigm.get("id") in ("bank_pb_roe", "insurance_ev", "broker_cycle")
        or str(item.get("ths_l1") or "") in ("银行", "非银金融", "金融")
    )

    # 1) 港股多源 PE 交叉核验（腾讯 r_hk vs 东财 PE_TTM）
    pe_cur = item.get("pe")
    if market == "HK" and pe_cur is not None and pe_alt_em is not None and pe_alt_em > 0:
        diff_ratio = abs(float(pe_cur) - float(pe_alt_em)) / float(pe_alt_em)
        if diff_ratio > 0.30:
            warnings.append(
                f"港股多源PE差异({pe_cur}x vs 财报TTM {pe_alt_em}x)，已优先采用财报TTM口径"
            )
            item["pe"] = safe_round(pe_alt_em, 1)

    # 2) 物理合理区间硬拦截（超界即置空，绝不放行离谱脏数）
    bounds = [
        ("pe", 0.01, 300.0, "PE"),
        ("pb", 0.08, 60.0, "PB"),
        ("fwd_pe", 0.01, 300.0, "前瞻PE"),
        ("div_yield_pct", 0.0, 15.0, "股息率"),
        ("roe", -80.0, 120.0, "ROE"),
        ("gross_margin", -30.0, 100.0, "毛利率"),
        ("net_margin", -200.0, 100.0, "净利率"),
    ]
    for key, lo, hi, label in bounds:
        v = item.get(key)
        if v is not None and not _in_range(v, lo, hi):
            warnings.append(f"{label} 原始值({v})超出物理合理区间[{lo}, {hi}]，已拦截置空")
            item[key] = None

    # 3) 会计口径标准化：非年报期 ROE 统一优先采用最近完整年报 ROE（防止 Q1 未年化 3.8% 误触发低 ROE 排雷）
    rep_period = str(item.get("report_period") or "")
    ann_roe = trends.get("annual_roe")
    ann_roe_period = str(trends.get("annual_roe_period") or "")
    roe_basis = f"最新期({rep_period[:10]})" if rep_period else "最新财报"
    if rep_period and not rep_period.endswith("12-31") and ann_roe is not None:
        item["roe_raw_interim"] = item.get("roe")
        item["roe"] = ann_roe
        roe_basis = f"完整年报({ann_roe_period[:4]}A，避免季报未年化失真)"
    elif ann_roe is not None and item.get("roe") is None:
        item["roe"] = ann_roe
        roe_basis = f"完整年报({ann_roe_period[:4]}A)"

    # 4) 金融股豁免“净现比（经营现金流/净利）”评分与排雷
    if is_financial:
        trends["ocf_exempt"] = True
        trends["ocf_to_np"] = None
        for row in trends.get("series") or []:
            row["ocf_to_np"] = None
        roe_ref = item.get("roe") or trends.get("roe_avg")
        div_ref = item.get("div_yield_pct")
        f_score = 0
        f_notes: list[str] = ["金融股已豁免净现比口径"]
        if roe_ref is not None:
            if roe_ref >= 11.0:
                f_score += 2
                f_notes.append(f"年报ROE {roe_ref}% 资本回报稳健")
            elif roe_ref >= 8.0:
                f_score += 1
                f_notes.append(f"年报ROE {roe_ref}% 处于行业中游")
            else:
                f_notes.append(f"年报ROE {roe_ref}% 偏低")
        if div_ref is not None and div_ref >= 4.0:
            f_score += 2
            f_notes.append(f"股息率 {div_ref}% 提供现金安全垫")
        elif div_ref is not None and div_ref >= 2.0:
            f_score += 1
            f_notes.append(f"股息率 {div_ref}%")
        trends["quality_grade"] = "A" if f_score >= 4 else ("B" if f_score >= 2 else "C")
        trends["quality_note"] = "；".join(f_notes)

    # 5) 估值序列血缘与港股股价位置隔离标注
    if market == "HK" and val_hist.get("reconstructed_hk_val"):
        val_basis = f"东财F10多期EPS/BPS×腾讯5年日线重建({val_hist.get('sample_days')}日)"
    elif market == "HK" and val_hist.get("is_price_position_only"):
        val_basis = "腾讯港股股价位置（缺多期EPS，已隔离防误判）"
    elif val_hist.get("sample_days") and int(val_hist.get("sample_days") or 0) >= 500:
        val_basis = f"东财近5年真实{'PB' if primary == 'pb' else 'PE-TTM'}序列({val_hist['sample_days']}日)"
    else:
        val_basis = "历史样本不足2年（已熔断，仅启用前瞻/敏感性矩阵）"

    # 6) 置信度评分
    core_hits = sum(1 for k in ("price", "pe", "roe", "profit_yoy") if item.get(k) is not None)
    if core_hits >= 4 and len(warnings) == 0:
        confidence = "high"
        conf_label = "高置信度"
    elif core_hits >= 2:
        confidence = "medium"
        conf_label = "中置信度（部分口径待补或有提示）"
    else:
        confidence = "low"
        conf_label = "低置信度（数据源部分缺失）"

    fin_ccy = str(item.get("fin_currency") or ("HKD" if market == "HK" else "CNY"))
    hk_fx_note = f"·汇率对齐({fin_ccy}→HKD)" if (market == "HK" and fin_ccy != "HKD") else ""
    div_basis = (
        f"东财港股TTM分红({item.get('dps_detail')})"
        if (market == "HK" and item.get("dps_detail"))
        else (
            f"{item.get('dps_source')}({item.get('dps_detail')})"
            if item.get("dps_source") and item.get("dps_detail")
            else ("东财港股股息率" if market == "HK" else "除权日滚动12M分红")
        )
    )
    quote_src = f"腾讯港股(HKD){hk_fx_note}" if market == "HK" else "腾讯A股PE-TTM(CNY)"
    rep_str = rep_period[:10] if rep_period else "待更新"

    return {
        "confidence": confidence,
        "confidence_label": conf_label,
        "warnings": warnings,
        "provenance": {
            "quote": quote_src,
            "report_period": rep_str,
            "roe": roe_basis,
            "valuation": val_basis,
            "dividend": div_basis,
            "quote_source": quote_src,
            "fin_source": f"东财F10港股多期{hk_fx_note}" if market == "HK" else "同花顺财务摘要(归母优先)",
            "fin_period": rep_str,
            "roe_basis": roe_basis,
            "val_basis": val_basis,
            "div_basis": div_basis,
        },
    }


def is_cacheable_stock_payload(item: dict[str, Any]) -> bool:
    """残缺数据不入长缓存（Negative-Cache Isolation）：防止数据源瞬时抖动污染 4 小时缓存。"""
    if item.get("price") is None:
        return False
    core_non_null = sum(
        1 for k in ("rev_yoy", "profit_yoy", "roe", "pe", "pb")
        if item.get(k) is not None
    )
    return core_non_null >= 2


def audit_ai_reply_numbers(reply_text: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """与其他对客内容共用单位与路径规则，保留前端的审计字段。"""
    result = require_numeric_grounding(reply_text, items)
    return {**result, "unverified": []}
