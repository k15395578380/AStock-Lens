"""行业与主题透视镜 —— 数据底座、预置主题篮子与基本面/K线高速拉取子模块。

遵循 PROJECT_RULES.md：
1. 走势与快照统一采用腾讯证券极速 K 线与批量行情（零东财 push2 调用，杜绝限流）。
2. 基本面与盈利预测统一采用同花顺财务摘要与一致预期 EPS，按日长缓存。
3. 行业目录与成分股严格统一采用同花顺本地映射（data/ths_industry_stocks.csv）与同花顺行业指数。
"""
from __future__ import annotations

import copy
import json
import logging
import re
import statistics
from datetime import datetime
from typing import Any

from .http_pool import get_http_client
import pandas as pd

from ..datasource.akshare_source import market_prefix, parse_cn_num, source, tracked_call
from . import market_facts
from ..db import get_setting, set_setting
from ..market_store import market_store
from . import cache
from .ths_industry_service import _load_ths_mapping
from .utils import safe_round

log = logging.getLogger(__name__)

LENS_CONFIG_KEY = "sector_lens_config_v1"
LENS_PRESETS_KEY = "sector_lens_presets_v1"

DEFAULT_LENS_CONFIG: dict[str, Any] = {
    "card_title": "行业与主题深度透视",
    "author_tag": "投研服务专席",
    "template": "classic",  # classic | blackgold | wechat
    "compliance_footer": "风险提示：以上客观行情与财务统计仅供投研与市场交流参考，不构成任何证券投资建议或收益承诺。",
}

DEFAULT_PRESET_GROUPS: list[dict[str, Any]] = [
    {
        "id": "tech_chains",
        "name": "国产科技链 vs 英伟达科技链",
        "subtitle": "自主可控半导体/国产算力 vs 海外AI光模块/服务器硬件映射",
        "baskets": [
            {
                "key": "cn_tech",
                "name": "国产科技链",
                "color": "#dc2626",
                "desc": "国产晶圆/AI芯片/设备/国产服务器",
                "codes": ["688981", "688041", "688256", "002371", "688012", "603019", "000977", "603986"],
            },
            {
                "key": "nvda_chain",
                "name": "英伟达科技链",
                "color": "#2563eb",
                "desc": "光模块CPO/AI服务器代工/高多层PCB",
                "codes": ["300308", "300502", "300394", "601138", "002463", "300476", "002475", "300570"],
            },
        ],
    },
    {
        "id": "style_triad",
        "name": "真高股息红利 vs 成长科技 vs 短线题材",
        "subtitle": "防守现金流底仓 · 核心硬科技成长 · 跨平台高人气短线风向标",
        "baskets": [
            {
                "key": "true_dividend",
                "name": "真高股息红利",
                "color": "#d97706",
                "desc": "水电核电/煤炭龙头/高息大行运营商",
                "codes": ["600900", "601088", "601398", "600036", "600941", "600025", "601225", "601985"],
            },
            {
                "key": "growth_tech",
                "name": "成长科技",
                "color": "#2563eb",
                "desc": "锂电/半导体/算力硬件核心龙头",
                "codes": ["300750", "002594", "688981", "002371", "300308", "688041", "002475", "603986"],
            },
            {
                "key": "hot_theme",
                "name": "短线题材(实时热股)",
                "color": "#dc2626",
                "desc": "默认动态联动当日多平台热股交集 TOP8（可改固定代码）",
                "dynamic_source": "hot_top10",
                "codes": [],
            },
        ],
    },
    {
        "id": "banks_pk",
        "name": "国有大行 vs 股份制银行",
        "subtitle": "六大国有商业银行稳健底仓 vs 市场化股份行弹性对比",
        "baskets": [
            {
                "key": "state_banks",
                "name": "国有大行",
                "color": "#b91c1c",
                "desc": "工/农/中/建/交/邮储六大行",
                "codes": ["601398", "601288", "601988", "601939", "601328", "601658"],
            },
            {
                "key": "joint_banks",
                "name": "股份制银行",
                "color": "#1d4ed8",
                "desc": "招行/兴业/中信/浦发/民生/平安/光大/华夏",
                "codes": ["600036", "601166", "601998", "600000", "600016", "000001", "601818", "600015"],
            },
        ],
    },
]


def norm_codes_list(raw_codes: Any) -> list[str]:
    if isinstance(raw_codes, str):
        tokens = re.findall(r"\d{6}", raw_codes)
    elif isinstance(raw_codes, list):
        tokens = []
        for x in raw_codes:
            m = re.search(r"(\d{6})", str(x or ""))
            if m:
                tokens.append(m.group(1))
    else:
        tokens = []
    return list(dict.fromkeys(tokens))[:20]


def get_sector_lens_config() -> dict[str, Any]:
    saved = get_setting(LENS_CONFIG_KEY, {}) or {}
    if not isinstance(saved, dict):
        saved = {}
    return {**DEFAULT_LENS_CONFIG, **saved}


def save_sector_lens_config(payload: dict[str, Any]) -> dict[str, Any]:
    cur = get_sector_lens_config()
    for k in ("card_title", "author_tag", "template", "compliance_footer"):
        if k in payload and payload[k] is not None:
            cur[k] = str(payload[k]).strip() or DEFAULT_LENS_CONFIG[k]
    if cur["template"] not in ("classic", "blackgold", "wechat"):
        cur["template"] = "classic"
    set_setting(LENS_CONFIG_KEY, cur)
    return cur


def get_basket_groups() -> list[dict[str, Any]]:
    saved = get_setting(LENS_PRESETS_KEY, None)
    if isinstance(saved, list) and len(saved) > 0:
        return saved
    return copy.deepcopy(DEFAULT_PRESET_GROUPS)


def save_basket_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    palette = ["#dc2626", "#2563eb", "#d97706"]
    for idx, g in enumerate(groups[:12]):
        gid = str(g.get("id") or f"custom_{idx + 1}").strip()
        gname = str(g.get("name") or f"自定义对比组 {idx + 1}").strip()
        gsub = str(g.get("subtitle") or "").strip()
        b_list: list[dict[str, Any]] = []
        for b_idx, b in enumerate((g.get("baskets") or [])[:3]):
            dyn = str(b.get("dynamic_source") or "").strip()
            codes = norm_codes_list(b.get("codes") or [])
            if codes:
                dyn = ""
            b_list.append({
                "key": str(b.get("key") or f"b_{b_idx + 1}"),
                "name": str(b.get("name") or f"篮子{b_idx + 1}").strip(),
                "color": str(b.get("color") or palette[b_idx % len(palette)]),
                "desc": str(b.get("desc") or "").strip(),
                "dynamic_source": dyn,
                "codes": codes,
            })
        if len(b_list) >= 2:
            cleaned.append({"id": gid, "name": gname, "subtitle": gsub, "baskets": b_list})
    if not cleaned:
        cleaned = copy.deepcopy(DEFAULT_PRESET_GROUPS)
    set_setting(LENS_PRESETS_KEY, cleaned)
    return cleaned


def reset_basket_groups() -> list[dict[str, Any]]:
    fresh = copy.deepcopy(DEFAULT_PRESET_GROUPS)
    set_setting(LENS_PRESETS_KEY, fresh)
    return fresh


def _pull_tx_kline_df(sym: str, start_year: int, end_year: int, count: int, adj: str) -> pd.DataFrame:
    url = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
    params = {
        "_var": "kline_day",
        "param": f"{sym},day,{start_year}-01-01,{end_year}-12-31,{count},{adj}",
    }
    resp = get_http_client().get(url, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=8.0)
    resp.raise_for_status()
    txt = resp.text
    eq_pos = txt.find("={")
    payload = json.loads(txt[eq_pos + 1:] if eq_pos >= 0 else txt)
    node = (payload.get("data") or {}).get(sym) or {}
    arr = node.get("qfqday") or node.get("day") or node.get("hfqday") or []
    records: list[dict[str, Any]] = []
    for item in arr:
        if not isinstance(item, list) or len(item) < 3:
            continue
        dt_s = str(item[0])[:10]
        op = parse_cn_num(item[1]) if len(item) > 1 else None
        cl = parse_cn_num(item[2])
        hi = parse_cn_num(item[3]) if len(item) > 3 else cl
        lo = parse_cn_num(item[4]) if len(item) > 4 else cl
        vol = parse_cn_num(item[5]) if len(item) > 5 else None
        if dt_s and cl and cl > 0:
            records.append({
                "date": dt_s,
                "open": float(op) if op else float(cl),
                "close": float(cl),
                "high": float(hi) if hi else float(cl),
                "low": float(lo) if lo else float(cl),
                "volume": float(vol) if vol is not None else None,
            })
    return pd.DataFrame(records)


def fetch_tx_recent_kline(symbol_or_code: str, start_date: str = "2026-01-01", is_index: bool = False) -> list[dict[str, Any]]:
    """DuckDB 增量 K 线底座 + 腾讯前复权日线：股票/ETF 优先走 DuckDB daily_bars 增量补齐，指数走轻量缓存。"""
    from .market_calendar import latest_trade_date, market_phase_label

    raw = str(symbol_or_code).strip().lower()
    if raw.startswith(("sh", "sz", "bj")):
        sym = raw
        pure_code = raw[2:].zfill(6)
    else:
        pure_code = raw.zfill(6)
        sym = f"{market_prefix(pure_code)}{pure_code}"
    adj = "" if is_index else "qfq"
    end_year = datetime.now().year
    start_year = end_year - 1

    # 股票/ETF 走 DuckDB daily_bars 增量读写，避免每次重启/过期重复拉 640 天全量
    if not is_index and re.fullmatch(r"\d{6}", pure_code):
        target_td = latest_trade_date(require_closed=False)
        phase = market_phase_label()
        mem_ttl = 300 if phase.get("is_market_open") else 14400
        mem_key = f"lens:duck_kline_v1:{pure_code}:{start_date}:{target_td}"
        cached_rows = cache.get(mem_key)
        if isinstance(cached_rows, list) and cached_rows:
            return cached_rows

        try:
            existing = market_store.get_daily_bars(pure_code, start=start_date)
            last_dt = market_store.last_bar_date(pure_code)
            need_full = existing is None or existing.empty or len(existing) < 20
            need_inc = (not need_full) and (not last_dt or last_dt < target_td or phase.get("is_market_open"))

            if need_full:
                df_pull = tracked_call(
                    "主题日线全量(腾讯)",
                    lambda: _pull_tx_kline_df(sym, start_year, end_year, 640, adj),
                    retries=1,
                )
                if df_pull is not None and not df_pull.empty:
                    market_store.save_daily_bars(pure_code, df_pull)
                    existing = market_store.get_daily_bars(pure_code, start=start_date)
            elif need_inc:
                inc_start_yr = int(last_dt[:4]) if last_dt and last_dt[:4].isdigit() else end_year
                df_inc = tracked_call(
                    "主题日线增量(腾讯)",
                    lambda: _pull_tx_kline_df(sym, inc_start_yr, end_year, 45, adj),
                    retries=1,
                )
                if df_inc is not None and not df_inc.empty:
                    market_store.save_daily_bars(pure_code, df_inc)
                    existing = market_store.get_daily_bars(pure_code, start=start_date)

            if existing is not None and not existing.empty:
                rows = [
                    {"date": str(r["date"])[:10], "close": float(r["close"])}
                    for _, r in existing.iterrows()
                    if pd.notna(r.get("close")) and float(r["close"]) > 0
                ]
                if rows:
                    cache.set(mem_key, rows, ttl=mem_ttl)
                    return rows
        except Exception as e:
            log.debug("DuckDB 增量 K 线 %s 跳过: %s", pure_code, e)

    cache_key = f"lens:tx_kline_v2:{sym}:{start_year}:{end_year}:{datetime.now().strftime('%Y-%m-%d')}"

    def _pull() -> list[dict[str, Any]]:
        df = _pull_tx_kline_df(sym, start_year, end_year, 640, adj)
        if df is None or df.empty:
            return []
        return [
            {"date": str(r["date"])[:10], "close": float(r["close"])}
            for _, r in df.iterrows()
            if pd.notna(r.get("close")) and float(r["close"]) > 0
        ]

    try:
        return cache.cached(cache_key, ttl=14400, fn=lambda: tracked_call("主题日线(腾讯)", _pull, retries=1)) or []
    except Exception as e:
        log.debug("拉取腾讯日线 %s 跳过: %s", sym, e)
        return []


def fetch_stock_fundamental(code: str, quote: dict[str, Any] | None = None) -> dict[str, Any]:
    """拉取单只股票同花顺最新季报核心指标 + 机构一致预期 EPS 增速（12小时缓存）。"""
    c = str(code).zfill(6)
    q = quote or {}
    day_key = datetime.now().strftime("%Y-%m-%d")
    fin_cache_key = f"lens:ths_fin_v1:{c}:{day_key}"

    def _load_ths_fin() -> dict[str, Any]:
        res: dict[str, Any] = {
            "report_period": None,
            "rev_yoy": None,
            "profit_yoy": None,
            "gross_margin": None,
            "net_margin": None,
            "roe": None,
            "cur_fy": None,
            "cur_eps": None,
            "next_eps": None,
            "fwd_eps_growth": None,
            "analyst_count": None,
        }
        try:
            fa = source.financial_abstract(c)
            if fa is not None and not fa.empty and "报告期" in fa.columns:
                fa_sorted = fa.sort_values("报告期")
                last = fa_sorted.iloc[-1]
                res["report_period"] = str(last.get("报告期") or "")
                res["rev_yoy"] = safe_round(parse_cn_num(last.get("营业总收入同比增长率")), 2)
                res["profit_yoy"] = safe_round(parse_cn_num(last.get("净利润同比增长率")), 2)
                res["gross_margin"] = safe_round(parse_cn_num(last.get("销售毛利率")), 2)
                res["net_margin"] = safe_round(parse_cn_num(last.get("销售净利率")), 2)
                roe_v = parse_cn_num(last.get("净资产收益率"))
                if roe_v is None:
                    roe_v = parse_cn_num(last.get("净资产收益率-摊薄"))
                res["roe"] = safe_round(roe_v, 2)
        except Exception as e:
            log.debug("同花顺财务摘要 %s 跳过: %s", c, e)

        try:
            ep = source.consensus_eps_forecast(c)
            if ep is not None and not ep.empty and "年度" in ep.columns and "均值" in ep.columns:
                ep_s = ep.sort_values("年度").reset_index(drop=True)
                r0 = ep_s.iloc[0]
                eps0 = parse_cn_num(r0.get("均值"))
                cnt0 = parse_cn_num(r0.get("预测机构数"))
                res["cur_fy"] = str(r0.get("年度") or "")
                res["cur_eps"] = eps0
                res["analyst_count"] = int(cnt0) if cnt0 is not None else None
                if len(ep_s) >= 2:
                    eps1 = parse_cn_num(ep_s.iloc[1].get("均值"))
                    res["next_eps"] = eps1
                    if eps0 is not None and eps1 is not None and abs(eps0) > 0.02:
                        res["fwd_eps_growth"] = safe_round((eps1 - eps0) / abs(eps0) * 100.0, 1)
        except Exception as e:
            log.debug("同花顺一致预期 %s 跳过: %s", c, e)
        return res

    fin = cache.cached(fin_cache_key, ttl=43200, fn=_load_ths_fin) or {}
    px = parse_cn_num(q.get("price"))
    cur_eps = fin.get("cur_eps")
    fwd_pe = safe_round(px / cur_eps, 1) if (px and cur_eps and cur_eps > 0) else None
    mkt_cap = q.get("mkt_cap")
    amt = q.get("amount")
    nm = str(q.get("name") or "").strip() or (market_store.get_stock_names([c]).get(c) or c)

    return {
        "code": c,
        "name": nm,
        "price": safe_round(px, 2),
        "pct": safe_round(q.get("pct"), 2),
        "turnover": safe_round(q.get("turnover"), 2),
        "amount_yi": safe_round(float(amt) / 1e8, 2) if amt is not None and pd.notna(amt) else None,
        "mkt_cap_yi": safe_round(float(mkt_cap) / 1e8, 1) if mkt_cap is not None and pd.notna(mkt_cap) else None,
        "pe": safe_round(q.get("pe"), 1),
        "pb": safe_round(q.get("pb"), 2),
        "fwd_pe": fwd_pe,
        "report_period": fin.get("report_period"),
        "rev_yoy": fin.get("rev_yoy"),
        "profit_yoy": fin.get("profit_yoy"),
        "gross_margin": fin.get("gross_margin"),
        "net_margin": fin.get("net_margin"),
        "roe": fin.get("roe"),
        "fwd_eps_growth": fin.get("fwd_eps_growth"),
        "analyst_count": fin.get("analyst_count"),
    }


def safe_median(vals: list[float | None], ndigits: int = 2) -> float | None:
    clean = [float(v) for v in vals if v is not None and pd.notna(v)]
    if not clean:
        return None
    return safe_round(float(statistics.median(clean)), ndigits)


def list_ths_industries_catalog() -> dict[str, Any]:
    """返回同花顺一级大类（如食品饮料）与二级细分行业目录及今日实时表现。"""
    mapping = _load_ths_mapping()
    by_l2: dict[str, list[dict[str, str]]] = mapping.get("by_l2") or {}
    l1_groups: dict[str, set[str]] = {}
    l1_counts: dict[str, int] = {}
    for l2_name, items in by_l2.items():
        for it in items:
            l1 = it.get("l1") or ""
            if l1:
                l1_groups.setdefault(l1, set()).add(l2_name)
                l1_counts[l1] = l1_counts.get(l1, 0) + 1

    board_map: dict[str, dict[str, Any]] = {}
    try:
        bdf = market_facts.Fact("industry_boards").read(90)
        if bdf is not None and not bdf.empty:
            for _, r in bdf.iterrows():
                nm = str(r.get("name") or "").strip()
                if nm:
                    board_map[nm] = {
                        "pct": safe_round(r.get("pct"), 2),
                        "amount_yi": safe_round(float(r["amount"]) / 1e8, 1) if pd.notna(r.get("amount")) else None,
                        "net_inflow_yi": safe_round(float(r["net_inflow"]) / 1e8, 2) if pd.notna(r.get("net_inflow")) else None,
                    }
    except Exception:
        pass

    l1_list = []
    for l1_name, sub_l2s in sorted(l1_groups.items(), key=lambda x: -l1_counts.get(x[0], 0)):
        sub_pcts = [board_map[s]["pct"] for s in sub_l2s if s in board_map and board_map[s].get("pct") is not None]
        l1_list.append({
            "name": l1_name,
            "level": "L1",
            "stock_count": l1_counts.get(l1_name, 0),
            "sub_industries": sorted(sub_l2s),
            "pct": safe_round(sum(sub_pcts) / len(sub_pcts), 2) if sub_pcts else None,
        })

    l2_list = []
    for l2_name, items in by_l2.items():
        bm = board_map.get(l2_name) or {}
        l2_list.append({
            "name": l2_name,
            "level": "L2",
            "l1": items[0].get("l1") if items else "",
            "stock_count": len(items),
            "pct": bm.get("pct"),
            "amount_yi": bm.get("amount_yi"),
            "net_inflow_yi": bm.get("net_inflow_yi"),
        })
    l2_list.sort(key=lambda x: (x["pct"] is not None, x["pct"] if x["pct"] is not None else -999.0), reverse=True)
    return {"l1": l1_list, "l2": l2_list}
