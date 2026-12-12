"""同花顺行业成分股本地映射与行情聚合服务（读取 data/ths_industry_stocks.csv）。"""
from __future__ import annotations

import concurrent.futures
import csv
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import akshare as ak
import pandas as pd

from ..datasource.akshare_source import source, tracked_call
from . import cache
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

_DATA_CSV = Path(__file__).resolve().parents[3] / "data" / "ths_industry_stocks.csv"
_CACHE_STATE: dict[str, Any] = {"mtime": None, "by_l2": {}, "by_l3": {}, "by_code": {}, "total": 0}


def _load_ths_mapping() -> dict[str, Any]:
    if not _DATA_CSV.exists():
        return {"by_l2": {}, "by_l3": {}, "by_code": {}, "total": 0}

    mtime = os.path.getmtime(_DATA_CSV)
    if _CACHE_STATE["mtime"] == mtime and _CACHE_STATE["by_l2"]:
        return _CACHE_STATE

    by_l2: dict[str, list[dict[str, str]]] = {}
    by_l3: dict[str, list[dict[str, str]]] = {}
    by_code: dict[str, str] = {}
    total = 0

    with _DATA_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            raw_code = str(row.get("代码") or "").strip()
            code = raw_code.split(".")[0].zfill(6) if raw_code else ""
            name = str(row.get("名称") or "").strip()
            ind_full = str(row.get("所属同花顺行业") or "").strip()
            if not code or not name or not ind_full:
                continue
            parts = [p.strip() for p in ind_full.split("-") if p.strip()]
            l1 = parts[0] if len(parts) >= 1 else ""
            l2 = parts[1] if len(parts) >= 2 else l1
            l3 = parts[2] if len(parts) >= 3 else l2
            item = {
                "code": code,
                "raw_code": raw_code,
                "name": name,
                "l1": l1,
                "l2": l2,
                "l3": l3,
                "industry_full": ind_full,
            }
            by_l2.setdefault(l2, []).append(item)
            if l3:
                by_l3.setdefault(l3, []).append(item)
            if l2:
                by_code[code] = l2
            total += 1

    _CACHE_STATE["mtime"] = mtime
    _CACHE_STATE["by_l2"] = by_l2
    _CACHE_STATE["by_l3"] = by_l3
    _CACHE_STATE["by_code"] = by_code
    _CACHE_STATE["total"] = total
    return _CACHE_STATE


def get_stock_industry_map() -> dict[str, str]:
    """返回 {6位股票代码: 完整同花顺二级行业名}，避免东财涨停池4字截断。"""
    return _load_ths_mapping().get("by_code", {})


def get_ths_industry_stocks(industry_name: str, limit: int = 30) -> dict[str, Any]:
    nm = str(industry_name or "").strip()
    if not _DATA_CSV.exists():
        return clean_json({
            "industry": nm,
            "source": "同花顺本地成分股(ths_industry_stocks.csv)",
            "items": [],
            "error": "未找到本地同花顺行业成分股映射文件 data/ths_industry_stocks.csv",
        })

    mapping = _load_ths_mapping()
    members = mapping["by_l2"].get(nm) or mapping["by_l3"].get(nm) or []
    if not members:
        return clean_json({
            "industry": nm,
            "source": "同花顺本地成分股(ths_industry_stocks.csv)",
            "items": [],
            "error": f"在同花顺行业映射表中未找到「{nm}」成分股",
        })

    sub_map = {m["code"]: m for m in members}
    codes = list(sub_map.keys())
    cache_key = f"ths_ind_stocks:{nm}:{len(codes)}"

    def _fetch_quotes() -> list[dict[str, Any]]:
        df = source.spot_quotes(codes)
        items: list[dict[str, Any]] = []
        if df is not None and not df.empty:
            for r in df.to_dict("records"):
                code = str(r.get("code") or "").zfill(6)
                meta = sub_map.get(code, {})
                amt = r.get("amount")
                items.append({
                    "code": code,
                    "name": str(r.get("name") or meta.get("name") or code),
                    "price": safe_round(r.get("price"), 2),
                    "pct": safe_round(r.get("pct"), 2),
                    "amount_yi": safe_round(float(amt) / 1e8, 2) if amt is not None else None,
                    "turnover": safe_round(r.get("turnover"), 2),
                    "sub_industry": meta.get("l3") or "",
                })
        items.sort(
            key=lambda x: (
                x["pct"] if x["pct"] is not None else -999.0,
                x["amount_yi"] if x["amount_yi"] is not None else -1.0,
            ),
            reverse=True,
        )
        return items

    all_items = cache.cached(cache_key, ttl=90, fn=_fetch_quotes)
    return clean_json({
        "industry": nm,
        "source": "同花顺本地成分股(ths_industry_stocks.csv)",
        "total_count": len(members),
        "items": all_items[:limit],
        "error": None,
    })


def _classify_persistence_label(days: list[dict[str, Any]]) -> dict[str, str]:
    """根据近 5 日同花顺行业涨跌幅序列给出客观持续性状态标签（防电风扇一日游）。"""
    if not days:
        return {"tag": "--", "color": "default"}
    pcts = [float(d.get("pct") or 0.0) for d in days]
    today_p = pcts[-1]
    prev_pcts = pcts[:-1]

    # 计算末尾连阳天数
    up_streak = 0
    for p in reversed(pcts):
        if p > 0.05:
            up_streak += 1
        else:
            break

    cum_5d = round(sum(pcts), 2)
    if up_streak >= 3:
        return {"tag": f"🔥 {up_streak}连阳主升({cum_5d:+.1f}%)", "color": "red"}
    if today_p > 0.3 and len(prev_pcts) >= 2 and prev_pcts[-1] < -0.15 and sum(1 for x in prev_pcts[-3:] if x > 0.2) >= 1:
        return {"tag": f"🔄 分歧后回流({cum_5d:+.1f}%)", "color": "volcano"}
    if today_p > 0.5 and prev_pcts and all(x <= 0.1 for x in prev_pcts[-3:]):
        return {"tag": "⚡ 超跌首日反抽", "color": "gold"}
    if up_streak == 2:
        return {"tag": f"📈 2连阳延续({cum_5d:+.1f}%)", "color": "orange"}
    if today_p < -0.3 and len(prev_pcts) >= 1 and prev_pcts[-1] > 0.8:
        return {"tag": "💧 冲高次日兑现", "color": "green"}
    return {"tag": f"〰️ 5日累计 {cum_5d:+.1f}%", "color": "blue" if cum_5d >= 0 else "default"}


def _fetch_single_ths_board_5d(board_name: str, end_date_str: str) -> list[dict[str, Any]]:
    """拉取单个同花顺一级/二级行业指数近 5 个交易日逐日涨跌幅（严格同花顺同源口径）。"""
    cache_key = f"ths_ind_5d:{board_name}:{end_date_str}"

    def _load() -> list[dict[str, Any]]:
        end_dt = datetime.strptime(end_date_str[:10], "%Y-%m-%d")
        start_s = (end_dt - timedelta(days=22)).strftime("%Y%m%d")
        end_s = end_dt.strftime("%Y%m%d")
        df = tracked_call(
            "行业日线指数(同花顺)",
            lambda: ak.stock_board_industry_index_ths(symbol=board_name, start_date=start_s, end_date=end_s),
            retries=0,
        )
        if df is None or df.empty:
            return []
        c_dt = next((c for c in df.columns if "日期" in str(c)), "日期")
        c_close = next((c for c in df.columns if "收盘" in str(c)), "收盘价")
        c_amt = next((c for c in df.columns if "成交额" in str(c)), None)
        work = pd.DataFrame({
            "date": pd.to_datetime(df[c_dt]).dt.strftime("%Y-%m-%d"),
            "close": pd.to_numeric(df[c_close], errors="coerce"),
            "amount_yi": (pd.to_numeric(df[c_amt], errors="coerce") / 1e8) if c_amt else None,
        }).dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)
        work["pct"] = work["close"].pct_change() * 100.0
        tail5 = work.tail(5)
        out: list[dict[str, Any]] = []
        for _, r in tail5.iterrows():
            pv = safe_round(r.get("pct"), 2)
            if pv is None:
                continue
            out.append({
                "date": str(r["date"])[5:],
                "full_date": str(r["date"]),
                "pct": pv,
                "amount_yi": safe_round(r.get("amount_yi"), 1),
            })
        return out

    try:
        # 历史 5 日收盘序列当日不变（今日格由实时 pct 动态补齐），TTL 拉长至 12 小时大幅降调用
        return cache.cached(cache_key, ttl=43200, fn=_load) or []
    except Exception as e:
        log.debug("同花顺行业 %s 近5日序列获取跳过: %s", board_name, e)
        return []


def enrich_industries_with_5d_persistence(
    boards: list[dict[str, Any]],
    ref_date: str,
    max_boards: int = 8,
    budget_sec: float = 3.0,
) -> list[dict[str, Any]]:
    """为领涨行业列表挂载近 5 日同花顺行业逐日涨跌热力条与持续性标签。

    性能优化：
    1. 优先零耗时直读 L1/L2 缓存（12h TTL，命中时 <2ms / 0 次网络请求）；
    2. 仅对未命中板块并发拉取，且施加严格全局时间预算（默认 3.0s），超时项留在后台静默回填缓存，绝不卡死刷新接口。
    """
    if not boards:
        return boards
    targets = boards[:max_boards]
    names = [str(b.get("name") or "").strip() for b in targets if b.get("name")]

    series_by_name: dict[str, list[dict[str, Any]]] = {}
    miss_names: list[str] = []
    for nm in names:
        hit = cache.get(f"ths_ind_5d:{nm}:{ref_date}")
        if hit is not None:
            series_by_name[nm] = hit or []
        else:
            miss_names.append(nm)

    if miss_names:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        futs = {pool.submit(_fetch_single_ths_board_5d, nm, ref_date): nm for nm in miss_names}
        done, _pending = concurrent.futures.wait(futs.keys(), timeout=budget_sec)
        for fut in done:
            nm = futs[fut]
            try:
                series_by_name[nm] = fut.result() or []
            except Exception:
                series_by_name[nm] = []
        # 不等待超时任务，允许其后台写入缓存供下次毫秒命中
        pool.shutdown(wait=False, cancel_futures=False)

    enriched: list[dict[str, Any]] = []
    for idx, b in enumerate(boards):
        item = dict(b)
        nm = str(item.get("name") or "").strip()
        if idx < max_boards and nm in series_by_name and series_by_name[nm]:
            days = list(series_by_name[nm])
            # 若当日盘中/收盘最新涨跌幅已出且同花顺日线末尾尚未推进到 ref_date，用最新同源实时涨跌幅补齐今日格
            if days and days[-1]["full_date"] < ref_date and item.get("pct") is not None:
                days = (days + [{
                    "date": ref_date[5:],
                    "full_date": ref_date,
                    "pct": item["pct"],
                    "amount_yi": item.get("amount_yi"),
                }])[-5:]
            elif days and days[-1]["full_date"] == ref_date and item.get("pct") is not None:
                days[-1]["pct"] = item["pct"]
            meta = _classify_persistence_label(days)
            item["days_5d"] = days
            item["persistence_tag"] = meta["tag"]
            item["persistence_color"] = meta["color"]
            item["cum_5d_pct"] = round(sum(float(d.get("pct") or 0.0) for d in days), 2)
        enriched.append(item)
    return enriched
