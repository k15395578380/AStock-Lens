"""P2 基本面四层说服力引擎（激活 7 个沉睡免费接口 + DuckDB 季报持久化）。

四层架构：
- Layer 1 生意本质画布（business_canvas）：主营产品/地区收入、利润、毛利率结构拆解 + 一句话生意画像
- Layer 2 行业周期与宏观映射（industry_context）：联动 P0 宏观二阶导传导矩阵 + DuckDB 90行业拥挤度与相对位置
- Layer 3 三表前瞻排雷与筹码（three_stmt_audit）：真实自由现金流 FCF = OCF - CapEx 与 FCF 收益率、合同负债同比、净现金、研发强度、十大流通股东变动、未来6个月限售解禁排雷
- Layer 4 大白话赔率与配置建议（client_plain_verdict）：值不值 / 赌什么与怕什么 / 组合角色与观察纪律（100% 合规白盒）
"""
from __future__ import annotations

import concurrent.futures
from contextlib import nullcontext
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import pandas as pd

from ..datasource.akshare_source import parse_cn_num, source
from ..market_store import market_store
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

FINANCIAL_SECTORS = ("银行", "保险", "证券", "多元金融", "非银金融")
SMART_MONEY_KEYWORDS = ("社保", "养老", "汇金", "证金", "香港中央结算", "保险", "人寿", "平安", "QFII", "阿布达比", "科威特")


def _is_financial_sector(ths_l1: str = "", ths_l2: str = "", name: str = "") -> bool:
    txt = f"{ths_l1} {ths_l2} {name}"
    return any(k in txt for k in FINANCIAL_SECTORS)


def _find_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    if df is None or df.empty:
        return None
    cols = list(df.columns)
    for cand in candidates:
        c_low = cand.lower()
        for col in cols:
            if c_low == str(col).strip().lower():
                return col
    for cand in candidates:
        c_low = cand.lower()
        for col in cols:
            if c_low in str(col).strip().lower():
                return col
    return None


def _pick_row_val_yi(row: pd.Series, candidates: list[str]) -> float | None:
    """从同花顺财报行中按候选列名提取金额并统一转为亿元。"""
    cols = list(row.index)
    for exact in (True, False):
        for cand in candidates:
            c_low = cand.lower()
            for col in cols:
                col_s = str(col).strip().lower()
                matched = (c_low == col_s) if exact else (c_low in col_s)
                if not matched:
                    continue
                raw = row.get(col)
                val = parse_cn_num(raw)
                if val is None:
                    continue
                # parse_cn_num 已将 '1.23亿' -> 1.23e8, '500万' -> 5e6；若原始是纯元数(>1e5)同样除以 1e8
                return round(float(val) / 1e8, 2)
    return None


def _normalize_ratio_pct(val: Any) -> float | None:
    """将比例统一为百分数（例如 0.45 -> 45.0，45.2 -> 45.2）。"""
    num = parse_cn_num(val)
    if num is None:
        return None
    if abs(num) <= 1.05 and "%" not in str(val or ""):
        return round(float(num) * 100.0, 2)
    return round(float(num), 2)


def _sort_ths_report_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    dt_col = _find_col(df, ["报告期", "截止日期", "日期"])
    if not dt_col:
        return df.copy()
    work = df.copy()
    work["_dt"] = work[dt_col].astype(str).str.slice(0, 10)
    work = work[work["_dt"].str.match(r"^\d{4}-\d{2}-\d{2}$", na=False)]
    if work.empty:
        return df.copy()
    return work.sort_values("_dt", ascending=False).reset_index(drop=True)


def _parse_business_breakdown(df: pd.DataFrame, mb_dict: dict[str, Any]) -> dict[str, Any]:
    """解析东财 F10 主营构成（按产品 / 按地区）与同花顺主营介绍。"""
    out: dict[str, Any] = {
        "report_period": "",
        "main_business_desc": "",
        "products": [],
        "regions": [],
        "overseas_ratio_pct": None,
        "business_model_tag": "待补充主营拆解",
    }

    if isinstance(mb_dict, dict) and mb_dict:
        desc_parts = []
        for k in ("主营业务", "产品类型", "产品名称", "经营范围"):
            v = str(mb_dict.get(k) or "").strip()
            if v and v not in ("--", "nan", "None"):
                desc_parts.append(f"{k}：{v[:85]}")
                if len(desc_parts) >= 2:
                    break
        out["main_business_desc"] = "；".join(desc_parts)[:180]

    if df is None or df.empty:
        return out

    dt_col = _find_col(df, ["报告日期", "报告期", "截止日期"])
    type_col = _find_col(df, ["分类类型", "分类方向", "分类"])
    name_col = _find_col(df, ["主营构成", "项目名称", "构成名称", "产品名称"])
    rev_col = _find_col(df, ["主营收入", "营业收入"])
    rev_ratio_col = _find_col(df, ["收入比例", "营收占比", "主营收入占比"])
    prof_ratio_col = _find_col(df, ["利润比例", "利润占比", "主营利润占比"])
    gm_col = _find_col(df, ["毛利率"])

    work = df.copy()
    if dt_col:
        work["_dt"] = work[dt_col].astype(str).str.slice(0, 10)
        latest_dt = str(work["_dt"].max() or "")
        out["report_period"] = latest_dt
        work = work[work["_dt"] == latest_dt].copy()

    def _extract_rows(sub: pd.DataFrame, limit: int = 5) -> list[dict[str, Any]]:
        rows_out = []
        for _, r in sub.iterrows():
            nm = str(r.get(name_col) or "").strip() if name_col else ""
            if not nm or nm in ("合计", "其他补充", "内部抵消", "分部间抵销", "抵销"):
                continue
            rev_raw = parse_cn_num(r.get(rev_col)) if rev_col else None
            rev_yi = round(float(rev_raw) / 1e8, 2) if rev_raw is not None else None
            rev_pct = _normalize_ratio_pct(r.get(rev_ratio_col)) if rev_ratio_col else None
            prof_pct = _normalize_ratio_pct(r.get(prof_ratio_col)) if prof_ratio_col else None
            gm_pct = _normalize_ratio_pct(r.get(gm_col)) if gm_col else None
            rows_out.append({
                "name": nm[:22],
                "revenue_yi": rev_yi,
                "rev_ratio_pct": rev_pct,
                "profit_ratio_pct": prof_pct,
                "gross_margin_pct": gm_pct,
            })
        rows_out.sort(key=lambda x: x.get("rev_ratio_pct") if x.get("rev_ratio_pct") is not None else -1.0, reverse=True)
        return rows_out[:limit]

    if type_col:
        t_series = work[type_col].astype(str)
        prod_df = work[t_series.str.contains("产品|业务", na=False)]
        if prod_df.empty:
            prod_df = work[t_series.str.contains("行业", na=False)]
        reg_df = work[t_series.str.contains("地区|区域", na=False)]
        out["products"] = _extract_rows(prod_df if not prod_df.empty else work, limit=5)
        out["regions"] = _extract_rows(reg_df, limit=4) if not reg_df.empty else []
    else:
        out["products"] = _extract_rows(work, limit=5)

    # 识别海外收入占比
    overseas_sum = 0.0
    has_region = False
    for rg in out["regions"]:
        has_region = True
        rname = rg["name"]
        if any(k in rname for k in ("国外", "海外", "境外", "出口", "欧美", "北美", "欧洲", "亚洲其他", "港澳台")):
            if rg.get("rev_ratio_pct") is not None:
                overseas_sum += float(rg["rev_ratio_pct"])
    if has_region:
        out["overseas_ratio_pct"] = round(min(100.0, overseas_sum), 1)

    # 确定性生意模式标签
    prods = out["products"]
    top_p = prods[0] if prods else None
    ov = out["overseas_ratio_pct"]
    if ov is not None and ov >= 35.0:
        out["business_model_tag"] = f"全球化出海型（境外占比 {ov:.0f}%）"
    elif top_p and (top_p.get("rev_ratio_pct") or 0) >= 60.0 and (top_p.get("gross_margin_pct") or 0) >= 40.0:
        out["business_model_tag"] = f"高毛利核心单品驱动（{top_p['name']}毛利{top_p['gross_margin_pct']:.0f}%）"
    elif top_p and (top_p.get("rev_ratio_pct") or 0) >= 60.0:
        out["business_model_tag"] = f"单主业聚焦型（{top_p['name']}占{top_p['rev_ratio_pct']:.0f}%）"
    elif len(prods) >= 3:
        out["business_model_tag"] = "多业务均衡矩阵型"
    return out


def _parse_three_statements(
    bs_df: pd.DataFrame,
    is_df: pd.DataFrame,
    cf_df: pd.DataFrame,
    is_financial: bool = False,
) -> dict[str, Any]:
    """解析同花顺三表：真实 FCF、合同负债同比、净现金、研发强度。"""
    bs = _sort_ths_report_df(bs_df)
    inc = _sort_ths_report_df(is_df)
    cf = _sort_ths_report_df(cf_df)

    out: dict[str, Any] = {
        "is_financial_exempt": is_financial,
        "fcf": None,
        "contract_liab": None,
        "net_cash": None,
        "rd_intensity": None,
        "roic_est": None,
    }

    # 1) 真实自由现金流 FCF = OCF - CapEx（优先取最新完整年报 -12-31，避免单季/中报口径扭曲）
    if not is_financial and not cf.empty:
        annual_cf = cf[cf["_dt"].str.endswith("-12-31", na=False)] if "_dt" in cf.columns else pd.DataFrame()
        target_cf = annual_cf.iloc[0] if not annual_cf.empty else cf.iloc[0]
        cf_period = str(target_cf.get("_dt") or target_cf.get("报告期") or "")[:10]
        is_annual = cf_period.endswith("-12-31")
        ocf_yi = _pick_row_val_yi(target_cf, ["经营活动产生的现金流量净额", "经营活动现金流量净额", "经营现金流量净额"])
        capex_yi = _pick_row_val_yi(
            target_cf,
            [
                "购建固定资产、无形资产和其他长期资产支付的现金",
                "购建固定资产、无形资产和其他长期资产所支付的现金",
                "购建固定资产",
            ],
        )
        if ocf_yi is not None:
            cap_abs = abs(capex_yi) if capex_yi is not None else None
            fcf_yi = round(ocf_yi - cap_abs, 2) if cap_abs is not None else None
            out["fcf"] = {
                "period": cf_period,
                "is_annual": is_annual,
                "ocf_yi": ocf_yi,
                "capex_yi": cap_abs,
                "capex_observed": cap_abs is not None,
                "fcf_yi": fcf_yi,
                "note": "完整年报口径" if is_annual else f"阶段报告期({cf_period})，非全年口径",
            }

    # 2) 合同负债 / 预收款项（前瞻订单蓄水池）与同比
    if not is_financial and not bs.empty:
        r0 = bs.iloc[0]
        bs_period = str(r0.get("_dt") or r0.get("报告期") or "")[:10]
        cl_val = _pick_row_val_yi(r0, ["合同负债", "预收款项", "预收账款"])
        if cl_val is not None:
            cl_yoy = None
            if len(bs_period) == 10 and "_dt" in bs.columns:
                prev_yr_period = f"{int(bs_period[:4]) - 1}{bs_period[4:]}"
                prev_match = bs[bs["_dt"] == prev_yr_period]
                if not prev_match.empty:
                    cl_prev = _pick_row_val_yi(prev_match.iloc[0], ["合同负债", "预收款项", "预收账款"])
                    if cl_prev is not None and abs(cl_prev) > 0.05:
                        cl_yoy = round((cl_val - cl_prev) / abs(cl_prev) * 100.0, 1)

            # 占同期营收比例
            cl_to_rev = None
            if not inc.empty and "_dt" in inc.columns:
                inc_match = inc[inc["_dt"] == bs_period]
                if not inc_match.empty:
                    rev_yi = _pick_row_val_yi(inc_match.iloc[0], ["营业总收入", "营业收入"])
                    if rev_yi is not None and rev_yi > 0.1:
                        cl_to_rev = round(cl_val / rev_yi * 100.0, 1)

            out["contract_liab"] = {
                "period": bs_period,
                "value_yi": cl_val,
                "yoy_pct": cl_yoy,
                "to_rev_pct": cl_to_rev,
            }

        # 3) 净现金 = 货币资金 - 有息负债（短期借款 + 一年内到期非流动负债 + 长期借款 + 应付债券）
        cash_yi = _pick_row_val_yi(r0, ["货币资金"])
        if cash_yi is not None:
            debts = [_pick_row_val_yi(r0, [field]) for field in
                     ("短期借款", "一年内到期的非流动负债", "长期借款", "应付债券")]
            complete = all(d is not None and d >= 0 for d in debts)
            int_debt = round(sum(debts), 2) if complete else None
            out["net_cash"] = {
                "period": bs_period,
                "cash_yi": cash_yi,
                "interest_debt_yi": int_debt,
                "debt_complete": complete,
                "net_cash_yi": round(cash_yi - int_debt, 2) if complete else None,
            }

    # 4) 研发投入强度（研发费用 / 营业总收入，优先完整年报或最新期）
    if not is_financial and not inc.empty:
        annual_inc = inc[inc["_dt"].str.endswith("-12-31", na=False)] if "_dt" in inc.columns else pd.DataFrame()
        target_inc = annual_inc.iloc[0] if not annual_inc.empty else inc.iloc[0]
        inc_period = str(target_inc.get("_dt") or target_inc.get("报告期") or "")[:10]
        rd_yi = _pick_row_val_yi(target_inc, ["研发费用", "研究开发费用"])
        rev_yi = _pick_row_val_yi(target_inc, ["营业总收入", "营业收入"])
        if rd_yi is not None and rev_yi is not None and rev_yi > 0.1:
            out["rd_intensity"] = {
                "period": inc_period,
                "rd_yi": rd_yi,
                "rd_ratio_pct": round(rd_yi / rev_yi * 100.0, 2),
            }
        # 4.5) 估算投入资本回报率 ROIC = NOPAT / (股东权益 + 有息负债 - 货币资金)
        ebit_yi = _pick_row_val_yi(target_inc, ["营业利润", "利润总额"])
        if ebit_yi is not None and not bs.empty:
            bs_match = bs[bs["_dt"] == inc_period] if "_dt" in bs.columns else pd.DataFrame()
            bs_row = bs_match.iloc[0] if not bs_match.empty else bs.iloc[0]
            eq_yi = _pick_row_val_yi(bs_row, ["所有者权益合计", "股东权益合计", "归属于母公司所有者权益合计", "归属于母公司股东权益合计"])
            if eq_yi is not None and eq_yi > 0.1:
                cash_r = _pick_row_val_yi(bs_row, ["货币资金"]) or 0.0
                debt_r = sum(
                    max(0.0, _pick_row_val_yi(bs_row, [f]) or 0.0)
                    for f in ("短期借款", "一年内到期的非流动负债", "长期借款", "应付债券")
                )
                inv_cap = eq_yi + debt_r - cash_r
                if inv_cap <= 0.1:
                    inv_cap = eq_yi
                ann_factor = 1.0
                if inc_period.endswith("-03-31"):
                    ann_factor = 4.0
                elif inc_period.endswith("-06-30"):
                    ann_factor = 2.0
                elif inc_period.endswith("-09-30"):
                    ann_factor = 4.0 / 3.0
                nopat_yi = ebit_yi * 0.85 * ann_factor
                roic_pct = round(nopat_yi / inv_cap * 100.0, 2)
                out["roic_est"] = {
                    "period": inc_period,
                    "roic_pct": roic_pct,
                    "nopat_yi": round(nopat_yi, 2),
                    "invested_cap_yi": round(inv_cap, 2),
                    "is_annual": inc_period.endswith("-12-31"),
                }

    # 5) 五项三表财务排雷评分卡（0 额外网络请求，直接复用已拉取的同花顺三表）
    if not is_financial:
        rf_items: list[dict[str, Any]] = []
        rf_alerts: list[str] = []
        score = 100

        # 5.1 商誉 / 净资产
        if not bs.empty:
            b0 = bs.iloc[0]
            gw = _pick_row_val_yi(b0, ["商誉"])
            eq = _pick_row_val_yi(b0, ["所有者权益合计", "股东权益合计", "归属于母公司所有者权益合计", "归属于母公司股东权益合计"])
            if gw is not None and eq is not None and eq > 0.1:
                gw_pct = round(gw / eq * 100.0, 1)
                if gw_pct >= 35.0:
                    lvl, pen = "danger", 25
                    rf_alerts.append(f"商誉占净资产 {gw_pct}%（高危减值风险）")
                elif gw_pct >= 20.0:
                    lvl, pen = "warning", 12
                    rf_alerts.append(f"商誉占净资产 {gw_pct}%（偏高）")
                else:
                    lvl, pen = "ok", 0
                score -= pen
                rf_items.append({"key": "goodwill_ratio", "label": "商誉/净资产", "value": f"{gw_pct}%", "level": lvl})

            # 5.2 有息负债 / 货币资金
            cash_v = _pick_row_val_yi(b0, ["货币资金"])
            st_d = _pick_row_val_yi(b0, ["短期借款"])
            lt_d = _pick_row_val_yi(b0, ["长期借款"])
            non_cur_1y = _pick_row_val_yi(b0, ["一年内到期的非流动负债"])
            if cash_v is not None and cash_v > 0.05 and None not in (st_d, lt_d, non_cur_1y):
                tot_debt = st_d + lt_d + non_cur_1y
                d_to_c = round(tot_debt / cash_v, 2)
                if d_to_c >= 2.0:
                    lvl, pen = "danger", 22
                    rf_alerts.append(f"有息负债/现金达 {d_to_c}x（偿债压力偏大）")
                elif d_to_c >= 1.3:
                    lvl, pen = "warning", 10
                    rf_alerts.append(f"有息负债/现金 {d_to_c}x（需关注流动性）")
                else:
                    lvl, pen = "ok", 0
                score -= pen
                rf_items.append({"key": "debt_to_cash", "label": "有息负债/现金", "value": f"{d_to_c}x", "level": lvl})

            # 5.3 存货 / 营收 & 应收账款增速剪刀差
            inv0 = _pick_row_val_yi(b0, ["存货"])
            ar0 = _pick_row_val_yi(b0, ["应收账款", "应收票据及应收账款"])
            if not inc.empty and b0.get("_dt") and b0["_dt"] == inc.iloc[0].get("_dt"):
                i0 = inc.iloc[0]
                rev0 = _pick_row_val_yi(i0, ["营业总收入", "营业收入"])
                if inv0 is not None and rev0 is not None and rev0 > 0.1:
                    inv_pct = round(inv0 / rev0 * 100.0, 1)
                    if inv_pct >= 50.0:
                        lvl, pen = "warning", 10
                        rf_alerts.append(f"存货占营收 {inv_pct}%（关注去库周期）")
                    else:
                        lvl, pen = "ok", 0
                    score -= pen
                    rf_items.append({"key": "inventory_ratio", "label": "存货/营收", "value": f"{inv_pct}%", "level": lvl})

                prior = f"{int(b0['_dt'][:4]) - 1}{b0['_dt'][4:]}"
                prev_bs = bs[bs["_dt"] == prior]
                prev_inc = inc[inc["_dt"] == prior]
                if ar0 is not None and rev0 is not None and rev0 > 0.1 and not prev_bs.empty and not prev_inc.empty:
                    ar_prev = _pick_row_val_yi(prev_bs.iloc[0], ["应收账款", "应收票据及应收账款"])
                    rev_prev = _pick_row_val_yi(prev_inc.iloc[0], ["营业总收入", "营业收入"])
                    if ar_prev and ar_prev > 0.05 and rev_prev and rev_prev > 0.1:
                        ar_yoy = (ar0 - ar_prev) / abs(ar_prev) * 100.0
                        rev_yoy = (rev0 - rev_prev) / abs(rev_prev) * 100.0
                        scissors = round(ar_yoy - rev_yoy, 1)
                        if scissors >= 25.0:
                            lvl, pen = "danger", 18
                            rf_alerts.append(f"应收增速超营收 {scissors:+.1f}pct（警惕赊销注水）")
                        elif scissors >= 12.0:
                            lvl, pen = "warning", 8
                            rf_alerts.append(f"应收增速快于营收 {scissors:+.1f}pct")
                        else:
                            lvl, pen = "ok", 0
                        score -= pen
                        rf_items.append({"key": "ar_rev_scissors", "label": "应收-营收增速差", "value": f"{scissors:+.1f}pct", "level": lvl})

        # 5.4 经营现金流 / 归母净利润（净现比）
        if (not cf.empty and not inc.empty and cf.iloc[0].get("_dt")
                and cf.iloc[0]["_dt"] == inc.iloc[0].get("_dt")):
            ocf0 = _pick_row_val_yi(cf.iloc[0], ["经营活动产生的现金流量净额", "经营现金流量净额"])
            ni0 = _pick_row_val_yi(inc.iloc[0], ["归属于母公司所有者的净利润", "归属于母公司股东的净利润", "净利润"])
            if ocf0 is not None and ni0 is not None and ni0 > 0.05:
                c2n = round(ocf0 / ni0, 2)
                if c2n < 0.4:
                    lvl, pen = "danger", 20
                    rf_alerts.append(f"净现比仅 {c2n}（利润含金量偏弱）")
                elif c2n < 0.7:
                    lvl, pen = "warning", 10
                    rf_alerts.append(f"净现比 {c2n}（回款偏慢）")
                else:
                    lvl, pen = "ok", 0
                score -= pen
                rf_items.append({"key": "ocf_to_ni", "label": "净现比(OCF/净利)", "value": f"{c2n}x", "level": lvl})

        if not rf_items:
            return out
        score = max(0, min(100, score))
        risk_level = "高风险" if score < 65 else ("中风险" if score < 85 else "低风险")
        out["red_flags"] = {
            "health_score": score,
            "evaluated_count": len(rf_items),
            "risk_level": risk_level,
            "alerts": rf_alerts[:4],
            "items": rf_items,
            "summary": f"三表排雷健康分 {score}/100（{risk_level}，已核算{len(rf_items)}/5项）" + (f"：{'；'.join(rf_alerts[:2])}" if rf_alerts else "，未见显著财务异动"),
        }

    return out


def _parse_consensus_forecast(df: Any) -> dict[str, Any]:
    """解析同花顺卖方一致预期 EPS / 净利润预测（激活沉睡接口 stock_profit_forecast_ths）。"""
    empty = {"available": False, "years": [], "eps_cagr_2y_pct": None, "summary": "暂无卖方一致预期覆盖"}
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return empty
    c_yr = _find_col(df, ["年度", "年份", "预测年度"])
    c_cnt = _find_col(df, ["预测机构数", "机构数"])
    c_eps = _find_col(df, ["均值", "预测每股收益", "EPS均值", "平均"])
    c_min = _find_col(df, ["最小值", "最低"])
    c_max = _find_col(df, ["最大值", "最高"])
    if not c_yr or not c_eps:
        return empty

    years: list[dict[str, Any]] = []
    for _, r in df.iterrows():
        yr_s = str(r.get(c_yr) or "").strip()
        m_yr = re.search(r"(20\d{2})", yr_s)
        if not m_yr:
            continue
        eps_v = parse_cn_num(r.get(c_eps))
        if eps_v is None:
            continue
        years.append({
            "year": int(m_yr.group(1)),
            "eps_mean": round(float(eps_v), 3),
            "eps_min": round(float(parse_cn_num(r.get(c_min))), 3) if (c_min and parse_cn_num(r.get(c_min)) is not None) else None,
            "eps_max": round(float(parse_cn_num(r.get(c_max))), 3) if (c_max and parse_cn_num(r.get(c_max)) is not None) else None,
            "inst_count": int(parse_cn_num(r.get(c_cnt)) or 0) if c_cnt else 0,
        })
    if not years:
        return empty
    years.sort(key=lambda x: x["year"])
    # 计算 2 年预期 EPS CAGR
    cagr_2y = None
    cur_yr = datetime.now().year
    fwd = [x for x in years if x["year"] >= cur_yr]
    if len(fwd) >= 2 and fwd[0]["eps_mean"] > 0 and fwd[-1]["eps_mean"] > 0:
        span = max(1, fwd[-1]["year"] - fwd[0]["year"])
        cagr_2y = round(((fwd[-1]["eps_mean"] / fwd[0]["eps_mean"]) ** (1.0 / span) - 1.0) * 100.0, 1)
    elif len(years) >= 2 and years[0]["eps_mean"] > 0 and years[-1]["eps_mean"] > 0:
        span = max(1, years[-1]["year"] - years[0]["year"])
        cagr_2y = round(((years[-1]["eps_mean"] / years[0]["eps_mean"]) ** (1.0 / span) - 1.0) * 100.0, 1)

    latest_fwd = fwd[0] if fwd else years[-1]
    cagr_txt = f"，未来复合增速约 {cagr_2y:+.1f}%" if cagr_2y is not None else ""
    inst_txt = f"（{latest_fwd['inst_count']}家机构覆盖）" if latest_fwd.get("inst_count") else ""
    return {
        "available": True,
        "years": years[-4:],
        "next_year": latest_fwd["year"],
        "next_eps_mean": latest_fwd["eps_mean"],
        "inst_count": latest_fwd.get("inst_count") or 0,
        "eps_cagr_2y_pct": cagr_2y,
        "summary": f"{latest_fwd['year']}E 一致预期 EPS {latest_fwd['eps_mean']:.2f} 元{inst_txt}{cagr_txt}",
    }


def _parse_holders_and_unlocks(
    holders_date: str,
    holders_df: pd.DataFrame,
    unlocks_df: pd.DataFrame,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """解析十大流通股东增减持信号与未来 6 个月限售股解禁排雷。"""
    holders_out: dict[str, Any] = {
        "report_date": holders_date or "",
        "top10_total_pct": None,
        "increased_cnt": 0,
        "decreased_cnt": 0,
        "new_cnt": 0,
        "smart_money_tags": [],
        "summary": "暂未获取到最新十大流通股东明细",
    }
    if holders_df is not None and not holders_df.empty:
        name_col = _find_col(holders_df, ["股东名称", "名称"])
        ratio_col = _find_col(holders_df, ["占总流通股本持股比例", "持股比例", "比例"])
        chg_col = _find_col(holders_df, ["增减", "变动方向", "持股变动"])
        total_pct = 0.0
        has_pct = False
        inc_cnt = dec_cnt = new_cnt = 0
        smart_tags: list[str] = []

        for _, r in holders_df.head(10).iterrows():
            nm = str(r.get(name_col) or "").strip() if name_col else ""
            if ratio_col:
                p = parse_cn_num(r.get(ratio_col))
                if p is not None:
                    has_pct = True
                    total_pct += float(p)
            if chg_col:
                chg_s = str(r.get(chg_col) or "").strip()
                if "新进" in chg_s:
                    new_cnt += 1
                elif "增" in chg_s or (chg_s.startswith("+") and chg_s != "+0"):
                    inc_cnt += 1
                elif "减" in chg_s or chg_s.startswith("-"):
                    dec_cnt += 1
                else:
                    cnum = parse_cn_num(chg_s)
                    if cnum is not None:
                        if cnum > 0:
                            inc_cnt += 1
                        elif cnum < 0:
                            dec_cnt += 1
            for kw in SMART_MONEY_KEYWORDS:
                if kw in nm and kw not in smart_tags:
                    smart_tags.append(kw)
                    break

        holders_out["top10_total_pct"] = round(total_pct, 2) if has_pct else None
        holders_out["increased_cnt"] = inc_cnt
        holders_out["decreased_cnt"] = dec_cnt
        holders_out["new_cnt"] = new_cnt
        holders_out["smart_money_tags"] = smart_tags[:4]

        parts = []
        if has_pct:
            parts.append(f"十大流通股东合计持股 {total_pct:.1f}%")
        parts.append(f"新进 {new_cnt} 家 / 增持 {inc_cnt} 家 / 减持 {dec_cnt} 家")
        if smart_tags:
            parts.append(f"含{'/'.join(smart_tags[:3])}等长线资金")
        holders_out["summary"] = "，".join(parts)

    unlocks_out: dict[str, Any] = {
        "has_upcoming_6m": False,
        "batches_6m": 0,
        "next_date": "",
        "next_shares_wan": None,
        "next_ratio_pct": None,
        "summary": "未来 6 个月无大额限售股解禁压力",
    }
    if unlocks_df is not None and not unlocks_df.empty:
        dt_col = _find_col(unlocks_df, ["解禁时间", "解禁日期", "上市日期", "日期"])
        sh_col = _find_col(unlocks_df, ["解禁数量", "解禁股数", "数量"])
        rat_col = _find_col(unlocks_df, ["占总股本比例", "解禁占比", "比例"])
        today_s = datetime.now().strftime("%Y-%m-%d")
        end_6m_s = (datetime.now() + timedelta(days=185)).strftime("%Y-%m-%d")
        upcoming: list[dict[str, Any]] = []
        if dt_col:
            for _, r in unlocks_df.iterrows():
                ds = str(r.get(dt_col) or "").strip()[:10]
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", ds):
                    continue
                if today_s <= ds <= end_6m_s:
                    sh_val = parse_cn_num(r.get(sh_col)) if sh_col else None
                    # 新浪解禁数量多为万股，若 > 1e6 则转为万股
                    if sh_val is not None and sh_val > 1e6:
                        sh_wan = round(sh_val / 1e4, 1)
                    else:
                        sh_wan = round(sh_val, 1) if sh_val is not None else None
                    rat_val = _normalize_ratio_pct(r.get(rat_col)) if rat_col else None
                    upcoming.append({"date": ds, "shares_wan": sh_wan, "ratio_pct": rat_val})
        if upcoming:
            upcoming.sort(key=lambda x: x["date"])
            nxt = upcoming[0]
            unlocks_out["has_upcoming_6m"] = True
            unlocks_out["batches_6m"] = len(upcoming)
            unlocks_out["next_date"] = nxt["date"]
            unlocks_out["next_shares_wan"] = nxt["shares_wan"]
            unlocks_out["next_ratio_pct"] = nxt["ratio_pct"]
            rat_txt = f"（占总股本约 {nxt['ratio_pct']:.1f}%）" if nxt["ratio_pct"] is not None else ""
            sh_txt = f"约 {nxt['shares_wan']:.0f} 万股" if nxt["shares_wan"] is not None else ""
            unlocks_out["summary"] = (
                f"未来 6 个月有 {len(upcoming)} 批解禁，最近一批 {nxt['date']} 解禁{sh_txt}{rat_txt}，需提前留意筹码承接"
            )

    return holders_out, unlocks_out


def _fetch_raw_deep_bundle(
    code: str, is_financial: bool, *, fresh_eps: pd.DataFrame | None = None,
    source_pool: concurrent.futures.Executor | None = None,
) -> dict[str, Any]:
    """批量研究共享数据源执行器，单独调用时自行管理生命周期。"""
    c = str(code).zfill(6)
    tasks: dict[str, Any] = {
        "business_breakdown": lambda: source.business_breakdown(c),
        "main_business": lambda: source.main_business(c),
        "top10_free_holders": lambda: source.top10_free_holders(c),
        "restricted_releases": lambda: source.restricted_releases(c),
    }
    if fresh_eps is None:
        tasks["consensus_eps"] = lambda: source.consensus_eps_forecast(c)
    if not is_financial:
        tasks["balance_sheet"] = lambda: source.balance_sheet_ths(c)
        tasks["income_statement"] = lambda: source.income_statement_ths(c)
        tasks["cashflow_statement"] = lambda: source.cashflow_statement_ths(c)

    results: dict[str, Any] = {"consensus_eps": fresh_eps}
    errors: list[str] = []
    executor = nullcontext(source_pool) if source_pool is not None else concurrent.futures.ThreadPoolExecutor(max_workers=6)
    with executor as pool:
        fut_map = {pool.submit(fn): key for key, fn in tasks.items()}
        for fut, key in fut_map.items():
            try:
                results[key] = fut.result(timeout=14)
            except Exception as e:  # noqa: BLE001
                log.debug("深度基本面接口 %s(%s) 跳过: %s", key, c, e)
                errors.append(key)
                results[key] = None

    business_canvas = _parse_business_breakdown(
        results.get("business_breakdown"),
        results.get("main_business") or {},
    )
    three_stmt = _parse_three_statements(
        results.get("balance_sheet"),
        results.get("income_statement"),
        results.get("cashflow_statement"),
        is_financial=is_financial,
    )
    consensus_forecast = _parse_consensus_forecast(results.get("consensus_eps"))
    h_res = results.get("top10_free_holders")
    h_date, h_df = h_res if (isinstance(h_res, tuple) and len(h_res) == 2) else ("", pd.DataFrame())
    holders_out, unlocks_out = _parse_holders_and_unlocks(
        h_date,
        h_df,
        results.get("restricted_releases"),
    )

    report_period = (
        business_canvas.get("report_period")
        or (three_stmt.get("contract_liab") or {}).get("period")
        or (three_stmt.get("fcf") or {}).get("period")
        or datetime.now().strftime("%Y-%m-%d")
    )
    return {
        "report_period": report_period,
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "business_canvas": business_canvas,
        "three_stmt_raw": three_stmt,
        "consensus_forecast": consensus_forecast,
        "holders": holders_out,
        "unlocks": unlocks_out,
        "failed_sources": errors,
    }


def recent_industry_rollup() -> dict[str, Any]:
    """同一批研究固定一次行业排名，避免逐股访问同一个时间窗口。"""
    now = datetime.now()
    try:
        return market_store.query_industry_period_rollup(
            (now - timedelta(days=32)).date().isoformat(), now.date().isoformat(),
        )
    except Exception as exc:
        log.debug("读取行业台账失败: %s", exc)
        return {}


def _build_industry_macro_context(
    ths_l1: str,
    ths_l2: str,
    overseas_ratio_pct: float | None,
    paradigm_id: str = "",
    industry_rollup: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Layer 2: 联动 P0 宏观二阶导传导矩阵 + DuckDB 90 行业近 20 日拥挤度与相对排名。"""
    bucket_name = "顺周期与内需消费"
    txt = f"{ths_l1} {ths_l2} {paradigm_id}"
    if any(k in txt for k in ("银行", "电力", "公用事业", "煤炭", "石油", "公路", "港口", "电信", "通信服务", "dividend", "bank", "utility")):
        bucket_name = "红利现金流资产"
    elif (overseas_ratio_pct is not None and overseas_ratio_pct >= 35.0) or any(
        k in txt for k in ("家电", "工程机械", "电网设备", "汽车零部件", "船舶", "纺织制造", "出口")
    ):
        bucket_name = "出海与全球制造"
    elif any(k in txt for k in ("半导体", "电子", "计算机", "通信", "AI", "光模块", "医药", "生物", "军工", "机器人", "growth", "tech")):
        bucket_name = "科技成长与产业升级"

    macro_bias = "中性"
    macro_reason = "宏观台账待同步，暂按行业自身景气度评估"
    macro_regime_label = ""
    try:
        from .periodic_data_ledger import compute_macro_regime_snapshot

        snap = compute_macro_regime_snapshot()
        macro_regime_label = str(snap.get("regime_label") or "")
        for row in snap.get("transmission_matrix") or []:
            if row.get("bucket") == bucket_name:
                stance_txt = str(row.get("stance") or "")
                if any(k in stance_txt for k in ("占优", "转暖")):
                    macro_bias = "顺风"
                elif any(k in stance_txt for k in ("承压", "偏弱")):
                    macro_bias = "逆风"
                else:
                    macro_bias = "中性"
                macro_reason = str(row.get("macro_driver") or stance_txt)
                break
    except Exception as e:  # noqa: BLE001
        log.debug("读取宏观传导矩阵跳过: %s", e)

    # 读取 DuckDB 近 20 交易日 90 行业上卷，定位所处板块的涨跌排名与拥挤度
    ind_rank_text = ""
    ind_crowding_pct = None
    ind_20d_pct = None
    try:
        rollup = recent_industry_rollup() if industry_rollup is None else industry_rollup
        items = rollup.get("items") or []
        total_n = len(items)
        if total_n > 0 and (ths_l2 or ths_l1):
            hit_idx = None
            for idx, it in enumerate(items, start=1):
                bn = str(it.get("name") or "")
                if ths_l2 and (ths_l2 == bn or ths_l2 in bn or bn in ths_l2):
                    hit_idx = idx
                    break
            if hit_idx is None and ths_l1:
                for idx, it in enumerate(items, start=1):
                    if ths_l1 in str(it.get("l1_name") or "") or ths_l1 in str(it.get("name") or ""):
                        hit_idx = idx
                        break
            if hit_idx is not None:
                hit = items[hit_idx - 1]
                ind_20d_pct = safe_round(hit.get("period_pct"), 2)
                ind_crowding_pct = safe_round(hit.get("avg_crowding_pct"), 2)
                ind_rank_text = (
                    f"同花顺「{hit.get('name')}」近{rollup.get('days_count')}日涨跌 {ind_20d_pct:+.1f}%（全行业第 {hit_idx}/{total_n} 名），"
                    f"日均成交拥挤度 {ind_crowding_pct or '--'}%"
                )
    except Exception as e:  # noqa: BLE001
        log.debug("读取行业拥挤度台账跳过: %s", e)

    return {
        "sector_label": f"{ths_l1}/{ths_l2}" if (ths_l1 and ths_l2) else (ths_l1 or ths_l2 or "A股核心标的"),
        "macro_bucket": bucket_name,
        "macro_regime": macro_regime_label,
        "macro_bias": macro_bias,
        "macro_reason": macro_reason,
        "industry_20d_pct": ind_20d_pct,
        "industry_crowding_pct": ind_crowding_pct,
        "industry_rank_text": ind_rank_text,
    }


def _build_client_plain_verdict(
    name: str,
    mkt_cap_yi: float | None,
    div_yield_pct: float | None,
    val_anchors: dict[str, Any],
    trends: dict[str, Any],
    industry_ctx: dict[str, Any],
    three_stmt: dict[str, Any],
    unlocks: dict[str, Any],
) -> dict[str, str]:
    """Layer 4: 用客户听得懂的大白话给出【值不值】【赌什么与怕什么】【组合角色与操作纪律】（100% 合规）。"""
    va = val_anchors or {}
    tr = trends or {}
    pct_val = va.get("percentile")
    hist_valid = bool(va.get("history_valid"))
    watermark = str(va.get("watermark_label") or "")
    fcf = three_stmt.get("fcf") or {}
    fcf_yield = fcf.get("fcf_yield_pct")
    cl = three_stmt.get("contract_liab") or {}
    nc = three_stmt.get("net_cash") or {}

    # 1) 值不值（估值赔率 + 真实自由现金流/股息支撑）
    worth_parts: list[str] = []
    if hist_valid and pct_val is not None:
        if pct_val <= 30.0:
            worth_parts.append(f"估值处于近 5 年 {pct_val:.0f}% 低位区间，赔率偏有利")
        elif pct_val >= 75.0:
            worth_parts.append(f"估值位于近 5 年 {pct_val:.0f}% 偏高分位，当前已计入较多乐观预期")
        else:
            worth_parts.append(f"估值处于近 5 年 {pct_val:.0f}% 中枢位置（{watermark}）")
    else:
        worth_parts.append(va.get("quick_anchor") or "历史分位不适用，需重点盯紧盈利兑现与同业稳态对比")

    if fcf_yield is not None and fcf.get("is_annual"):
        if fcf_yield >= 5.0:
            worth_parts.append(f"年报真实自由现金流收益率达 {fcf_yield:.1f}%，自我造血能力扎实")
        elif fcf_yield < 0:
            worth_parts.append(f"年报真实自由现金流为负（{fcf.get('fcf_yi')} 亿元），处于高资本开支或耗现周期")
    elif div_yield_pct is not None and div_yield_pct >= 4.0:
        worth_parts.append(f"股息率约 {div_yield_pct:.2f}%，具备类固收底仓打底属性")

    if nc.get("net_cash_yi") is not None and mkt_cap_yi and mkt_cap_yi > 0:
        nc_ratio = nc["net_cash_yi"] / mkt_cap_yi * 100.0
        if nc_ratio >= 20.0:
            worth_parts.append(f"账面净现金占总市值约 {nc_ratio:.0f}%，安全垫较厚")

    worth_it = "；".join(worth_parts) + "。"

    # 2) 赌什么与怕什么
    bet_side = f"顺风项看【{industry_ctx.get('macro_bucket')}】当前宏观{industry_ctx.get('macro_bias')}背景下的{tr.get('trend_label') or '业绩兑现'}"
    if cl.get("yoy_pct") is not None and cl["yoy_pct"] >= 15.0:
        bet_side += f"（合同负债同比 {cl['yoy_pct']:+.1f}%，在手订单蓄水池较厚）"

    fear_items: list[str] = []
    if unlocks.get("has_upcoming_6m"):
        fear_items.append(f"未来 6 个月有解禁（最近 {unlocks.get('next_date')}）")
    if cl.get("yoy_pct") is not None and cl["yoy_pct"] <= -15.0:
        fear_items.append(f"合同负债同比回落 {cl['yoy_pct']:.1f}%，需验证下游订单是否放缓")
    if fcf.get("fcf_yi") is not None and fcf["fcf_yi"] < 0:
        fear_items.append("自由现金流持续为负拖累分红与抗风险能力")
    if industry_ctx.get("macro_bias") == "逆风":
        fear_items.append(f"宏观大环境当前对「{industry_ctx.get('macro_bucket')}」偏逆风")
    if not fear_items:
        fear_items.append("下季毛利率或营收增速低于市场隐含预期")
    bet_and_fear = f"{bet_side}；最怕{'、'.join(fear_items[:2])}。"

    # 3) 组合角色与具体观察纪律
    q_grade = str(tr.get("quality_grade") or "")
    if (div_yield_pct is not None and div_yield_pct >= 4.0) or (
        fcf_yield is not None and fcf.get("is_annual") and fcf_yield >= 5.0 and (pct_val is None or pct_val <= 45.0)
    ):
        role = (
            f"【防守底仓/现金牛角色】适合作为组合压舱石，按季度跟踪股息与自由现金流覆盖度，"
            f"避免在短期情绪拉高时追涨，更适合在回踩估值中枢下沿时分批配置观察。"
        )
    elif hist_valid and pct_val is not None and pct_val >= 75.0:
        role = (
            f"【高预期观察区】赔率空间收窄，不宜盲目追高；若已持有建议紧盯下季业绩与订单兑现，"
            f"一旦基本面证伪或放量滞涨需严守止盈纪律。"
        )
    elif q_grade in ("A", "A+", "B+") and industry_ctx.get("macro_bias") == "顺风":
        role = (
            f"【核心进攻/卫星弹性角色】质地与宏观周期同频，可纳入重点跟踪池，"
            f"围绕财报节点与行业拥挤度回落窗口分步评估。"
        )
    else:
        role = (
            f"【均衡观察标的】当前多空因素交织，建议控制单一标的仓位权重，"
            f"以合同负债、毛利率与自由现金流改善作为后续加减权重的客观锚点。"
        )

    return {
        "worth_it": worth_it,
        "bet_and_fear": bet_and_fear,
        "portfolio_role": role,
    }


def get_stock_deep_fundamentals(
    code: str,
    name: str,
    mkt_cap_yi: float | None = None,
    div_yield_pct: float | None = None,
    ths_l1: str = "",
    ths_l2: str = "",
    paradigm_id: str = "",
    val_anchors: dict[str, Any] | None = None,
    trends: dict[str, Any] | None = None,
    force: bool = False,
    *,
    fresh_eps: pd.DataFrame | None = None,
    source_pool: concurrent.futures.Executor | None = None,
    financial_period: str | None = None,
    industry_rollup: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """获取 A 股四层说服力深度基本面（F10/三表/筹码走 DuckDB 90天季报持久化，宏观映射与赔率结论实时计算）。"""
    c = str(code).zfill(6)
    canonical = f"A:{c}"
    is_fin = _is_financial_sector(ths_l1, ths_l2, name)

    raw_bundle = None if force else market_store.get_fundamental_ledger(canonical, "deep_f10_v2", max_age_hours=2160.0)
    # 同花顺摘要的报告期与主营披露期可能不同，只比较同口径的版本。
    period = str(financial_period or "")[:10]
    if raw_bundle is not None and (
        raw_bundle.get("is_financial", is_fin) != is_fin
        or (period and raw_bundle.get("financial_period") != period)
    ):
        raw_bundle = None
    from_cache = raw_bundle is not None
    if raw_bundle is None:
        raw_bundle = _fetch_raw_deep_bundle(c, is_financial=is_fin, fresh_eps=fresh_eps, source_pool=source_pool)
        raw_bundle["financial_period"] = period
        raw_bundle["is_financial"] = is_fin
        # 有源异常时仍返回已获取的部分，但不把失败固化 90 天或覆盖旧台账。
        has_any = bool(
            (raw_bundle.get("business_canvas") or {}).get("products")
            or (raw_bundle.get("three_stmt_raw") or {}).get("fcf")
            or (raw_bundle.get("three_stmt_raw") or {}).get("net_cash")
            or (raw_bundle.get("three_stmt_raw") or {}).get("red_flags")
            or (raw_bundle.get("consensus_forecast") or {}).get("available")
            or (raw_bundle.get("holders") or {}).get("top10_total_pct") is not None
        )
        if has_any and not raw_bundle.get("failed_sources"):
            try:
                market_store.upsert_fundamental_ledger(
                    canonical=canonical,
                    dataset="deep_f10_v2",
                    report_period=str(raw_bundle.get("report_period") or ""),
                    payload=raw_bundle,
                )
            except Exception as e:  # noqa: BLE001
                log.debug("写入 market.db fundamental_ledger 跳过(%s): %s", canonical, e)

    business_canvas = dict(raw_bundle.get("business_canvas") or {})
    three_stmt = dict(raw_bundle.get("three_stmt_raw") or {})
    consensus_forecast = dict(raw_bundle.get("consensus_forecast") or {"available": False, "years": []})
    holders = dict(raw_bundle.get("holders") or {})
    unlocks = dict(raw_bundle.get("unlocks") or {})

    # 结合最新价计算 Forward PE 与 PEG（若一致预期可用）
    if consensus_forecast.get("available") and consensus_forecast.get("next_eps_mean"):
        cur_price = (val_anchors or {}).get("price") or (val_anchors or {}).get("close")
        eps_m = float(consensus_forecast["next_eps_mean"])
        if cur_price and float(cur_price) > 0 and eps_m > 0:
            fwd_pe = round(float(cur_price) / eps_m, 1)
            consensus_forecast["forward_pe"] = fwd_pe
            cagr_v = consensus_forecast.get("eps_cagr_2y_pct")
            if cagr_v and float(cagr_v) > 1.0:
                consensus_forecast["peg"] = round(fwd_pe / float(cagr_v), 2)

    # 实时用当前总市值计算 FCF 收益率 & 净现金市值占比
    if isinstance(three_stmt.get("fcf"), dict):
        fcf_node = dict(three_stmt["fcf"])
        fcf_yi = fcf_node.get("fcf_yi")
        if fcf_yi is not None and mkt_cap_yi and mkt_cap_yi > 0:
            fcf_node["fcf_yield_pct"] = round(float(fcf_yi) / float(mkt_cap_yi) * 100.0, 2)
        else:
            fcf_node["fcf_yield_pct"] = None
        three_stmt["fcf"] = fcf_node

    if isinstance(three_stmt.get("net_cash"), dict):
        nc_node = dict(three_stmt["net_cash"])
        nc_yi = nc_node.get("net_cash_yi")
        if nc_yi is not None and mkt_cap_yi and mkt_cap_yi > 0:
            nc_node["to_mkt_cap_pct"] = round(float(nc_yi) / float(mkt_cap_yi) * 100.0, 1)
        else:
            nc_node["to_mkt_cap_pct"] = None
        three_stmt["net_cash"] = nc_node

    industry_ctx = _build_industry_macro_context(
        ths_l1=ths_l1,
        ths_l2=ths_l2,
        overseas_ratio_pct=business_canvas.get("overseas_ratio_pct"),
        paradigm_id=paradigm_id,
        industry_rollup=industry_rollup,
    )

    client_verdict = _build_client_plain_verdict(
        name=name,
        mkt_cap_yi=mkt_cap_yi,
        div_yield_pct=div_yield_pct,
        val_anchors=val_anchors or {},
        trends=trends or {},
        industry_ctx=industry_ctx,
        three_stmt=three_stmt,
        unlocks=unlocks,
    )

    dual_axis_score, suggested_alerts = _compute_dual_axis_and_alerts(
        name=name,
        val_anchors=val_anchors or {},
        trends=trends or {},
        three_stmt=three_stmt,
        unlocks=unlocks,
        consensus_forecast=consensus_forecast,
        div_yield_pct=div_yield_pct,
        mkt_cap_yi=mkt_cap_yi,
    )
    should_persist_dual = (not from_cache) and (not raw_bundle.get("failed_sources")) and bool(
        (business_canvas or {}).get("products")
        or (three_stmt or {}).get("fcf")
        or (three_stmt or {}).get("net_cash")
        or (three_stmt or {}).get("red_flags")
        or (consensus_forecast or {}).get("available")
        or (holders or {}).get("top10_total_pct") is not None
    )
    if should_persist_dual:
        try:
            market_store.upsert_fundamental_ledger(
                canonical=canonical,
                dataset="dual_axis_v1",
                report_period=str(raw_bundle.get("report_period") or ""),
                payload={
                    "dual_axis_score": dual_axis_score,
                    "suggested_alerts": suggested_alerts,
                    "red_flag_score": (three_stmt.get("red_flags") or {}).get("health_score"),
                    "has_upcoming_6m_unlock": bool(unlocks.get("has_upcoming_6m")),
                    "next_unlock_date": str(unlocks.get("next_date") or ""),
                    "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                },
            )
        except Exception as e:  # noqa: BLE001
            log.debug("写入 dual_axis_v1 台账跳过(%s): %s", canonical, e)

    return clean_json({
        "from_duckdb_cache": from_cache,
        "report_period": raw_bundle.get("report_period") or "",
        "fetched_at": raw_bundle.get("fetched_at") or "",
        "business_canvas": business_canvas,
        "industry_context": industry_ctx,
        "consensus_forecast": consensus_forecast,
        "financial_red_flags": three_stmt.get("red_flags") or {},
        "three_stmt_audit": {
            **three_stmt,
            "holders": holders,
            "unlocks": unlocks,
        },
        "client_plain_verdict": client_verdict,
        "dual_axis_score": dual_axis_score,
        "suggested_alerts": suggested_alerts,
    })


def _compute_dual_axis_and_alerts(
    name: str,
    val_anchors: dict[str, Any],
    trends: dict[str, Any],
    three_stmt: dict[str, Any],
    unlocks: dict[str, Any],
    consensus_forecast: dict[str, Any],
    div_yield_pct: float | None,
    mkt_cap_yi: float | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """好坏轴（ROIC/FCF/排雷/合同负债）× 价值轴（分位/股息/PEG/净现金）双轴评分与客观安全垫预警带。"""
    va = val_anchors or {}
    tr = trends or {}
    roic = (three_stmt.get("roic_est") or {}).get("roic_pct")
    fcf = three_stmt.get("fcf") or {}
    fcf_yi = fcf.get("fcf_yi")
    fcf_yield = fcf.get("fcf_yield_pct")
    rf = three_stmt.get("red_flags") or {}
    rf_score = rf.get("health_score")
    cl = three_stmt.get("contract_liab") or {}
    cl_yoy = cl.get("yoy_pct")
    nc = three_stmt.get("net_cash") or {}
    nc_pct = nc.get("to_mkt_cap_pct")
    q_grade = str(tr.get("quality_grade") or "").upper()

    # 1) 好坏轴（公司质地 0-100）
    q_score = 50.0
    q_drivers: list[str] = []
    if roic is not None:
        if roic >= 15.0:
            q_score += 18
            q_drivers.append(f"ROIC {roic:.1f}%（优秀）")
        elif roic >= 10.0:
            q_score += 10
            q_drivers.append(f"ROIC {roic:.1f}%（稳健）")
        elif roic < 5.0:
            q_score -= 12
            q_drivers.append(f"ROIC {roic:.1f}%（偏低）")
    if fcf_yield is not None and fcf.get("is_annual"):
        if fcf_yield >= 5.0:
            q_score += 14
            q_drivers.append(f"年报FCF收益率 {fcf_yield:.1f}%")
        elif fcf_yi is not None and fcf_yi > 0:
            q_score += 6
        elif fcf_yi is not None and fcf_yi < 0:
            q_score -= 12
            q_drivers.append("年报自由现金流为负")
    elif fcf_yi is not None:
        q_score += 5 if fcf_yi > 0 else -10
    if rf_score is not None:
        if rf_score >= 90:
            q_score += 12
        elif rf_score >= 80:
            q_score += 5
        elif rf_score < 65:
            q_score -= 18
            q_drivers.append(f"排雷健康分偏低({rf_score})")
    if cl_yoy is not None:
        if cl_yoy >= 15.0:
            q_score += 6
            q_drivers.append(f"合同负债同比 {cl_yoy:+.1f}%")
        elif cl_yoy <= -15.0:
            q_score -= 8
    if q_grade in ("A+", "A"):
        q_score += 6
    elif q_grade == "B+":
        q_score += 3
    elif q_grade in ("C", "D"):
        q_score -= 8
    quality_score = int(max(5, min(98, round(q_score))))

    # 2) 价值轴（赔率与安全边际 0-100）
    v_score = 50.0
    v_drivers: list[str] = []
    pct_val = va.get("percentile")
    if va.get("history_valid") and pct_val is not None:
        if pct_val <= 25.0:
            v_score += 24
            v_drivers.append(f"5年估值分位 {pct_val:.0f}%（低估区）")
        elif pct_val <= 40.0:
            v_score += 14
            v_drivers.append(f"5年估值分位 {pct_val:.0f}%（偏低）")
        elif pct_val >= 75.0:
            v_score -= 20
            v_drivers.append(f"5年估值分位 {pct_val:.0f}%（偏高）")
        elif pct_val >= 60.0:
            v_score -= 8
    if div_yield_pct is not None:
        if div_yield_pct >= 4.0:
            v_score += 14
            v_drivers.append(f"股息率 {div_yield_pct:.2f}%")
        elif div_yield_pct >= 2.5:
            v_score += 6
    if fcf_yield is not None and fcf_yield >= 5.0:
        v_score += 10
    peg = consensus_forecast.get("peg") if isinstance(consensus_forecast, dict) else None
    if peg is not None:
        if peg <= 1.0:
            v_score += 10
            v_drivers.append(f"PEG {peg:.2f}")
        elif peg >= 2.2:
            v_score -= 10
    if nc_pct is not None and nc_pct >= 20.0:
        v_score += 8
        v_drivers.append(f"净现金占市值 {nc_pct:.0f}%")
    value_score = int(max(5, min(98, round(v_score))))

    if quality_score >= 65 and value_score >= 60:
        quadrant = "好公司 · 好价格"
    elif quality_score >= 65:
        quadrant = "好公司 · 偏贵等回踩"
    elif value_score >= 60:
        quadrant = "低估博弈 · 看质地拐点"
    else:
        quadrant = "高估弱质 · 保持观察"

    # 3) 唯一核心跟踪指标
    if cl_yoy is not None:
        tracking_metric = f"合同负债同比（当前 {cl_yoy:+.1f}%，验证下游订单兑现）"
    elif roic is not None:
        tracking_metric = f"投入资本回报率 ROIC（当前 {roic:.1f}%，跟踪盈利护城河）"
    elif fcf_yield is not None:
        tracking_metric = f"自由现金流收益率（当前 {fcf_yield:.1f}%，跟踪利润含金量）"
    else:
        tracking_metric = "下季营收增速与毛利率边际变化"

    dual_axis = {
        "quality_score": quality_score,
        "value_score": value_score,
        "quadrant_tag": quadrant,
        "roic_pct": roic,
        "tracking_metric": tracking_metric,
        "quality_drivers": q_drivers[:3],
        "value_drivers": v_drivers[:3],
    }

    # 4) 客观安全垫观察带（仅作行情触达提醒，不含买卖建议）
    px = va.get("price") or va.get("close")
    alert_low: float | None = None
    alert_high: float | None = None
    if px is not None:
        try:
            p_f = float(px)
            if p_f > 0:
                pe_now = va.get("pe_ttm") or va.get("current_val")
                pe_p25 = va.get("p25") or va.get("pe_p25")
                pe_p75 = va.get("p75") or va.get("pe_p75")
                if pe_now and pe_p25 and float(pe_now) > 0 and float(pe_p25) > 0:
                    raw_low = p_f * (float(pe_p25) / float(pe_now))
                    alert_low = round(max(p_f * 0.78, min(p_f * 0.96, raw_low)), 2)
                else:
                    alert_low = round(p_f * 0.90, 2)
                if pe_now and pe_p75 and float(pe_now) > 0 and float(pe_p75) > 0:
                    raw_high = p_f * (float(pe_p75) / float(pe_now))
                    alert_high = round(max(p_f * 1.06, min(p_f * 1.35, raw_high)), 2)
                else:
                    alert_high = round(p_f * 1.15, 2)
        except Exception:
            pass

    suggested_alerts = {
        "available": alert_low is not None and alert_high is not None,
        "alert_low": alert_low,
        "alert_high": alert_high,
        "rationale": "基于近5年估值分位与波动区间测算的客观观察带，仅作价格触达提醒，不构成投资建议。",
    }
    return dual_axis, suggested_alerts
