"""全维度看盘全景指挥台聚合服务（宏观 × 全球外盘 × 大盘长线ETF资金 × 产业主线）。

设计原则：
1. 零 AI 成本、全白盒客观数据、对客只读安全；
2. 四路数据并发拉取且单路异常完全隔离，同时内置本地 SQLite 历史快照兜底，确保绝不出现全屏空白；
3. 提炼一句人话全局定调，把宏观赔率、长线机构底仓与当日产业主线串成一条清晰逻辑。
"""
from __future__ import annotations

import concurrent.futures
import logging
from datetime import datetime
from typing import Any

from ..datasource.akshare_source import source
from ..db import get_setting
from ..market_store import market_store
from . import cache
from .etf_flow_service import get_etf_flow_overview
from .market_calendar import market_phase_label
from .morning_brief_service import OVERSEAS_TENCENT_TARGETS, _fetch_global_overnight_anchors
from .periodic_data_ledger import compute_macro_regime_snapshot
from .sector_lens_data import list_ths_industries_catalog
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)


def _compose_panorama_verdict(
    macro: dict[str, Any],
    etf_flow: dict[str, Any],
    l1_list: list[dict[str, Any]],
) -> str:
    parts: list[str] = []
    regime = str(macro.get("regime_label") or "").strip()
    if regime and regime != "宏观数据待同步":
        parts.append(f"宏观定位：{regime}")
    erp = macro.get("erp") or {}
    if erp.get("erp_percentile_5y") is not None:
        parts.append(f"沪深300股债性价比处于近5年{erp['erp_percentile_5y']}%分位")
    if etf_flow.get("available") and etf_flow.get("phase_label"):
        parts.append(f"宽基ETF长线资金处于「{etf_flow['phase_label']}」")
    top_l1 = [x["name"] for x in l1_list[:3] if x.get("pct") is not None and x["pct"] > 0]
    if top_l1:
        parts.append(f"产业端领涨主线集中在 {'、'.join(top_l1)}")
    if not parts:
        return "正在聚合宏观利率、宽基ETF资金与同花顺产业实时数据，可点击右上角刷新同步。"
    return "；".join(parts) + "。"


def _fallback_global_anchors_from_local(macro_snap: dict[str, Any]) -> list[dict[str, Any]]:
    """外盘实时接口超时或休市时，从本地持久化外盘收盘曲线与宏观表毫秒兜底，绝不留空。"""
    anchors: list[dict[str, Any]] = []
    for it in OVERSEAS_TENCENT_TARGETS:
        code = it["code"]
        saved = get_setting(f"overseas_last_valid_curve:{code}") or get_setting(f"hk_last_valid_curve:{code}")
        if isinstance(saved, dict) and saved.get("last") is not None:
            anchors.append({
                "name": it["name"],
                "value": saved.get("last"),
                "pct": saved.get("pct"),
                "category": "global_index",
            })
    erp = (macro_snap or {}).get("erp") or {}
    if erp.get("usd_cny") is not None:
        anchors.append({"name": "USD/CNY 汇率", "value": erp["usd_cny"], "pct": None, "category": "fx"})
    if erp.get("cn10y_yield") is not None:
        anchors.append({"name": "10Y中债收益率", "value": f"{erp['cn10y_yield']}%", "pct": None, "category": "rate"})
    if erp.get("us10y_yield") is not None:
        anchors.append({"name": "10Y美债收益率", "value": f"{erp['us10y_yield']}%", "pct": None, "category": "rate"})
    return anchors[:8]


def _fallback_industries_from_local_db() -> dict[str, list[dict[str, Any]]]:
    """当实时行业接口超时或未返回涨跌幅时，直接从 market.db industry_daily_facts 最近交易日兜底。"""
    try:
        with market_store._read_cursor() as cur:  # noqa: SLF001
            row = cur.execute("SELECT MAX(date) FROM industry_daily_facts").fetchone()
            latest_dt = row[0] if row and row[0] else None
            if not latest_dt:
                return {"l1": [], "l2": []}
            rows = cur.execute(
                """
                SELECT board_name, l1_name, pct, amount_yi, net_inflow_yi, up_count, down_count
                FROM industry_daily_facts
                WHERE date = ?
                """,
                (latest_dt,),
            ).fetchall()
        l2_list: list[dict[str, Any]] = []
        l1_agg: dict[str, dict[str, Any]] = {}
        for board_name, l1_name, pct, amt_yi, inflow_yi, up_c, dn_c in rows:
            nm = str(board_name or "").strip()
            if not nm:
                continue
            l1 = str(l1_name or "").strip() or nm
            cnt = int((up_c or 0) + (dn_c or 0))
            l2_list.append({
                "name": nm,
                "level": "L2",
                "l1": l1,
                "stock_count": cnt,
                "pct": safe_round(pct, 2),
                "amount_yi": safe_round(amt_yi, 1),
                "net_inflow_yi": safe_round(inflow_yi, 2),
            })
            bucket = l1_agg.setdefault(l1, {"pcts": [], "subs": [], "stock_count": 0})
            if pct is not None:
                bucket["pcts"].append(float(pct))
            bucket["subs"].append(nm)
            bucket["stock_count"] += cnt
        l1_list: list[dict[str, Any]] = []
        for l1_name, info in l1_agg.items():
            pcts = info["pcts"]
            l1_list.append({
                "name": l1_name,
                "level": "L1",
                "stock_count": info["stock_count"],
                "sub_industries": sorted(info["subs"]),
                "pct": safe_round(sum(pcts) / len(pcts), 2) if pcts else None,
            })
        return {"l1": l1_list, "l2": l2_list}
    except Exception as exc:  # noqa: BLE001
        log.debug("全景聚合-本地行业表兜底跳过: %s", exc)
        return {"l1": [], "l2": []}


def _fallback_broad_etf_spot() -> list[dict[str, Any]]:
    """当宽基 ETF 资金接口超时时，用腾讯批量快照极速补齐 6 大核心宽基 ETF 实时量价。"""
    core = [
        ("510300", "沪深300ETF"),
        ("510500", "中证500ETF"),
        ("588000", "科创50ETF"),
        ("159915", "创业板ETF"),
        ("512890", "红利低波ETF"),
        ("510050", "上证50ETF"),
    ]
    try:
        qdf = source.spot_quotes([c for c, _ in core])
        if qdf is None or qdf.empty:
            return []
        name_map = dict(core)
        out: list[dict[str, Any]] = []
        for _, r in qdf.iterrows():
            c = str(r.get("code") or "").zfill(6)
            amt = r.get("amount")
            out.append({
                "code": c,
                "name": str(r.get("name") or name_map.get(c, c)),
                "price": safe_round(r.get("price"), 3),
                "pct": safe_round(r.get("pct"), 2),
                "amount_yi": safe_round(float(amt) / 1e8, 2) if amt is not None else None,
                "vol_ratio": safe_round(r.get("vol_ratio"), 2),
            })
        return out
    except Exception:
        return []


_PANORAMA_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="panorama")


def get_client_panorama(force: bool = False) -> dict[str, Any]:
    """聚合宏观罗盘、全球外盘、宽基ETF机构资金与同花顺一/二级产业全景（零阻塞 SWR + 本地 SQLite 永不空白兜底）。"""
    is_open = bool(market_phase_label().get("is_market_open"))
    ttl = 90 if is_open else 900
    stale_ttl = 900 if is_open else 14400
    cache_key = "client:panorama_v2"

    def _build() -> dict[str, Any]:
        macro_snap: dict[str, Any] = {"available": False}
        global_anchors: list[dict[str, Any]] = []
        etf_overview: dict[str, Any] = {"available": False}
        industries_raw: dict[str, Any] = {"l1": [], "l2": []}

        f_macro = _PANORAMA_POOL.submit(compute_macro_regime_snapshot)
        f_global = _PANORAMA_POOL.submit(_fetch_global_overnight_anchors)
        f_etf = _PANORAMA_POOL.submit(get_etf_flow_overview, "3m", "510300", False, True)
        f_ind = _PANORAMA_POOL.submit(list_ths_industries_catalog)

        try:
            macro_snap = f_macro.result(timeout=12) or {"available": False}
        except Exception as exc:  # noqa: BLE001
            log.debug("全景聚合-宏观快照跳过: %s", exc)

        try:
            global_anchors = f_global.result(timeout=10) or []
        except Exception as exc:  # noqa: BLE001
            log.debug("全景聚合-全球外盘跳过: %s", exc)

        if not global_anchors:
            global_anchors = _fallback_global_anchors_from_local(macro_snap)

        try:
            etf_overview = f_etf.result(timeout=12) or {"available": False}
        except Exception as exc:  # noqa: BLE001
            log.debug("全景聚合-宽基ETF跳过: %s", exc)

        etf_spot = list(etf_overview.get("cross_market_spot") or [])
        if not etf_spot:
            etf_spot = _fallback_broad_etf_spot()

        try:
            industries_raw = f_ind.result(timeout=10) or {"l1": [], "l2": []}
        except Exception as exc:  # noqa: BLE001
            log.debug("全景聚合-同花顺产业跳过: %s", exc)

        l1_all = list(industries_raw.get("l1") or [])
        l2_all = list(industries_raw.get("l2") or [])
        l2_with_pct = [x for x in l2_all if x.get("pct") is not None]
        if not l2_with_pct:
            fb_ind = _fallback_industries_from_local_db()
            if fb_ind.get("l2"):
                l1_all = fb_ind["l1"]
                l2_all = fb_ind["l2"]
                l2_with_pct = [x for x in l2_all if x.get("pct") is not None]

        l1_sorted = sorted(
            l1_all,
            key=lambda x: (x.get("pct") is not None, x.get("pct") if x.get("pct") is not None else -999.0),
            reverse=True,
        )
        l2_top = sorted(l2_with_pct, key=lambda x: x["pct"], reverse=True)[:12]
        l2_bottom = sorted(l2_with_pct, key=lambda x: x["pct"])[:8]
        l2_inflow = sorted(
            [x for x in l2_all if x.get("net_inflow_yi") is not None],
            key=lambda x: x["net_inflow_yi"],
            reverse=True,
        )[:10]

        verdict = _compose_panorama_verdict(macro_snap, etf_overview, l1_sorted)

        return clean_json({
            "ok": True,
            "updated_at": datetime.now().strftime("%H:%M:%S"),
            "panorama_verdict": verdict,
            "global_anchors": global_anchors,
            "macro": macro_snap,
            "broad_etf": {
                "available": bool(etf_overview.get("available") or etf_spot),
                "phase_label": etf_overview.get("phase_label") or ("宽基快照" if etf_spot else ""),
                "summary_text": etf_overview.get("summary_text") or "",
                "stats": etf_overview.get("stats") or {},
                "cross_market_spot": etf_spot,
            },
            "industries": {
                "l1": l1_sorted,
                "l2_top": l2_top,
                "l2_bottom": l2_bottom,
                "l2_inflow": l2_inflow,
            },
        })

    return cache.cached_swr(
        cache_key,
        ttl=ttl,
        stale_ttl=stale_ttl,
        fn=_build,
        force_refresh=force,
        valid=lambda v: (
            isinstance(v, dict)
            and bool(v.get("ok"))
            and (
                bool((v.get("macro") or {}).get("available"))
                or bool((v.get("industries") or {}).get("l2_top"))
                or bool(v.get("global_anchors"))
            )
        ),
    )
