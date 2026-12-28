"""合并后的盘中看盘驾驶舱主引擎（整合原『盘中全景看盘』与『盘中归因驾驶舱』）。

核心模块：
1. 盘面五维体感仪表：赚钱效应（涨跌比+涨跌停+中位数）、量能体感（实时+预计全天+放缩量%及亿数）、
   主线与资金集中度（同花顺吸金前三+成交集中度）、风格剪刀差、外盘环境（日韩实时+隔夜美股+汇率）与港股联动。
2. 盘中即时战报（如 10:30 速览）：结构化回答大盘现状、涨跌停家数、谁涨谁跌、资金流向与今日消息线索，支持历史时刻快照对比与 AI 简评。
3. 四大宽基指数叠加分时图 + 全市场 9 档涨跌幅分布直方图。
4. 谁在拉/拖累指数（20 只权重股 + 同花顺行业贡献拆解）+ 四大核心阵营强弱 PK 矩阵 + 盘中异动。
"""
from __future__ import annotations

import concurrent.futures
import logging
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from ..datasource.akshare_source import source
from . import market_facts
from . import cache
from .fact_gate import (
    build_blocked_intraday_brief,
    build_blocked_intraday_verdict,
    gate_intraday_cockpit_facts,
)
from .hot_aggregator_service import get_hot_aggregation
from .intraday_markers_service import collect_and_get_intraday_markers
from .intraday_p2_enhancements import build_broad_etf_pulse_radar, build_opening_auction_digest
from .intraday_snapshot_service import (
    build_intraday_instant_brief,
    fetch_external_asia_us_env,
    get_intraday_progress_ratio,
    get_prev_day_sync_ratio,
    get_prev_day_turnover_fallback,
    list_intraday_snapshots,
    save_intraday_vol_curve,
)
from .market_calendar import market_phase_label
from .morning_brief_service import _fetch_overseas_intraday
from .utils import clean_json, safe_round

QUADRANT_BASKETS: list[tuple[str, str, list[str]]] = [
    (
        "高息红利",
        "银行 / 水电 / 煤炭等高股息防守底仓",
        ["601398", "601288", "600036", "600900", "601088", "600025", "600886", "601985", "600919", "601166"],
    ),
    (
        "成长科技",
        "国产半导体 / AI 算力 / 科创硬科技",
        ["002371", "688981", "688041", "688012", "688256", "603986", "300308", "601138", "300750", "002594"],
    ),
]


_spot_all_refreshing = False
_spot_all_lock = __import__("threading").Lock()


_BREADTH_BUCKETS_ORDER = [
    "跌停", "-20%~-10%", "-10%~-5%", "-5%~-2%", "-2%~0%",
    "平盘",
    "0%~+2%", "+2%~+5%", "+5%~+10%", "+10%~+20%", "涨停",
]


def _compute_breadth_from_spot_df(df: pd.DataFrame | None) -> dict[str, Any] | None:
    """将 5500+ 行沪深京全市场 DataFrame 压缩为 11 档统计 + 沪/深/京分市场明细，覆盖 10cm/20cm/30cm 全口径。"""
    if df is None or df.empty or "pct" not in df.columns:
        return None
    v_all = pd.to_numeric(df["pct"], errors="coerce").to_numpy(dtype=np.float64)
    valid_mask = ~np.isnan(v_all)
    v = v_all[valid_mask]
    exchanges: dict[str, dict[str, Any]] = {}
    total_amt_yi = None
    if "amount" in df.columns:
        amt_all = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
        tot_a = float(amt_all.sum())
        if tot_a > 0:
            total_amt_yi = safe_round(tot_a / 1e8, 1)
    else:
        amt_all = None

    if len(v) > 0:
        if "code" in df.columns:
            valid_idx = np.flatnonzero(valid_mask)
            codes_s = df["code"].iloc[valid_idx].astype(str).str.zfill(6)
            is_30 = codes_s.str.startswith(("8", "4", "92")).to_numpy()
            is_20 = (~is_30) & codes_s.str.startswith(("30", "68")).to_numpy()
            is_sh = (~is_30) & codes_s.str.startswith(("5", "6", "9")).to_numpy()
            is_sz = (~is_30) & (~is_sh)
            up_lim = np.where(is_30, 29.5, np.where(is_20, 19.6, 9.7))
            dn_lim = -up_lim
            amt_valid = amt_all[valid_idx] if amt_all is not None else None
            for mk_key, mk_label, mk_mask in (("sh", "沪市", is_sh), ("sz", "深市", is_sz), ("bj", "京市", is_30)):
                mv = v[mk_mask]
                m_amt = float(amt_valid[mk_mask].sum()) / 1e8 if (amt_valid is not None and len(mv) > 0) else 0.0
                exchanges[mk_key] = {
                    "label": mk_label,
                    "count": int(len(mv)),
                    "up": int(np.sum(mv > 0.01)),
                    "down": int(np.sum(mv < -0.01)),
                    "flat": int(np.sum((mv >= -0.01) & (mv <= 0.01))),
                    "median_pct": safe_round(float(np.median(mv)), 2) if len(mv) > 0 else None,
                    "amount_yi": safe_round(m_amt, 1) if m_amt > 0 else None,
                }
        else:
            up_lim = 9.7
            dn_lim = -9.7
        conds = [
            v <= dn_lim,
            v < -10.0,
            v < -5.0,
            v < -2.0,
            v < -0.01,
            v <= 0.01,
            v <= 2.0,
            v <= 5.0,
            (v < up_lim) & (v <= 10.0),
            v < up_lim,
        ]
        bucket_idx = np.select(conds, [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], default=10)
        binc = np.bincount(bucket_idx, minlength=11)
        counts = {k: int(binc[i]) for i, k in enumerate(_BREADTH_BUCKETS_ORDER)}
        median_pct = safe_round(float(np.median(v)), 2)
    else:
        counts = {k: 0 for k in _BREADTH_BUCKETS_ORDER}
        median_pct = 0.0

    up_total = sum(counts[k] for k in ("0%~+2%", "+2%~+5%", "+5%~+10%", "+10%~+20%", "涨停"))
    down_total = sum(counts[k] for k in ("跌停", "-20%~-10%", "-10%~-5%", "-5%~-2%", "-2%~0%"))
    return {
        "available": True,
        "market_scope": "沪深京全市场",
        "total_stocks": int(len(v)),
        "total_amount_yi": total_amt_yi,
        "up_total": up_total,
        "down_total": down_total,
        "flat_total": counts["平盘"],
        "median_pct": median_pct,
        "exchanges": exchanges,
        "buckets": [{"label": k, "count": counts[k]} for k in _BREADTH_BUCKETS_ORDER],
    }


def _refresh_spot_all_async(ttl_spot: int) -> None:
    global _spot_all_refreshing
    with _spot_all_lock:
        if _spot_all_refreshing:
            return
        _spot_all_refreshing = True

    def _job() -> None:
        global _spot_all_refreshing
        try:
            df = source.spot_all()
            breadth_obj = _compute_breadth_from_spot_df(df)
            if breadth_obj is not None:
                cache.set("intraday:breadth_v2", breadth_obj, ttl=ttl_spot)
                cache.set("intraday:breadth_stale_v2", breadth_obj, ttl=86400)
                cache.invalidate_keys(["intraday:spot_all", "intraday:spot_all_stale"])
        except Exception as e:
            log.debug("后台刷新全市场涨跌分布跳过: %s", e)
        finally:
            with _spot_all_lock:
                _spot_all_refreshing = False

    __import__("threading").Thread(target=_job, daemon=True).start()


def _build_breadth_distribution(ttl_sec: int, force: bool = False) -> dict[str, Any]:
    """构建覆盖创业板/科创板 20cm 波动的全市场 11 档涨跌幅分布直方图（紧凑聚合缓存策略，~250B 替代 630KB Pickle）。"""
    try:
        ttl_spot = max(300, ttl_sec)
        cached_b = None if force else cache.get("intraday:breadth_v2")
        if isinstance(cached_b, dict) and cached_b.get("available"):
            return cached_b

        if not force:
            stale_b = cache.get("intraday:breadth_stale_v2")
            if isinstance(stale_b, dict) and stale_b.get("available"):
                _refresh_spot_all_async(ttl_spot)
                return stale_b

            # 兼容升级期：若存在旧版 DataFrame 缓存，一次性转换并清理大对象
            legacy_df = cache.get("intraday:spot_all") or cache.get("intraday:spot_all_stale")
            if legacy_df is not None and not legacy_df.empty:
                converted = _compute_breadth_from_spot_df(legacy_df)
                if converted is not None:
                    cache.set("intraday:breadth_v2", converted, ttl=ttl_spot)
                    cache.set("intraday:breadth_stale_v2", converted, ttl=86400)
                    cache.invalidate_keys(["intraday:spot_all", "intraday:spot_all_stale"])
                    _refresh_spot_all_async(ttl_spot)
                    return converted

            _refresh_spot_all_async(ttl_spot)
            return {"available": False, "up_total": 0, "down_total": 0, "flat_total": 0, "median_pct": None, "buckets": []}

        df = source.spot_all()
        breadth_obj = _compute_breadth_from_spot_df(df)
        if breadth_obj is not None:
            cache.set("intraday:breadth_v2", breadth_obj, ttl=ttl_spot)
            cache.set("intraday:breadth_stale_v2", breadth_obj, ttl=86400)
            cache.invalidate_keys(["intraday:spot_all", "intraday:spot_all_stale"])
            return breadth_obj
    except Exception as e:
        log.warning("全市场快照分档退回简版统计: %s", e)
    return {"available": False, "up_total": 0, "down_total": 0, "flat_total": 0, "median_pct": None, "buckets": []}

log = logging.getLogger(__name__)

COCKPIT_INDICES: dict[str, str] = {
    "sh000001": "上证指数",
    "sz399001": "深证成指",
    "sz399006": "创业板指",
    "sh000300": "沪深300",
    "sh000688": "科创50",
    "bj899050": "北证50",
}

INDEX_HEAVYWEIGHTS: list[tuple[str, str, str]] = [
    ("601398", "工商银行", "国有大行"),
    ("601288", "农业银行", "国有大行"),
    ("601939", "建设银行", "国有大行"),
    ("601988", "中国银行", "国有大行"),
    ("600036", "招商银行", "股份银行"),
    ("601318", "中国平安", "保险权重"),
    ("600030", "中信证券", "券商旗手"),
    ("300059", "东方财富", "互金券商"),
    ("600519", "贵州茅台", "消费权重"),
    ("601857", "中国石油", "石油央企"),
    ("600941", "中国移动", "运营商央企"),
    ("601088", "中国神华", "煤炭红利"),
    ("600900", "长江电力", "水电红利"),
    ("300750", "宁德时代", "创业板头号权重"),
    ("002594", "比亚迪", "新能源整车权重"),
    ("601138", "工业富联", "AI算力硬件权重"),
    ("300308", "中际旭创", "光模块龙头"),
    ("688981", "中芯国际", "科创板头号权重"),
    ("688041", "海光信息", "国产算力权重"),
    ("002371", "北方华创", "半导体设备龙头"),
]


def _hhmm_to_minutes(hhmm: str) -> int | None:
    s = str(hhmm or "").strip()
    if len(s) >= 16 and s[4] == "-":
        s = s[11:16]
    parts = s.split(":")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1][:2].isdigit():
        return None
    return int(parts[0]) * 60 + int(parts[1][:2])


def _trading_progress_ratio(latest_hhmm: str) -> float:
    """A 股真实分时成交额分布曲线经验权重（早盘前30分钟占约24%，午间收盘60%，全天100%）。"""
    m = _hhmm_to_minutes(latest_hhmm)
    if m is None:
        return 1.0
    if m <= 9 * 60 + 30:
        return 0.03
    if m <= 10 * 60:
        return max(0.04, (m - 570) / 30.0 * 0.24)
    if m <= 11 * 60 + 30:
        return 0.24 + (m - 600) / 90.0 * 0.36
    if m < 13 * 60:
        return 0.60
    if m <= 14 * 60 + 30:
        return 0.60 + (m - 780) / 90.0 * 0.26
    if m <= 15 * 60:
        return 0.86 + (m - 870) / 30.0 * 0.14
    return 1.0


def get_intraday_cockpit(
    symbol: str = "sh000001",
    threshold_pct: float = 0.25,  # 保留参数签名兼容旧调用
    force: bool = False,
) -> dict[str, Any]:
    target_sym = symbol if symbol in COCKPIT_INDICES else "sh000001"
    phase = market_phase_label()
    ttl_sec = 25 if phase["is_market_open"] else 240

    if force:
        for s in COCKPIT_INDICES:
            cache.set(f"intraday:curve:{s}", None, -1)
        cache.invalidate_keys(["intraday:breadth_v2", "intraday:spot_all", "intraday:spot_all_stale"])

    heavy_codes = [c for c, _, _ in INDEX_HEAVYWEIGHTS]
    all_basket_codes: list[str] = list(heavy_codes)
    for _, _, codes in QUADRANT_BASKETS:
        all_basket_codes.extend(codes)
    all_basket_codes = list(dict.fromkeys(all_basket_codes))

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=12)
    try:
        f_curves = {
            s: pool.submit(lambda sym=s: cache.cached(f"intraday:curve:{sym}", ttl=ttl_sec, fn=lambda: source.index_intraday_curve(sym)))
            for s in COCKPIT_INDICES
        }
        bench_d = phase["benchmark_date"]
        facts = market_facts.snapshot_facts(bench_d)
        f_idx_spot = pool.submit(facts["idx"].read, ttl_sec, force)
        f_ind = pool.submit(facts["ind"].read, 60, force)
        f_con = pool.submit(facts["con"].read, 60, force)
        f_quotes = pool.submit(market_facts.basket, all_basket_codes, ttl_sec, force)
        f_hot_agg = pool.submit(lambda: get_hot_aggregation(limit=10, force=force))
        f_breadth = pool.submit(_build_breadth_distribution, ttl_sec, force)
        f_overseas = pool.submit(_fetch_overseas_intraday)
        f_ext_env = pool.submit(fetch_external_asia_us_env)
        f_fx = pool.submit(lambda: cache.cached("morning:fx_usdcny", ttl=900, fn=source.macro_fx_usdcny))
        f_zt = pool.submit(facts["zt"].read, max(45, ttl_sec), force)
        f_dt = pool.submit(facts["dt"].read, max(45, ttl_sec), force)
        f_zb = pool.submit(facts["zb"].read, max(45, ttl_sec), force)
        f_prev_zt = pool.submit(facts["pzt"].read, max(90, ttl_sec), force)
        f_etf_radar = pool.submit(build_broad_etf_pulse_radar, max(45, ttl_sec))

        curves_map: dict[str, dict[str, Any]] = {}
        for s, fut in f_curves.items():
            try:
                curves_map[s] = fut.result(timeout=12) or {}
            except Exception:
                curves_map[s] = {}

        idx_df = pd.DataFrame()
        try:
            idx_df = f_idx_spot.result(timeout=10)
        except Exception:
            pass

        ind_df = pd.DataFrame()
        try:
            ind_df = f_ind.result(timeout=12)
        except Exception:
            pass

        con_df = pd.DataFrame()
        try:
            con_df = f_con.result(timeout=12)
        except Exception:
            pass

        quotes_df = pd.DataFrame()
        q_map: dict[str, dict[str, Any]] = {}
        try:
            quotes_df = f_quotes.result(timeout=10)
            if quotes_df is not None and not quotes_df.empty:
                for c_str, rec in zip(quotes_df["code"].astype(str).str.zfill(6), quotes_df.to_dict("records")):
                    q_map[c_str] = rec
        except Exception:
            pass

        hot_agg: dict[str, Any] = {"top10": [], "platforms": []}
        try:
            hot_agg = f_hot_agg.result(timeout=12) or {"top10": [], "platforms": []}
        except Exception:
            pass

        breadth = {"available": False, "up_total": 0, "down_total": 0, "flat_total": 0, "median_pct": None, "buckets": []}
        try:
            breadth = f_breadth.result(timeout=18)
        except Exception:
            pass

        overseas_intra = []
        try:
            overseas_intra = f_overseas.result(timeout=12) or []
        except Exception:
            pass

        ext_env = {"asia": [], "us": []}
        try:
            ext_env = f_ext_env.result(timeout=10) or {"asia": [], "us": []}
        except Exception:
            pass

        fx_usdcny = None
        try:
            fx_usdcny = f_fx.result(timeout=6)
        except Exception:
            pass

        zt_df = pd.DataFrame()
        dt_df = pd.DataFrame()
        zb_df = pd.DataFrame()
        prev_zt_df = pd.DataFrame()
        for key, fut in (("zt", f_zt), ("dt", f_dt), ("zb", f_zb), ("pzt", f_prev_zt)):
            try:
                r = fut.result(timeout=10)
                if isinstance(r, pd.DataFrame):
                    if key == "zt":
                        zt_df = r
                    elif key == "dt":
                        dt_df = r
                    elif key == "zb":
                        zb_df = r
                    else:
                        prev_zt_df = r
            except Exception:
                pass

        etf_pulse_radar: dict[str, Any] = {"etfs": [], "pulses": [], "has_pulse": False}
        try:
            etf_pulse_radar = f_etf_radar.result(timeout=10) or etf_pulse_radar
        except Exception:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    target_curve = curves_map.get(target_sym) or {}
    points = target_curve.get("points") or []
    curve_date = target_curve.get("date") or phase["benchmark_date"]
    latest_hhmm = points[-1]["time"] if points else "15:00"

    # ==================== 1. 四大指数分时叠加对比图 ====================
    base_times: list[str] = []
    for sym in COCKPIT_INDICES:
        pts = curves_map.get(sym, {}).get("points") or []
        if len(pts) > len(base_times):
            base_times = [p["time"] for p in pts]

    intraday_series: list[dict[str, Any]] = []
    latest_idx_pct: dict[str, float] = {}
    for sym, label in COCKPIT_INDICES.items():
        c_obj = curves_map.get(sym) or {}
        pt_map = {p["time"]: p["pct"] for p in (c_obj.get("points") or [])}
        aligned = [pt_map.get(t) for t in base_times]
        last_v = next((v for v in reversed(aligned) if v is not None), 0.0)
        latest_idx_pct[sym] = float(last_v)
        intraday_series.append({"symbol": sym, "name": label, "data": aligned, "latest_pct": last_v})

    # ==================== 2. 盘面五维体感仪表 ====================
    # (1) 量能体感（沪深京三市全市场成交额 + 具体放/缩量亿数）
    sh_amt = sz_amt = bj_amt = 0.0
    indices_bar: list[dict[str, Any]] = []
    if idx_df is not None and not idx_df.empty:
        for r in idx_df.to_dict("records"):
            nm = str(r.get("name") or "")
            sym_l = str(r.get("symbol") or "").lower()
            amt = float(r.get("amount") or 0.0)
            if "上证" in nm or sym_l == "sh000001":
                sh_amt = amt
            elif "深证成指" in nm or sym_l == "sz399001":
                sz_amt = amt
            elif "北证" in nm or sym_l == "bj899050":
                bj_amt = amt
            indices_bar.append({
                "symbol": str(r.get("symbol") or ""),
                "name": nm,
                "price": safe_round(r.get("price"), 2),
                "pct": safe_round(r.get("pct"), 2),
                "amount_yi": safe_round(amt / 1e8, 1) if amt else None,
            })

    if bj_amt <= 0 and isinstance(breadth.get("exchanges"), dict):
        bj_ex_yi = ((breadth.get("exchanges") or {}).get("bj") or {}).get("amount_yi")
        if bj_ex_yi:
            bj_amt = float(bj_ex_yi) * 1e8

    sh_curve = curves_map.get("sh000001") or {}
    if sh_curve.get("date") and sh_curve.get("points"):
        save_intraday_vol_curve(sh_curve["date"], sh_curve["points"])

    cur_turnover_yi = safe_round((sh_amt + sz_amt + bj_amt) / 1e8, 1) if (sh_amt + sz_amt + bj_amt) > 0 else None
    is_intraday_session = bool(phase["is_market_open"] or phase.get("status_label") == "午间休市")
    if is_intraday_session:
        prog_ratio, _prog_mode = get_intraday_progress_ratio(curve_date, latest_hhmm)
    else:
        prog_ratio, _prog_mode = 1.0, "closed"
    est_full_turnover_yi = round(cur_turnover_yi / max(0.015, prog_ratio), 1) if cur_turnover_yi else None
    prev_turnover_yi = get_prev_day_turnover_fallback(curve_date)
    prev_sync_ratio = get_prev_day_sync_ratio(curve_date, latest_hhmm) if is_intraday_session else 1.0
    prev_sync_yi = (
        round(prev_turnover_yi * prev_sync_ratio, 1)
        if (prev_turnover_yi and prev_sync_ratio)
        else None
    )
    sync_diff_yi = (
        round(cur_turnover_yi - prev_sync_yi, 1)
        if (cur_turnover_yi and prev_sync_yi)
        else None
    )
    vol_diff_yi = (
        round(est_full_turnover_yi - prev_turnover_yi, 1)
        if (est_full_turnover_yi and prev_turnover_yi)
        else None
    )
    vol_diff_pct = (
        round((est_full_turnover_yi - prev_turnover_yi) / prev_turnover_yi * 100.0, 1)
        if (est_full_turnover_yi and prev_turnover_yi and prev_turnover_yi > 0)
        else None
    )
    m_now = _hhmm_to_minutes(latest_hhmm)
    is_open_pulse = bool(phase["is_market_open"] and m_now is not None and (9 * 60 + 30) <= m_now <= (9 * 60 + 45))

    # (2) 赚钱效应（涨跌家数比 + 涨跌停家数 + 中位数）
    up_stocks = down_stocks = 0
    sector_rows: list[dict[str, Any]] = []
    if ind_df is not None and not ind_df.empty:
        up_stocks = int(ind_df["up"].sum()) if "up" in ind_df.columns else 0
        down_stocks = int(ind_df["down"].sum()) if "down" in ind_df.columns else 0
        tot_ind_amt = float(ind_df["amount"].sum()) if "amount" in ind_df.columns else 0.0
        for r in ind_df.to_dict("records"):
            pct_v = safe_round(r.get("pct"), 2) or 0.0
            amt_yi = safe_round((float(r.get("amount") or 0.0)) / 1e8, 1) or 0.0
            inflow_yi = safe_round((float(r.get("net_inflow") or 0.0)) / 1e8, 2) or 0.0
            share_pct = round(float(r.get("amount") or 0.0) / tot_ind_amt * 100.0, 2) if tot_ind_amt > 0 else 0.0
            impact_score = round(share_pct * pct_v * 0.35, 2)
            sector_rows.append({
                "name": str(r.get("name") or ""),
                "pct": pct_v,
                "turnover_yi": amt_yi,
                "share_pct": share_pct,
                "net_inflow_yi": inflow_yi,
                "leader": str(r.get("leader") or "--"),
                "leader_pct": safe_round(r.get("leader_pct"), 2),
                "impact_score": impact_score,
            })

    if breadth.get("available") and (breadth.get("up_total") or breadth.get("down_total")):
        up_stocks = int(breadth["up_total"])
        down_stocks = int(breadth["down_total"])

    buckets_map = {b["label"]: b["count"] for b in (breadth.get("buckets") or [])}
    limit_up_cnt = int(buckets_map.get("涨停", 0))
    limit_down_cnt = int(buckets_map.get("跌停", 0))
    median_pct = breadth.get("median_pct")

    tot_counted = max(1, up_stocks + down_stocks)
    up_ratio_pct = round(up_stocks / tot_counted * 100.0, 1)
    if up_ratio_pct >= 62:
        money_label = "普涨赚钱效应强"
        money_color = "#cf1322"
    elif up_ratio_pct >= 45:
        money_label = "结构性局部赚钱"
        money_color = "#fa8c16"
    else:
        money_label = "跌多涨少亏钱承压"
        money_color = "#16a34a"

    # (3) 主线集中度 & 资金集中度（同花顺一级行业）
    inflow_sorted = sorted(sector_rows, key=lambda x: x["net_inflow_yi"], reverse=True)
    top3_mainlines = inflow_sorted[:3]
    top3_share_sum = round(sum(x["share_pct"] for x in sorted(sector_rows, key=lambda x: x["share_pct"], reverse=True)[:3]), 1)

    # (4) 风格剪刀差
    growth_avg = (latest_idx_pct.get("sz399006", 0.0) + latest_idx_pct.get("sh000688", 0.0)) / 2.0
    value_avg = (latest_idx_pct.get("sh000001", 0.0) + latest_idx_pct.get("sh000300", 0.0)) / 2.0
    scissors_pct = round(growth_avg - value_avg, 2)

    # (5) 外盘环境（日韩实时 + 隔夜美股 + 汇率）与港股联动（恒指/恒科单独展示）
    hsi_pct = hstech_pct = None
    for ov in overseas_intra:
        if ov["code"] == "hkHSI":
            hsi_pct = ov["pct"]
        elif ov["code"] == "hkHSTECH":
            hstech_pct = ov["pct"]

    asia_items = ext_env.get("asia") or []
    us_items = ext_env.get("us") or []
    if not us_items:
        # 兜底：从腾讯隔夜分时快照提取美股三大指数
        us_items = [
            {"name": f"隔夜{ov['name']}", "value": ov["last"], "pct": ov["pct"]}
            for ov in overseas_intra
            if ov["code"].startswith("us.")
        ]

    five_gauges = {
        "money_effect": {
            "up_count": up_stocks,
            "down_count": down_stocks,
            "up_ratio_pct": up_ratio_pct,
            "limit_up_count": limit_up_cnt,
            "limit_down_count": limit_down_cnt,
            "median_pct": median_pct,
            "label": money_label,
            "color": money_color,
        },
        "volume_pulse": {
            "market_scope": "沪深京全市场",
            "current_turnover_yi": cur_turnover_yi,
            "sh_turnover_yi": safe_round(sh_amt / 1e8, 1) if sh_amt > 0 else None,
            "sz_turnover_yi": safe_round(sz_amt / 1e8, 1) if sz_amt > 0 else None,
            "bj_turnover_yi": safe_round(bj_amt / 1e8, 1) if bj_amt > 0 else None,
            "est_full_day_yi": est_full_turnover_yi,
            "prev_day_yi": prev_turnover_yi,
            "prev_sync_yi": prev_sync_yi,
            "sync_diff_yi": sync_diff_yi,
            "vol_diff_pct": vol_diff_pct,
            "vol_diff_yi": vol_diff_yi,
            "prog_ratio": round(prog_ratio, 4),
            "prog_mode": _prog_mode,
            "label": (
                ("开盘脉冲 · " if is_open_pulse else "")
                + (
                    f"预计放量 {vol_diff_pct:+.1f}%（{vol_diff_yi:+.0f}亿）"
                    if (vol_diff_pct is not None and vol_diff_yi is not None and vol_diff_pct >= 6)
                    else f"预计缩量 {vol_diff_pct:+.1f}%（{vol_diff_yi:+.0f}亿）"
                    if (vol_diff_pct is not None and vol_diff_yi is not None and vol_diff_pct <= -6)
                    else f"量能基本持平（{vol_diff_yi:+.0f}亿）" if vol_diff_yi is not None else "量能与昨持平"
                )
            ),
        },
        "mainline_focus": {
            "source_name": "同花顺一级行业",
            "top3_inflow": [
                {"name": x["name"], "pct": x["pct"], "net_inflow_yi": x["net_inflow_yi"]}
                for x in top3_mainlines
            ],
            "top3_turnover_share_pct": top3_share_sum,
            "label": (
                "主线吸金清晰"
                if (top3_mainlines and (top3_mainlines[0]["net_inflow_yi"] >= 8.0 or top3_share_sum >= 18.0))
                else "多板块轮动分散"
            ),
        },
        "style_scissors": {
            "scissors_pct": scissors_pct,
            "growth_avg_pct": round(growth_avg, 2),
            "value_avg_pct": round(value_avg, 2),
            "label": (
                "硬科技成长领跑进攻"
                if scissors_pct >= 0.6
                else "银行红利大盘护盘占优"
                if scissors_pct <= -0.6
                else "大小盘均衡同步"
            ),
        },
        "external_anchor": {
            "asia": asia_items,
            "us": us_items,
            "usdcny": fx_usdcny,
            "hk_linkage": {
                "hsi_pct": hsi_pct,
                "hstech_pct": hstech_pct,
            },
            "label": (
                "外盘整体偏暖"
                if any((x.get("pct") or 0) >= 0.6 for x in (asia_items + us_items))
                else "外盘整体偏弱"
                if any((x.get("pct") or 0) <= -0.6 for x in (asia_items + us_items))
                else "外盘环境平稳中性"
            ),
        },
    }

    # ==================== 3. 谁在拉/拖累指数（动态指数基准点位 + 权重股与行业贡献拆解） ====================
    sh_bar = next((x for x in indices_bar if "上证" in str(x.get("name") or "") or x.get("symbol") == "sh000001"), None)
    sh_base_pts = float(sh_bar["price"]) if (sh_bar and sh_bar.get("price")) else 3300.0
    heavy_contributors: list[dict[str, Any]] = []
    tag_lookup = {c: (nm, tg) for c, nm, tg in INDEX_HEAVYWEIGHTS}
    heavy_rows = [q_map[c] for c in heavy_codes if c in q_map]
    if heavy_rows:
        tot_mcap = sum(float(r.get("mkt_cap") or 0.0) for r in heavy_rows) or 1e13
        for r in heavy_rows:
            c = str(r["code"]).zfill(6)
            def_nm, role_tg = tag_lookup.get(c, (c, "权重股"))
            pct_v = safe_round(r.get("pct"), 2) or 0.0
            mcap = float(r.get("mkt_cap") or 0.0)
            est_pts = round((mcap / tot_mcap) * (pct_v / 100.0) * sh_base_pts * 0.42, 2)
            heavy_contributors.append({
                "code": c,
                "name": str(r.get("name") or def_nm),
                "role_tag": role_tg,
                "price": safe_round(r.get("price"), 2),
                "pct": pct_v,
                "mkt_cap_yi": safe_round(mcap / 1e8, 0),
                "est_index_points": est_pts,
            })

    top_lifters = sorted([x for x in heavy_contributors if x["est_index_points"] > 0], key=lambda x: x["est_index_points"], reverse=True)[:6]
    top_draggers = sorted([x for x in heavy_contributors if x["est_index_points"] < 0], key=lambda x: x["est_index_points"])[:6]

    sector_lifters = sorted([x for x in sector_rows if x["pct"] > 0], key=lambda x: x["pct"], reverse=True)[:5]
    sector_draggers = sorted([x for x in sector_rows if x["pct"] < 0], key=lambda x: x["pct"])[:5]

    # 铁律：结论要在质检后（在生成结构定调与盘中即时快报前执行前置门控）
    fact_gate = gate_intraday_cockpit_facts(
        curve_date=curve_date,
        latest_hhmm=latest_hhmm,
        indices_bar=indices_bar,
        five_gauges=five_gauges,
        breadth=breadth,
        sector_rows=sector_rows,
    )

    sh_pct = latest_idx_pct.get("sh000001", 0.0)
    if not fact_gate["conclusion_allowed"]:
        structure_verdict = build_blocked_intraday_verdict(fact_gate)
    elif sh_pct >= 0.15 and up_ratio_pct < 44:
        structure_verdict = {
            "type": "warning",
            "title": "⚠️ 典型『权重护盘型虚涨（赚指数不赚钱）』",
            "detail": f"上证指数红盘（{sh_pct:+.2f}%），主要由 {('、'.join(x['name'] for x in top_lifters[:3])) or '大市值权重'} 护盘拉升，但全市场仅 {up_ratio_pct}% 个股上涨，题材中小票承压，切忌看指数盲目追高。",
        }
    elif sh_pct >= 0.20 and up_ratio_pct >= 58:
        structure_verdict = {
            "type": "success",
            "title": "🔥 『权重搭台 · 个股普涨』健康多头共振",
            "detail": f"指数上行（{sh_pct:+.2f}%）且全市场 {up_ratio_pct}% 个股同步红盘，领涨主线（{('、'.join(x['name'] for x in sector_lifters[:3]))}）赚钱效应扎实。",
        }
    elif sh_pct < -0.10 and up_ratio_pct >= 54:
        structure_verdict = {
            "type": "info",
            "title": "💡 『大盘权重压制 · 题材个股活跃』（轻指数重结构）",
            "detail": f"受 {('、'.join(x['name'] for x in top_draggers[:3])) or '权重股'} 回调拖累指数微绿，但全市场超半数（{up_ratio_pct}%）个股红盘，结构性机会依然活跃。",
        }
    else:
        structure_verdict = {
            "type": "info",
            "title": "🧭 指数与个股方向基本同步（常规震荡分化）",
            "detail": f"当前上证 {sh_pct:+.2f}%，全市场上涨家数占比 {up_ratio_pct}%，拉升主力为 {('、'.join(x['name'] for x in top_lifters[:2])) or '局部权重'}，拖累项为 {('、'.join(x['name'] for x in top_draggers[:2])) or '局部回调板块'}。",
        }

    # 实时涨跌停看板数据（结合东财涨停/跌停/炸板池）
    zt_real = limit_up_cnt
    dt_real = limit_down_cnt
    zb_real = len(zb_df) if not zb_df.empty else 0
    max_board = 1
    if not zt_df.empty:
        c_nm = next((c for c in zt_df.columns if "名称" in str(c)), None)
        c_st = next((c for c in zt_df.columns if "连板" in str(c)), None)
        if c_nm:
            zt_sub = zt_df[~zt_df[c_nm].astype(str).str.upper().str.contains("ST")]
            zt_real = len(zt_sub)
        else:
            zt_real = len(zt_df)
        if c_st:
            s_vals = pd.to_numeric(zt_df[c_st], errors="coerce").dropna()
            if not s_vals.empty:
                max_board = int(s_vals.max())
    if not dt_df.empty:
        c_dn = next((c for c in dt_df.columns if "名称" in str(c)), None)
        dt_real = int((~dt_df[c_dn].astype(str).str.upper().str.contains("ST")).sum()) if c_dn else len(dt_df)
    seal_rate = round(zt_real / max(1, zt_real + zb_real) * 100.0, 1) if (zt_real + zb_real) > 0 else 75.0
    prev_zt_avg_pct = None
    prev_zt_up_ratio = None
    if not prev_zt_df.empty:
        c_pct = next((c for c in prev_zt_df.columns if "涨跌" in str(c)), None)
        if c_pct:
            p_vals = pd.to_numeric(prev_zt_df[c_pct], errors="coerce").dropna()
            if not p_vals.empty:
                prev_zt_avg_pct = safe_round(float(p_vals.mean()), 2)
                prev_zt_up_ratio = round(float((p_vals > 0).sum()) / len(p_vals) * 100.0, 1)

    if zt_real >= 80 and seal_rate >= 72 and (prev_zt_avg_pct is None or prev_zt_avg_pct >= 1.5):
        short_sent_label = "短线高潮亢奋"
    elif zt_real >= 45 and seal_rate >= 65 and (prev_zt_avg_pct is None or prev_zt_avg_pct >= 0.0):
        short_sent_label = "短线情绪偏暖"
    elif dt_real >= 25 or seal_rate < 52 or (prev_zt_avg_pct is not None and prev_zt_avg_pct <= -1.5):
        short_sent_label = "退潮亏钱承压"
    else:
        short_sent_label = "短线震荡分化"

    five_gauges["money_effect"]["limit_up_count"] = zt_real
    five_gauges["money_effect"]["limit_down_count"] = dt_real

    outflow_sorted = sorted(sector_rows, key=lambda x: x["net_inflow_yi"])
    cockpit_panels = {
        "sentiment": {
            "up_count": up_stocks,
            "down_count": down_stocks,
            "up_ratio_pct": up_ratio_pct,
            "median_pct": median_pct,
            "scissors_pct": scissors_pct,
            "style_label": five_gauges["style_scissors"]["label"],
            "label": money_label,
            "color": money_color,
        },
        "limit_board": {
            "limit_up_count": zt_real,
            "limit_down_count": dt_real,
            "broken_count": zb_real,
            "seal_rate_pct": seal_rate,
            "max_board": max_board,
            "prev_zt_avg_pct": prev_zt_avg_pct,
            "prev_zt_up_ratio": prev_zt_up_ratio,
            "short_sentiment_label": short_sent_label,
        },
        "capital": {
            "current_turnover_yi": cur_turnover_yi,
            "est_full_day_yi": est_full_turnover_yi,
            "prev_day_yi": prev_turnover_yi,
            "prev_sync_yi": prev_sync_yi,
            "sync_diff_yi": sync_diff_yi,
            "vol_diff_yi": vol_diff_yi,
            "vol_diff_pct": vol_diff_pct,
            "label": five_gauges["volume_pulse"]["label"],
            "top_inflow_sectors": inflow_sorted[:5],
            "top_outflow_sectors": outflow_sorted[:5],
        },
        "industry": {
            "top_sectors": sorted(sector_rows, key=lambda x: x["pct"], reverse=True)[:6],
            "bottom_sectors": sorted(sector_rows, key=lambda x: x["pct"])[:6],
        },
    }

    # ==================== 4. 重点关注三大板块（高息红利 / 成长科技 / 短线题材） ====================
    quadrants: list[dict[str, Any]] = []
    for title, subtitle, codes in QUADRANT_BASKETS:
        stocks = []
        pcts = []
        for c in codes:
            q = q_map.get(c, {})
            pv = safe_round(q.get("pct"), 2)
            if pv is not None:
                pcts.append(pv)
            stocks.append({
                "code": c,
                "name": q.get("name") or c,
                "price": safe_round(q.get("price"), 2),
                "pct": pv,
                "turnover": safe_round(q.get("turnover"), 2),
            })
        stocks.sort(key=lambda x: (x["pct"] is not None, x["pct"] or -999), reverse=True)
        avg_p = safe_round(sum(pcts) / len(pcts), 2) if pcts else None
        quadrants.append({"title": title, "subtitle": subtitle, "avg_pct": avg_p, "stocks": stocks})

    agg_top = hot_agg.get("top10") or []
    fallback_hot = next((p.get("items") for p in (hot_agg.get("platforms") or []) if p.get("items")), None) or []
    short_stocks = agg_top[:10] if agg_top else fallback_hot[:10]
    quadrants.append({
        "title": "短线题材",
        "subtitle": "跨平台高人气交集 · 高换手短线风向标",
        "avg_pct": safe_round(
            sum(x["pct"] for x in short_stocks if x.get("pct") is not None)
            / max(1, len([x for x in short_stocks if x.get("pct") is not None])),
            2,
        ) if short_stocks else None,
        "stocks": short_stocks,
    })

    # ==================== 5. 盘中即时战报 & 历史快照 ====================
    if not fact_gate["conclusion_allowed"]:
        instant_brief = build_blocked_intraday_brief(curve_date, latest_hhmm, fact_gate)
    else:
        instant_brief = build_intraday_instant_brief(
            curve_date=curve_date,
            latest_hhmm=latest_hhmm,
            indices_bar=indices_bar,
            five_gauges=five_gauges,
            breadth=breadth,
            sector_lifters=sector_lifters,
            sector_draggers=sector_draggers,
            top_lifters=top_lifters,
            top_draggers=top_draggers,
            allow_sync_ai=force,
        )
    saved_snapshots = list_intraday_snapshots(curve_date)
    recent_anomalies: list[dict[str, Any]] = []
    sh_aligned = next((s.get("data") or [] for s in intraday_series if s.get("symbol") == "sh000001"), [])
    chart_markers_res = collect_and_get_intraday_markers(
        curve_date=curve_date,
        latest_hhmm=latest_hhmm,
        base_times=base_times,
        base_pcts=sh_aligned,
        ind_df=ind_df,
        anomalies=recent_anomalies,
        is_market_open=bool(phase.get("is_market_open")),
        con_df=con_df,
        intraday_series=intraday_series,
    )

    payload_out = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "market_status": phase,
        "curve_date": curve_date,
        "symbol": target_sym,
        "symbol_name": COCKPIT_INDICES[target_sym],
        "opening_auction": build_opening_auction_digest(
            curve_date=curve_date,
            idx_df=idx_df,
            prev_zt_df=prev_zt_df,
            ind_df=ind_df,
            latest_hhmm=latest_hhmm,
        ),
        "etf_pulse_radar": etf_pulse_radar,
        "indices_bar": indices_bar,
        "five_gauges": five_gauges,
        "cockpit_panels": cockpit_panels,
        "instant_brief": instant_brief,
        "ai_pending": bool(instant_brief.get("ai_pending")),
        "saved_snapshots": saved_snapshots,
        "intraday_chart": {
            "times": base_times,
            "series": intraday_series,
            "markers": chart_markers_res["markers"],
            "timeline": chart_markers_res["timeline"],
        },
        "breadth": breadth,
        "index_drivers": {
            "structure_verdict": structure_verdict,
            "top_lifters": top_lifters,
            "top_draggers": top_draggers,
            "sector_lifters": sector_lifters,
            "sector_draggers": sector_draggers,
        },
        "quadrants": quadrants,
        "hot_aggregation": hot_agg,
        "recent_anomalies": recent_anomalies,
        "fact_gate": fact_gate,
        "watchdog": fact_gate["watchdog"],
    }
    return clean_json(payload_out)
