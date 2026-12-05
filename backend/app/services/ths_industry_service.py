"""同花顺行业成分股本地映射与行情聚合服务（读取 data/ths_industry_stocks.csv）。"""
from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Any

from ..datasource.akshare_source import source
from . import cache
from .utils import clean_json, safe_round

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
            for _, r in df.iterrows():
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
