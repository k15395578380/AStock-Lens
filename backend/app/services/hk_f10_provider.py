"""港股 F10 多期财报/分红/真实历史估值重建引擎 + A 股滚动 12M(TTM) 精确股息率引擎。

彻底解决 4 大核心客观数据硬伤：
1. A 股中期+年度分红截断/双算（如招商银行/交通银行等）：
   - 直连东财结构化分红明细 RPT_SHAREBONUS_DET（零正则脆弱性），与同花顺分红双源兜底；
   - 按「除权除息日滚动 365 天 + 报告期去重（每期型最多 1 次年报 + 1 次中报）」精确计算真实 TTM 股息率。
2. 港股多期财报缺失（此前 stock_hk_financial_indicator_em 仅 1 行无报告期）：
   - 直连东财数据中心 RPT_HKF10_FN_MAININDICATOR（非 push2 不限流），拿到近 5~8 期完整年报/中报、
     币种 CURRENCY、年化 ROE_YEARLY、EPS_TTM、BPS、每股经营现金流与净利增速。
3. 港股跨币种错配（CNY/USD 财报 vs HKD 现价的 8%~10% 系统性偏差）：
   - 日缓存实时汇率（CNY->HKD, USD->HKD），所有非港币 EPS/BPS/DPS 统一折算为 HKD 后再计算 PE/PB/股息率。
4. 港股近 5 年真实 PE-TTM / PB 分位序列重建：
   - 将东财多期 EPS_TTM(HKD) / BPS(HKD) 按财报日期对齐到腾讯港股近 5 年前复权日线，
     逐日重建真实历史 PE(t) 与 PB(t) 序列，彻底告别“股价位置冒充 PE 分位”。
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import akshare as ak
import numpy as np
import pandas as pd

from ..datasource.akshare_source import parse_cn_num, source, tracked_call
from . import cache
from .http_pool import get_http_client
from .stock_research_analytics import _summarize_trend_and_quality
from .utils import safe_round

log = logging.getLogger(__name__)

EM_DATACENTER_URL = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
EM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://emweb.securities.eastmoney.com/",
}


# =====================================================================
# 1. 实时汇率引擎（CNY / USD -> HKD，12 小时缓存）
# =====================================================================
def get_fx_to_hkd_rates() -> dict[str, float]:
    """返回各财报币种折算为港币（HKD）的乘数：1 CNY -> ~1.085 HKD, 1 USD -> ~7.78 HKD。"""
    day_key = datetime.now().strftime("%Y-%m-%d")

    def _load() -> dict[str, float]:
        rates = {"HKD": 1.0, "CNY": 1.085, "RMB": 1.085, "USD": 7.78}
        try:
            df = ak.fx_spot_quote()
            if df is not None and not df.empty and "货币对" in df.columns:
                usd_cny = None
                hkd_cny = None
                for _, r in df.iterrows():
                    pair = str(r.get("货币对") or "").upper()
                    bid = parse_cn_num(r.get("买报价"))
                    ask = parse_cn_num(r.get("卖报价"))
                    mid = (bid + ask) / 2.0 if (bid and ask) else (bid or ask)
                    if not mid or mid <= 0:
                        continue
                    if "USD/CNY" in pair:
                        usd_cny = mid
                    elif "HKD/CNY" in pair:
                        hkd_cny = mid
                if hkd_cny and 0.75 <= hkd_cny <= 1.05:
                    cny_to_hkd = round(1.0 / hkd_cny, 4)
                    rates["CNY"] = cny_to_hkd
                    rates["RMB"] = cny_to_hkd
                if usd_cny and hkd_cny and 6.0 <= usd_cny <= 8.5 and 0.75 <= hkd_cny <= 1.05:
                    usd_to_hkd = round(usd_cny / hkd_cny, 4)
                    if 7.70 <= usd_to_hkd <= 7.90:
                        rates["USD"] = usd_to_hkd
        except Exception as e:  # noqa: BLE001
            log.debug("实时汇率拉取降级使用默认参考汇率: %s", e)
        return rates

    return cache.cached(f"research:fx_to_hkd_v1:{day_key}", ttl=43200, fn=_load) or {
        "HKD": 1.0,
        "CNY": 1.085,
        "RMB": 1.085,
        "USD": 7.78,
    }


def _norm_currency_code(raw: Any) -> str:
    txt = str(raw or "").strip().upper()
    if any(k in txt for k in ("CNY", "RMB", "人民币", "元")):
        return "CNY"
    if any(k in txt for k in ("USD", "美元", "美金")):
        return "USD"
    if any(k in txt for k in ("HKD", "港币", "港元")):
        return "HKD"
    return "HKD"


def _fetch_em_datacenter(report_name: str, filter_str: str, sort_col: str, page_size: int = 16) -> list[dict[str, Any]]:
    """直连东财数据中心 JSON 接口（非 push2，稳定不限流）。"""
    params = {
        "reportName": report_name,
        "columns": "ALL",
        "filter": filter_str,
        "pageNumber": "1",
        "pageSize": str(page_size),
        "sortColumns": sort_col,
        "sortTypes": "-1",
        "source": "F10",
        "client": "PC",
    }
    resp = get_http_client().get(EM_DATACENTER_URL, params=params, headers=EM_HEADERS, timeout=8.0)
    resp.raise_for_status()
    payload = resp.json() or {}
    return ((payload.get("result") or {}).get("data")) or []


# =====================================================================
# 2. A 股精确 TTM 股息率引擎（除权日滚动 365 天 + 报告期去重 + 双源）
# =====================================================================
def _classify_report_period(raw_period: Any) -> tuple[str, str]:
    """将 '2025-12-31' / '2025年报' / '2025中报' 归一为 (年份, 期型: A/H1/Q3/Q1/OTHER)。"""
    s = str(raw_period or "").strip()
    yr_m = re.search(r"(20\d{2})", s)
    yr = yr_m.group(1) if yr_m else ""
    if "12-31" in s or "年报" in s or "年度" in s:
        return yr, "A"
    if "06-30" in s or "中报" in s or "中期" in s or "半年" in s:
        return yr, "H1"
    if "09-30" in s or "三季" in s:
        return yr, "Q3"
    if "03-31" in s or "一季" in s:
        return yr, "Q1"
    return yr, "OTHER"


def _parse_dps_from_plan(plan_txt: str) -> float | None:
    """兼容 '10派20.00元(含税)' 与 '每股派2.00元' 两种写法，返回每股现金派息（元）。"""
    txt = str(plan_txt or "").replace(" ", "")
    m10 = re.search(r"10派([0-9]+(?:\.[0-9]+)?)元", txt)
    if m10:
        return round(float(m10.group(1)) / 10.0, 5)
    m1 = re.search(r"每股派([0-9]+(?:\.[0-9]+)?)元", txt)
    if m1:
        return round(float(m1.group(1)), 5)
    return None


def _aggregate_ttm_dividends(records: list[dict[str, Any]]) -> dict[str, Any]:
    """基于已实施分红记录，按『除权日滚动 365 天 + 每期型最多取最新 1 次』精确计算 TTM 每股派息。"""
    if not records:
        return {"dps": None, "detail": None}

    today = datetime.now().date()
    cutoff_365 = today - timedelta(days=365)

    # 先按 (年份, 期型) 去重，保留除权日最新的那条
    dedup_map: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in records:
        dps = rec.get("dps")
        if dps is None or dps <= 0:
            continue
        yr, ptype = _classify_report_period(rec.get("report_date"))
        key = (yr, ptype) if yr else (str(rec.get("ex_date") or ""), ptype)
        prev = dedup_map.get(key)
        if prev is None or str(rec.get("ex_date") or "") > str(prev.get("ex_date") or ""):
            dedup_map[key] = {**rec, "yr": yr, "ptype": ptype}

    clean_list = sorted(
        dedup_map.values(),
        key=lambda x: (str(x.get("ex_date") or ""), str(x.get("yr") or "")),
        reverse=True,
    )
    if not clean_list:
        return {"dps": None, "detail": None}

    # 1) 优先取除权日在最近 365 天内的记录（每种期型 A/H1/Q3/Q1 最多计入最新 1 次，防 365 天内跨两次年报双算）
    picked_by_type: dict[str, dict[str, Any]] = {}
    for rec in clean_list:
        ex_str = str(rec.get("ex_date") or "")[:10]
        try:
            ex_dt = datetime.strptime(ex_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if cutoff_365 <= ex_dt <= today:
            pt = rec["ptype"]
            if pt not in picked_by_type:
                picked_by_type[pt] = rec

    # 2) 关键补齐：如果近 365 天内只有中报/季报（例如上一年报除权日刚好在 375 天前），
    #    必须补入最近一次已实施的年报（A），彻底避免招行/交行等银行股息率腰斩！
    if picked_by_type and "A" not in picked_by_type:
        latest_annual = next(
            (
                r for r in clean_list
                if r["ptype"] == "A"
                and r.get("ex_date")
                and str(r["ex_date"])[:10] <= today.strftime("%Y-%m-%d")
                and (today - datetime.strptime(str(r["ex_date"])[:10], "%Y-%m-%d").date()).days <= 540
            ),
            None,
        )
        if latest_annual:
            picked_by_type["A"] = latest_annual

    # 3) 若近 365 天无除权记录（例如年报刚刚超过 365 天未到今年除权日），回退取最近 1 个完整财年的全部已实施分红
    if not picked_by_type:
        latest_implemented = next(
            (r for r in clean_list if not r.get("ex_date") or str(r["ex_date"])[:10] <= today.strftime("%Y-%m-%d")),
            clean_list[0],
        )
        target_yr = latest_implemented.get("yr")
        if target_yr:
            for r in clean_list:
                if r.get("yr") == target_yr and r["ptype"] not in picked_by_type:
                    picked_by_type[r["ptype"]] = r
        else:
            picked_by_type[latest_implemented["ptype"]] = latest_implemented

    total_dps = round(sum(float(r["dps"]) for r in picked_by_type.values()), 4)
    parts = [f"{r.get('yr') or ''}{r['ptype']}({r['dps']:.2f})" for r in picked_by_type.values()]
    return {"dps": total_dps if total_dps > 0 else None, "detail": "+".join(parts)}


def compute_a_ttm_dividend_yield(code: str, price: float | None) -> dict[str, Any]:
    """A 股精确 TTM 股息率（东财结构化分红优先 + 同花顺兜底，24 小时缓存）。"""
    c = str(code).zfill(6)
    day_key = datetime.now().strftime("%Y-%m-%d")

    from .research_observations import observe

    def record(records, provider):
        # Only dated, implemented payments. Never aggregate across providers or years.
        paid = {(x["ex_date"], x["report_date"]): x["dps"] for x in records
                if x.get("ex_date") and len(x["ex_date"]) == 10 and x["ex_date"] <= day_key
                and x.get("report_date") and len(x["report_date"]) == 10}
        if paid:
            year = max(period for _, period in paid)[:4]
            amount = sum(v for (_, period), v in paid.items() if period.startswith(year))
            observe(c, "dividend", {"year": year, "dps": round(amount, 5), "provider": provider})

    def _load() -> dict[str, Any]:
        # 优先源：东财数据中心结构化分红明细 RPT_SHAREBONUS_DET（无需正则，带精确除权除息日）
        em_records: list[dict[str, Any]] = []
        try:
            rows = tracked_call(
                f"A股分红明细(东财F10:{c})",
                lambda: _fetch_em_datacenter(
                    "RPT_SHAREBONUS_DET",
                    f'(SECURITY_CODE="{c}")',
                    "EX_DIVIDEND_DATE",
                    page_size=12,
                ),
                push2=False,
                retries=1,
            )
            for r in rows:
                plan_progress = str(r.get("ASSIGN_PROGRESS") or "")
                ex_date = str(r.get("EX_DIVIDEND_DATE") or "")[:10]
                if not ex_date or ex_date == "None":
                    continue
                if plan_progress and any(k in plan_progress for k in ("预案", "不分配", "股东大会")):
                    if "实施" not in plan_progress:
                        continue
                pretax_10 = parse_cn_num(r.get("PRETAX_BONUS_RMB"))
                dps = round(pretax_10 / 10.0, 5) if (pretax_10 and pretax_10 > 0) else None
                if dps is None:
                    dps = _parse_dps_from_plan(str(r.get("IMPL_PLAN_PROFILE") or ""))
                if dps and dps > 0:
                    em_records.append({
                        "report_date": str(r.get("REPORT_DATE") or "")[:10],
                        "ex_date": ex_date,
                        "dps": dps,
                    })
        except Exception as e:  # noqa: BLE001
            log.debug("东财分红明细 %s 跳过: %s", c, e)

        if em_records:
            record(em_records, "东财")
            agg = _aggregate_ttm_dividends(em_records)
            if agg.get("dps"):
                return {**agg, "source": "东财分红TTM(除权日滚动12M)"}

        # 备用源：同花顺历史分红
        ths_records: list[dict[str, Any]] = []
        try:
            df = source.dividends(c)
            if df is not None and not df.empty:
                plan_col = next((col for col in df.columns if "方案" in str(col)), None)
                rep_col = next((col for col in df.columns if "报告期" in str(col)), None)
                ex_col = next((col for col in df.columns if "除权除息日" in str(col)), None)
                status_col = next((col for col in df.columns if any(k in str(col) for k in ("进度", "状态"))), None)
                if plan_col:
                    for _, row in df.head(12).iterrows():
                        if status_col:
                            st = str(row.get(status_col) or "")
                            if st and ("预案" in st or "不分配" in st) and "实施" not in st:
                                continue
                        dps = _parse_dps_from_plan(str(row.get(plan_col) or ""))
                        if not dps or dps <= 0:
                            continue
                        ex_raw = str(row.get(ex_col) or "").strip()[:10] if ex_col else ""
                        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", ex_raw):
                            ex_raw = ""
                        ths_records.append({
                            "report_date": str(row.get(rep_col) or "") if rep_col else "",
                            "ex_date": ex_raw,
                            "dps": dps,
                        })
        except Exception as e:  # noqa: BLE001
            log.debug("同花顺分红明细 %s 跳过: %s", c, e)

        if ths_records:
            record(ths_records, "同花顺")
            agg = _aggregate_ttm_dividends(ths_records)
            if agg.get("dps"):
                return {**agg, "source": "同花顺分红TTM(除权日滚动12M)"}

        return {"dps": None, "detail": None, "source": None}

    info = cache.cached(f"research:a_dps_ttm_v3:{c}:{day_key}", ttl=86400, fn=_load) or {}
    dps = info.get("dps")
    div_yield = safe_round((dps / price) * 100.0, 2) if (dps and price and price > 0) else None
    return {
        "dps": dps,
        "div_yield_pct": div_yield,
        "dps_detail": info.get("detail"),
        "dps_source": info.get("source"),
    }


# =====================================================================
# 3. 港股 F10 多期财报 + 汇率对齐 + 真实 5 年 PE/PB 历史序列重建
# =====================================================================
def _parse_hk_div_amount_and_ccy(row: dict[str, Any]) -> tuple[float | None, str]:
    """从东财港股分红记录 RPT_HKF10_FN_DIVIDEND 解析每股派息金额与币种。"""
    plan_txt = str(row.get("IMPL_PLAN_PROFILE") or row.get("DIVIDEND_PLAN") or row.get("PLAN_EXPLAIN") or "")
    ccy = _norm_currency_code(row.get("CURRENCY") or plan_txt)
    for k in ("PER_SHARE_DIV", "DIV_TAX", "PRETAX_BONUS_HKD", "CASH_DIV"):
        v = parse_cn_num(row.get(k))
        if v and v > 0:
            return float(v), ccy
    m = re.search(r"每股派[^\d]{0,6}([0-9]+(?:\.[0-9]+)?)", plan_txt)
    if m:
        return float(m.group(1)), ccy
    return None, ccy


def _rebuild_hk_val_history(
    kline_points: list[tuple[str, float]],
    fin_snapshots: list[dict[str, Any]],
) -> dict[str, Any]:
    """用东财多期 EPS_TTM(HKD) / BPS(HKD) 对齐腾讯港股近 5 年日线，重建真实历史 PE-TTM / PB 分位序列。"""
    if len(kline_points) < 20:
        return {"sample_days": len(kline_points), "is_price_position_only": True}

    closes = [p[1] for p in kline_points]
    s_px = pd.Series(closes, dtype=float)
    cur_px = float(s_px.iloc[-1])
    out: dict[str, Any] = {
        "sample_days": len(kline_points),
        "px_pct_5y": safe_round(float((s_px <= cur_px).mean() * 100.0), 1),
        "px_p25": safe_round(float(np.percentile(s_px, 25)), 2),
        "px_p50": safe_round(float(np.percentile(s_px, 50)), 2),
        "px_p75": safe_round(float(np.percentile(s_px, 75)), 2),
        "is_price_position_only": True,
    }

    # 需要至少 2 期跨度覆盖才能重建有意义的真实历史 PE/PB 序列
    valid_eps_snaps = sorted(
        [x for x in fin_snapshots if x.get("report_date") and x.get("eps_ttm_hkd") and x["eps_ttm_hkd"] > 0.01],
        key=lambda x: x["report_date"],
    )
    valid_bps_snaps = sorted(
        [x for x in fin_snapshots if x.get("report_date") and x.get("bps_hkd") and x["bps_hkd"] > 0.01],
        key=lambda x: x["report_date"],
    )

    def _align_series(snaps: list[dict[str, Any]], field: str, upper_bound: float) -> list[float]:
        if len(snaps) < 2:
            return []
        vals: list[float] = []
        s_idx = 0
        # 财报通常在报告期后约 60 天披露，但用于跨年估值分位对齐，按报告期向前对齐最近一期即可
        for dt_str, px in kline_points:
            while s_idx + 1 < len(snaps) and snaps[s_idx + 1]["report_date"] <= dt_str:
                s_idx += 1
            if dt_str >= snaps[0]["report_date"]:
                denom = float(snaps[s_idx][field])
                if denom > 0.01:
                    ratio = px / denom
                    if 0.05 < ratio < upper_bound:
                        vals.append(ratio)
        return vals

    pe_hist = _align_series(valid_eps_snaps, "eps_ttm_hkd", 300.0)
    pb_hist = _align_series(valid_bps_snaps, "bps_hkd", 60.0)

    if len(pe_hist) >= 120:
        pe_s = pd.Series(pe_hist, dtype=float)
        cur_pe = float(pe_s.iloc[-1])
        pe_mean = float(pe_s.mean())
        out["pe_pct_5y"] = safe_round(float((pe_s <= cur_pe).mean() * 100.0), 1)
        out["pe_p25"] = safe_round(float(np.percentile(pe_s, 25)), 1)
        out["pe_p50"] = safe_round(float(np.percentile(pe_s, 50)), 1)
        out["pe_p75"] = safe_round(float(np.percentile(pe_s, 75)), 1)
        out["pe_cv"] = safe_round(float(pe_s.std() / pe_mean), 2) if pe_mean > 0 else None
        out["cur_pe_ttm"] = safe_round(cur_pe, 1)
        out["pe_sample_days"] = len(pe_hist)
        out["is_price_position_only"] = False
        out["reconstructed_hk_val"] = True

    if len(pb_hist) >= 120:
        pb_s = pd.Series(pb_hist, dtype=float)
        cur_pb = float(pb_s.iloc[-1])
        pb_mean = float(pb_s.mean())
        out["pb_pct_5y"] = safe_round(float((pb_s <= cur_pb).mean() * 100.0), 1)
        out["pb_p25"] = safe_round(float(np.percentile(pb_s, 25)), 2)
        out["pb_p50"] = safe_round(float(np.percentile(pb_s, 50)), 2)
        out["pb_p75"] = safe_round(float(np.percentile(pb_s, 75)), 2)
        out["pb_cv"] = safe_round(float(pb_s.std() / pb_mean), 2) if pb_mean > 0 else None
        out["pb_sample_days"] = len(pb_hist)
        out["is_price_position_only"] = False
        out["reconstructed_hk_val"] = True

    return out


def fetch_hk_f10_bundle(code: str, quote: dict[str, Any]) -> dict[str, Any]:
    """港股完整基本面 + 多期趋势 + 汇率对齐 + TTM 分红 + 重建 5 年 PE/PB 历史分位。"""
    c = str(code).zfill(5)
    day_key = datetime.now().strftime("%Y-%m-%d")
    fx_rates = get_fx_to_hkd_rates()

    def _load_hk_f10() -> dict[str, Any]:
        out: dict[str, Any] = {
            "currency": "HKD",
            "report_period": None,
            "eps_ttm_hkd": None,
            "bps_hkd": None,
            "ocfps_hkd": None,
            "debt_asset_ratio": None,
            "roe": None,
            "gross_margin": None,
            "net_margin": None,
            "rev_yoy": None,
            "profit_yoy": None,
            "pe_em": None,
            "pb_em": None,
            "div_yield_em": None,
            "dps_hkd": None,
            "dps_detail": None,
            "trends": _summarize_trend_and_quality([]),
            "fin_snapshots": [],
        }

        # 1) 东财港股多期主要财务指标（一次拿到近 5~8 年年报+中报）
        try:
            rows = tracked_call(
                f"港股多期财报(东财F10:{c})",
                lambda: _fetch_em_datacenter(
                    "RPT_HKF10_FN_MAININDICATOR",
                    f'(SECURITY_CODE="{c}")',
                    "REPORT_DATE",
                    page_size=16,
                ),
                push2=False,
                retries=1,
            )
            if rows:
                # 按报告期升序排列以构造趋势与历史估值快照
                rows_sorted = sorted(rows, key=lambda x: str(x.get("REPORT_DATE") or "")[:10])
                latest = rows_sorted[-1]
                fin_ccy = _norm_currency_code(latest.get("CURRENCY"))
                fx_mul = fx_rates.get(fin_ccy, 1.0)
                out["currency"] = fin_ccy
                out["report_period"] = str(latest.get("REPORT_DATE") or "")[:10]

                eps_raw = parse_cn_num(latest.get("EPS_TTM")) or parse_cn_num(latest.get("BASIC_EPS"))
                bps_raw = parse_cn_num(latest.get("BPS"))
                ocfps_raw = parse_cn_num(latest.get("PER_NETCASH_OPERATE"))
                out["eps_ttm_hkd"] = round(eps_raw * fx_mul, 4) if eps_raw is not None else None
                out["bps_hkd"] = round(bps_raw * fx_mul, 4) if bps_raw is not None else None
                out["ocfps_hkd"] = round(ocfps_raw * fx_mul, 4) if ocfps_raw is not None else None
                out["debt_asset_ratio"] = safe_round(parse_cn_num(latest.get("DEBT_ASSET_RATIO")), 1)

                # 优先取年化 ROE_YEARLY，避免港股中报 ROE 未年化减半
                roe_v = parse_cn_num(latest.get("ROE_YEARLY"))
                if roe_v is None:
                    roe_v = parse_cn_num(latest.get("ROE_AVG"))
                out["roe"] = safe_round(roe_v, 2)
                out["gross_margin"] = safe_round(parse_cn_num(latest.get("GROSS_PROFIT_RATIO")), 2)
                out["net_margin"] = safe_round(parse_cn_num(latest.get("NET_PROFIT_RATIO")), 2)
                out["rev_yoy"] = safe_round(parse_cn_num(latest.get("OPERATE_INCOME_YOY")), 2)
                out["profit_yoy"] = safe_round(parse_cn_num(latest.get("HOLDER_PROFIT_YOY")), 2)

                # 构造多期快照（用于 5 年真实 PE/PB 重建）和 3~4 期趋势序列
                fin_snaps: list[dict[str, Any]] = []
                all_series: list[dict[str, Any]] = []
                for r in rows_sorted:
                    dt = str(r.get("REPORT_DATE") or "")[:10]
                    if not dt:
                        continue
                    r_ccy = _norm_currency_code(r.get("CURRENCY") or fin_ccy)
                    r_fx = fx_rates.get(r_ccy, 1.0)
                    r_eps_ttm = parse_cn_num(r.get("EPS_TTM"))
                    r_eps_basic = parse_cn_num(r.get("BASIC_EPS"))
                    r_bps = parse_cn_num(r.get("BPS"))
                    r_ocfps = parse_cn_num(r.get("PER_NETCASH_OPERATE"))
                    # 对于年报若缺 EPS_TTM，可用 BASIC_EPS 补充
                    eps_use = r_eps_ttm if r_eps_ttm is not None else (r_eps_basic if dt.endswith("12-31") else None)
                    fin_snaps.append({
                        "report_date": dt,
                        "eps_ttm_hkd": round(eps_use * r_fx, 4) if eps_use is not None else None,
                        "bps_hkd": round(r_bps * r_fx, 4) if r_bps is not None else None,
                    })

                    ocf_denom = r_eps_basic if (r_eps_basic and r_eps_basic > 0.01) else r_eps_ttm
                    ocf_to_np = safe_round(r_ocfps / ocf_denom, 2) if (r_ocfps is not None and ocf_denom and ocf_denom > 0.01) else None
                    lbl = f"{dt[:4]}A" if dt.endswith("12-31") else (f"{dt[:4]}H1" if dt.endswith("06-30") else dt[:7])
                    r_roe = parse_cn_num(r.get("ROE_YEARLY"))
                    if r_roe is None:
                        r_roe = parse_cn_num(r.get("ROE_AVG"))
                    all_series.append({
                        "period": dt,
                        "label": lbl,
                        "rev_yoy": safe_round(parse_cn_num(r.get("OPERATE_INCOME_YOY")), 1),
                        "profit_yoy": safe_round(parse_cn_num(r.get("HOLDER_PROFIT_YOY")), 1),
                        "gross_margin": safe_round(parse_cn_num(r.get("GROSS_PROFIT_RATIO")), 1),
                        "net_margin": safe_round(parse_cn_num(r.get("NET_PROFIT_RATIO")), 1),
                        "roe": safe_round(r_roe, 1),
                        "ocf_to_np": ocf_to_np,
                    })

                annuals = [x for x in all_series if x["period"].endswith("12-31")][-3:]
                picked = list(annuals)
                if all_series and (not picked or picked[-1]["period"] != all_series[-1]["period"]):
                    picked.append(all_series[-1])
                if not picked:
                    picked = all_series[-4:]
                out["trends"] = _summarize_trend_and_quality(picked)
                out["fin_snapshots"] = fin_snaps
        except Exception as e:  # noqa: BLE001
            log.debug("港股多期财报东财F10 %s 跳过: %s", c, e)

        # 2) 东财港股分红明细 RPT_HKF10_FN_DIVIDEND（滚动 365 天 TTM + 币种折算 HKD）
        try:
            d_rows = tracked_call(
                f"港股分红明细(东财F10:{c})",
                lambda: _fetch_em_datacenter(
                    "RPT_HKF10_FN_DIVIDEND",
                    f'(SECURITY_CODE="{c}")',
                    "EX_DIVIDEND_DATE",
                    page_size=12,
                ),
                push2=False,
                retries=1,
            )
            hk_div_recs: list[dict[str, Any]] = []
            for r in d_rows:
                ex_date = str(r.get("EX_DIVIDEND_DATE") or "")[:10]
                if not ex_date or ex_date == "None":
                    continue
                amt, d_ccy = _parse_hk_div_amount_and_ccy(r)
                if amt and amt > 0:
                    hk_div_recs.append({
                        "report_date": str(r.get("REPORT_DATE") or r.get("FISCAL_YEAR") or "")[:10],
                        "ex_date": ex_date,
                        "dps": round(amt * fx_rates.get(d_ccy, 1.0), 4),
                    })
            if hk_div_recs:
                agg = _aggregate_ttm_dividends(hk_div_recs)
                out["dps_hkd"] = agg.get("dps")
                out["dps_detail"] = agg.get("detail")
        except Exception as e:  # noqa: BLE001
            log.debug("港股分红明细东财F10 %s 跳过: %s", c, e)

        # 3) 补充东财港股核心摘要指标（用于交叉校验 PE_TTM / PB / 股息率TTM）
        try:
            df_ind = tracked_call(
                f"港股核心指标摘要({c})",
                lambda: ak.stock_hk_financial_indicator_em(symbol=c),
                push2=False,
                retries=0,
            )
            if df_ind is not None and not df_ind.empty:
                r0 = df_ind.iloc[0]
                for col in df_ind.columns:
                    cl = str(col)
                    if "市盈率" in cl and out["pe_em"] is None:
                        out["pe_em"] = safe_round(parse_cn_num(r0.get(col)), 1)
                    elif "市净率" in cl and out["pb_em"] is None:
                        out["pb_em"] = safe_round(parse_cn_num(r0.get(col)), 2)
                    elif "股息率" in cl and out["div_yield_em"] is None:
                        out["div_yield_em"] = safe_round(parse_cn_num(r0.get(col)), 2)
        except Exception as e:  # noqa: BLE001
            log.debug("港股核心摘要 %s 跳过: %s", c, e)

        return out

    def _load_hk_kline() -> list[tuple[str, float]]:
        try:
            end_y = datetime.now().year
            start_y = end_y - 5
            resp = get_http_client().get(
                "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
                params={"_var": "kline_day", "param": f"hk{c},day,{start_y}-01-01,{end_y}-12-31,1300,qfq"},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=8.0,
            )
            resp.raise_for_status()
            txt = resp.text
            eq_pos = txt.find("={")
            payload = json.loads(txt[eq_pos + 1:] if eq_pos >= 0 else txt)
            node = (payload.get("data") or {}).get(f"hk{c}") or {}
            arr = node.get("qfqday") or node.get("day") or []
            pts: list[tuple[str, float]] = []
            for it in arr:
                if isinstance(it, list) and len(it) >= 3:
                    dt_s = str(it[0])[:10]
                    cl = parse_cn_num(it[2])
                    if dt_s and cl and cl > 0:
                        pts.append((dt_s, float(cl)))
            return pts
        except Exception as e:  # noqa: BLE001
            log.debug("腾讯港股5年K线 %s 跳过: %s", c, e)
            return []

    fin = cache.cached(f"research:hk_f10_v5:{c}:{day_key}", ttl=86400, fn=_load_hk_f10) or {}
    kline_pts = cache.cached(f"research:hk_kline_pts_v2:{c}:{day_key}", ttl=43200, fn=_load_hk_kline) or []

    price = quote.get("price")
    eps_hkd = fin.get("eps_ttm_hkd")
    bps_hkd = fin.get("bps_hkd")
    ocfps_hkd = fin.get("ocfps_hkd")

    # 优先使用“同币种港币现价 ÷ 港币折算 EPS_TTM/BPS”计算精确 PE/PB，再用东财摘要和腾讯 r_hk 兜底
    pe_calc = safe_round(price / eps_hkd, 1) if (price and eps_hkd and eps_hkd > 0.01) else None
    pb_calc = safe_round(price / bps_hkd, 2) if (price and bps_hkd and bps_hkd > 0.01) else None

    pe = pe_calc or fin.get("pe_em") or quote.get("pe")
    pb = pb_calc or fin.get("pb_em")

    dps = fin.get("dps_hkd")
    div_yield = safe_round((dps / price) * 100.0, 2) if (dps and price and price > 0) else fin.get("div_yield_em")
    if dps is None and price and div_yield and div_yield > 0:
        dps = round(price * div_yield / 100.0, 4)

    div_cash_coverage = (
        safe_round(ocfps_hkd / dps, 2)
        if (ocfps_hkd is not None and dps is not None and dps > 0.01)
        else None
    )

    val_hist = _rebuild_hk_val_history(kline_pts, fin.get("fin_snapshots") or [])

    return {
        "pe": pe,
        "pe_em": fin.get("pe_em"),
        "pb": pb,
        "fwd_pe": None,
        "eps": eps_hkd,
        "bps": bps_hkd,
        "ocfps": ocfps_hkd,
        "debt_asset_ratio": fin.get("debt_asset_ratio"),
        "dps": dps,
        "dps_detail": fin.get("dps_detail"),
        "div_yield_pct": div_yield,
        "div_cash_coverage": div_cash_coverage,
        "fin_currency": fin.get("currency") or "HKD",
        "report_period": fin.get("report_period"),
        "rev_yoy": fin.get("rev_yoy"),
        "profit_yoy": fin.get("profit_yoy"),
        "gross_margin": fin.get("gross_margin"),
        "net_margin": fin.get("net_margin"),
        "roe": fin.get("roe"),
        "fwd_eps_growth": None,
        "analyst_count": None,
        "trends": fin.get("trends") or _summarize_trend_and_quality([]),
        "val_hist": val_hist,
    }
