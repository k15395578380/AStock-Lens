"""简单可靠的本地缓存：有界内存 LRU + 磁盘 pickle 文件（自动清理冲突副本与容量封顶）。"""
from __future__ import annotations

import hashlib
import os
import pickle
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from ..config import DATA_DIR

CACHE_DIR = DATA_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

MAX_MEM_ITEMS = 256
MAX_DISK_FILES = 400
_VALID_PKL_RE = re.compile(r"^[0-9a-f]{32}\.pkl$")

_mem: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_mem_lock = threading.Lock()
_locks: dict[str, threading.Lock] = {}
_glock = threading.Lock()


def _path(key: str) -> Path:
    h = hashlib.md5(key.encode()).hexdigest()
    return CACHE_DIR / f"{h}.pkl"


def get(key: str, allow_stale: bool = False) -> Any:
    now = time.time()
    with _mem_lock:
        if key in _mem:
            exp, val = _mem[key]
            if exp > now or allow_stale:
                _mem.move_to_end(key)
                return val
            if not allow_stale:
                _mem.pop(key, None)
    p = _path(key)
    if p.exists():
        try:
            with p.open("rb") as f:
                exp, val = pickle.load(f)
            if exp > now or allow_stale:
                with _mem_lock:
                    _mem[key] = (exp, val)
                    _mem.move_to_end(key)
                    while len(_mem) > MAX_MEM_ITEMS:
                        _mem.popitem(last=False)
                return val
        except Exception:
            pass
    return None


def set(key: str, val: Any, ttl: float) -> None:  # noqa: A001
    if ttl < 0 or val is None:
        invalidate(key)
        return
    exp = time.time() + ttl
    with _mem_lock:
        _mem[key] = (exp, val)
        _mem.move_to_end(key)
        while len(_mem) > MAX_MEM_ITEMS:
            _mem.popitem(last=False)
    target = _path(key)
    tmp_path = target.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with tmp_path.open("wb") as f:
            pickle.dump((exp, val), f)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)


def invalidate(key: str) -> None:
    with _mem_lock:
        _mem.pop(key, None)
    try:
        _path(key).unlink(missing_ok=True)
    except Exception:
        pass


def cached(key: str, ttl: float, fn: Callable[[], Any], stale_on_error: bool = True) -> Any:
    v = get(key)
    if v is not None:
        return v
    with _glock:
        if len(_locks) > 512:
            # 清理当前未被持有的旧锁，防止长期运行锁字典膨胀
            idle_keys = [k for k, lk in _locks.items() if not lk.locked()]
            for k in idle_keys[:256]:
                _locks.pop(k, None)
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


def cleanup(max_age_days: int = 3, max_files: int = MAX_DISK_FILES) -> int:
    """清理过期缓存、iCloud/Finder 冲突副本（如 `* 2.pkl`）及残留临时文件，并执行 LRU 容量封顶。"""
    n = 0
    now = time.time()

    with _mem_lock:
        if max_age_days <= 0:
            _mem.clear()
        else:
            expired_keys = [k for k, (exp, _) in _mem.items() if exp <= now]
            for k in expired_keys:
                _mem.pop(k, None)

    for tmp in CACHE_DIR.glob("*.tmp"):
        try:
            tmp.unlink(missing_ok=True)
            n += 1
        except Exception:
            pass

    if max_age_days <= 0:
        for p in CACHE_DIR.glob("*.pkl"):
            try:
                p.unlink(missing_ok=True)
                n += 1
            except Exception:
                pass
        return n

    cutoff = now - max_age_days * 86400
    survivors: list[tuple[float, Path]] = []
    for p in CACHE_DIR.glob("*.pkl"):
        try:
            if not _VALID_PKL_RE.match(p.name):
                p.unlink(missing_ok=True)
                n += 1
                continue
            mtime = p.stat().st_mtime
            if mtime < cutoff:
                p.unlink(missing_ok=True)
                n += 1
            else:
                survivors.append((mtime, p))
        except Exception:
            pass

    if max_files > 0 and len(survivors) > max_files:
        survivors.sort(key=lambda item: item[0])
        excess = len(survivors) - max_files
        for _, p in survivors[:excess]:
            try:
                p.unlink(missing_ok=True)
                n += 1
            except Exception:
                pass

    return n
