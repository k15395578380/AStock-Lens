"""沪市核心宽基 ETF 份额资金观察子模块（借鉴 DFD 宏观 ETF 份额对照逻辑）。

追踪沪市 8 只核心宽基 ETF 合计份额（亿份）与任一选定宽基 ETF 单位净值对比，
自动测算区间峰值、谷底、峰后回落、谷底回升与份额回补率，并附带严格的数据边界说明。
"""
from __future__ import annotations

import concurrent.futures
import logging
from datetime import datetime, timedelta
from typing import Any

import akshare as ak
import pandas as pd

from ..datasource.akshare_source import source, tracked_call
from ..db import get_setting, set_setting
from . import cache
from .market_calendar import get_all_trade_dates, latest_trade_date
from .utils import clean_json

log = logging.getLogger(__name__)

SSE_BROAD_ETFS: dict[str, str] = {
    "510300": "华泰柏瑞沪深300ETF",
    "510310": "易方达沪深300ETF",
    "510330": "华夏沪深300ETF",
    "510050": "华夏上证50ETF",
    "510500": "南方中证500ETF",
    "512100": "南方中证1000ETF",
    "588000": "华夏科创50ETF",
    "588080": "易方达科创50ETF",
}

SZSE_CORE_BROAD_ETFS: dict[str, str] = {
    "159915": "易方达创业板ETF",
    "159919": "嘉实沪深300ETF",
    "159845": "华夏中证1000ETF",
    "159949": "华安创业板50ETF",
}

ETF_SCALE_STORE_KEY = "macro_sse_broad_etf_shares_v1"
ETF_MAX_DAILY_CHANGE_PCT = 10.0


def _parse_sse_scale_total_yi(df: pd.DataFrame) -> float | None:
    """从上交所 ETF 规模表提取 8 只宽基 ETF 合计份额（统一转为亿份）。

    强熔断规则：必须集齐全部 8 只沪市核心宽基 ETF 且份额均为正数，缺任何一只即返回 None。
    """
    if df is None or df.empty:
        return None
    code_col = next((c for c in df.columns if "代码" in str(c)), None)
    share_col = next((c for c in df.columns if "份额" in str(c)), None)
    if not code_col or not share_col:
        return None

    sub = df.copy()
    sub["_etf_code"] = sub[code_col].astype(str).str.strip().str.zfill(6)
    sub = sub[sub["_etf_code"].isin(SSE_BROAD_ETFS.keys())].copy()
    if sub.empty:
        return None
    sub["_shares"] = pd.to_numeric(sub[share_col], errors="coerce")
    sub = sub[sub["_shares"].notna() & (sub["_shares"] > 0)].drop_duplicates(subset=["_etf_code"], keep="last")

    present_codes = set(sub["_etf_code"].tolist())
    if len(present_codes) < len(SSE_BROAD_ETFS):
        missing = sorted(set(SSE_BROAD_ETFS.keys()) - present_codes)
        log.warning("上交所宽基ETF规模缺只熔断：仅匹配 %d/%d 只，缺失 %s", len(present_codes), len(SSE_BROAD_ETFS), missing)
        return None

    raw_sum = float(sub["_shares"].sum())
    if raw_sum <= 0:
        return None
    if raw_sum > 1e9:
        return round(raw_sum / 1e8, 2)
    if "万" in str(share_col) or raw_sum > 1e5:
        return round(raw_sum / 1e4, 2)
    return round(raw_sum, 2)


def sanitize_etf_shares_series(
    shares_map: dict[str, Any],
    max_daily_change_pct: float = ETF_MAX_DAILY_CHANGE_PCT,
) -> tuple[dict[str, float], list[dict[str, Any]]]:
    """对历史/新增宽基 ETF 份额序列执行单日突变强熔断（相邻日 >10% 剔除隔离）。"""
    if not isinstance(shares_map, dict) or not shares_map:
        return {}, []

    parsed: list[tuple[str, float]] = []
    quarantined: list[dict[str, Any]] = []
    for d_key in sorted(shares_map.keys()):
        try:
            fv = float(shares_map[d_key])
        except (TypeError, ValueError):
            quarantined.append({"date": str(d_key), "value": shares_map[d_key], "reason": "非数值异常"})
            continue
        if fv <= 100:
            quarantined.append({"date": str(d_key), "value": fv, "reason": "合计份额异常偏低(<=100亿份)"})
            continue
        parsed.append((str(d_key), round(fv, 2)))

    if not parsed:
        return {}, quarantined

    start_idx = 0
    if len(parsed) >= 3:
        first_three_med = sorted(v for _, v in parsed[:3])[1]
        if first_three_med > 0 and abs(parsed[0][1] - first_three_med) / first_three_med * 100.0 > 15.0:
            d0, v0 = parsed[0]
            chg0 = round((v0 - first_three_med) / first_three_med * 100.0, 2)
            quarantined.append({
                "date": d0,
                "value": v0,
                "prev_date": None,
                "prev_value": round(first_three_med, 2),
                "change_pct": chg0,
                "reason": f"首日基线偏离前3节点中位数 {chg0:+.2f}%",
            })
            start_idx = 1

    clean: dict[str, float] = {}
    prev_d: str | None = None
    prev_v: float | None = None
    for d_str, val in parsed[start_idx:]:
        if prev_v is not None and prev_d is not None and prev_v > 0:
            chg_pct = (val - prev_v) / prev_v * 100.0
            try:
                day_gap = (datetime.strptime(d_str, "%Y-%m-%d") - datetime.strptime(prev_d, "%Y-%m-%d")).days
            except ValueError:
                day_gap = 1
            limit_pct = max_daily_change_pct if day_gap <= 5 else min(25.0, max_daily_change_pct * 2.5)
            if abs(chg_pct) > limit_pct:
                quarantined.append({
                    "date": d_str,
                    "value": val,
                    "prev_date": prev_d,
                    "prev_value": prev_v,
                    "change_pct": round(chg_pct, 2),
                    "reason": f"相对 {prev_d} 变动 {chg_pct:+.2f}% 超过熔断阈值 ±{limit_pct:.0f}%",
                })
                continue
        clean[d_str] = val
        prev_d, prev_v = d_str, val

    return clean, quarantined


def _fetch_single_sse_date(d_str: str) -> tuple[str, float | None]:
    try:
        df = tracked_call(
            "宽基ETF规模(上交所)",
            lambda: ak.fund_etf_scale_sse(date=d_str.replace("-", "")),
            retries=0,
        )
        return d_str, _parse_sse_scale_total_yi(df)
    except Exception:
        return d_str, None


def _sync_sse_etf_history(force: bool = False) -> dict[str, float]:
    """增量沉淀近 1 年沪市 8 只宽基 ETF 合计份额（冷启动抽样约 28 个节点，日常仅补最新日，自动清洗异常脏点）。"""
    stored: dict[str, float] = get_setting(ETF_SCALE_STORE_KEY, {}) or {}
    if not isinstance(stored, dict):
        stored = {}

    migrated = False
    for k, v in list(stored.items()):
        try:
            fv = float(v)
            if fv > 100000:
                stored[k] = round(fv / 1e4, 2)
                migrated = True
        except Exception:
            pass

    clean_stored, hist_quarantined = sanitize_etf_shares_series(stored)
    if hist_quarantined:
        log.warning("宽基ETF历史台账自动清洗 %d 个异常份额节点: %s", len(hist_quarantined), hist_quarantined[:5])
        migrated = True
    if migrated:
        set_setting(ETF_SCALE_STORE_KEY, clean_stored)
    stored = clean_stored

    all_td = get_all_trade_dates()
    ref_closed = latest_trade_date(require_closed=True)
    recent_1y = [d for d in all_td if d <= ref_closed][-250:]
    if not recent_1y:
        return stored

    need_dates: list[str] = []
    if len(stored) < 12 or force:
        step = max(1, len(recent_1y) // 26)
        sampled = set(recent_1y[::step])
        sampled.update(recent_1y[-5:])
        need_dates = sorted(d for d in sampled if d not in stored)
    else:
        need_dates = [d for d in recent_1y[-3:] if d not in stored]

    if need_dates:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(_fetch_single_sse_date, d) for d in need_dates[:30]]
            changed = False
            for fut in concurrent.futures.as_completed(futs, timeout=25):
                try:
                    d_str, val = fut.result()
                    if val is not None and val > 100:
                        stored[d_str] = float(val)
                        changed = True
                except Exception:
                    pass
            if changed:
                clean_after, new_quarantined = sanitize_etf_shares_series(stored)
                if new_quarantined:
                    log.warning("宽基ETF新拉取节点触发突变熔断已拦截: %s", new_quarantined)
                cutoff = (datetime.now() - timedelta(days=420)).strftime("%Y-%m-%d")
                trimmed = {k: v for k, v in sorted(clean_after.items()) if k >= cutoff}
                set_setting(ETF_SCALE_STORE_KEY, trimmed)
                stored = trimmed

    return stored


def _fetch_etf_nav(fund_code: str = "510300") -> pd.DataFrame:
    """获取指定宽基 ETF 的单位净值或复权收盘价序列作为右轴价格对照。"""
    code = str(fund_code or "510300").strip().zfill(6)
    if code not in SSE_BROAD_ETFS:
        code = "510300"
    start_ymd = (datetime.now() - timedelta(days=430)).strftime("%Y%m%d")
    end_ymd = datetime.now().strftime("%Y%m%d")
    try:
        df = tracked_call(
            "ETF单位净值(东财)",
            lambda: ak.fund_etf_fund_info_em(fund=code, start_date=start_ymd, end_date=end_ymd),
            retries=0,
        )
        if df is not None and not df.empty:
            dt_col = next((c for c in df.columns if "日期" in str(c)), None)
            nav_col = next((c for c in df.columns if "单位净值" in str(c)), None)
            if dt_col and nav_col:
                out = pd.DataFrame({
                    "date": pd.to_datetime(df[dt_col]).dt.strftime("%Y-%m-%d"),
                    "nav": pd.to_numeric(df[nav_col], errors="coerce"),
                }).dropna()
                return out.sort_values("date").tail(400).reset_index(drop=True)
    except Exception:
        pass

    start_dt = (datetime.now() - timedelta(days=420)).strftime("%Y-%m-%d")
    end_dt = datetime.now().strftime("%Y-%m-%d")
    bars = source.security_daily_bars(code, start_dt, end_dt, adjust="qfq")
    if bars is not None and not bars.empty:
        return pd.DataFrame({"date": bars["date"], "nav": pd.to_numeric(bars["close"], errors="coerce")}).dropna()
    return pd.DataFrame(columns=["date", "nav"])


def get_etf_flow_overview(
    window: str = "1y",
    nav_code: str = "510300",
    force: bool = False,
    include_spot: bool = True,
) -> dict[str, Any]:
    """返回宽基 ETF 合计份额 vs 选定宽基 ETF 净值双轴观测数据及量化统计。"""
    target_nav_code = str(nav_code or "510300").strip().zfill(6)
    if target_nav_code not in SSE_BROAD_ETFS:
        target_nav_code = "510300"
    target_nav_name = SSE_BROAD_ETFS[target_nav_code]

    if force:
        cache.set("macro:etf_flow_shares", None, -1)
        cache.set(f"macro:etf_nav:{target_nav_code}", None, -1)

    shares_map = cache.cached("macro:etf_flow_shares", ttl=3600, fn=lambda: _sync_sse_etf_history(force=force))
    nav_df = (
        cache.cached(f"macro:etf_nav:{target_nav_code}", ttl=3600, fn=lambda: _fetch_etf_nav(target_nav_code))
        if include_spot
        else pd.DataFrame(columns=["date", "nav"])
    )

    raw_shares_map = shares_map if isinstance(shares_map, dict) else {}
    latest_raw_date = max(raw_shares_map.keys()) if raw_shares_map else None
    shares_map, quarantined_dates = sanitize_etf_shares_series(raw_shares_map)
    latest_quarantined = bool(latest_raw_date and any(q.get("date") == latest_raw_date for q in quarantined_dates))

    if not shares_map or latest_quarantined:
        msg = (
            f"宽基 ETF 份额触发强熔断（{latest_raw_date} 单日变动异常，已隔离屏蔽）"
            if latest_quarantined
            else "暂未获取到上交所宽基 ETF 份额数据（可能受接口限流或缺只熔断影响）。"
        )
        return clean_json({
            "available": False,
            "quarantined": latest_quarantined,
            "quarantined_dates": quarantined_dates,
            "message": msg,
            "etf_list": [{"code": k, "name": v} for k, v in SSE_BROAD_ETFS.items()],
        })

    days_map = {"3m": 92, "6m": 183, "1y": 366, "all": 999}
    lookback = days_map.get(window, 366)
    cutoff = (datetime.now() - timedelta(days=lookback)).strftime("%Y-%m-%d")

    nav_lookup: dict[str, float] = {}
    if nav_df is not None and not nav_df.empty:
        for _, r in nav_df.iterrows():
            nav_lookup[str(r["date"])] = round(float(r["nav"]), 4)

    series: list[dict[str, Any]] = []
    for d in sorted(shares_map.keys()):
        if d < cutoff:
            continue
        series.append({
            "date": d,
            "shares_yi": round(float(shares_map[d]), 1),
            "nav": nav_lookup.get(d),
            "nav_510300": nav_lookup.get(d),
        })

    if not series:
        series = [
            {
                "date": d,
                "shares_yi": round(float(shares_map[d]), 1),
                "nav": nav_lookup.get(d),
                "nav_510300": nav_lookup.get(d),
            }
            for d in sorted(shares_map.keys())
        ]

    peak_item = max(series, key=lambda x: x["shares_yi"])
    after_peak = [x for x in series if x["date"] >= peak_item["date"]]
    trough_item = min(after_peak, key=lambda x: x["shares_yi"]) if after_peak else min(series, key=lambda x: x["shares_yi"])
    latest_item = series[-1]

    peak_v = peak_item["shares_yi"]
    trough_v = trough_item["shares_yi"]
    latest_v = latest_item["shares_yi"]

    drop_amt = round(peak_v - trough_v, 1)
    rebound_amt = round(latest_v - trough_v, 1)
    drop_pct = round((trough_v - peak_v) / peak_v * 100.0, 1) if peak_v > 0 else 0.0
    rebound_pct = round((latest_v - trough_v) / trough_v * 100.0, 1) if trough_v > 0 else 0.0
    recovery_pct = round(rebound_amt / drop_amt * 100.0, 1) if drop_amt > 1.0 else (100.0 if latest_v >= peak_v else 0.0)

    if latest_v >= peak_v * 0.98:
        phase_label = "份额重返高位"
    elif rebound_amt > drop_amt * 0.25:
        phase_label = "回升修复阶段"
    elif latest_v <= trough_v * 1.03:
        phase_label = "低位蓄势/流出观察"
    else:
        phase_label = "区间震荡整理"

    summary_text = (
        f"观测期内 8 只沪市宽基 ETF 份额先收缩 {drop_amt:,.0f} 亿份（{drop_pct:+.1f}%），"
        f"随后回补 {rebound_amt:,.0f} 亿份（谷底回升 {rebound_pct:+.1f}%，回补前期回落的 {recovery_pct:.1f}%）。"
    )

    # 补充沪深代表性核心宽基 ETF 实时量价矩阵（严格腾讯同源快照，不与上交所日频历史份额曲线混算）
    cross_market_spot: list[dict[str, Any]] = []
    if include_spot:
        try:
            spot_codes = ["510300", "510050", "510500", "512100", "588000"] + list(SZSE_CORE_BROAD_ETFS.keys())
            all_names = {**SSE_BROAD_ETFS, **SZSE_CORE_BROAD_ETFS}
            qdf = cache.cached("etf_flow:cross_spot", ttl=60, fn=lambda: source.spot_quotes(spot_codes))
            if qdf is not None and not qdf.empty:
                for _, r in qdf.iterrows():
                    c = str(r.get("code") or "").zfill(6)
                    amt = r.get("amount")
                    cross_market_spot.append({
                        "code": c,
                        "market": "深市" if c.startswith("159") else "沪市",
                        "name": all_names.get(c) or str(r.get("name") or c),
                        "price": round(float(r["price"]), 3) if pd.notna(r.get("price")) else None,
                        "pct": round(float(r["pct"]), 2) if pd.notna(r.get("pct")) else None,
                        "amount_yi": round(float(amt) / 1e8, 2) if pd.notna(amt) else None,
                        "vol_ratio": round(float(r["vol_ratio"]), 2) if pd.notna(r.get("vol_ratio")) else None,
                    })
        except Exception:
            pass

    return clean_json({
        "available": True,
        "quarantined": False,
        "quarantined_dates": quarantined_dates,
        "window": window,
        "nav_code": target_nav_code,
        "nav_name": target_nav_name,
        "start_date": series[0]["date"],
        "end_date": series[-1]["date"],
        "etf_count": len(SSE_BROAD_ETFS),
        "etf_list": [{"code": k, "name": v} for k, v in SSE_BROAD_ETFS.items()],
        "cross_market_spot": cross_market_spot,
        "phase_label": phase_label,
        "summary_text": summary_text,
        "stats": {
            "peak_shares_yi": peak_v,
            "peak_date": peak_item["date"],
            "trough_shares_yi": trough_v,
            "trough_date": trough_item["date"],
            "latest_shares_yi": latest_v,
            "latest_date": latest_item["date"],
            "drop_from_peak_pct": drop_pct,
            "rebound_from_trough_pct": rebound_pct,
            "recovery_ratio_pct": recovery_pct,
            "latest_nav": latest_item.get("nav"),
            "latest_nav_510300": latest_item.get("nav_510300"),
        },
        "boundaries": [
            "左侧双轴历史份额曲线严格按上交所官方披露口径统计沪市 8 只代表性宽基 ETF，绝不混拼深市不同统计口径。",
            "下方沪深核心宽基实时矩阵（含深市 159915 创业板ETF、159919 沪深300ETF、159845 中证1000ETF）统一采用腾讯实时快照展示当日量价与量比活跃度。",
            "份额变化反映机构与长期资金申赎节奏，不能直接作为短期指数涨跌的单一推导依据。",
        ],
        "series": series,
    })
