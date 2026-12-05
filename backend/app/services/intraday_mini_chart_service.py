"""通用指数与个股分时迷你图查询子模块。

支持传入：
- 指数代码（如 sh000001 / sz399106 / sh000680 / sz399006 / sh000300 / sh000688）
- 个股 6 位代码（如 600519 / 300750 / 688981）
自动补全市场前缀并调用腾讯 1 分钟分时接口，带短周期内存缓存以支撑前端悬停秒开。
"""
from __future__ import annotations

import logging
from typing import Any

from ..datasource.akshare_source import market_prefix, source
from . import cache
from .market_calendar import market_phase_label
from .utils import clean_json

log = logging.getLogger(__name__)

INDEX_ALIAS_MAP: dict[str, tuple[str, str]] = {
    "sh000001": ("sh000001", "上证综指"),
    "000001": ("sh000001", "上证综指"),
    "sz399106": ("sz399106", "深证综指"),
    "399106": ("sz399106", "深证综指"),
    "sh000680": ("sh000680", "科创综指"),
    "000680": ("sh000680", "科创综指"),
    "sz399006": ("sz399006", "创业板指"),
    "399006": ("sz399006", "创业板指"),
    "sh000300": ("sh000300", "沪深300"),
    "000300": ("sh000300", "沪深300"),
    "sh000688": ("sh000688", "科创50"),
    "000688": ("sh000688", "科创50"),
    "sz399001": ("sz399001", "深证成指"),
    "399001": ("sz399001", "深证成指"),
}


def normalize_symbol(raw: str, is_index: bool = False) -> tuple[str, str | None]:
    s = str(raw or "").strip().lower()
    if s in INDEX_ALIAS_MAP and (is_index or s.startswith(("sh", "sz"))):
        return INDEX_ALIAS_MAP[s]
    if s.startswith(("sh", "sz", "bj")) and len(s) == 8:
        return s, INDEX_ALIAS_MAP.get(s, (s, None))[1]
    digits = "".join(ch for ch in s if ch.isdigit()).zfill(6)
    if is_index and digits in INDEX_ALIAS_MAP:
        return INDEX_ALIAS_MAP[digits]
    return f"{market_prefix(digits)}{digits}", None


def get_mini_intraday_curve(symbol: str, is_index: bool = False) -> dict[str, Any]:
    norm_sym, alias_name = normalize_symbol(symbol, is_index=is_index)
    phase = market_phase_label()
    ttl = 30 if phase.get("is_market_open") else 300

    def _fetch() -> dict[str, Any]:
        res = source.index_intraday_curve(norm_sym) or {}
        pts = res.get("points") or []
        latest_px = pts[-1]["price"] if pts else None
        latest_pct = pts[-1]["pct"] if pts else None
        return {
            "available": len(pts) > 0,
            "symbol": norm_sym,
            "name": alias_name or res.get("name") or norm_sym,
            "date": res.get("date") or phase.get("benchmark_date"),
            "pre_close": res.get("pre_close"),
            "latest_price": latest_px,
            "latest_pct": latest_pct,
            "points": [{"time": p["time"], "price": p["price"], "pct": p["pct"]} for p in pts],
        }

    try:
        data = cache.cached(f"mini_curve:{norm_sym}", ttl=ttl, fn=_fetch)
        return clean_json(data)
    except Exception as e:
        log.debug("获取分时迷你图 %s 失败: %s", norm_sym, e)
        return clean_json({
            "available": False,
            "symbol": norm_sym,
            "name": alias_name or norm_sym,
            "points": [],
            "error": str(e)[:120],
        })
