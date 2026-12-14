"""Optional bounded process counters. Never store hosts, prompts, headers or bodies."""
import os
import threading
import time
from collections import deque
from datetime import datetime
from functools import wraps
from math import ceil

import httpx

ENABLED = os.getenv("ASTOCK_RESEARCH_METRICS") == "1"
_started = datetime.now().isoformat(timespec="seconds")
_lock = threading.Lock()
_days = {}
_active = 0


def _today():
    key = datetime.now().date().isoformat()
    if key not in _days:
        if len(_days) >= 14:
            del _days[next(iter(_days))]
        _days[key] = {"http": dict(sends=0, failed=0, redirects=0, downloaded_bytes=0,
                                   incomplete=0, peak=0), "reports": {}}
    return _days[key]


class MeteredClient(httpx.Client):
    def send(self, request, **kwargs):
        global _active
        with _lock:
            stats = _today()["http"]
            _active += 1
            stats["peak"] = max(stats["peak"], _active)
            stats["sends"] += 1
        response = None
        try:
            response = super().send(request, **kwargs)
            return response
        finally:
            with _lock:
                _active -= 1
                if response is None or response.is_error:
                    stats["failed"] += 1
                if response is None or not response.is_closed:
                    stats["incomplete"] += 1
                if response is not None:
                    stats["redirects"] += len(response.history)
                    stats["downloaded_bytes"] += sum(r.num_bytes_downloaded for r in
                                                     [*response.history, response] if r.is_closed)


def _record(kind, mode, status, start):
    if kind not in ("weekly", "monthly", "annual"):
        kind = "other"
    with _lock:
        key = f"{kind}/{mode}/{status}"
        group = _today()["reports"].setdefault(key, [0, deque(maxlen=128)])
        group[0] += 1
        group[1].append(round((time.perf_counter() - start) * 1000, 2))


def timed(fn):
    if not ENABLED:
        return fn

    @wraps(fn)
    def sync(granularity="weekly", *args, **kwargs):
        start, status = time.perf_counter(), "failed"
        try:
            result = fn(granularity, *args, **kwargs)
            status = "cached" if result.get("cached") else "generated"
            return result
        finally:
            _record(granularity, "sync", status, start)
    return sync


def timed_stream(fn):
    if not ENABLED:
        return fn

    @wraps(fn)
    def stream(granularity="weekly", *args, **kwargs):
        start, status = time.perf_counter(), "interrupted"
        try:
            for event in fn(granularity, *args, **kwargs):
                if event.startswith("event: result"):
                    status = "cached" if '"cached": true' in event.partition('"granularity"')[0] else "generated"
                elif event.startswith("event: error"):
                    status = "failed"
                if status != "interrupted":
                    _record(granularity, "stream", status, start)
                yield event
        finally:
            if status == "interrupted":
                _record(granularity, "stream", status, start)
    return stream


def snapshot():
    with _lock:
        return {"enabled": ENABLED, "since": _started, "scope": "http_pool.send only",
                "increment_budget": None, "days": {
                    day: {"http": bucket["http"].copy(), "reports": {
                        key: {"count": count, "samples": len(times),
                              "p95_ms": sorted(times)[ceil(.95 * len(times)) - 1]}
                        for key, (count, times) in bucket["reports"].items()}}
                    for day, bucket in _days.items()}}
