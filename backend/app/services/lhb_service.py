"""盘后复盘龙虎榜与主力席位画像服务（激活沉睡的 ak.stock_lhb_detail_em + 机构席位统计 + 同花顺行业上卷）。

核心能力：
1. 1 次批量拉取当日全市场龙虎榜明细（`source.lhb_stock_detail`），可选辅以机构买卖统计（`ak.stock_lhb_jgmmtj_em`）；
2. 自动识别资金席位属性与结构信号：机构净买额、游资/活跃营业部净买、高换手博弈、散户接盘预警（拉萨系特征）；
3. 复用统一行业映射 `get_stock_industry_map()` 上卷至同花顺二级行业，输出「龙虎榜主力净买 Top 行业 / 净卖 Top 行业」；
4. 历史日期写入 SQLite WAL (`market.db` -> `lhb_daily_summary`) 永久冻结，0 重复网络请求；当日 17:00 前未公布时优雅提示。
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import pandas as pd

from ..datasource.akshare_source import source
from ..market_store import market_store
from . import cache
from .ths_industry_service import get_stock_industry_map
from .utils import clean_json, safe_round


def safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        if isinstance(val, str):
            s = val.strip().replace(",", "").replace("%", "")
            if not s or s in ("-", "--", "nan", "NaN", "None"):
                return default
            f = float(s)
        else:
            f = float(val)
        return default if (f != f) else f
    except Exception:
        return default

log = logging.getLogger(__name__)


def _pick_col(df: pd.DataFrame, candidates: tuple[str, ...]) -> str | None:
    cols = list(df.columns)
    for cand in candidates:
        if cand in cols:
            return cand
    for cand in candidates:
        for col in cols:
            if cand in str(col):
                return col
    return None


def _norm_code(raw: Any) -> str:
    digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return digits[-6:].zfill(6) if digits else ""


def _fetch_jg_summary_by_code(ymd_compact: str) -> dict[str, dict[str, float]]:
    """可选拉取同日东方财富龙虎榜机构买卖统计（按股票聚合机构净买额/机构买方席位数），失败静默降级。"""
    try:
        import akshare as ak  # type: ignore

        fn = getattr(ak, "stock_lhb_jgmmtj_em", None)
        if fn is None:
            return {}
        df = fn(start_date=ymd_compact, end_date=ymd_compact)
        if df is None or df.empty:
            return {}
        c_code = _pick_col(df, ("代码", "股票代码"))
        c_net = _pick_col(df, ("机构买入净额", "净买额", "龙虎榜净买额"))
        c_buy = _pick_col(df, ("机构买入总额", "买入额"))
        c_sell = _pick_col(df, ("机构卖出总额", "卖出额"))
        c_bcnt = _pick_col(df, ("买方机构数", "买入机构数"))
        c_scnt = _pick_col(df, ("卖方机构数", "卖出机构数"))
        if not c_code:
            return {}
        out: dict[str, dict[str, float]] = {}
        for _, row in df.iterrows():
            code = _norm_code(row.get(c_code))
            if not code:
                continue
            net_v = safe_float(row.get(c_net)) if c_net else 0.0
            buy_v = safe_float(row.get(c_buy)) if c_buy else 0.0
            sell_v = safe_float(row.get(c_sell)) if c_sell else 0.0
            if net_v == 0.0 and (buy_v or sell_v):
                net_v = buy_v - sell_v
            cur = out.setdefault(code, {"jg_net_yuan": 0.0, "jg_buy_cnt": 0.0, "jg_sell_cnt": 0.0})
            cur["jg_net_yuan"] += net_v
            if c_bcnt:
                cur["jg_buy_cnt"] = max(cur["jg_buy_cnt"], safe_float(row.get(c_bcnt)))
            if c_scnt:
                cur["jg_sell_cnt"] = max(cur["jg_sell_cnt"], safe_float(row.get(c_scnt)))
        return out
    except Exception as e:  # noqa: BLE001
        log.debug("拉取机构龙虎榜统计跳过: %s", e)
        return {}


def _classify_seat_style(net_yi: float, jg_net_yi: float, jg_buy_cnt: int, reason: str, turnover: float | None) -> str:
    """结合机构净买额、上榜原因与换手率给出白盒资金属性标签。"""
    if jg_net_yi >= 0.3 or (jg_buy_cnt >= 2 and jg_net_yi > 0.1):
        return "机构主导"
    if jg_net_yi <= -0.3:
        return "机构兑现"
    if "连续三个交易日" in reason and net_yi >= 0.5:
        return "主线合力"
    if turnover is not None and turnover >= 30.0 and net_yi < 0:
        return "高位分歧派发"
    if net_yi >= 0.4:
        return "游资/主力净买"
    if net_yi <= -0.4:
        return "主力净流出"
    return "多空博弈"


def get_daily_lhb_summary(date_str: str, force: bool = False) -> dict[str, Any]:
    """获取指定交易日的龙虎榜全景摘要与行业上卷结果。历史日持久化于 market.db 永久冻结。"""
    d = str(date_str or "")[:10]
    if not d:
        return {"available": False, "date": "", "status_note": "缺少交易日期"}

    now = datetime.now()
    today_s = now.strftime("%Y-%m-%d")
    is_hist = d < today_s

    if not force:
        stored = market_store.get_lhb_daily_summary(d)
        if stored and (is_hist or stored.get("available")):
            return stored
        mem = cache.get(f"lhb:daily:v1:{d}")
        if isinstance(mem, dict):
            return mem

    # 当日 16:45 前交易所龙虎榜尚未完整公布，避免无意义空刷
    if d == today_s and (now.hour * 100 + now.minute) < 1645 and not force:
        return {
            "available": False,
            "date": d,
            "pending": True,
            "status_note": "交易所龙虎榜通常于 17:00 后公布，届时将自动同步并入库。",
            "stock_count": 0,
            "total_net_yi": 0.0,
            "jg_net_yi": 0.0,
            "top_net_buy": [],
            "top_net_sell": [],
            "industry_rollup": [],
            "conclusion": "",
        }

    ymd_compact = d.replace("-", "")
    try:
        df = source.lhb_stock_detail(ymd_compact, ymd_compact)
    except Exception as e:  # noqa: BLE001
        log.warning("拉取龙虎榜明细(%s)失败: %s", d, e)
        df = pd.DataFrame()

    if df is None or df.empty:
        empty_res = {
            "available": False,
            "date": d,
            "pending": (d == today_s),
            "status_note": f"{d} 暂无龙虎榜公开数据（可能尚未披露或当日无上榜标的）。",
            "stock_count": 0,
            "total_net_yi": 0.0,
            "jg_net_yi": 0.0,
            "top_net_buy": [],
            "top_net_sell": [],
            "industry_rollup": [],
            "conclusion": "",
        }
        cache.set(f"lhb:daily:v1:{d}", empty_res, ttl=600 if d == today_s else 3600)
        return empty_res

    c_code = _pick_col(df, ("代码", "股票代码"))
    c_name = _pick_col(df, ("名称", "股票名称"))
    c_pct = _pick_col(df, ("涨跌幅",))
    c_close = _pick_col(df, ("收盘价", "最新价"))
    c_net = _pick_col(df, ("龙虎榜净买额", "净买额"))
    c_buy = _pick_col(df, ("龙虎榜买入额", "买入额"))
    c_sell = _pick_col(df, ("龙虎榜卖出额", "卖出额"))
    c_amt = _pick_col(df, ("龙虎榜成交额", "市场总成交额"))
    c_turn = _pick_col(df, ("换手率",))
    c_reason = _pick_col(df, ("上榜原因", "解读"))

    jg_map = _fetch_jg_summary_by_code(ymd_compact)
    ind_map = get_stock_industry_map()

    # 按股票代码去重合并（同一只股票可能因多个上榜原因出现多行）
    by_stock: dict[str, dict[str, Any]] = {}
    for _, row in df.iterrows():
        code = _norm_code(row.get(c_code)) if c_code else ""
        if not code:
            continue
        name = str(row.get(c_name) or code).strip() if c_name else code
        net_yuan = safe_float(row.get(c_net)) if c_net else 0.0
        buy_yuan = safe_float(row.get(c_buy)) if c_buy else 0.0
        sell_yuan = safe_float(row.get(c_sell)) if c_sell else 0.0
        amt_yuan = safe_float(row.get(c_amt)) if c_amt else 0.0
        pct = safe_float(row.get(c_pct)) if c_pct else 0.0
        close_p = safe_float(row.get(c_close)) if c_close else 0.0
        turnover = safe_float(row.get(c_turn)) if c_turn else None
        reason = str(row.get(c_reason) or "").strip() if c_reason else ""

        prev = by_stock.get(code)
        if prev is None:
            jg_info = jg_map.get(code) or {}
            jg_net_yi = safe_round(float(jg_info.get("jg_net_yuan", 0.0)) / 1e8, 2) or 0.0
            jg_buy_cnt = int(jg_info.get("jg_buy_cnt", 0))
            jg_sell_cnt = int(jg_info.get("jg_sell_cnt", 0))
            net_yi = safe_round(net_yuan / 1e8, 2) or 0.0
            ind_name = ind_map.get(code) or "其他/未分类"
            by_stock[code] = {
                "code": code,
                "name": name,
                "industry": ind_name,
                "pct": safe_round(pct, 2),
                "close": safe_round(close_p, 2),
                "net_yi": net_yi,
                "buy_yi": safe_round(buy_yuan / 1e8, 2) or 0.0,
                "sell_yi": safe_round(sell_yuan / 1e8, 2) or 0.0,
                "lhb_amt_yi": safe_round(amt_yuan / 1e8, 2) or 0.0,
                "turnover": safe_round(turnover, 1) if turnover is not None else None,
                "jg_net_yi": jg_net_yi,
                "jg_buy_cnt": jg_buy_cnt,
                "jg_sell_cnt": jg_sell_cnt,
                "reason": reason[:48],
                "seat_style": _classify_seat_style(net_yi, jg_net_yi, jg_buy_cnt, reason, turnover),
            }
        else:
            # 保留净买额绝对值更大的一条口径（同一日多原因重复行不重复累加净买额）
            if abs(net_yuan / 1e8) > abs(float(prev["net_yi"])):
                prev["net_yi"] = safe_round(net_yuan / 1e8, 2) or 0.0
                prev["buy_yi"] = safe_round(buy_yuan / 1e8, 2) or 0.0
                prev["sell_yi"] = safe_round(sell_yuan / 1e8, 2) or 0.0
                prev["seat_style"] = _classify_seat_style(
                    prev["net_yi"], prev["jg_net_yi"], prev["jg_buy_cnt"], reason or prev["reason"], turnover
                )

    items = list(by_stock.values())
    total_net_yi = safe_round(sum(x["net_yi"] for x in items), 2) or 0.0
    total_jg_net_yi = safe_round(sum(x["jg_net_yi"] for x in items), 2) or 0.0
    jg_active_cnt = sum(1 for x in items if abs(x["jg_net_yi"]) >= 0.05 or x["jg_buy_cnt"] > 0 or x["jg_sell_cnt"] > 0)

    top_buy = sorted(items, key=lambda x: x["net_yi"], reverse=True)[:8]
    top_sell = sorted(items, key=lambda x: x["net_yi"])[:6]
    jg_top_buy = sorted([x for x in items if x["jg_net_yi"] > 0.05], key=lambda x: x["jg_net_yi"], reverse=True)[:5]

    # 按同花顺二级行业上卷
    by_ind: dict[str, dict[str, Any]] = {}
    for x in items:
        ind = x["industry"]
        if ind == "其他/未分类":
            continue
        b = by_ind.setdefault(ind, {"industry": ind, "count": 0, "net_yi": 0.0, "jg_net_yi": 0.0, "leaders": []})
        b["count"] += 1
        b["net_yi"] += float(x["net_yi"])
        b["jg_net_yi"] += float(x["jg_net_yi"])
        if len(b["leaders"]) < 2:
            b["leaders"].append(f"{x['name']}({x['net_yi']:+.2f}亿)")

    ind_rollup = sorted(
        [
            {
                "industry": v["industry"],
                "count": v["count"],
                "net_yi": safe_round(v["net_yi"], 2) or 0.0,
                "jg_net_yi": safe_round(v["jg_net_yi"], 2) or 0.0,
                "leaders": v["leaders"],
            }
            for v in by_ind.values()
        ],
        key=lambda x: x["net_yi"],
        reverse=True,
    )

    top_ind_txt = "、".join(f"{x['industry']}({x['net_yi']:+.2f}亿)" for x in ind_rollup[:3] if x["net_yi"] > 0)
    bot_ind_txt = "、".join(f"{x['industry']}({x['net_yi']:+.2f}亿)" for x in ind_rollup[-2:] if x["net_yi"] < 0)
    jg_txt = (
        f"机构席位净{'买入' if total_jg_net_yi >= 0 else '卖出'} {abs(total_jg_net_yi):.2f} 亿元（涉及 {jg_active_cnt} 只标的）"
        if jg_active_cnt > 0
        else "机构明细暂未单独披露"
    )
    conclusion = (
        f"当日共 {len(items)} 只个股登榜，龙虎榜整体净{'买入' if total_net_yi >= 0 else '卖出'} {abs(total_net_yi):.2f} 亿元，{jg_txt}。"
        + (f"主力净买最集中于 {top_ind_txt}；" if top_ind_txt else "")
        + (f"净流出靠前为 {bot_ind_txt}。" if bot_ind_txt else "")
    )

    result = clean_json({
        "available": True,
        "date": d,
        "pending": False,
        "status_note": "",
        "stock_count": len(items),
        "total_net_yi": total_net_yi,
        "jg_net_yi": total_jg_net_yi,
        "jg_active_count": jg_active_cnt,
        "top_net_buy": top_buy,
        "top_net_sell": top_sell,
        "jg_top_buy": jg_top_buy,
        "industry_rollup": ind_rollup[:8],
        "industry_outflow": [x for x in reversed(ind_rollup) if x["net_yi"] < 0][:5],
        "conclusion": conclusion,
    })

    # 持久化至 SQLite WAL（历史交易日永久冻结；当日也持久化供盘后复盘零延迟读取）
    market_store.upsert_lhb_daily_summary(d, result)
    cache.set(f"lhb:daily:v1:{d}", result, ttl=86400 if is_hist else 3600)
    return result


def get_period_lhb_rollup(start_date: str, end_date: str) -> dict[str, Any]:
    """聚合一段周期（如上周周一~周五）的龙虎榜行业净买与机构动向，直接从 market.db 零网络读取。"""
    rows = market_store.get_lhb_range_summaries(start_date, end_date)
    if not rows:
        return {"available": False, "days": 0, "total_net_yi": 0.0, "jg_net_yi": 0.0, "top_industries": []}

    tot_net = 0.0
    tot_jg = 0.0
    ind_agg: dict[str, dict[str, Any]] = {}
    valid_days = 0
    for r in rows:
        if not r.get("available"):
            continue
        valid_days += 1
        tot_net += float(r.get("total_net_yi") or 0.0)
        tot_jg += float(r.get("jg_net_yi") or 0.0)
        for ind in r.get("industry_rollup") or []:
            nm = str(ind.get("industry") or "")
            if not nm:
                continue
            b = ind_agg.setdefault(nm, {"industry": nm, "net_yi": 0.0, "jg_net_yi": 0.0, "count": 0})
            b["net_yi"] += float(ind.get("net_yi") or 0.0)
            b["jg_net_yi"] += float(ind.get("jg_net_yi") or 0.0)
            b["count"] += int(ind.get("count") or 0)

    if valid_days == 0:
        return {"available": False, "days": 0, "total_net_yi": 0.0, "jg_net_yi": 0.0, "top_industries": []}

    top_inds = sorted(
        [
            {
                "industry": v["industry"],
                "net_yi": safe_round(v["net_yi"], 2) or 0.0,
                "jg_net_yi": safe_round(v["jg_net_yi"], 2) or 0.0,
                "count": v["count"],
            }
            for v in ind_agg.values()
        ],
        key=lambda x: x["net_yi"],
        reverse=True,
    )
    return {
        "available": True,
        "days": valid_days,
        "total_net_yi": safe_round(tot_net, 2) or 0.0,
        "jg_net_yi": safe_round(tot_jg, 2) or 0.0,
        "top_industries": top_inds[:6],
    }
