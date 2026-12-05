"""简单可靠的本地缓存：pickle 文件 + 过期时间；带进程内内存层。"""
from __future__ import annotations

import hashlib
import pickle
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..config import DATA_DIR

CACHE_DIR = DATA_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
_mem: dict[str, tuple[float, Any]] = {}
_locks: dict[str, threading.Lock] = {}
_glock = threading.Lock()


def _path(key: str) -> Path:
    h = hashlib.md5(key.encode()).hexdigest()
    return CACHE_DIR / f"{h}.pkl"


def get(key: str, allow_stale: bool = False) -> Any:
    now = time.time()
    if key in _mem:
        exp, val = _mem[key]
        if exp > now or allow_stale:
            return val
    p = _path(key)
    if p.exists():
        try:
            with p.open("rb") as f:
                exp, val = pickle.load(f)
            if exp > now or allow_stale:
                _mem[key] = (exp, val)
                return val
        except Exception:
            pass
    return None


def set(key: str, val: Any, ttl: float) -> None:  # noqa: A001
    exp = time.time() + ttl
    _mem[key] = (exp, val)
    try:
        with _path(key).open("wb") as f:
            pickle.dump((exp, val), f)
    except Exception:
        pass


def cached(key: str, ttl: float, fn: Callable[[], Any], stale_on_error: bool = True) -> Any:
    v = get(key)
    if v is not None:
        return v
    with _glock:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        v = get(key)
        if v is not None:
            return v
        try:
            v = fn()
        except Exception:
            if stale_on_error:
                old = get(key, allow_stale=True)
                if old is not None:
                    return old
            raise
        if v is not None:
            set(key, v, ttl)
        return v


def cleanup(max_age_days: int = 7) -> int:
    n = 0
    cutoff = time.time() - max_age_days * 86400
    for p in CACHE_DIR.glob("*.pkl"):
        if p.stat().st_mtime < cutoff:
            p.unlink(missing_ok=True)
            n += 1
    return n
