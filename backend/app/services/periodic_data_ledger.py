"""P0 统一分析型时序台账与宏观二阶导传导引擎（SQLite WAL Write-Once, Read-Forever · V2）。

V2 核心升级：
1. 读路径 0 外网 / 0 写库：所有 GET 聚合（指数、跨资产 ETF、行业复利、周内节奏、年度季度拆分）默认
   `allow_network=False`，通过 `market_store.get_daily_bars_batch` 单次批量 SQL + 纯 Python 单遍扫描计算，
   严格保留「区间前最后一个交易日收盘价」昨收基准口径（精度误差 < 1e-6）。
2. 历史时点隔离（`as_of`）：`compute_macro_regime_snapshot(as_of=...)` 与 `compute_hs300_next_year_matrix(..., as_of=...)`
   严格按 `period <= as_of` 截断，并自动识别滞后宏观序列（stale_indicators）避免用未来或陈旧数据污染历史报告。
3. 行业覆盖率五档分级：`>=90%`（normal）、`70%~90%`（partial_warning）、`30%~70%`（sample_only）、
   `<30%`（hidden_ranking）、`0%`（no_data），透明暴露数据边界。
4. 独立后台深拉：`backfill_periodic_history(years=3)` 显式补齐核心指数/跨资产 ETF 3 年日线与宏观台账。
"""
from __future__ import annotations

import calendar as pycal
import concurrent.futures
import json as _json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import akshare as ak
import numpy as np
import pandas as pd
from sqlalchemy import select

from ..datasource.akshare_source import source, tracked_call
from ..db import Report, SessionLocal
from ..market_store import market_store
from . import cache, market_facts
from .market_calendar import is_trade_date, latest_trade_date
from .ths_industry_service import _load_ths_mapping
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

CORE_PERIODIC_INDICES: list[tuple[str, str, str]] = [
    ("sh000001", "IDX_SH000001", "上证综指"),
    ("sz399106", "IDX_SZ399106", "深证综指"),
    ("sz399001", "IDX_SZ399001", "深证成指"),
    ("sz399006", "IDX_SZ399006", "创业板指"),
    ("sh000300", "IDX_SH000300", "沪深300"),
    ("sh000688", "IDX_SH000688", "科创50"),
]

# 全球大类资产人民币口径代理（场内高流动性 ETF，与 A 股交易日历一致、本地持久化毫秒读）
CROSS_ASSET_ETFS: list[tuple[str, str, str, str]] = [
    ("sh512890", "ETF_512890", "红利低波", "A股红利"),
    ("sh518880", "ETF_518880", "现货黄金", "商品避险"),
    ("sh511260", "ETF_511260", "十年国债", "国债利率债"),
    ("sh513100", "ETF_513100", "纳斯达克100", "美股科技"),
    ("sh513180", "ETF_513180", "恒生科技", "港股成长"),
]

_MACRO_YM_CN_RE = re.compile(r"^(\d{4})年(\d{1,2})月")
_MACRO_YM_NUM_RE = re.compile(r"^(\d{4})(\d{2})$")
_MACRO_YMD_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _normalize_macro_period_to_date(period: Any) -> str | None:
    """将宏观周期字符串（YYYY-MM-DD / YYYY年MM月份 / YYYYMM）归一化为 YYYY-MM-DD（月末日）用于 as_of 截断与滞后检测。"""
    s = str(period or "").strip()
    if not s:
        return None
    m = _MACRO_YMD_RE.match(s)
    if m:
        return m.group(1)
    m = _MACRO_YM_CN_RE.match(s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            last_d = pycal.monthrange(y, mo)[1]
            return f"{y:04d}-{mo:02d}-{last_d:02d}"
    m = _MACRO_YM_NUM_RE.match(s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            last_d = pycal.monthrange(y, mo)[1]
            return f"{y:04d}-{mo:02d}-{last_d:02d}"
    return None


def _filter_macro_as_of(rows: list[dict[str, Any]], as_of: str | None) -> list[dict[str, Any]]:
    """严格按 as_of（YYYY-MM-DD）过滤宏观序列，防止历史报告混入未来数据。"""
    if not as_of or not rows:
        return rows
    cutoff = str(as_of)[:10]
    out: list[dict[str, Any]] = []
    for r in rows:
        norm = _normalize_macro_period_to_date(r.get("period"))
        if norm is not None and norm <= cutoff:
            out.append(r)
    return out


def _detect_stale_macro(
    series_map: list[tuple[str, str, list[dict[str, Any]], int]],
    ref_date_str: str,
) -> list[dict[str, Any]]:
    """检测滞后宏观序列（按 ref_date_str 评估：日频 >10天、月频 >65天 标记为滞后）。"""
    try:
        ref_dt = datetime.strptime(ref_date_str[:10], "%Y-%m-%d").date()
    except Exception:
        ref_dt = datetime.now().date()
    stale: list[dict[str, Any]] = []
    for key, label, rows, max_lag_days in series_map:
        if not rows:
            stale.append({"key": key, "label": label, "latest_period": None, "lag_days": None, "reason": "缺失"})
            continue
        last_p = str(rows[-1].get("period") or "")
        norm = _normalize_macro_period_to_date(last_p)
        if not norm:
            continue
        try:
            p_dt = datetime.strptime(norm, "%Y-%m-%d").date()
        except Exception:
            continue
        lag = (ref_dt - p_dt).days
        if lag > max_lag_days:
            stale.append({
                "key": key,
                "label": label,
                "latest_period": last_p,
                "lag_days": int(lag),
                "reason": f"滞后 {lag} 天（最新 {last_p}）",
            })
    return stale


def _l2_to_l1_map() -> dict[str, str]:
    mapping = _load_ths_mapping()
    by_l2 = mapping.get("by_l2") or {}
    out: dict[str, str] = {}
    for l2_name, items in by_l2.items():
        if items and items[0].get("l1"):
            out[l2_name] = str(items[0]["l1"])
    return out


def record_daily_facts_to_duckdb(
    date_str: str,
    review_payload: dict[str, Any],
    ind_df: pd.DataFrame | None = None,
) -> dict[str, int]:
    """将当日复盘市场事实与全量同花顺二级行业写入本地行情库（零额外外网请求，<10ms）。"""
    dt = str(date_str or "")[:10]
    if not dt:
        return {"market": 0, "industries": 0}
    now_dt = datetime.now()
    today_s = now_dt.strftime("%Y-%m-%d")
    if dt == today_s and is_trade_date(today_s) and (now_dt.hour * 100 + now_dt.minute) < 1505:
        if not review_payload.get("is_closed"):
            return {"market": 0, "industries": 0}

    written_market = 0
    written_ind = 0
    try:
        idx_map = {str(x.get("symbol") or "").lower(): x for x in (review_payload.get("indices") or [])}
        breadth = review_payload.get("breadth") or {}
        sentiment = review_payload.get("sentiment") or {}
        total_tv = review_payload.get("total_turnover_yi")

        fact = {
            "date": dt,
            "sh_close": (idx_map.get("sh000001") or {}).get("price"),
            "sh_pct": (idx_map.get("sh000001") or {}).get("pct"),
            "sz_pct": (idx_map.get("sz399001") or idx_map.get("sz399106") or {}).get("pct"),
            "cy_pct": (idx_map.get("sz399006") or {}).get("pct"),
            "hs300_close": (idx_map.get("sh000300") or {}).get("price"),
            "hs300_pct": (idx_map.get("sh000300") or {}).get("pct"),
            "kc50_pct": (idx_map.get("sh000688") or {}).get("pct"),
            "total_turnover_yi": total_tv,
            "up_count": breadth.get("up"),
            "down_count": breadth.get("down"),
            "limit_up": breadth.get("limit_up"),
            "limit_down": breadth.get("limit_down"),
            "sentiment_temp": sentiment.get("temperature"),
        }
        market_store.upsert_market_daily_fact(fact)
        written_market = 1
    except Exception as e:
        log.debug("写入 market_daily_facts 跳过 (%s): %s", dt, e)

    if (ind_df is not None and not ind_df.empty and not ind_df.attrs.get("fallback")
            and not ind_df.attrs.get("stale")):
        try:
            written_ind = _write_industries(dt, ind_df, float(review_payload.get("total_turnover_yi") or 0))
        except Exception as e:
            log.debug("写入 industry_daily_facts 跳过 (%s): %s", dt, e)

    return {"market": written_market, "industries": written_ind}


def _write_industries(dt: str, ind_df: pd.DataFrame, total_tv: float) -> int:
    l1_map = _l2_to_l1_map()
    rows: list[dict[str, Any]] = []
    for _, r in ind_df.iterrows():
        nm = str(r.get("name") or "").strip()
        if not nm:
            continue
        amt_yi = safe_round((r.get("amount") or 0.0) / 1e8, 2) if pd.notna(r.get("amount")) else None
        net_yi = safe_round((r.get("net_inflow") or 0.0) / 1e8, 2) if pd.notna(r.get("net_inflow")) else None
        crowd = safe_round((amt_yi / total_tv) * 100.0, 2) if (amt_yi is not None and total_tv > 0) else None
        rows.append({
            "board_name": nm,
            "l1_name": l1_map.get(nm, ""),
            "pct": safe_round(r.get("pct"), 2),
            "amount_yi": amt_yi,
            "net_inflow_yi": net_yi,
            "up_count": int(r.get("up") or 0) if pd.notna(r.get("up")) else None,
            "down_count": int(r.get("down") or 0) if pd.notna(r.get("down")) else None,
            "leader": str(r.get("leader") or "").strip(),
            "leader_pct": safe_round(r.get("leader_pct"), 2),
            "crowding_pct": crowd,
        })
    return market_store.upsert_industry_daily_facts(dt, rows)


def _closed_industry_date(now: datetime) -> str | None:
    """无日期行情只允许归入最近收盘日。竞价开始至最终收盘确认期间禁止补写。"""
    today = now.strftime("%Y-%m-%d")
    if 915 <= now.hour * 100 + now.minute < 1505 and is_trade_date(today):
        return None
    return latest_trade_date(now, require_closed=True)


def backfill_daily_facts_from_reports(force: bool = False) -> int:
    """幂等将 SQLite 已有历史盘后复盘归档回填至 market_daily_facts（仅由后台同步/刷新调用，不在 GET 路径触发）。"""
    if not force and cache.get("periodic:backfill_done_v1"):
        return 0
    count = 0
    try:
        with SessionLocal() as s:
            rows = s.execute(
                select(Report).where(Report.kind == "market_review", Report.ref == "daily")
            ).scalars().all()
        for r in rows:
            if isinstance(r.data, dict) and r.date:
                res = record_daily_facts_to_duckdb(r.date, r.data, ind_df=None)
                count += res["market"]
        cache.set("periodic:backfill_done_v1", True, ttl=600)
    except Exception as e:
        log.debug("回填 market_daily_facts 跳过: %s", e)
    return count


def sync_macro_and_erp_ledger(force: bool = False, timeout_sec: float = 15.0) -> dict[str, Any]:
    """按自然更新频率并发同步 10 个宏观与全市场定价锚至 macro_series（全局超时非阻塞）。"""
    tasks: list[tuple[str, float, Any]] = []

    def _need(key: str, ttl_h: float) -> bool:
        if force:
            return True
        age = market_store.macro_series_age_hours(key)
        return age is None or age >= ttl_h

    def _sync_bonds() -> int:
        start_dt = (datetime.now() - timedelta(days=365 * 5 + 30)).strftime("%Y%m%d")
        df = source.macro_bond_yields(start_date=start_dt)
        if df is None or df.empty:
            return 0
        rows = [
            {
                "period": str(r["date"])[:10],
                "val1": safe_round(r.get("cn_10y"), 4),
                "val2": safe_round(r.get("us_10y"), 4),
                "val3": safe_round(r.get("cn_2y"), 4),
                "meta": {"cn_30y": safe_round(r.get("cn_30y"), 4)},
            }
            for _, r in df.tail(1500).iterrows()
        ]
        return market_store.upsert_macro_series("bond_yields", rows)

    def _sync_fx() -> int:
        fx = source.macro_fx_usdcny()
        if fx is None:
            return 0
        today = datetime.now().strftime("%Y-%m-%d")
        return market_store.upsert_macro_series("fx_usdcny", [{"period": today, "val1": safe_round(fx, 4)}])

    def _sync_csi300_pe() -> int:
        df = source.csi300_pe_history()
        if df is None or df.empty:
            return 0
        rows = [
            {"period": str(r["date"])[:10], "val1": safe_round(r.get("pe_ttm"), 2)}
            for _, r in df.tail(1500).iterrows()
        ]
        return market_store.upsert_macro_series("csi300_pe", rows)

    def _sync_margin() -> int:
        df = source.macro_margin_total()
        if df is None or df.empty:
            return 0
        rows = [
            {
                "period": str(r["date"])[:10],
                "val1": safe_round(r.get("fin_balance"), 2),
                "val2": safe_round(r.get("fin_buy"), 2),
            }
            for _, r in df.tail(300).iterrows()
        ]
        return market_store.upsert_macro_series("margin_total", rows)

    def _sync_pmi() -> int:
        df = source.macro_pmi()
        if df is None or df.empty:
            return 0
        rows = [
            {
                "period": str(r["month"]).strip(),
                "val1": safe_round(r.get("mfg_pmi"), 2),
                "val2": safe_round(r.get("non_mfg_pmi"), 2),
            }
            for _, r in df.tail(36).iterrows()
        ]
        return market_store.upsert_macro_series("pmi", rows)

    def _sync_money() -> int:
        df = source.macro_money_supply()
        if df is None or df.empty:
            return 0
        rows = [
            {
                "period": str(r["month"]).strip(),
                "val1": safe_round(r.get("m1_yoy"), 2),
                "val2": safe_round(r.get("m2_yoy"), 2),
                "val3": safe_round(r.get("scissors"), 2),
            }
            for _, r in df.tail(36).iterrows()
        ]
        return market_store.upsert_macro_series("money_supply", rows)

    def _sync_cpi_ppi() -> int:
        df = source.macro_cpi_ppi()
        if df is None or df.empty:
            return 0
        rows = [
            {
                "period": str(r["month"]).strip(),
                "val1": safe_round(r.get("cpi_yoy"), 2),
                "val2": safe_round(r.get("ppi_yoy"), 2),
                "val3": safe_round(r.get("ppi_cpi_scissors"), 2),
            }
            for _, r in df.tail(36).iterrows()
        ]
        return market_store.upsert_macro_series("cpi_ppi", rows)

    def _sync_tsf() -> int:
        df = source.macro_social_financing()
        if df is None or df.empty:
            return 0
        rows = [
            {
                "period": str(r["month"]).strip(),
                "val1": safe_round(r.get("tsf_inc"), 2),
                "val2": safe_round(r.get("rmb_loan"), 2),
            }
            for _, r in df.tail(36).iterrows()
        ]
        return market_store.upsert_macro_series("social_financing", rows)

    def _sync_lpr() -> int:
        df = source.macro_lpr()
        if df is None or df.empty:
            return 0
        rows = [
            {
                "period": str(r["date"])[:10],
                "val1": safe_round(r.get("lpr_1y"), 2),
                "val2": safe_round(r.get("lpr_5y"), 2),
            }
            for _, r in df.tail(36).iterrows()
        ]
        return market_store.upsert_macro_series("lpr", rows)

    def _sync_exports() -> int:
        df = source.macro_exports()
        if df is None or df.empty:
            return 0
        rows = [
            {
                "period": str(r["date"])[:10],
                "val1": safe_round(r.get("actual"), 2),
                "val2": safe_round(r.get("forecast"), 2),
                "val3": safe_round(r.get("prev"), 2),
            }
            for _, r in df.tail(36).iterrows()
        ]
        return market_store.upsert_macro_series("exports", rows)

    spec = [
        ("bond_yields", 18.0, _sync_bonds),
        ("fx_usdcny", 18.0, _sync_fx),
        ("csi300_pe", 18.0, _sync_csi300_pe),
        ("margin_total", 18.0, _sync_margin),
        ("pmi", 72.0, _sync_pmi),
        ("money_supply", 72.0, _sync_money),
        ("cpi_ppi", 72.0, _sync_cpi_ppi),
        ("social_financing", 72.0, _sync_tsf),
        ("lpr", 72.0, _sync_lpr),
        ("exports", 72.0, _sync_exports),
    ]
    for k, ttl_h, fn in spec:
        if _need(k, ttl_h):
            tasks.append((k, ttl_h, fn))

    synced: dict[str, int] = {}
    errors: dict[str, str] = {}
    if not tasks:
        return {"synced": synced, "errors": errors, "skipped_all": True}

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=5)
    try:
        futs = {pool.submit(fn): k for k, _, fn in tasks}
        done, not_done = concurrent.futures.wait(futs.keys(), timeout=max(0.1, float(timeout_sec)))
        for fut in done:
            k = futs[fut]
            try:
                synced[k] = int(fut.result() or 0)
            except Exception as e:
                errors[k] = str(e)[:120]
                log.debug("宏观台账同步 %s 跳过: %s", k, e)
        for fut in not_done:
            k = futs[fut]
            fut.cancel()
            errors[k] = f"timeout(>{timeout_sec:g}s)"
            log.debug("宏观台账同步 %s 超时跳过 (>%gs)", k, timeout_sec)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    return {"synced": synced, "errors": errors, "skipped_all": False}


def _calc_slope(rows: list[dict[str, Any]], key: str = "val1", window: int = 3) -> float | None:
    vals = [float(r[key]) for r in rows if r.get(key) is not None]
    if len(vals) < 2:
        return None
    w = min(window, len(vals))
    return safe_round(vals[-1] - vals[-w], 2)


def _build_macro_transmission_matrix(
    erp_pct_5y: float | None,
    cn10y: float | None,
    us10y: float | None,
    term_spread_bp: float | None,
    mfg_pmi: float | None,
    pmi_slope: float | None,
    m_scis_slope: float | None,
    ppi_cpi_scis: float | None,
    ppi_cpi_slope: float | None,
    exports_yoy: float | None,
    exports_surprise: float | None,
) -> list[dict[str, str]]:
    """纯确定性宏观二阶导 → 四大资产/风格传导映射表（零 AI 幻觉）。"""
    rows: list[dict[str, str]] = []

    if cn10y is not None and cn10y <= 2.15:
        div_stance = "占优（底仓压舱石）"
        div_why = f"10Y中债低位运行({cn10y}%)，国债利率锚压低使高股息相对债市具备持续息差吸引力。"
    else:
        div_stance = "中性（防守配置）"
        div_why = f"10Y中债位于 {cn10y or '--'}%，红利资产主要承担回撤缓冲垫角色。"
    rows.append({
        "bucket": "红利现金流资产",
        "stance": div_stance,
        "macro_driver": div_why,
        "watch_trigger": "若 10Y 中债快速上行突破 2.3% 且 M1-M2 大幅转正，红利相对弹性将让位于顺周期。",
    })

    if (exports_yoy is not None and exports_yoy >= 4.0) or (exports_surprise is not None and exports_surprise > 0):
        exp_stance = "占优（外需景气支撑）"
        surp_txt = f"（超预期 {exports_surprise:+.1f}pct）" if exports_surprise is not None else ""
        exp_why = f"出口同比 {exports_yoy if exports_yoy is not None else '--'}%{surp_txt}，外需韧性与海外毛利率优势提供盈利确定性。"
    else:
        exp_stance = "中性（精选细分阿尔法）"
        exp_why = f"出口增速 {exports_yoy if exports_yoy is not None else '--'}%，需警惕关税与海外需求边际放缓对订单的扰动。"
    rows.append({
        "bucket": "出海与全球制造",
        "stance": exp_stance,
        "macro_driver": exp_why,
        "watch_trigger": "紧盯月度出口预期差与人民币汇率波动，优选具备海外本地化产能的龙头。",
    })

    if (erp_pct_5y is not None and erp_pct_5y >= 55) and (us10y is None or us10y <= 4.45):
        tech_stance = "结构占优（赔率与产业共振）"
        tech_why = f"沪深300 ERP 处于近5年 {erp_pct_5y}% 分位，美债 10Y({us10y or '--'}%)未形成极端压制，利于高景气产业估值扩张。"
    elif us10y is not None and us10y > 4.55:
        tech_stance = "分化承压（估值敏感）"
        tech_why = f"10Y美债高位({us10y}%)压制长久期成长估值，仅真业绩兑现环节抗跌。"
    else:
        tech_stance = "中性轮动（重业绩验证）"
        tech_why = f"ERP 分位 {erp_pct_5y or '--'}%，成长方向需靠产业订单与毛利率兑现消化估值。"
    rows.append({
        "bucket": "科技成长与产业升级",
        "stance": tech_stance,
        "macro_driver": tech_why,
        "watch_trigger": "跟踪 10Y 美债利率拐点与两市日均成交额能否维持活跃中枢。",
    })

    pro_up = (mfg_pmi is not None and mfg_pmi >= 50.0) or (pmi_slope is not None and pmi_slope >= 0.4) or (m_scis_slope is not None and m_scis_slope >= 0.5)
    if pro_up:
        cyc_stance = "边际转暖（左侧向右侧过渡）"
        cyc_why = f"制造业 PMI {mfg_pmi or '--'}（3月变化 {pmi_slope if pmi_slope is not None else '--'}），M1-M2 剪刀差 3月变化 {m_scis_slope if m_scis_slope is not None else '--'}pct，企业盈利预期出现修复苗头。"
    else:
        cyc_stance = "偏弱磨底（等待价格与信用拐点）"
        cyc_why = f"PMI {mfg_pmi or '--'}、PPI-CPI 剪刀差 {ppi_cpi_scis if ppi_cpi_scis is not None else '--'}%（3月变化 {ppi_cpi_slope if ppi_cpi_slope is not None else '--'}），利润分配偏向下游/中游成本减压，强复苏尚待信用活化确认。"
    rows.append({
        "bucket": "顺周期与内需消费",
        "stance": cyc_stance,
        "macro_driver": cyc_why,
        "watch_trigger": f"核心观察中债 10Y-2Y 期限利差（当前 {term_spread_bp if term_spread_bp is not None else '--'}bp）走陡及 PPI 同比回升。",
    })

    return rows


def compute_macro_regime_snapshot(as_of: str | None = None) -> dict[str, Any]:
    """纯本地毫秒级计算 6 维宏观二阶导、期限利差、ERP 5年分位与风格传导矩阵（支持严格 as_of 历史截断）。"""
    cutoff = str(as_of)[:10] if as_of else None
    ref_date_str = cutoff or datetime.now().strftime("%Y-%m-%d")

    bonds, pe_rows = market_store.erp_observations(ref_date_str)
    fx_rows = _filter_macro_as_of(market_store.get_macro_series("fx_usdcny", limit=60), cutoff)
    margin_rows = _filter_macro_as_of(market_store.get_macro_series("margin_total", limit=300), cutoff)
    pmi_rows = _filter_macro_as_of(market_store.get_macro_series("pmi", limit=60), cutoff)
    money_rows = _filter_macro_as_of(market_store.get_macro_series("money_supply", limit=60), cutoff)
    cpi_rows = _filter_macro_as_of(market_store.get_macro_series("cpi_ppi", limit=60), cutoff)
    tsf_rows = _filter_macro_as_of(market_store.get_macro_series("social_financing", limit=60), cutoff)
    lpr_rows = _filter_macro_as_of(market_store.get_macro_series("lpr", limit=60), cutoff)
    exp_rows = _filter_macro_as_of(market_store.get_macro_series("exports", limit=60), cutoff)

    # 1. 利率曲线（2Y/10Y/30Y）与中美利差、汇率
    latest_cn10y = latest_us10y = latest_cn2y = latest_cn30y = None
    cn10y_5d_bp = us10y_5d_bp = None
    latest_bond_dt = ""

    if bonds:
        last_b = bonds[-1]
        latest_cn10y = safe_round(last_b.get("val1"), 3)
        latest_us10y = safe_round(last_b.get("val2"), 3)
        latest_cn2y = safe_round(last_b.get("val3"), 3)
        latest_bond_dt = str(last_b.get("period") or "")
        try:
            m_obj = _json.loads(last_b.get("meta") or "{}") if last_b.get("meta") else {}
            if isinstance(m_obj, dict) and m_obj.get("cn_30y") is not None:
                latest_cn30y = safe_round(m_obj.get("cn_30y"), 3)
        except Exception:
            pass
        if len(bonds) >= 6:
            prev_b = bonds[-6]
            if latest_cn10y is not None and prev_b.get("val1") is not None:
                cn10y_5d_bp = safe_round((latest_cn10y - float(prev_b["val1"])) * 100.0, 1)
            if latest_us10y is not None and prev_b.get("val2") is not None:
                us10y_5d_bp = safe_round((latest_us10y - float(prev_b["val2"])) * 100.0, 1)

    term_spread_bp = (
        safe_round((latest_cn10y - latest_cn2y) * 100.0, 1)
        if (latest_cn10y is not None and latest_cn2y is not None)
        else None
    )
    cn_us_spread_bp = (
        safe_round((latest_cn10y - latest_us10y) * 100.0, 1)
        if (latest_cn10y is not None and latest_us10y is not None)
        else None
    )
    usd_cny = safe_round(fx_rows[-1]["val1"], 4) if fx_rows and fx_rows[-1].get("val1") is not None else None

    # 2. ERP = (100 / HS300_PE) - CN10Y 及 5 年历史分位
    erp_vals: list[float] = []
    latest_erp = latest_pe = None
    for r in pe_rows:
        pe, y10 = r["val1"], r["yield_at_close"]
        if pe and pe > 0 and y10 is not None:
            erp_vals.append(100.0 / float(pe) - float(y10))
    if pe_rows and pe_rows[-1]["val1"] and pe_rows[-1]["val1"] > 0:
        latest_pe = safe_round(pe_rows[-1]["val1"], 2)
        if pe_rows[-1]["yield_at_close"] is not None:
            latest_erp = safe_round(erp_vals[-1], 2)

    erp_pct_5y = None
    if erp_vals and latest_erp is not None and len(erp_vals) >= 30:
        erp_pct_5y = safe_round(sum(v <= erp_vals[-1] for v in erp_vals) * 100 / len(erp_vals), 1)

    # 3. 融资余额变化
    margin_latest = safe_round(margin_rows[-1]["val1"], 1) if margin_rows else None
    margin_5d_diff = (
        safe_round(margin_rows[-1]["val1"] - margin_rows[-min(6, len(margin_rows))]["val1"], 1)
        if len(margin_rows) >= 2 and margin_rows[-1].get("val1") and margin_rows[-min(6, len(margin_rows))].get("val1")
        else None
    )
    margin_20d_diff = (
        safe_round(margin_rows[-1]["val1"] - margin_rows[-min(21, len(margin_rows))]["val1"], 1)
        if len(margin_rows) >= 10 and margin_rows[-1].get("val1") and margin_rows[-min(21, len(margin_rows))].get("val1")
        else None
    )

    # 4. 月度宏观最新值 + 3期二阶导斜率 + 出口预期差
    pmi_last = pmi_rows[-1] if pmi_rows else {}
    money_last = money_rows[-1] if money_rows else {}
    cpi_last = cpi_rows[-1] if cpi_rows else {}
    tsf_last = tsf_rows[-1] if tsf_rows else {}
    lpr_last = lpr_rows[-1] if lpr_rows else {}
    exp_last = exp_rows[-1] if exp_rows else {}

    pmi_3m_slope = _calc_slope(pmi_rows, "val1", 3)
    m_scis_3m_slope = _calc_slope(money_rows, "val3", 3)
    ppi_cpi_3m_slope = _calc_slope(cpi_rows, "val3", 3)

    exp_actual = exp_last.get("val1")
    exp_forecast = exp_last.get("val2")
    exp_surprise = (
        safe_round(float(exp_actual) - float(exp_forecast), 2)
        if (exp_actual is not None and exp_forecast is not None)
        else None
    )

    # 5. 滞后指标检测
    stale_indicators = _detect_stale_macro(
        [
            ("bond_yields", "国债收益率", bonds, 10),
            ("csi300_pe", "沪深300估值", pe_rows, 10),
            ("margin_total", "两市融资余额", margin_rows, 12),
            ("fx_usdcny", "美元/人民币汇率", fx_rows, 10),
            ("pmi", "制造业PMI", pmi_rows, 65),
            ("money_supply", "M1/M2货币供应", money_rows, 65),
            ("cpi_ppi", "CPI/PPI通胀", cpi_rows, 65),
            ("social_financing", "社融增量", tsf_rows, 65),
            ("exports", "出口同比", exp_rows, 65),
        ],
        ref_date_str=ref_date_str,
    )

    # 6. 宏观象限综合定调 + 风格传导矩阵
    mfg_pmi = pmi_last.get("val1")
    m_scis = money_last.get("val3")
    ppi_cpi_scis = cpi_last.get("val3")

    regime_tags: list[str] = []
    if erp_pct_5y is not None:
        regime_tags.append("估值性价比占优" if erp_pct_5y >= 65 else ("估值性价比中性" if erp_pct_5y >= 35 else "估值偏贵"))
    if mfg_pmi is not None:
        slope_tag = "边际改善" if (pmi_3m_slope is not None and pmi_3m_slope > 0.2) else ("边际回落" if (pmi_3m_slope is not None and pmi_3m_slope < -0.2) else "走平")
        regime_tags.append(f"PMI{'扩张' if mfg_pmi >= 50 else '磨底'}({slope_tag})")
    if m_scis_3m_slope is not None:
        regime_tags.append("信用活化改善" if m_scis_3m_slope > 0.2 else ("信用活化偏弱" if m_scis_3m_slope < -0.2 else "流动性平稳"))
    regime_label = " · ".join(regime_tags[:3]) if regime_tags else "宏观数据待同步"

    from .market_transmission_service import compute_continuous_macro_transmission

    transmission_matrix = compute_continuous_macro_transmission(
        cn10y=latest_cn10y,
        us10y=latest_us10y,
        erp_pct5=erp_pct_5y,
        pmi=mfg_pmi,
        exports_yoy=exp_actual,
        m1_m2=m_scis,
    )

    return clean_json({
        "available": bool(bonds or pe_rows or pmi_rows or money_rows),
        "as_of_cutoff": cutoff,
        "regime_label": regime_label,
        "data_quality": {
            "as_of": ref_date_str,
            "stale_count": len(stale_indicators),
            "stale_indicators": stale_indicators,
        },
        "erp": {
            "hs300_pe": latest_pe,
            "cn10y_yield": latest_cn10y,
            "cn2y_yield": latest_cn2y,
            "cn30y_yield": latest_cn30y,
            "cn_10y_2y_spread_bp": term_spread_bp,
            "us10y_yield": latest_us10y,
            "cn_us_spread_bp": cn_us_spread_bp,
            "cn10y_5d_bp": cn10y_5d_bp,
            "us10y_5d_bp": us10y_5d_bp,
            "usd_cny": usd_cny,
            "erp_pct": latest_erp,
            "erp_percentile_5y": erp_pct_5y,
            "sample_days": len(erp_vals),
            "as_of": latest_bond_dt,
        },
        "liquidity": {
            "margin_balance_yi": margin_latest,
            "margin_5d_diff_yi": margin_5d_diff,
            "margin_20d_diff_yi": margin_20d_diff,
            "m1_yoy": money_last.get("val1"),
            "m2_yoy": money_last.get("val2"),
            "m1_m2_scissors": m_scis,
            "m1_m2_3m_slope": m_scis_3m_slope,
            "m1_m2_period": money_last.get("period"),
            "tsf_inc": tsf_last.get("val1"),
            "tsf_period": tsf_last.get("period"),
            "lpr_1y": lpr_last.get("val1"),
            "lpr_5y": lpr_last.get("val2"),
        },
        "cycle": {
            "mfg_pmi": mfg_pmi,
            "pmi_3m_slope": pmi_3m_slope,
            "non_mfg_pmi": pmi_last.get("val2"),
            "pmi_date": pmi_last.get("period"),
            "cpi_yoy": cpi_last.get("val1"),
            "ppi_yoy": cpi_last.get("val2"),
            "ppi_cpi_scissors": ppi_cpi_scis,
            "ppi_cpi_3m_slope": ppi_cpi_3m_slope,
            "cpi_period": cpi_last.get("period"),
            "exports_yoy": exp_actual,
            "exports_forecast": exp_forecast,
            "exports_surprise": exp_surprise,
            "exports_period": exp_last.get("period"),
        },
        "transmission_matrix": transmission_matrix,
        "compass": _compute_macro_compass(
            erp_pct_5y=erp_pct_5y,
            cn10y=latest_cn10y,
            us10y=latest_us10y,
            cn_us_spread_bp=cn_us_spread_bp,
            mfg_pmi=mfg_pmi,
            pmi_slope=pmi_3m_slope,
            m_scis_slope=m_scis_3m_slope,
            exports_yoy=exp_actual,
            margin_5d_diff=margin_5d_diff,
        ),
    })


def compute_hs300_return_attribution(start_date: str, end_date: str, hs300_period_pct: float | None) -> dict[str, Any]:
    """将沪深300区间涨跌幅精确拆解为「估值 PE 贡献 + 盈利 EPS 贡献」（(1+R)=(1+dPE)*(1+dEPS)）。"""
    if hs300_period_pct is None:
        return {"available": False}
    pe_rows = market_store.get_macro_series("csi300_pe", limit=1500)
    if not pe_rows:
        return {"available": False}
    in_win = [r for r in pe_rows if start_date <= r["period"] <= end_date and r.get("val1")]
    pre_win = [r for r in pe_rows if r["period"] < start_date and r.get("val1")]
    if not in_win:
        return {"available": False}
    start_pe = float(pre_win[-1]["val1"]) if pre_win else float(in_win[0]["val1"])
    end_pe = float(in_win[-1]["val1"])
    if start_pe <= 0 or end_pe <= 0:
        return {"available": False}
    pe_chg = (end_pe / start_pe - 1.0) * 100.0
    total_factor = 1.0 + float(hs300_period_pct) / 100.0
    pe_factor = end_pe / start_pe
    eps_chg = (total_factor / pe_factor - 1.0) * 100.0 if pe_factor > 0 else 0.0
    driver = "估值驱动为主" if abs(pe_chg) >= abs(eps_chg) else "盈利驱动为主"
    actual_start = pre_win[-1]["period"] if pre_win else in_win[0]["period"]
    is_partial = (not pre_win) and (in_win[0]["period"] > start_date)
    return {
        "available": True,
        "start_pe": round(start_pe, 2),
        "end_pe": round(end_pe, 2),
        "total_pct": round(float(hs300_period_pct), 2),
        "pe_contribution_pct": round(pe_chg, 2),
        "eps_contribution_pct": round(eps_chg, 2),
        "driver_label": driver,
        "actual_start_date": actual_start,
        "actual_end_date": in_win[-1]["period"],
        "is_partial": is_partial,
    }


def _ensure_index_daily_bars(
    sym: str,
    store_code: str,
    target_end: str,
    target_start: str | None = None,
    allow_network: bool = True,
) -> pd.DataFrame:
    """将核心指数/跨资产 ETF 日线增量持久化至 daily_bars（allow_network=False 时纯本地只读，零外网阻塞）。"""
    dt_end = datetime.strptime(target_end[:10], "%Y-%m-%d")
    default_start = (dt_end - timedelta(days=420)).strftime("%Y-%m-%d")
    if target_start:
        req_start = (datetime.strptime(target_start[:10], "%Y-%m-%d") - timedelta(days=15)).strftime("%Y-%m-%d")
        start_need = min(default_start, req_start)
    else:
        start_need = default_start
    existing = market_store.get_daily_bars(store_code, start=start_need, end=target_end)
    if not allow_network:
        return existing if existing is not None else pd.DataFrame()

    last_dt = market_store.last_bar_date(store_code)
    first_dt = str(existing.iloc[0]["date"]) if (existing is not None and not existing.empty) else None

    missing_head = bool(target_start and first_dt and first_dt > target_start)
    need_pull = existing is None or existing.empty or len(existing) < 60 or missing_head or (not last_dt) or (last_dt < target_end)
    if need_pull:
        if existing is not None and len(existing) >= 60 and not missing_head and last_dt:
            pull_start = (datetime.strptime(last_dt, "%Y-%m-%d") - timedelta(days=10)).strftime("%Y%m%d")
        else:
            pull_start = (datetime.strptime(start_need, "%Y-%m-%d") - timedelta(days=10)).strftime("%Y%m%d")
        try:
            df = tracked_call(
                f"日线增量({sym})",
                lambda: ak.stock_zh_a_hist_tx(symbol=sym, start_date=pull_start),
                retries=1,
            )
            if df is not None and not df.empty:
                work = pd.DataFrame({
                    "date": pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d"),
                    "open": pd.to_numeric(df["open"], errors="coerce") if "open" in df.columns else None,
                    "high": pd.to_numeric(df["high"], errors="coerce") if "high" in df.columns else None,
                    "low": pd.to_numeric(df["low"], errors="coerce") if "low" in df.columns else None,
                    "close": pd.to_numeric(df["close"], errors="coerce"),
                    "amount": pd.to_numeric(df["amount"], errors="coerce") if "amount" in df.columns else None,
                }).dropna(subset=["date", "close"])
                work["pct"] = work["close"].pct_change() * 100.0
                market_store.save_daily_bars(store_code, work)
                existing = market_store.get_daily_bars(store_code, start=start_need, end=target_end)
        except Exception as e:
            log.debug("日线同步 %s 跳过: %s", sym, e)
    return existing if existing is not None else pd.DataFrame()


def backfill_periodic_history(
    years: int = 3,
    force: bool = False,
    timeout_sec: float = 30.0,
) -> dict[str, Any]:
    """后台/显式刷新专用：将 6 大核心指数 + 5 只跨资产 ETF 历史日线深拉至近 N 年，并同步宏观台账。"""
    end_d = latest_trade_date()
    start_d = (datetime.strptime(end_d[:10], "%Y-%m-%d") - timedelta(days=365 * max(1, years) + 20)).strftime("%Y-%m-%d")
    all_specs: list[tuple[str, str, str]] = [
        *CORE_PERIODIC_INDICES,
        *[(sym, sc, nm) for sym, sc, nm, _ in CROSS_ASSET_ETFS],
    ]
    bounds_map = market_store.get_daily_bars_bounds_batch([sc for _, sc, _ in all_specs])

    to_pull: list[tuple[str, str, str]] = []
    for sym, sc, nm in all_specs:
        min_d, max_d, cnt = bounds_map.get(sc, (None, None, 0))
        if force or cnt < 60 or not min_d or min_d > start_d or not max_d or max_d < end_d:
            to_pull.append((sym, sc, nm))

    pulled: dict[str, int] = {}
    errors: dict[str, str] = {}
    if to_pull:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=5)
        try:
            futs = {
                pool.submit(_ensure_index_daily_bars, sym, sc, end_d, start_d, True): sc
                for sym, sc, _ in to_pull
            }
            done, not_done = concurrent.futures.wait(futs.keys(), timeout=max(1.0, float(timeout_sec)))
            for fut in done:
                sc = futs[fut]
                try:
                    df = fut.result()
                    pulled[sc] = int(len(df)) if df is not None else 0
                except Exception as e:
                    errors[sc] = str(e)[:120]
            for fut in not_done:
                sc = futs[fut]
                fut.cancel()
                errors[sc] = f"timeout(>{timeout_sec:g}s)"
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    backfill_daily_facts_from_reports(force=force)
    macro_res = sync_macro_and_erp_ledger(force=force, timeout_sec=min(15.0, float(timeout_sec)))
    return clean_json({
        "ok": True,
        "years": years,
        "target_start": start_d,
        "target_end": end_d,
        "bars_pulled": pulled,
        "bars_errors": errors,
        "macro_sync": macro_res,
    })


def _compute_single_series_stats(
    bars: list[dict[str, Any]],
    start_date: str,
    end_date: str,
    *,
    with_curve: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, float]]:
    """纯 Python 单遍计算区间收益、最大回撤、高低点与归一化曲线（严格保持昨收基准口径）。"""
    if not bars:
        return None, {}
    pre_close: float | None = None
    in_win: list[dict[str, Any]] = []
    for b in bars:
        d = b["date"]
        c = b.get("close")
        if c is None:
            continue
        if d < start_date:
            pre_close = float(c)
        elif d <= end_date:
            in_win.append(b)

    if not in_win:
        return None, {}

    first_bar = in_win[0]
    base_close = pre_close if pre_close is not None else float(first_bar.get("open") or first_bar["close"])
    last_close = float(in_win[-1]["close"])
    if base_close <= 0 or last_close <= 0:
        return None, {}
    period_pct = (last_close - base_close) / base_close * 100.0

    running_max = -1e18
    max_dd = 0.0
    high_v = -1e18
    low_v = 1e18
    cmap: dict[str, float] = {}

    for b in in_win:
        cl = float(b["close"])
        if cl > running_max:
            running_max = cl
        if running_max > 0:
            dd = (cl - running_max) / running_max * 100.0
            if dd < max_dd:
                max_dd = dd
        hv = float(b["high"]) if b.get("high") is not None else cl
        lv = float(b["low"]) if b.get("low") is not None else cl
        if hv > high_v:
            high_v = hv
        if lv < low_v:
            low_v = lv
        if with_curve:
            cmap[b["date"]] = round((cl / base_close - 1.0) * 100.0, 2) if base_close > 0 else 0.0

    actual_start = in_win[0]["date"]
    actual_end = in_win[-1]["date"]
    # 若起点晚于 start_date 超过 12 天且无前置收盘价，说明头部历史缺失
    try:
        gap_days = (datetime.strptime(actual_start, "%Y-%m-%d") - datetime.strptime(start_date[:10], "%Y-%m-%d")).days
    except Exception:
        gap_days = 0
    missing_head = (pre_close is None) and (gap_days > 12)

    stat = {
        "base_close": base_close,
        "end_close": round(last_close, 2),
        "period_pct": round(period_pct, 2),
        "max_drawdown_pct": round(float(max_dd), 2),
        "high": round(float(high_v), 2),
        "low": round(float(low_v), 2),
        "trading_days": len(in_win),
        "actual_start": actual_start,
        "actual_end": actual_end,
        "has_prev_close": pre_close is not None,
        "missing_head": missing_head,
    }
    return stat, cmap


def get_index_period_performance(
    start_date: str,
    end_date: str,
    allow_network: bool = False,
) -> dict[str, Any]:
    """计算 6 大核心宽基指数区间收益、最大回撤、区间高低点与 ECharts 归一化曲线（单次批量 SQL，GET 零外网）。"""
    if allow_network:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futs = [
                pool.submit(_ensure_index_daily_bars, sym, sc, end_date, start_date, True)
                for sym, sc, _ in CORE_PERIODIC_INDICES
            ]
            concurrent.futures.wait(futs, timeout=12)

    store_codes = [sc for _, sc, _ in CORE_PERIODIC_INDICES]
    bars_by_code = market_store.get_daily_bars_batch(store_codes, start=start_date, end=end_date, include_prev_close=True)

    results: list[dict[str, Any]] = []
    curves_by_name: dict[str, dict[str, float]] = {}
    missing_head_names: list[str] = []

    for sym, sc, name in CORE_PERIODIC_INDICES:
        stat, cmap = _compute_single_series_stats(bars_by_code.get(sc) or [], start_date, end_date, with_curve=True)
        if not stat:
            continue
        if stat.get("missing_head"):
            missing_head_names.append(name)
        results.append({
            "symbol": sym,
            "name": name,
            **stat,
        })
        curves_by_name[name] = cmap

    all_dates = sorted({d for cm in curves_by_name.values() for d in cm.keys()})
    series = [
        {"name": name, "data": [curves_by_name[name].get(d) for d in all_dates]}
        for name in curves_by_name
    ]
    return {
        "indices": results,
        "chart": {
            "dates": all_dates,
            "series": series,
        },
        "data_quality": {
            "expected_start": start_date,
            "expected_end": end_date,
            "actual_start": all_dates[0] if all_dates else None,
            "actual_end": all_dates[-1] if all_dates else None,
            "series_count": len(results),
            "missing_head_count": len(missing_head_names),
            "missing_head_names": missing_head_names,
            "is_complete": bool(results) and len(missing_head_names) == 0,
        },
    }


def _classify_industry_coverage(days_cnt: int, expected_days: int) -> tuple[float, str, str, bool]:
    """行业日频台账五档覆盖率分级（>=90% / 70-90% / 30-70% / <30% / 0%）。"""
    if days_cnt <= 0:
        return 0.0, "empty", "no_data", False
    ratio = round(min(1.0, float(days_cnt) / max(1, int(expected_days))), 4)
    if ratio >= 0.90:
        return ratio, "full", "normal", True
    if ratio >= 0.70:
        return ratio, "high", "partial_warning", True
    if ratio >= 0.30:
        return ratio, "medium", "sample_only", True
    return ratio, "low", "hidden_ranking", False


def get_industry_period_ranking(
    start_date: str,
    end_date: str,
    expected_days: int = 5,
    allow_network: bool = False,
) -> dict[str, Any]:
    """按本地行业台账汇总；GET 读路径（allow_network=False）严格 0 外网、0 写库，并附带五档覆盖率分级。"""
    rollup = market_store.query_industry_period_rollup(start_date, end_date)
    if allow_network and rollup["days_count"] == 0:
        try:
            closed = _closed_industry_date(datetime.now())
            if closed and start_date <= closed <= end_date:
                fact = market_facts.Fact("industry_boards")
                ind_df = fact.read(600, stale_on_error=False)
                if (ind_df is not None and not ind_df.empty and not ind_df.attrs.get("fallback")
                        and fact.session == market_facts.session_key()):
                    _write_industries(closed, ind_df, 0.0)
                    rollup = market_store.query_industry_period_rollup(start_date, end_date)
        except Exception as e:
            log.debug("行业台账首日冷启写入跳过: %s", e)

    items = rollup.get("items") or []
    days_cnt = int(rollup.get("days_count") or 0)
    boards_cnt = int(rollup.get("boards_count") or 0)
    excluded = rollup.get("excluded_dates") or []
    cov_ratio, cov_tier, display_mode, can_rank = _classify_industry_coverage(days_cnt, expected_days)
    items = [x for x in items if x.get("period_pct") is not None and x.get("sample_days") == days_cnt]
    can_rank = can_rank and bool(items)
    is_full_window = can_rank and not excluded and days_cnt == expected_days

    top_list = items[:8] if can_rank else []
    bottom_list = sorted(items, key=lambda x: float(x.get("period_pct") or 0.0))[:8] if can_rank else []
    inflow_top = sorted((x for x in items if x.get("sum_net_inflow_yi") is not None), key=lambda x: x["sum_net_inflow_yi"], reverse=True)[:6] if can_rank else []
    crowding_top = sorted((x for x in items if x.get("avg_crowding_pct") is not None), key=lambda x: x["avg_crowding_pct"], reverse=True)[:6] if can_rank else []

    pct_label = f"{round(cov_ratio * 100)}%"
    if cov_tier == "empty":
        note = f"本周期（{start_date}~{end_date}）暂无有效行业日频历史台账（0/{expected_days} 个交易日）。"
    elif cov_tier == "low":
        note = f"同花顺行业台账仅覆盖 {days_cnt}/{expected_days} 个交易日（{pct_label}，低于 30%），样本不足，不建议据此做完整周期排名结论。"
    elif cov_tier == "medium":
        note = f"同花顺行业台账覆盖 {boards_cnt} 个行业、{days_cnt}/{expected_days} 个交易日（{pct_label}），仅作样本观察参考。"
    elif cov_tier == "high":
        note = f"同花顺行业台账覆盖 {boards_cnt} 个行业、{days_cnt}/{expected_days} 个交易日（{pct_label}），样本略缺，按已核验日期复利计算。"
    else:
        note = f"同花顺行业台账覆盖 {boards_cnt} 个行业、{days_cnt}/{expected_days} 个交易日（{pct_label}），按已核验日期复利计算。"
    if excluded:
        note += f" 已排除疑似错期副本 {', '.join(excluded)}。"

    return clean_json({
        "excluded_dates": excluded,
        "boards_count": boards_cnt,
        "days_covered": days_cnt,
        "expected_days": expected_days,
        "coverage_ratio": cov_ratio,
        "coverage_tier": cov_tier,
        "display_mode": display_mode,
        "can_rank": can_rank,
        "is_full_window": is_full_window,
        "source_note": note,
        "top": top_list,
        "bottom": bottom_list,
        "inflow_top": inflow_top,
        "crowding_top": crowding_top,
    })


def get_global_cross_asset_performance(
    start_date: str,
    end_date: str,
    allow_network: bool = False,
) -> list[dict[str, Any]]:
    """计算全球大类资产（红利/黄金/国债/纳指/恒生科技）同期人民币口径收益率排行（单次批量 SQL，GET 零外网）。"""
    if allow_network:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futs = [
                pool.submit(_ensure_index_daily_bars, sym, sc, end_date, start_date, True)
                for sym, sc, _, _ in CROSS_ASSET_ETFS
            ]
            concurrent.futures.wait(futs, timeout=10)

    store_codes = [sc for _, sc, _, _ in CROSS_ASSET_ETFS]
    bars_by_code = market_store.get_daily_bars_batch(store_codes, start=start_date, end=end_date, include_prev_close=True)

    out: list[dict[str, Any]] = []
    for sym, sc, name, category in CROSS_ASSET_ETFS:
        stat, _ = _compute_single_series_stats(bars_by_code.get(sc) or [], start_date, end_date, with_curve=False)
        if not stat:
            continue
        out.append({
            "symbol": sym,
            "name": name,
            "category": category,
            "period_pct": stat["period_pct"],
            "max_drawdown_pct": stat["max_drawdown_pct"],
            "actual_start": stat["actual_start"],
            "actual_end": stat["actual_end"],
            "missing_head": stat["missing_head"],
        })
    out.sort(key=lambda x: x["period_pct"], reverse=True)
    return out


def get_weekly_daily_rhythm(start_date: str, end_date: str) -> list[dict[str, Any]]:
    """周报专属：提取上周周一至周五逐日节奏（涨跌 + 成交额 + 情绪温度，单次批量 SQL）。"""
    wd_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    bars_map = market_store.get_daily_bars_batch(
        ["IDX_SH000001", "IDX_SZ399006"],
        start=start_date,
        end=end_date,
        include_prev_close=False,
    )
    facts = {r["date"]: r for r in market_store.get_market_daily_facts(start_date, end_date)}

    sh_map = {b["date"]: safe_round(b.get("pct"), 2) for b in (bars_map.get("IDX_SH000001") or [])}
    cy_map = {b["date"]: safe_round(b.get("pct"), 2) for b in (bars_map.get("IDX_SZ399006") or [])}
    all_dates = sorted(set(sh_map.keys()) | set(cy_map.keys()) | set(facts.keys()))

    rows: list[dict[str, Any]] = []
    for d in all_dates:
        try:
            wd = wd_names[datetime.strptime(d[:10], "%Y-%m-%d").weekday()]
        except Exception:
            wd = ""
        f = facts.get(d) or {}
        rows.append({
            "date": d,
            "weekday": wd,
            "sh_pct": sh_map.get(d) if sh_map.get(d) is not None else safe_round(f.get("sh_pct"), 2),
            "cy_pct": cy_map.get(d) if cy_map.get(d) is not None else safe_round(f.get("cy_pct"), 2),
            "turnover_yi": safe_round(f.get("total_turnover_yi"), 0),
            "sentiment_temp": f.get("sentiment_temp"),
        })
    return rows


def get_annual_quarterly_breakdown(start_date: str, end_date: str) -> list[dict[str, Any]]:
    """年报专属：将复盘年度拆解为 Q1~Q4 四个季度的真实收益率与最大回撤（单次批量 SQL，保留昨收基准）。"""
    yr = start_date[:4]
    quarters = [
        ("Q1", f"{yr}-01-01", f"{yr}-03-31"),
        ("Q2", f"{yr}-04-01", f"{yr}-06-30"),
        ("Q3", f"{yr}-07-01", f"{yr}-09-30"),
        ("Q4", f"{yr}-10-01", f"{yr}-12-31"),
    ]
    bars_map = market_store.get_daily_bars_batch(
        ["IDX_SH000300", "IDX_SZ399006"],
        start=f"{yr}-01-01",
        end=end_date,
        include_prev_close=True,
    )
    hs_bars = bars_map.get("IDX_SH000300") or []
    cy_bars = bars_map.get("IDX_SZ399006") or []

    def _q_stat(bars: list[dict[str, Any]], qs: str, qe: str) -> tuple[float | None, float | None]:
        stat, _ = _compute_single_series_stats(bars, qs, min(qe, end_date), with_curve=False)
        if not stat:
            return None, None
        return stat["period_pct"], stat["max_drawdown_pct"]

    out: list[dict[str, Any]] = []
    for q_label, qs, qe in quarters:
        if qs > end_date:
            continue
        hs_pct, hs_dd = _q_stat(hs_bars, qs, qe)
        cy_pct, _ = _q_stat(cy_bars, qs, qe)
        if hs_pct is None and cy_pct is None:
            continue
        style = "成长占优" if ((cy_pct or 0) - (hs_pct or 0)) > 1.5 else ("大盘价值抗跌" if ((hs_pct or 0) - (cy_pct or 0)) > 1.5 else "风格均衡")
        out.append({
            "quarter": f"{yr}{q_label}",
            "hs300_pct": hs_pct,
            "cy_pct": cy_pct,
            "hs300_max_dd": hs_dd,
            "style_note": style,
        })
    return out


def compute_hs300_next_year_matrix(macro_snap: dict[str, Any], as_of: str | None = None) -> dict[str, Any]:
    """年报专属：基于近 5 年沪深300 PE 分位与 3 档下年 EPS 增速，白盒测算下年 3×3 赔率矩阵（支持 as_of 截断）。"""
    pe_rows = _filter_macro_as_of(market_store.get_macro_series("csi300_pe", limit=1500), as_of)
    pe_vals = [float(r["val1"]) for r in pe_rows if r.get("val1") and float(r["val1"]) > 0]
    cur_pe = (macro_snap.get("erp") or {}).get("hs300_pe") or (pe_vals[-1] if pe_vals else None)
    if not cur_pe or len(pe_vals) < 30:
        return {"available": False}
    arr = np.array(pe_vals, dtype=float)
    p25 = round(float(np.percentile(arr, 25)), 2)
    p50 = round(float(np.percentile(arr, 50)), 2)
    p75 = round(float(np.percentile(arr, 75)), 2)
    eps_cases = [("保守(0%)", 0.0), ("中性(+6%)", 6.0), ("乐观(+12%)", 12.0)]
    pe_cases = [("估值承压(5Y 25%分位)", p25), ("估值中枢(5Y 50%分位)", p50), ("估值修复(5Y 75%分位)", p75)]

    rows = []
    for pe_label, target_pe in pe_cases:
        cells = []
        for eps_label, eps_g in eps_cases:
            ret_pct = round(((target_pe / float(cur_pe)) * (1.0 + eps_g / 100.0) - 1.0) * 100.0, 1)
            cells.append({"eps_label": eps_label, "return_pct": ret_pct})
        rows.append({"row_label": pe_label, "target_pe": target_pe, "cells": cells})

    return clean_json({
        "available": True,
        "current_pe": round(float(cur_pe), 2),
        "col_headers": [c[0] for c in eps_cases],
        "rows": rows,
    })


def build_annual_next_year_roadmap(forecast_year: int) -> list[dict[str, str]]:
    """年报专属：下一年四季宏观政策与财报关键窗口路线图。"""
    y = int(forecast_year)
    return [
        {
            "quarter": f"{y}Q1（1~3月）",
            "theme": "政策定调与春季躁动",
            "milestones": "全国两会（GDP目标/财政赤字率/特别国债）、年初社融开门红、年报预告与春季政策落地",
        },
        {
            "quarter": f"{y}Q2（4~6月）",
            "theme": "业绩决断与年中定调",
            "milestones": "4月年报与一季报密集兑现（去伪存真）、4月底政治局会议、美联储年中利率路径验证",
        },
        {
            "quarter": f"{y}Q3（7~9月）",
            "theme": "中报验真与外需检验",
            "milestones": "7月底政治局会议（下半年增量政策）、8月中报景气验证、出口与欧美需求拐点确认",
        },
        {
            "quarter": f"{y}Q4（10~12月）",
            "theme": "估值切换与跨年布局",
            "milestones": "三季报确立全年业绩底、12月政治局会议与中央经济工作会议定调次年主线",
        },
    ]


def _clamp_score(v: float) -> int:
    return max(5, min(98, int(round(v))))


def _compute_macro_compass(
    erp_pct_5y: float | None,
    cn10y: float | None,
    us10y: float | None,
    cn_us_spread_bp: float | None,
    mfg_pmi: float | None,
    pmi_slope: float | None,
    m_scis_slope: float | None,
    exports_yoy: float | None,
    margin_5d_diff: float | None,
) -> dict[str, Any]:
    """四维宏观罗盘定量打分（0~100）+ 核心矛盾一句话，供一页通画报可视化渲染。"""
    erp_score = _clamp_score(erp_pct_5y) if erp_pct_5y is not None else 50

    liq_base = 52.0
    if cn10y is not None:
        liq_base += (2.3 - cn10y) * 18.0
    if m_scis_slope is not None:
        liq_base += m_scis_slope * 10.0
    if margin_5d_diff is not None:
        liq_base += max(-10.0, min(10.0, margin_5d_diff / 30.0))
    liquidity_score = _clamp_score(liq_base)

    grow_base = 50.0
    if mfg_pmi is not None:
        grow_base += (mfg_pmi - 50.0) * 12.0
    if pmi_slope is not None:
        grow_base += pmi_slope * 10.0
    if exports_yoy is not None:
        grow_base += max(-12.0, min(15.0, exports_yoy * 1.2))
    growth_score = _clamp_score(grow_base)

    ext_base = 55.0
    if us10y is not None:
        ext_base += (4.3 - us10y) * 28.0
    if cn_us_spread_bp is not None:
        ext_base += max(-15.0, min(15.0, (cn_us_spread_bp + 200.0) / 15.0))
    external_score = _clamp_score(ext_base)

    pillars = [
        {"key": "erp", "label": "权益赔率(ERP)", "score": erp_score, "hint": "分越高赔率越厚"},
        {"key": "liquidity", "label": "国内流动性", "score": liquidity_score, "hint": "低利率+信用活化"},
        {"key": "growth", "label": "实体增长景气", "score": growth_score, "hint": "PMI斜率+外需"},
        {"key": "external", "label": "海外利率友好度", "score": external_score, "hint": "美债与中美利差"},
    ]
    strongest = max(pillars, key=lambda x: x["score"])
    weakest = min(pillars, key=lambda x: x["score"])
    core_contradiction = f"当前定价核心矛盾：「{strongest['label']}({strongest['score']}分)」提供支撑，但「{weakest['label']}({weakest['score']}分)」构成主要约束。"
    return clean_json({
        "pillars": pillars,
        "core_contradiction": core_contradiction,
    })


def compute_style_diagnostics(
    indices: list[dict[str, Any]],
    industries: dict[str, Any],
    daily_facts: list[dict[str, Any]],
) -> dict[str, Any]:
    """市场风格宽度、行业离散度与赚钱效应定量诊断（纯本地计算，0ms 外网耗时）。"""
    idx_map = {str(x.get("symbol") or ""): x for x in (indices or [])}
    def spread(left, right):
        a = idx_map.get(left, {}).get("period_pct")
        b = idx_map.get(right, {}).get("period_pct")
        return round(float(a) - float(b), 2) if a is not None and b is not None else None

    growth_vs_value = spread("sz399006", "sh000300")
    tech_vs_broad = spread("sh000688", "sh000001")
    top1_pct = (industries.get("top") or [{}])[0].get("period_pct")
    bot1_pct = (industries.get("bottom") or [{}])[0].get("period_pct")
    dispersion = round(top1_pct - bot1_pct, 2) if (top1_pct is not None and bot1_pct is not None) else None

    up_ratios: list[float] = []
    limit_ups: list[int] = []
    limit_downs: list[int] = []
    for f in (daily_facts or []):
        u = f.get("up_count")
        d = f.get("down_count")
        if u is not None and d is not None and (int(u) + int(d)) > 0:
            up_ratios.append(int(u) / (int(u) + int(d)) * 100.0)
        if f.get("limit_up") is not None:
            limit_ups.append(int(f["limit_up"]))
        if f.get("limit_down") is not None:
            limit_downs.append(int(f["limit_down"]))

    avg_up_ratio = round(sum(up_ratios) / len(up_ratios), 1) if up_ratios else None
    avg_limit_up = round(sum(limit_ups) / len(limit_ups), 1) if limit_ups else None
    avg_limit_down = round(sum(limit_downs) / len(limit_downs), 1) if limit_downs else None

    style_tag = "风格样本不足" if growth_vs_value is None else "成长弹性占优" if growth_vs_value > 0.8 else ("大盘价值占优" if growth_vs_value < -0.8 else "大小盘风格均衡")
    structure_tag = "行业样本不足" if dispersion is None else "极致结构分化" if (dispersion is not None and dispersion >= 10.0) else ("温和轮动" if (dispersion is not None and dispersion >= 5.0) else "普涨/普跌贝塔主导")

    return clean_json({
        "growth_vs_value": growth_vs_value,
        "tech_vs_broad": tech_vs_broad,
        "industry_dispersion": dispersion,
        "avg_up_ratio_pct": avg_up_ratio,
        "avg_limit_up": avg_limit_up,
        "avg_limit_down": avg_limit_down,
        "style_tag": style_tag,
        "structure_tag": structure_tag,
    })
