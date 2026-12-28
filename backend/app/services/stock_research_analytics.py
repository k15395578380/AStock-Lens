"""跨市场个股深度研究 —— 财务趋势/质量验真、白盒估值算式、3×3 隐含预期矩阵、同赛道 PK 与自用假设沙盘。

设计原则（反黑盒、零幻觉）：
1. 样本置信度熔断：历史交易日 < 500 天（如上市不足两年的次新股）严禁套用 5 年历史分位，
   强制切换为 PEG / 相对增速 / 现价基准敏感性沙盘，并明确提示原因。
2. 白盒估值说明书：每一条参考价都输出完整算式、数据口径与出处，杜绝“神秘黑盒区间”。
3. 3×3 隐含预期矩阵：纵轴估值倍数 × 横轴盈利增速，高亮当前股价落点，回答“当前价隐含了什么预期”。
4. 自用假设持久化：允许投顾微调预期增速、目标估值倍数、目标股息率与调研备注，实时重算。
"""
from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from ..datasource.akshare_source import parse_cn_num
from ..db import get_setting, set_setting
from .utils import safe_round

log = logging.getLogger(__name__)

ASSUMPTIONS_SETTING_KEY = "stock_research_assumptions_v1"
WATCHLISTS_SETTING_KEY = "stock_research_watchlists_v1"
MIN_HISTORY_SAMPLE_DAYS = 750


# =====================================================================
# 1. 自用研究假设沙盘 & 客户清单档案持久化（SQLite）
# =====================================================================
def get_stock_assumptions() -> dict[str, dict[str, Any]]:
    raw = get_setting(ASSUMPTIONS_SETTING_KEY, {}) or {}
    return raw if isinstance(raw, dict) else {}


def save_stock_assumption(canonical: str, payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    key = str(canonical or "").strip().upper()
    if not key:
        raise ValueError("缺少标的代码 canonical")
    cur = get_stock_assumptions()
    entry: dict[str, Any] = {}
    for f in ("expected_growth_pct", "target_multiple", "target_div_yield_pct"):
        v = payload.get(f)
        if v is not None and str(v).strip() != "":
            try:
                entry[f] = round(float(v), 2)
            except (TypeError, ValueError):
                pass
    for s in ("custom_catalyst", "custom_verdict"):
        txt = str(payload.get(s) or "").strip()
        if txt:
            entry[s] = txt[:240]
    if entry:
        cur[key] = entry
    else:
        cur.pop(key, None)
    set_setting(ASSUMPTIONS_SETTING_KEY, cur)
    return cur


def delete_stock_assumption(canonical: str) -> dict[str, dict[str, Any]]:
    key = str(canonical or "").strip().upper()
    cur = get_stock_assumptions()
    cur.pop(key, None)
    set_setting(ASSUMPTIONS_SETTING_KEY, cur)
    return cur


def list_client_watchlists() -> list[dict[str, Any]]:
    raw = get_setting(WATCHLISTS_SETTING_KEY, []) or []
    return raw if isinstance(raw, list) else []


def save_client_watchlist(name: str, raw_text: str, note: str = "") -> list[dict[str, Any]]:
    from datetime import datetime

    nm = str(name or "").strip()[:48]
    txt = str(raw_text or "").strip()[:2000]
    if not nm or not txt:
        raise ValueError("档案名称与股票清单均不能为空")
    cur = list_client_watchlists()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    wid = f"wl_{int(datetime.now().timestamp())}"
    existing = next((x for x in cur if str(x.get("name") or "").strip() == nm), None)
    if existing:
        existing["raw_text"] = txt
        existing["note"] = str(note or "").strip()[:160]
        existing["updated_at"] = now_str
    else:
        cur.insert(0, {
            "id": wid,
            "name": nm,
            "raw_text": txt,
            "note": str(note or "").strip()[:160],
            "updated_at": now_str,
        })
    cur = cur[:30]
    set_setting(WATCHLISTS_SETTING_KEY, cur)
    return cur


def delete_client_watchlist(watchlist_id: str) -> list[dict[str, Any]]:
    cur = [x for x in list_client_watchlists() if str(x.get("id") or "") != str(watchlist_id)]
    set_setting(WATCHLISTS_SETTING_KEY, cur)
    return cur


# =====================================================================
# 2. 3~4 年财务趋势序列 + 盈利质量验真
# =====================================================================
def _pick_row_num(row: pd.Series, candidates: list[str]) -> float | None:
    cols = list(row.index)
    for cand in candidates:
        c_low = cand.lower()
        for col in cols:
            if c_low == str(col).strip().lower():
                v = parse_cn_num(row.get(col))
                if v is not None:
                    return v
    for cand in candidates:
        c_low = cand.lower()
        for col in cols:
            if c_low in str(col).strip().lower():
                v = parse_cn_num(row.get(col))
                if v is not None:
                    return v
    return None


def _summarize_trend_and_quality(series: list[dict[str, Any]]) -> dict[str, Any]:
    """根据按时间正序排列的 3~5 期财务序列，生成确定性趋势定调与盈利质量评分。"""
    if not series:
        return {
            "series": [],
            "trend_code": "insufficient",
            "trend_label": "多期财报待补充",
            "trend_detail": "暂无足够连续财报期数判断趋势斜率",
            "quality_grade": "N/A",
            "ocf_to_np": None,
            "roe_avg": None,
            "annual_roe": None,
            "annual_roe_period": None,
            "gm_trend": "待观察",
            "quality_note": "现金流与多期 ROE 数据待补充",
        }

    latest = series[-1]
    prev = series[-2] if len(series) >= 2 else None
    py_vals = [x["profit_yoy"] for x in series if x.get("profit_yoy") is not None]
    annual_roe_rows = [x for x in series if str(x.get("period") or "").endswith("12-31") and x.get("roe") is not None]
    annual_roe = annual_roe_rows[-1]["roe"] if annual_roe_rows else None
    annual_roe_period = annual_roe_rows[-1]["period"] if annual_roe_rows else None
    # 多期 ROE 均值优先仅用年报（12-31），避免被未年化的季报/中报 ROE 拉低
    roe_vals = [x["roe"] for x in annual_roe_rows] if annual_roe_rows else [x["roe"] for x in series if x.get("roe") is not None]
    gm_vals = [x["gross_margin"] for x in series if x.get("gross_margin") is not None]
    ocf_vals = [x["ocf_to_np"] for x in series if x.get("ocf_to_np") is not None]

    cur_py = latest.get("profit_yoy")
    prev_py = prev.get("profit_yoy") if prev else None
    cur_ry = latest.get("rev_yoy")

    if cur_py is None and cur_ry is None:
        t_code, t_label = "insufficient", "财报增速待补"
        t_detail = "最新期缺少同比增速口径"
    elif cur_py is not None and cur_py >= 15 and (prev_py is None or cur_py >= prev_py - 2):
        t_code, t_label = "accelerating", "高增/加速扩张"
        t_detail = f"最新净利同比 {cur_py:+.1f}%，盈利动能处于扩张通道"
    elif cur_py is not None and cur_py > 0 and prev_py is not None and prev_py < 0:
        t_code, t_label = "turnaround", "业绩拐点修复"
        t_detail = f"净利增速由 {prev_py:+.1f}% 转正至 {cur_py:+.1f}%，呈现底部修复信号"
    elif cur_py is not None and cur_py >= 0 and (cur_ry is None or cur_ry >= -3):
        if prev_py is not None and prev_py - cur_py >= 10:
            t_code, t_label = "decelerating", "增速换挡趋稳"
            t_detail = f"净利仍维持正增长({cur_py:+.1f}%)，但较前期({prev_py:+.1f}%)明显降速"
        else:
            t_code, t_label = "resilient", "稳健韧性增长"
            t_detail = f"近几期盈利维持稳健正增长（最新 {cur_py:+.1f}%）"
    else:
        t_code, t_label = "under_pressure", "业绩阶段承压"
        t_detail = f"最新净利同比 {cur_py:+.1f}%" if cur_py is not None else f"最新营收同比 {cur_ry:+.1f}%"

    gm_trend = "稳定"
    if len(gm_vals) >= 2:
        diff_gm = gm_vals[-1] - gm_vals[0]
        if diff_gm >= 1.5:
            gm_trend = f"扩张 ({diff_gm:+.1f}pct)"
        elif diff_gm <= -1.5:
            gm_trend = f"收窄 ({diff_gm:+.1f}pct)"
        else:
            gm_trend = f"平稳 ({gm_vals[-1]:.1f}%)"
    elif gm_vals:
        gm_trend = f"最新 {gm_vals[-1]:.1f}%"

    roe_avg = safe_round(sum(roe_vals) / len(roe_vals), 1) if roe_vals else None
    latest_ocf = ocf_vals[-1] if ocf_vals else None

    score = 0
    notes: list[str] = []
    if roe_avg is not None:
        if roe_avg >= 14:
            score += 2
            notes.append(f"多期均值 ROE {roe_avg}% 盈利能力突出")
        elif roe_avg >= 8:
            score += 1
            notes.append(f"多期均值 ROE {roe_avg}% 处于稳健区间")
        else:
            notes.append(f"多期均值 ROE {roe_avg}% 偏弱")
    if latest_ocf is not None:
        if latest_ocf >= 0.9:
            score += 2
            notes.append(f"净现比 {latest_ocf:.2f}x，利润含金量扎实")
        elif latest_ocf >= 0.5:
            score += 1
            notes.append(f"净现比 {latest_ocf:.2f}x，现金回款尚可")
        else:
            notes.append(f"净现比仅 {latest_ocf:.2f}x，需关注应收或存货占款")
    if len(py_vals) >= 2 and all(v > 0 for v in py_vals[-2:]):
        score += 1

    if score >= 4:
        grade = "A"
    elif score >= 2:
        grade = "B"
    elif notes:
        grade = "C"
    else:
        grade = "N/A"

    return {
        "series": series[-4:],
        "trend_code": t_code,
        "trend_label": t_label,
        "trend_detail": t_detail,
        "quality_grade": grade,
        "ocf_to_np": latest_ocf,
        "roe_avg": roe_avg,
        "annual_roe": annual_roe,
        "annual_roe_period": annual_roe_period,
        "gm_trend": gm_trend,
        "quality_note": "；".join(notes) if notes else "盈利质量核心指标待补全",
    }


def extract_a_financial_trends(fa_df: pd.DataFrame | None) -> dict[str, Any]:
    """从同花顺财务摘要 DataFrame 提取近 3 年年报 + 最新报告期趋势与净现比。"""
    if fa_df is None or fa_df.empty or "报告期" not in fa_df.columns:
        return _summarize_trend_and_quality([])
    work = fa_df.copy()
    work["_dt"] = work["报告期"].astype(str).str.slice(0, 10)
    work = work.sort_values("_dt")

    annuals = work[work["_dt"].str.endswith("12-31")].tail(3)
    latest_row = work.iloc[-1:]
    if not annuals.empty and str(latest_row.iloc[0]["_dt"]) != str(annuals.iloc[-1]["_dt"]):
        picked = pd.concat([annuals, latest_row], ignore_index=True)
    elif not annuals.empty:
        picked = annuals
    else:
        picked = work.tail(4)

    series: list[dict[str, Any]] = []
    for _, r in picked.iterrows():
        dt = str(r.get("_dt") or "")
        lbl = f"{dt[:4]}A" if dt.endswith("12-31") else (f"{dt[:4]}Q{int(dt[5:7]) // 3}" if len(dt) >= 7 and dt[5:7].isdigit() else dt)
        eps = _pick_row_num(r, ["基本每股收益", "每股收益"])
        ocfps = _pick_row_num(r, ["每股经营现金流", "每股经营现金流量"])
        ocf_to_np = safe_round(ocfps / eps, 2) if (ocfps is not None and eps is not None and eps > 0.01) else None
        roe = _pick_row_num(r, ["净资产收益率", "净资产收益率-摊薄"])
        series.append({
            "period": dt,
            "label": lbl,
            "rev_yoy": safe_round(_pick_row_num(r, ["营业总收入同比增长率", "营业收入同比增长率"]), 1),
            "profit_yoy": safe_round(_pick_row_num(r, ["净利润同比增长率", "归母净利润同比增长率"]), 1),
            "gross_margin": safe_round(_pick_row_num(r, ["销售毛利率", "毛利率"]), 1),
            "net_margin": safe_round(_pick_row_num(r, ["销售净利率", "净利率"]), 1),
            "roe": safe_round(roe, 1),
            "ocf_to_np": ocf_to_np,
        })
    return _summarize_trend_and_quality(series)


def extract_hk_financial_trends(hk_df: pd.DataFrame | None) -> dict[str, Any]:
    """从东财港股财务指标 DataFrame 提取近 3~4 期趋势。"""
    if hk_df is None or hk_df.empty:
        return _summarize_trend_and_quality([])
    dt_col = next((col for col in hk_df.columns if any(k in str(col).upper() for k in ("REPORT_DATE", "报告期", "截止日期"))), None)
    if not dt_col:
        return _summarize_trend_and_quality([])
    work = hk_df.copy()
    work["_dt"] = work[dt_col].astype(str).str.slice(0, 10)
    work = work.drop_duplicates(subset=["_dt"]).sort_values("_dt")

    annuals = work[work["_dt"].str.endswith("12-31")].tail(3)
    latest_row = work.iloc[-1:]
    if not annuals.empty and str(latest_row.iloc[0]["_dt"]) != str(annuals.iloc[-1]["_dt"]):
        picked = pd.concat([annuals, latest_row], ignore_index=True)
    elif not annuals.empty:
        picked = annuals
    else:
        picked = work.tail(4)

    series: list[dict[str, Any]] = []
    for _, r in picked.iterrows():
        dt = str(r.get("_dt") or "")
        lbl = f"{dt[:4]}A" if dt.endswith("12-31") else (f"{dt[:4]}H1" if dt.endswith("06-30") else dt[:7])
        eps = _pick_row_num(r, ["EPS_TTM", "BASIC_EPS", "基本每股收益"])
        ocfps = _pick_row_num(r, ["PER_NETCASH_OPERATE", "每股经营现金流"])
        ocf_to_np = safe_round(ocfps / eps, 2) if (ocfps is not None and eps is not None and eps > 0.01) else None
        series.append({
            "period": dt,
            "label": lbl,
            "rev_yoy": safe_round(_pick_row_num(r, ["OPERATE_INCOME_YOY", "营业总收入同比增长", "营收同比增长"]), 1),
            "profit_yoy": safe_round(_pick_row_num(r, ["HOLDER_PROFIT_YOY", "净利润同比增长", "归母净利润同比增长"]), 1),
            "gross_margin": safe_round(_pick_row_num(r, ["GROSS_PROFIT_RATIO", "销售毛利率", "毛利率"]), 1),
            "net_margin": safe_round(_pick_row_num(r, ["NET_PROFIT_RATIO", "销售净利率", "净利率"]), 1),
            "roe": safe_round(_pick_row_num(r, ["ROE_AVG", "ROE", "净资产收益率"]), 1),
            "ocf_to_np": ocf_to_np,
        })
    return _summarize_trend_and_quality(series)


# =====================================================================
# 3. 白盒估值引擎 + 样本熔断 + 3×3 隐含预期矩阵 + 四象限归类
# =====================================================================
def _build_health_checks(
    item: dict[str, Any],
    trends: dict[str, Any],
) -> list[dict[str, str]]:
    """构造资产负债表与现金流排雷红黄绿灯（净现比 / 派息现金覆盖率 / 资产负债率）。"""
    checks: list[dict[str, str]] = []
    ocf_exempt = bool(trends.get("ocf_exempt"))
    ocf_to_np = trends.get("ocf_to_np")
    div_cov = item.get("div_cash_coverage")
    debt_ratio = item.get("debt_asset_ratio")

    if not ocf_exempt and ocf_to_np is not None:
        if ocf_to_np >= 0.9:
            checks.append({"key": "ocf_to_np", "label": "盈利含金量(净现比)", "value": f"{ocf_to_np:.2f}x", "status": "green", "note": "现金回款扎实"})
        elif ocf_to_np >= 0.5:
            checks.append({"key": "ocf_to_np", "label": "盈利含金量(净现比)", "value": f"{ocf_to_np:.2f}x", "status": "yellow", "note": "回款一般，关注营运占款"})
        else:
            checks.append({"key": "ocf_to_np", "label": "盈利含金量(净现比)", "value": f"{ocf_to_np:.2f}x", "status": "red", "note": "经营现金流远低于净利，警惕存货/应收占款"})

    if not ocf_exempt and div_cov is not None and item.get("dps"):
        if div_cov >= 1.2:
            checks.append({"key": "div_cash_coverage", "label": "派息现金覆盖率", "value": f"{div_cov:.2f}x", "status": "green", "note": "经营现金流充分覆盖分红"})
        elif div_cov >= 0.9:
            checks.append({"key": "div_cash_coverage", "label": "派息现金覆盖率", "value": f"{div_cov:.2f}x", "status": "yellow", "note": "分红覆盖偏紧"})
        else:
            checks.append({"key": "div_cash_coverage", "label": "派息现金覆盖率", "value": f"{div_cov:.2f}x", "status": "red", "note": "经营现金流不足以覆盖分红，需防耗现/举债派息"})

    if not ocf_exempt and debt_ratio is not None:
        if debt_ratio <= 50.0:
            checks.append({"key": "debt_asset_ratio", "label": "资产负债率", "value": f"{debt_ratio:.1f}%", "status": "green", "note": "财务杠杆稳健"})
        elif debt_ratio <= 68.0:
            checks.append({"key": "debt_asset_ratio", "label": "资产负债率", "value": f"{debt_ratio:.1f}%", "status": "yellow", "note": "杠杆中等"})
        else:
            checks.append({"key": "debt_asset_ratio", "label": "资产负债率", "value": f"{debt_ratio:.1f}%", "status": "red", "note": "负债率偏高，关注偿债压力"})

    return checks


def compute_whitebox_valuation(
    item: dict[str, Any],
    val_hist: dict[str, Any],
    paradigm: dict[str, Any],
    trends: dict[str, Any],
    assumption: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """V3 买方逆向白盒估值引擎：双熔断防泡沫分位 + 同业横截面反向隐含预期求解 + 现金流门控象限。"""
    asm = assumption or {}
    primary = paradigm.get("primary_anchor") or "pe"
    px = item.get("price")
    pe = item.get("pe")
    pb = item.get("pb")
    fwd_pe = item.get("fwd_pe")
    dps = item.get("dps")
    div_yield = item.get("div_yield_pct")
    div_cov = item.get("div_cash_coverage")
    roe = item.get("roe") or trends.get("roe_avg")
    cur_sym = item.get("currency_symbol") or "¥"
    ocf_to_np = trends.get("ocf_to_np")
    ocf_exempt = bool(trends.get("ocf_exempt"))

    sample_days = int(val_hist.get("sample_days") or 0)
    is_price_position_only = bool(val_hist.get("is_price_position_only"))
    px_pos = val_hist.get("px_pct_5y")

    # 双重熔断检测：1) 样本不足 3 年（750 交易日）；2) 估值方差过大（泡沫偏态 CV > 0.55）或增速腰斩（范式切换）
    cv_val = val_hist.get("pb_cv") if primary == "pb" else val_hist.get("pe_cv")
    series_rows = trends.get("series") or []
    py_seq = [r["profit_yoy"] for r in series_rows if r.get("profit_yoy") is not None]
    sharp_decel = (
        len(py_seq) >= 2
        and float(py_seq[-2]) >= 30.0
        and float(py_seq[-1]) < float(py_seq[-2]) * 0.5
    )
    high_variance = cv_val is not None and float(cv_val) > 0.55
    paradigm_shift_triggered = False

    if is_price_position_only:
        history_valid = False
        px_hint = f"（当前股价位于近3~5年 {px_pos}% 位置，非PE分位）" if px_pos is not None else ""
        history_warning = f"港股暂无公开历史PE-TTM序列{px_hint}，已自动隔离防误判，切换至同业稳态锚与反向隐含预期"
    elif sample_days == 0:
        history_valid = False
        history_warning = "缺少历史估值序列（接口暂未返回），已屏蔽历史分位，切换至同业横截面锚与反向预期求解"
    elif sample_days < MIN_HISTORY_SAMPLE_DAYS:
        history_valid = False
        paradigm_shift_triggered = True
        history_warning = (
            f"历史样本仅 {sample_days} 个交易日（不足 3 年/750 日完整周期），历史分位易受上市初期泡沫扭曲，已熔断屏蔽并切换至同业横截面锚与反向预期求解"
        )
    elif sharp_decel or high_variance:
        history_valid = False
        paradigm_shift_triggered = True
        reasons = []
        if sharp_decel:
            reasons.append(f"净利增速由 {py_seq[-2]:+.1f}% 换挡至 {py_seq[-1]:+.1f}%")
        if high_variance:
            reasons.append(f"历史估值波动系数高达 {cv_val:.2f}")
        history_warning = f"触发估值范式切换熔断（{'，'.join(reasons)}），历史自身分位已失效，切换至同业横截面稳态锚与反向隐含预期"
    else:
        history_valid = True
        history_warning = None

    raw_pct = val_hist.get("pb_pct_5y") if primary == "pb" else val_hist.get("pe_pct_5y")
    if raw_pct is None and not is_price_position_only:
        raw_pct = val_hist.get("pe_pct_5y") or val_hist.get("pb_pct_5y")
    pct_val = raw_pct if history_valid else None

    if is_price_position_only:
        w_code, w_label = "hk_px_only", "港股·看同业锚/反向预期"
    elif sample_days == 0:
        w_code, w_label = "data_gap", "历史样本暂缺"
    elif sample_days < MIN_HISTORY_SAMPLE_DAYS:
        w_code, w_label = "new_sample", "次新样本不足·看同业锚"
    elif paradigm_shift_triggered:
        w_code, w_label = "paradigm_shift", "范式切换·看反向预期"
    elif pct_val is None:
        w_code, w_label = "unknown", "分位数据待补充"
    elif pct_val <= 30.0:
        w_code, w_label = "low", "历史偏低区间"
    elif pct_val <= 70.0:
        w_code, w_label = "mid", "历史中枢区间"
    else:
        w_code, w_label = "high", "历史偏高区间"

    # 1) 构建同业横截面稳态倍数 + 反向隐含预期求解器（Reverse Valuation）
    active_pe = fwd_pe or pe
    pe_distorted = (primary != "pb") and (active_pe is None or active_pe <= 0 or active_pe > 100)
    use_pb_matrix = (primary == "pb" or pe_distorted) and pb is not None and pb > 0

    raw_peers = paradigm.get("peer_multiples") or []
    if use_pb_matrix:
        default_peers = [{"label": "行业底部", "value": 0.7}, {"label": "同业中枢", "value": 1.1}, {"label": "优质溢价", "value": 1.6}]
        peer_anchors = raw_peers if (len(raw_peers) >= 3 and primary == "pb") else default_peers
    else:
        default_peers = [{"label": "保守底", "value": 10.0}, {"label": "同业中枢", "value": 15.0}, {"label": "品牌溢价", "value": 22.0}]
        peer_anchors = raw_peers if (len(raw_peers) >= 3 and primary != "pb") else default_peers

    reverse_expectation: dict[str, Any] | None = None
    cur_mult = pb if use_pb_matrix else active_pe
    mult_label = "PB" if use_pb_matrix else "PE"
    unit_name = "每股净资产" if use_pb_matrix else "未来1年盈利"

    if px and px > 0 and cur_mult and cur_mult > 0 and len(peer_anchors) >= 3:
        rev_cases = []
        for pa in peer_anchors[:3]:
            m_v = float(pa["value"])
            imp_chg = safe_round((float(cur_mult) / m_v - 1.0) * 100.0, 1)
            rev_cases.append({
                "label": pa["label"],
                "peer_multiple": m_v,
                "implied_change_pct": imp_chg,
            })
        mid_imp = rev_cases[1]["implied_change_pct"]
        if mid_imp is not None and mid_imp <= -15.0:
            tone = "悲观收缩定价（市场正在提前定价业绩大幅下滑或杀逻辑）"
        elif mid_imp is not None and mid_imp >= 20.0:
            tone = "乐观高增定价（当前价已透支较高增长预期，容错率偏低）"
        else:
            tone = "中性稳态定价（市场预期与当前盈利体量大致匹配）"
        rev_summary = (
            f"当前 {cur_sym}{px}（{mult_label} {cur_mult}x）按同业稳态倍数倒推："
            f"在【{rev_cases[0]['label']} {rev_cases[0]['peer_multiple']}x / {rev_cases[1]['label']} {rev_cases[1]['peer_multiple']}x / {rev_cases[2]['label']} {rev_cases[2]['peer_multiple']}x】下，"
            f"分别隐含{unit_name}变化 {rev_cases[0]['implied_change_pct']:+.1f}% / {rev_cases[1]['implied_change_pct']:+.1f}% / {rev_cases[2]['implied_change_pct']:+.1f}%，属于{tone}。"
        )
        reverse_expectation = {
            "multiple_label": mult_label,
            "current_multiple": cur_mult,
            "unit_name": unit_name,
            "cases": rev_cases,
            "mid_implied_change_pct": mid_imp,
            "pricing_tone": tone,
            "summary": rev_summary,
        }

    # 2) 前瞻增速口径确定（严禁在无一致预期+范式切换时直接线性外推滞后暴涨财报）
    has_consensus = item.get("fwd_eps_growth") is not None
    if asm.get("expected_growth_pct") is not None:
        base_g = float(asm["expected_growth_pct"])
        g_source = "投顾沙盘手调假设"
    elif has_consensus:
        base_g = max(-35.0, min(40.0, float(item["fwd_eps_growth"])))
        g_source = "机构一致预期"
    elif paradigm_shift_triggered or (reverse_expectation and (reverse_expectation.get("mid_implied_change_pct") or 0) <= -20.0):
        mid_imp_val = (reverse_expectation or {}).get("mid_implied_change_pct")
        if mid_imp_val is not None:
            base_g = max(-35.0, min(15.0, round(float(mid_imp_val) / 5.0) * 5.0))
        else:
            base_g = 0.0
        g_source = "反向压力测试区间（无一致预期，已拦截滞后财报外推）"
    elif item.get("profit_yoy") is not None:
        base_g = max(-20.0, min(25.0, float(item["profit_yoy"])))
        g_source = "最新财报净利增速(封顶25%)"
    elif item.get("rev_yoy") is not None:
        base_g = max(-20.0, min(25.0, float(item["rev_yoy"])))
        g_source = "最新财报营收增速(封顶25%)"
    else:
        base_g = 5.0 if primary == "pb" else 8.0
        g_source = "中性基准假设"

    formula_specs: list[dict[str, Any]] = []
    scenario_band: dict[str, Any] | None = None

    if reverse_expectation:
        c0, c1, c2 = reverse_expectation["cases"][0], reverse_expectation["cases"][1], reverse_expectation["cases"][2]
        formula_specs.append({
            "anchor_name": "同业稳态反向隐含预期锚（防历史泡沫闭环）",
            "formula": f"{mult_label} {cur_mult}x ÷ 同业稳态({c0['peer_multiple']}x / {c1['peer_multiple']}x / {c2['peer_multiple']}x) − 1 = 隐含{unit_name}变化 {c0['implied_change_pct']:+.1f}% / {c1['implied_change_pct']:+.1f}% / {c2['implied_change_pct']:+.1f}%",
            "basis": f"买方逆向定价视角：{reverse_expectation['pricing_tone']}",
        })

    if primary == "pb" and pb and pb > 0:
        if roe and roe > 0:
            implied_ret = safe_round(roe / pb, 1)
            formula_specs.append({
                "anchor_name": "PB-ROE 隐含回报锚",
                "formula": f"ROE {roe:.1f}% ÷ 当前PB {pb:.2f}x = 隐含净资产复利回报 {implied_ret:.1f}%",
                "basis": "银行/金融核心防陷阱指标：低PB必须有稳健ROE支撑，若隐含回报>12%且分红稳定则具备赔率基础",
            })
        if history_valid and px and val_hist.get("pb_p50"):
            bps = px / pb
            p25, p50, p75 = val_hist.get("pb_p25"), val_hist.get("pb_p50"), val_hist.get("pb_p75")
            if p25 and p50 and p75:
                scenario_band = {
                    "low": safe_round(bps * p25, 2),
                    "mid": safe_round(bps * p50, 2),
                    "high": safe_round(bps * p75, 2),
                    "basis": f"BPS({cur_sym}{bps:.2f}) × 近5年PB({p25}x/{p50}x/{p75}x)",
                }
                formula_specs.append({
                    "anchor_name": "近5年 PB 分位中枢",
                    "formula": f"每股净资产 {cur_sym}{bps:.2f} × ({p25}x / {p50}x / {p75}x) = {cur_sym}{scenario_band['low']} ~ {cur_sym}{scenario_band['high']}",
                    "basis": f"基于近 {sample_days} 个交易日 PB 历史分布",
                })
    elif history_valid and px and val_hist.get("pe_p50"):
        eps_basis = None
        eps_tag = "TTM EPS"
        same_ruler_pe = val_hist.get("cur_pe_ttm") or pe
        if fwd_pe and fwd_pe > 0:
            eps_basis = px / fwd_pe
            eps_tag = "一致预期FY1 EPS"
        elif same_ruler_pe and same_ruler_pe > 0:
            eps_basis = px / same_ruler_pe
        p25, p50, p75 = val_hist.get("pe_p25"), val_hist.get("pe_p50"), val_hist.get("pe_p75")
        if eps_basis and p25 and p50 and p75:
            scenario_band = {
                "low": safe_round(eps_basis * p25, 2),
                "mid": safe_round(eps_basis * p50, 2),
                "high": safe_round(eps_basis * p75, 2),
                "basis": f"{eps_tag}({cur_sym}{eps_basis:.2f}) × 近5年PE({p25}x/{p50}x/{p75}x)",
            }
            src_desc = (
                "东财F10多期EPS×腾讯5年日线重建"
                if val_hist.get("reconstructed_hk_val")
                else "真实PE-TTM序列"
            )
            formula_specs.append({
                "anchor_name": "近5年 PE 分位中枢",
                "formula": f"{eps_tag} {cur_sym}{eps_basis:.2f} × ({p25}x / {p50}x / {p75}x) = {cur_sym}{scenario_band['low']} ~ {cur_sym}{scenario_band['high']}",
                "basis": f"基于近 {sample_days} 个交易日历史分布（{src_desc}）",
            })

    # PEG 仅在非范式切换或存在前瞻一致预期/手调增速时启用，防止滞后高增速算出伪 PEG 0.16
    peg_val: float | None = None
    allow_peg = (not paradigm_shift_triggered) or has_consensus or (asm.get("expected_growth_pct") is not None)
    if primary != "pb" and allow_peg and active_pe and active_pe > 0 and base_g > 3:
        peg_val = safe_round(active_pe / base_g, 2)
        peg_comment = "偏低估区间(<1.0)" if peg_val < 1.0 else ("相对合理(1.0~1.5)" if peg_val <= 1.5 else "隐含较高增长预期(>1.5)")
        formula_specs.append({
            "anchor_name": "PEG 成长匹配锚",
            "formula": f"{'前瞻PE' if fwd_pe else '静态PE'} {active_pe:.1f}x ÷ 基准增速 {base_g:.1f}%({g_source}) = PEG {peg_val:.2f}",
            "basis": f"成长股核心标尺：{peg_comment}",
        })

    dividend_floors: list[dict[str, Any]] = []
    target_yields = list(paradigm.get("target_dividend_yields") or [])
    if asm.get("target_div_yield_pct"):
        ty_custom = float(asm["target_div_yield_pct"])
        if ty_custom not in target_yields:
            target_yields = [ty_custom] + target_yields[:2]
    if dps and dps > 0 and target_yields:
        floor_parts = []
        for ty in target_yields[:3]:
            implied_px = safe_round(dps / (float(ty) / 100.0), 2)
            if implied_px:
                dividend_floors.append({"target_yield_pct": ty, "implied_price": implied_px})
                floor_parts.append(f"{ty}%息→{cur_sym}{implied_px}")
        if floor_parts:
            cov_hint = f"；派息现金覆盖率 {div_cov:.2f}x" if div_cov is not None else ""
            formula_specs.append({
                "anchor_name": "股息率安全垫反推",
                "formula": f"每股派息 {cur_sym}{dps:.2f} ÷ 目标股息率：{' / '.join(floor_parts)}",
                "basis": (f"当前股息率 {div_yield:.2f}%{cov_hint}" if div_yield else f"基于最近年度每股派息反推{cov_hint}"),
            })

    # 3) 3×3 情景敏感性矩阵（历史熔断时改用同业稳态倍数，且仅当误差 <= 15% 时才标注当前价落点）
    sensitivity_matrix: dict[str, Any] | None = None
    implied_expectation_text = (reverse_expectation or {}).get("summary") or "缺少有效盈利或估值倍数基数，暂无法构建敏感性矩阵。"

    if px and px > 0:
        if use_pb_matrix and pb and pb > 0:
            unit_base = px / pb
            g_step = 4.0
            g_cols = [round(base_g - g_step, 1), round(base_g, 1), round(base_g + g_step, 1)]
            if asm.get("target_multiple"):
                tm = float(asm["target_multiple"])
                m_rows = [
                    ("保守", safe_round(tm * 0.85, 2)),
                    ("手调中枢", safe_round(tm, 2)),
                    ("乐观", safe_round(tm * 1.15, 2)),
                ]
            elif history_valid and val_hist.get("pb_p25") and val_hist.get("pb_p50") and val_hist.get("pb_p75"):
                m_rows = [
                    ("悲观P25", val_hist["pb_p25"]),
                    ("中枢P50", val_hist["pb_p50"]),
                    ("乐观P75", val_hist["pb_p75"]),
                ]
            else:
                m_rows = [(pa["label"], float(pa["value"])) for pa in peer_anchors[:3]]
        elif not pe_distorted and active_pe and active_pe > 0:
            unit_base = px / active_pe
            g_step = 15.0 if (paradigm_shift_triggered or abs(base_g) >= 15) else 10.0
            g_cols = [
                round(max(-60.0, base_g - g_step), 1),
                round(base_g, 1),
                round(min(60.0, base_g + g_step), 1),
            ]
            if asm.get("target_multiple"):
                tm = float(asm["target_multiple"])
                m_rows = [
                    ("保守", safe_round(tm * 0.8, 1)),
                    ("手调中枢", safe_round(tm, 1)),
                    ("乐观", safe_round(tm * 1.2, 1)),
                ]
            elif history_valid and val_hist.get("pe_p25") and val_hist.get("pe_p50") and val_hist.get("pe_p75"):
                m_rows = [
                    ("悲观P25", val_hist["pe_p25"]),
                    ("中枢P50", val_hist["pe_p50"]),
                    ("乐观P75", val_hist["pe_p75"]),
                ]
            else:
                m_rows = [(pa["label"], float(pa["value"])) for pa in peer_anchors[:3]]
        else:
            unit_base = None
            g_cols = []
            m_rows = []

        if unit_base and unit_base > 0 and m_rows and g_cols:
            grid_rows: list[dict[str, Any]] = []
            best_diff = 1e9
            best_pos = (1, 1)
            for r_idx, (r_lbl, m_val) in enumerate(m_rows):
                cells = []
                for c_idx, g_val in enumerate(g_cols):
                    next_unit = unit_base * (1.0 + g_val / 100.0)
                    imp_px = safe_round(max(0.01, next_unit * float(m_val)), 2)
                    up_pct = safe_round((imp_px / px - 1.0) * 100.0, 1) if imp_px else None
                    diff = abs((imp_px or 0.0) - px) / px
                    if diff < best_diff:
                        best_diff = diff
                        best_pos = (r_idx, c_idx)
                    cells.append({
                        "growth_pct": g_val,
                        "implied_price": imp_px,
                        "upside_pct": up_pct,
                        "is_current_match": False,
                    })
                grid_rows.append({"row_label": r_lbl, "multiple": m_val, "cells": cells})

            br, bc = best_pos
            if best_diff <= 0.15:
                grid_rows[br]["cells"][bc]["is_current_match"] = True
                matched_m = grid_rows[br]["multiple"]
                matched_g = grid_rows[br]["cells"][bc]["growth_pct"]
                mid_cell = grid_rows[1]["cells"][1]
                implied_expectation_text = (
                    f"当前价 {cur_sym}{px} 落在【{grid_rows[br]['row_label']} {matched_m}x {mult_label} × 盈利变化 {matched_g:+.1f}%】附近；"
                    f"中性情景({grid_rows[1]['multiple']}x {mult_label}、变化 {g_cols[1]:+.1f}%)对应 {cur_sym}{mid_cell['implied_price']}（较现价 {mid_cell['upside_pct']:+.1f}%）。"
                )
            elif reverse_expectation:
                implied_expectation_text = reverse_expectation["summary"]

            sensitivity_matrix = {
                "multiple_label": mult_label,
                "growth_source": g_source,
                "base_growth_pct": round(base_g, 1),
                "col_headers": [f"压力 {g_cols[0]:+.0f}%", f"基准 {g_cols[1]:+.0f}%", f"乐观 {g_cols[2]:+.0f}%"],
                "rows": grid_rows,
                "implied_expectation_text": implied_expectation_text,
            }

    # 4) 资产负债表与现金流健康排雷灯
    health_checks = _build_health_checks(item, trends)

    # 5) 现金流门控的四象限定位（严禁把净现比/派息覆盖率不达标的标的误归为“高股息防线”）
    t_code = trends.get("trend_code") or "insufficient"
    cash_div_ok = ocf_exempt or (
        (ocf_to_np is None or ocf_to_np >= 0.7)
        and (div_cov is None or div_cov >= 1.0)
    )
    if div_yield is not None and div_yield >= 4.0 and t_code != "under_pressure" and cash_div_ok:
        q_id, q_label, q_desc = (
            "dividend_fortress",
            "高股息防线配置区",
            "股息率 ≥ 4.0% 且现金流充分覆盖分红，具备真实红利安全垫",
        )
    elif div_yield is not None and div_yield >= 4.0 and not cash_div_ok:
        q_id, q_label, q_desc = (
            "high_yield_trap_check",
            "高派息待验 · 现金流/周期博弈区",
            "表观股息率虽高，但净现比或派息现金覆盖率不足，需警惕存货占款或盈利下行导致高息不可持续",
        )
    elif paradigm_shift_triggered:
        q_id, q_label, q_desc = (
            "paradigm_shift_game",
            "估值范式切换 · 反向预期博弈区",
            "历史高估值分位已失效，市场正以低倍数重新定价未来盈利拐点，核心看反向隐含增速与证伪指标",
        )
    elif is_price_position_only:
        q_id, q_label, q_desc = (
            "hk_peg_watch",
            "港股 · 同业锚与反向预期观察区",
            "港股已隔离股价代理分位，重点结合同业稳态锚与反向隐含预期评估安全边际",
        )
    elif not history_valid:
        q_id, q_label, q_desc = (
            "growth_new",
            "次新 / 高弹性成长观察区",
            "历史样本不足 3 年，不看历史分位，重点跟踪同业锚、景气度与单店/订单兑现",
        )
    elif w_code == "low" and t_code in ("accelerating", "resilient", "turnaround"):
        q_id, q_label, q_desc = (
            "value_quality",
            "基本面稳健 · 历史偏低水位区",
            "业绩维持韧性或加速，同时估值处于近 5 年偏低分位，赔率相对友好",
        )
    elif w_code == "low" and t_code in ("under_pressure", "decelerating"):
        q_id, q_label, q_desc = (
            "turnaround_check",
            "估值偏低 · 基本面待验拐点区",
            "价格已充分反映悲观预期，但业绩仍处承压/换挡期，需盯紧拐点信号再右侧确认",
        )
    else:
        q_id, q_label, q_desc = (
            "quality_watch",
            "核心标的 · 中枢/偏高观察区",
            "估值处于历史中枢或偏高水位，更适合跟踪业绩兑现消化估值或等待回撤窗口",
        )

    if div_yield is not None and div_yield >= 4.0 and primary == "pb" and cash_div_ok:
        quick_anchor = f"PB {pb}x · 股息{div_yield}%" if pb else f"股息 {div_yield}%"
    elif paradigm_shift_triggered and reverse_expectation and reverse_expectation.get("mid_implied_change_pct") is not None:
        quick_anchor = f"{mult_label} {cur_mult}x · 隐含预期 {reverse_expectation['mid_implied_change_pct']:+.0f}%"
    elif not history_valid and peg_val is not None:
        quick_anchor = f"PE {active_pe}x · PEG {peg_val}"
    elif primary == "pb" and pb is not None:
        quick_anchor = f"PB {pb}x" + (f" ({pct_val}%分位)" if pct_val is not None else "")
    elif active_pe is not None:
        quick_anchor = f"{'前瞻PE' if fwd_pe else 'PE'} {active_pe}x" + (f" ({pct_val}%分位)" if pct_val is not None else "")
    else:
        quick_anchor = "估值口径待补"

    return {
        "percentile": pct_val,
        "px_pct_5y": px_pos,
        "sample_days": sample_days,
        "history_valid": history_valid,
        "paradigm_shift_triggered": paradigm_shift_triggered,
        "history_warning": history_warning,
        "is_price_position_only": is_price_position_only,
        "is_proxy_percentile": bool(val_hist.get("is_proxy_percentile")),
        "watermark_code": w_code,
        "watermark_label": w_label,
        "peg": peg_val,
        "quick_anchor": quick_anchor,
        "reverse_expectation": reverse_expectation,
        "health_checks": health_checks,
        "scenario_band": scenario_band,
        "dividend_floors": dividend_floors,
        "formula_specs": formula_specs,
        "sensitivity_matrix": sensitivity_matrix,
        "implied_expectation_text": implied_expectation_text,
        "quadrant": {"id": q_id, "label": q_label, "desc": q_desc},
    }


# =====================================================================
# 4. 同赛道横向 PK 总结 + 仅自用“客户尖锐追问弹药库”
# =====================================================================
def build_sector_pk_summary(group_items: list[dict[str, Any]]) -> dict[str, Any]:
    """针对同一估值范式内的 2+ 只标的，生成可验证的横向 PK 对比结论。"""
    if len(group_items) < 2:
        return {"has_pk": False, "insights": [], "leaders": {}}

    def _best(key: str, reverse: bool = True) -> dict[str, Any] | None:
        valid = [x for x in group_items if x.get(key) is not None]
        if not valid:
            return None
        valid.sort(key=lambda x: float(x[key]), reverse=reverse)
        top = valid[0]
        return {"name": top["name"], "canonical": top["canonical"], "value": top[key]}

    roe_top = _best("roe", True)
    div_top = _best("div_yield_pct", True)
    grow_top = _best("profit_yoy", True)
    primary = group_items[0].get("primary_anchor") or "pe"
    cheap_key = "pb" if primary == "pb" else "pe"
    valid_cheap = [x for x in group_items if x.get(cheap_key) is not None and float(x[cheap_key]) > 0]
    cheap_top = None
    if valid_cheap:
        valid_cheap.sort(key=lambda x: float(x[cheap_key]))
        cheap_top = {"name": valid_cheap[0]["name"], "canonical": valid_cheap[0]["canonical"], "value": valid_cheap[0][cheap_key]}

    insights: list[str] = []
    if roe_top and cheap_top:
        if roe_top["canonical"] == cheap_top["canonical"]:
            insights.append(
                f"盈利与估值共振：{roe_top['name']} 同时拥有组内最高 ROE({roe_top['value']}%) 与最低 {cheap_key.upper()}({cheap_top['value']}x)。"
            )
        else:
            insights.append(
                f"质地 vs 折价分化：{roe_top['name']} 盈利能力居首(ROE {roe_top['value']}%)，而 {cheap_top['name']} 估值折价最深({cheap_key.upper()} {cheap_top['value']}x)。"
            )
    if div_top and float(div_top["value"]) >= 2.0:
        insights.append(f"现金回报防守：{div_top['name']} 股息率居组内第一({div_top['value']}%)，下行保护垫最厚。")
    if grow_top:
        insights.append(f"业绩动能领先：{grow_top['name']} 最新净利增速最快({grow_top['value']:+.1f}%)。")

    return {
        "has_pk": True,
        "leaders": {
            "highest_roe": roe_top,
            "highest_div": div_top,
            "fastest_growth": grow_top,
            "lowest_valuation": cheap_top,
        },
        "insights": insights,
    }


def build_advisor_qa_ammo(item: dict[str, Any], val_anchors: dict[str, Any], trends: dict[str, Any]) -> list[dict[str, str]]:
    """纯确定性生成“客户最可能追问的 2 个尖锐问题 + 客观应答逻辑”（仅自用可见，不导出长图）。"""
    qa: list[dict[str, str]] = []
    name = item.get("name") or "该标的"
    primary = item.get("primary_anchor") or "pe"
    div_y = item.get("div_yield_pct")
    pct = val_anchors.get("percentile")
    t_code = trends.get("trend_code")
    history_valid = val_anchors.get("history_valid")

    if val_anchors.get("is_price_position_only"):
        qa.append({
            "q": f"为什么港股{name}不展示 5 年历史 PE 分位？",
            "a": f"公开免费数据源缺少港股连续 5 年的动态 PE-TTM 序列，若用股价位置冒充估值分位，会把业绩高增的公司误判为高估；因此改为直接看当前 PE/PEG 与 3×3 敏感性矩阵。",
        })
    elif not history_valid:
        qa.append({
            "q": f"为什么不给{name}画 5 年历史估值分位区间？",
            "a": f"{name}上市/有效历史交易样本不足 2 年，硬套历史高低点会严重失真；这类标的应重点看 PEG 匹配度与最新财报的营收/毛利率兑现节奏。",
        })
    elif pct is not None and pct <= 30 and t_code in ("under_pressure", "decelerating"):
        qa.append({
            "q": f"{name}估值已经处于近5年 {pct:.0f}% 低分位，现在便宜是不是“价值陷阱”？",
            "a": f"低估值本身不是立刻上涨的理由，当前{trends.get('trend_label')}（{trends.get('trend_detail')}）；需要把下季财报营收/利润增速止跌作为右侧确认信号，控制建仓节奏。",
        })
    elif pct is not None and pct >= 70:
        qa.append({
            "q": f"{name}基本面不错，但现在处于近5年 {pct:.0f}% 高分位，还能追吗？",
            "a": "高分位意味着市场已把乐观预期打入股价，此时买入容错率偏低；可通过 3×3 敏感性矩阵看清隐含增速，更适合等待业绩消化或情绪回撤窗口。",
        })

    if div_y is not None and div_y >= 4.0:
        qa.append({
            "q": f"{name}股息率有 {div_y}%，会不会出现“赚了股息亏了股价”？",
            "a": f"核心看两点：一是盈利与 ROE 能否守住（当前净现比/ROE 质量评级 {trends.get('quality_grade')}），二是分红率是否稳定；只要利润不大幅滑坡，高股息在回调时会自然抬升收益率吸引配置盘托底。",
        })
    elif primary == "pb":
        qa.append({
            "q": f"同样买金融/银行，看 PB 低就够了吗？",
            "a": "单看 PB 容易踩坑，必须用 PB-ROE 联合看：高 ROE 公司理应享受更高 PB 溢价，只有当 ROE 稳健且股息率具备吸引力时，低 PB 才是真安全边际。",
        })

    if len(qa) < 2:
        qa.append({
            "q": f"如果只盯 1 个指标来跟踪{name}，我下一季度该看什么？",
            "a": f"优先盯紧「{(item.get('manual_anchors') or ['核心盈利增速与毛利率'])[0]}」以及 3×3 矩阵里的中性增速能否兑现，一旦连续两季低于保守假设就需重新评估。",
        })

    return qa[:2]
