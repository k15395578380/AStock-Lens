"""A 股交易日历服务：识别交易日、休市日及当前最新有效基准交易日。"""
from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta

from ..datasource.akshare_source import source
from . import cache

_mem_dates_cache: dict[str, object] = {"dates": None, "date_set": None, "expires_at": 0.0}


_local_only = ContextVar("calendar_read_only", default=False)


@contextmanager
def local_only():
    """Never initiate an external calendar refresh on the report read path."""
    token = _local_only.set(True)
    try:
        yield
    finally:
        _local_only.reset(token)


def local_dates():
    if not _mem_dates_cache.get("estimated") and _mem_dates_cache.get("dates"):
        return _mem_dates_cache["dates"]
    return cache.get("calendar:trade_dates", allow_stale=True) or []


def _build_weekday_fallback() -> list[str]:
    today = datetime.now().date()
    fallback: list[str] = []
    cur = today - timedelta(days=730)
    end = today + timedelta(days=366)
    while cur <= end:
        if cur.weekday() < 5:
            fallback.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)
    return fallback


def get_all_trade_dates() -> list[str]:
    now_ts = time.monotonic()
    cached_dates = _mem_dates_cache.get("dates")
    if isinstance(cached_dates, list) and now_ts < float(_mem_dates_cache.get("expires_at") or 0.0):
        return cached_dates

    try:
        dates = cache.cached("calendar:trade_dates", ttl=86400, fn=source.trade_dates)
        if dates:
            ordered = sorted(dates)
            _mem_dates_cache["estimated"] = False
            _mem_dates_cache["dates"] = ordered
            _mem_dates_cache["date_set"] = frozenset(ordered)
            _mem_dates_cache["expires_at"] = now_ts + 3600.0
            return ordered
    except Exception:
        pass

    # 离线/降级兜底：生成近两年至未来一年周一至周五，并缓存 120 秒避免重复触发网络超时风暴
    fallback = _build_weekday_fallback()
    _mem_dates_cache["estimated"] = True
    _mem_dates_cache["dates"] = fallback
    _mem_dates_cache["date_set"] = frozenset(fallback)
    _mem_dates_cache["expires_at"] = now_ts + 120.0
    return fallback


def is_trade_date(date_str: str) -> bool:
    if _local_only.get():
        from bisect import bisect_left
        dates = local_dates()
        if dates and dates[0] <= date_str <= dates[-1]:
            return dates[bisect_left(dates, date_str)] == date_str
        return datetime.fromisoformat(date_str).weekday() < 5
    get_all_trade_dates()
    dset = _mem_dates_cache.get("date_set")
    if isinstance(dset, frozenset):
        return date_str in dset
    return date_str in set(get_all_trade_dates())


def latest_trade_date(now: datetime | None = None, require_closed: bool = False) -> str:
    """返回当前应当展示的数据基准交易日。
    - 若今天是交易日且已到 09:25 之后（require_closed=False），返回今天；
    - 若 require_closed=True 且今天尚未到 15:05，返回上一个交易日；
    - 周末、节假日或盘前清早，自动回退至最近一个已收盘交易日。
    """
    now = now or datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    dates = get_all_trade_dates()
    past_or_today = [d for d in dates if d <= today_str]
    if not past_or_today:
        return today_str
    last = past_or_today[-1]
    if last == today_str:
        hm = now.hour * 100 + now.minute
        if require_closed and hm < 1505:
            return past_or_today[-2] if len(past_or_today) >= 2 else last
        if not require_closed and hm < 925:
            return past_or_today[-2] if len(past_or_today) >= 2 else last
    return last


def prev_trade_date(date_str: str, offset: int = 1) -> str:
    dates = get_all_trade_dates()
    prior = [d for d in dates if d < date_str]
    if not prior:
        return date_str
    idx = max(0, len(prior) - offset)
    return prior[idx]


def recent_trade_dates(n: int = 30) -> list[str]:
    ref = latest_trade_date()
    dates = [d for d in get_all_trade_dates() if d <= ref]
    return list(reversed(dates[-n:]))


def market_phase_label(now: datetime | None = None) -> dict[str, str | bool]:
    now = now or datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    is_td = is_trade_date(today_str)
    ref_date = latest_trade_date(now)
    hm = now.hour * 100 + now.minute
    if not is_td:
        status = "休市（周末/节假日）"
        is_open = False
    elif hm < 915:
        status = "交易日盘前"
        is_open = False
    elif 915 <= hm < 930:
        status = "集合竞价"
        is_open = True
    elif 930 <= hm <= 1130 or 1300 <= hm <= 1500:
        status = "盘中交易"
        is_open = True
    elif 1130 < hm < 1300:
        status = "午间休市"
        is_open = False
    else:
        status = "已收盘"
        is_open = False
    return {
        "today": today_str,
        "is_trade_day": is_td,
        "is_market_open": is_open,
        "status_label": status,
        "benchmark_date": ref_date,
    }
