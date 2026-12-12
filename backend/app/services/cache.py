"""高性能两级本地缓存（Phase 1 升级版）：
- L1：有界内存 LRU（OrderedDict，毫秒级命中）
- L2：单一 SQLite WAL + zlib 压缩缓存库（`data/cache/cache.db`），彻底消灭 400+ 散落 `.pkl` 文件与 APFS 频繁重命名风暴，支持按前缀批量失效。
"""
from __future__ import annotations

import atexit
import logging
import pickle
import sqlite3
import threading
import time
import zlib
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from ..config import DATA_DIR

log = logging.getLogger(__name__)

CACHE_DIR = DATA_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DB_PATH = CACHE_DIR / "cache.db"

MAX_MEM_ITEMS = 256
MAX_DISK_ROWS = 400

_mem: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_mem_lock = threading.Lock()
_locks: dict[str, threading.Lock] = {}
_glock = threading.Lock()

_db_write_lock = threading.Lock()
_db_con: sqlite3.Connection | None = None
_local = threading.local()
_read_conns: list[sqlite3.Connection] = []
_read_conns_lock = threading.Lock()


def _open_cache_conn() -> sqlite3.Connection:
    con = sqlite3.connect(str(CACHE_DB_PATH), timeout=15.0, check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute("PRAGMA synchronous=NORMAL;")
    con.execute("PRAGMA busy_timeout=15000;")
    con.execute("PRAGMA temp_store=MEMORY;")
    con.execute("PRAGMA cache_size=-16000;")
    return con


def _ensure_db() -> sqlite3.Connection:
    global _db_con
    with _db_write_lock:
        if _db_con is None:
            _db_con = _open_cache_conn()
            _db_con.execute("""
                CREATE TABLE IF NOT EXISTS cache_entries (
                    key TEXT PRIMARY KEY,
                    exp REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    payload BLOB NOT NULL
                ) WITHOUT ROWID;
            """)
            _db_con.execute("CREATE INDEX IF NOT EXISTS idx_cache_exp ON cache_entries(exp);")
            _db_con.execute("CREATE INDEX IF NOT EXISTS idx_cache_updated ON cache_entries(updated_at);")
            _db_con.commit()
        return _db_con


def _get_read_conn() -> sqlite3.Connection:
    _ensure_db()
    con = getattr(_local, "con", None)
    if con is None:
        con = _open_cache_conn()
        _local.con = con
        with _read_conns_lock:
            _read_conns.append(con)
    return con


def _close_all() -> None:
    global _db_con
    with _db_write_lock:
        if _db_con is not None:
            try:
                _db_con.close()
            except Exception:
                pass
            _db_con = None
    with _read_conns_lock:
        for c in _read_conns:
            try:
                c.close()
            except Exception:
                pass
        _read_conns.clear()


atexit.register(_close_all)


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

    try:
        con = _get_read_conn()
        row = con.execute("SELECT exp, payload FROM cache_entries WHERE key = ?", (key,)).fetchone()
        if row is not None:
            exp, blob = float(row[0]), row[1]
            if exp > now or allow_stale:
                val = pickle.loads(zlib.decompress(blob))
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
    now = time.time()
    exp = now + ttl
    with _mem_lock:
        _mem[key] = (exp, val)
        _mem.move_to_end(key)
        while len(_mem) > MAX_MEM_ITEMS:
            _mem.popitem(last=False)
    try:
        blob = zlib.compress(pickle.dumps(val, protocol=5), level=1)
        con = _ensure_db()
        with _db_write_lock:
            con.execute(
                "INSERT OR REPLACE INTO cache_entries (key, exp, updated_at, payload) VALUES (?, ?, ?, ?)",
                (key, exp, now, sqlite3.Binary(blob)),
            )
            con.commit()
    except Exception as e:
        log.debug("SQLite 缓存写入跳过(%s): %s", key, e)


def invalidate(key: str) -> None:
    with _mem_lock:
        _mem.pop(key, None)
    try:
        con = _ensure_db()
        with _db_write_lock:
            con.execute("DELETE FROM cache_entries WHERE key = ?", (key,))
            con.commit()
    except Exception:
        pass


def invalidate_prefix(prefix: str) -> int:
    """按前缀批量失效内存与 SQLite 缓存。"""
    removed = 0
    with _mem_lock:
        hit_keys = [k for k in _mem if k.startswith(prefix)]
        for k in hit_keys:
            _mem.pop(k, None)
            removed += 1
    try:
        con = _ensure_db()
        with _db_write_lock:
            cur = con.execute("DELETE FROM cache_entries WHERE key LIKE ?", (f"{prefix}%",))
            con.commit()
            removed = max(removed, int(cur.rowcount or 0))
    except Exception:
        pass
    return removed


def cached(key: str, ttl: float, fn: Callable[[], Any], stale_on_error: bool = True) -> Any:
    v = get(key)
    if v is not None:
        return v
    with _glock:
        if len(_locks) > 512:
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


def cleanup(max_age_days: int = 3, max_files: int = MAX_DISK_ROWS) -> int:
    """清理过期 SQLite 缓存条目、历史遗留 `.pkl`/`.tmp` 散文件，并执行 LRU 容量封顶。"""
    n = 0
    now = time.time()

    with _mem_lock:
        if max_age_days <= 0:
            _mem.clear()
        else:
            expired_keys = [k for k, (exp, _) in _mem.items() if exp <= now]
            for k in expired_keys:
                _mem.pop(k, None)

    # 顺手清理旧版遗留的散落 .pkl 与 .tmp 文件（不触碰 cockpit_latest_snapshot.json）
    for pattern in ("*.tmp", "*.pkl"):
        for p in CACHE_DIR.glob(pattern):
            try:
                p.unlink(missing_ok=True)
                n += 1
            except Exception:
                pass

    try:
        con = _ensure_db()
        with _db_write_lock:
            if max_age_days <= 0:
                cur = con.execute("DELETE FROM cache_entries")
                n += int(cur.rowcount or 0)
            else:
                cutoff = now - max_age_days * 86400
                cur = con.execute(
                    "DELETE FROM cache_entries WHERE updated_at < ? OR exp < ?",
                    (cutoff, now - 3600),
                )
                n += int(cur.rowcount or 0)
                if max_files > 0:
                    total = int(con.execute("SELECT COUNT(*) FROM cache_entries").fetchone()[0])
                    if total > max_files:
                        excess = total - max_files
                        cur2 = con.execute(
                            """
                            DELETE FROM cache_entries
                            WHERE key IN (
                                SELECT key FROM cache_entries ORDER BY updated_at ASC LIMIT ?
                            )
                            """,
                            (excess,),
                        )
                        n += int(cur2.rowcount or 0)
            con.commit()
    except Exception as e:
        log.debug("SQLite 缓存清理跳过: %s", e)

    return n
