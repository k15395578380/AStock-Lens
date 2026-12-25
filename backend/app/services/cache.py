"""高性能两级本地缓存（Phase 2 极速瘦身版）：
- L1：有界内存 LRU（OrderedDict，毫秒级命中，上限 128 条）
- L2：单一 SQLite WAL + 自适应 zlib 压缩缓存库（`data/cache/cache.db`，上限 200 条 + 单条 512KB 封顶）
- 自动 GC：每 50 次写入自动清理过期条目并截断 WAL，附带安全的 `prune_app_db_bloat()` 防止 `app.db` 无限膨胀。
"""
from __future__ import annotations

import atexit
import concurrent.futures
import logging
import pickle
import sqlite3
import threading
import time
import zlib
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from ..config import DATA_DIR

log = logging.getLogger(__name__)

CACHE_DIR = DATA_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DB_PATH = CACHE_DIR / "cache.db"

MAX_MEM_ITEMS = 128
MAX_DISK_ROWS = 200
MAX_ENTRY_BYTES = 512 * 1024  # 单条压缩上限 512KB，防止超大表膨胀缓存库
_AUTO_GC_EVERY = 50

_mem: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_swr_written_at: dict[str, float] = {}
_mem_lock = threading.Lock()
_locks: dict[str, threading.Lock] = {}
_glock = threading.Lock()
_stats_lock = threading.Lock()
_hits_mem = 0
_hits_disk = 0
_misses = 0
_hits_swr = 0
_writes_since_gc = 0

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
    con.execute("PRAGMA cache_size=-8000;")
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
    global _hits_mem, _hits_disk, _misses
    now = time.time()
    with _mem_lock:
        if key in _mem:
            exp, val = _mem[key]
            if exp > now or allow_stale:
                _mem.move_to_end(key)
                with _stats_lock:
                    _hits_mem += 1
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
                with _stats_lock:
                    _hits_disk += 1
                return val
    except Exception:
        pass
    with _stats_lock:
        _misses += 1
    return None


def set(key: str, val: Any, ttl: float) -> None:  # noqa: A001
    global _writes_since_gc
    if ttl < 0 or val is None:
        invalidate(key)
        return
    now = time.time()
    exp = now + ttl
    with _mem_lock:
        _mem[key] = (exp, val)
        _mem.move_to_end(key)
        _swr_written_at[key] = now
        while len(_mem) > MAX_MEM_ITEMS:
            _mem.popitem(last=False)
    try:
        raw = pickle.dumps(val, protocol=5)
        comp_level = 6 if len(raw) > 16384 else 1
        blob = zlib.compress(raw, level=comp_level)
        if len(blob) > MAX_ENTRY_BYTES:
            log.debug("SQLite 缓存跳过超大对象(%s, %.1fKB)", key, len(blob) / 1024)
            return
        con = _ensure_db()
        need_gc = False
        with _db_write_lock:
            con.execute(
                "INSERT OR REPLACE INTO cache_entries (key, exp, updated_at, payload) VALUES (?, ?, ?, ?)",
                (key, exp, now, sqlite3.Binary(blob)),
            )
            con.commit()
            _writes_since_gc += 1
            if _writes_since_gc >= _AUTO_GC_EVERY:
                _writes_since_gc = 0
                need_gc = True
        if need_gc:
            cleanup(max_age_days=2, max_files=MAX_DISK_ROWS)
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


def invalidate_keys(keys: list[str]) -> int:
    """单事务批量失效指定键，避免逐条 commit 放大磁盘 IO。"""
    if not keys:
        return 0
    removed = 0
    with _mem_lock:
        for k in keys:
            if _mem.pop(k, None) is not None:
                removed += 1
    try:
        con = _ensure_db()
        placeholders = ",".join("?" for _ in keys)
        with _db_write_lock:
            cur = con.execute(f"DELETE FROM cache_entries WHERE key IN ({placeholders})", tuple(keys))
            con.commit()
            removed = max(removed, int(cur.rowcount or 0))
    except Exception:
        pass
    return removed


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


def cached(
    key: str,
    ttl: float,
    fn: Callable[[], Any],
    stale_on_error: bool = True,
    force_refresh: bool = False,
    valid: Callable[[Any], bool] | None = None,
    allow_stale: bool = False,
) -> Any:
    if not force_refresh:
        v = get(key, allow_stale=allow_stale)
        if v is not None and (valid is None or valid(v)):
            return v
    with _glock:
        if len(_locks) > 256:
            idle_keys = [k for k, lk in _locks.items() if not lk.locked()]
            for k in idle_keys[:128]:
                _locks.pop(k, None)
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        if not force_refresh:
            v = get(key)
            if v is not None and (valid is None or valid(v)):
                return v
        try:
            v = fn()
        except Exception:
            if stale_on_error:
                old = get(key, allow_stale=True)
                if old is not None:
                    return old
            raise
        if v is not None and (valid is None or valid(v)):
            set(key, v, ttl)
        return v


def cached_swr(
    key: str,
    ttl: float,
    stale_ttl: float,
    fn: Callable[[], Any],
    stale_on_error: bool = True,
    force_refresh: bool = False,
    valid: Callable[[Any], bool] | None = None,
) -> Any:
    """SWR 变体：

    - 新鲜（< ttl）：直接返回；
    - 陈旧（< stale_ttl）：返回旧值，同时后台 single-flight 触发一次 fn 刷新（不阻塞读）；
    - 完全过期或无值 / force_refresh：同步等待 fn（带锁去重）。

    陈旧值后台刷新采用模块级 single-flight：同一 key 同时只有一个在途线程，重复调用复用同一 future。
    """
    global _hits_swr
    if not force_refresh:
        v = get(key, allow_stale=True)
        if v is not None and (valid is None or valid(v)):
            with _mem_lock:
                written_at = _swr_written_at.get(key)
            if written_at is not None:
                age = time.time() - written_at
                if age < ttl:
                    return v
                if age < stale_ttl:
                    with _stats_lock:
                        _hits_swr += 1
                    _swr_refresh_singleflight(key, fn, ttl, stale_on_error, valid)
                    return v
    return cached(
        key,
        ttl=ttl,
        fn=fn,
        stale_on_error=stale_on_error,
        force_refresh=force_refresh,
        valid=valid,
    )


_swr_bg = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="swr-bg")
_swr_inflight: dict[str, "concurrent.futures.Future"] = {}
_swr_inflight_lock = threading.Lock()


def _swr_refresh_singleflight(key: str, fn: Callable[[], Any], ttl: float,
                             stale_on_error: bool, valid: Callable[[Any], bool] | None) -> None:
    """后台 single-flight 刷新：同 key 同时只有一个在途，失败静默（下次读会再次触发）。"""
    with _swr_inflight_lock:
        fut = _swr_inflight.get(key)
        if fut is not None:
            return
        fut = _swr_bg.submit(
            lambda: cached(key, ttl=ttl, fn=fn, stale_on_error=stale_on_error, force_refresh=True, valid=valid)
        )
        _swr_inflight[key] = fut

        def _cleanup(_f):
            with _swr_inflight_lock:
                if _swr_inflight.get(key) is _f:
                    _swr_inflight.pop(key, None)
            try:
                _f.result()
            except Exception:
                # 刷新失败：保留旧值（stale 直出已成功返回），下次陈旧读会再触发
                pass

        fut.add_done_callback(_cleanup)


def flush_writes() -> None:
    """测试/进程退出用：等待在途后台 SWR 刷新完成，保证落盘一致。"""
    with _swr_inflight_lock:
        futures = list(_swr_inflight.values())
    for fut in futures:
        try:
            fut.result(timeout=5.0)
        except Exception:
            pass


def stats() -> dict[str, Any]:
    """返回 L1 内存与 L2 SQLite 缓存精确运行指标。"""
    now = time.time()
    with _mem_lock:
        mem_cnt = len(_mem)
    with _stats_lock:
        hm, hd, ms = _hits_mem, _hits_disk, _misses
        hs = _hits_swr
    tot_req = hm + hd + ms
    hit_rate = round((hm + hd) / tot_req * 100.0, 1) if tot_req > 0 else 0.0
    disk_rows = 0
    expired_rows = 0
    payload_kb = 0.0
    try:
        con = _get_read_conn()
        row = con.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(payload)), 0) FROM cache_entries").fetchone()
        disk_rows = int(row[0] or 0)
        payload_kb = round(float(row[1] or 0) / 1024.0, 1)
        expired_rows = int(con.execute("SELECT COUNT(*) FROM cache_entries WHERE exp <= ?", (now,)).fetchone()[0] or 0)
    except Exception:
        pass
    db_kb = round(CACHE_DB_PATH.stat().st_size / 1024.0, 1) if CACHE_DB_PATH.exists() else 0.0
    wal_p = Path(str(CACHE_DB_PATH) + "-wal")
    wal_kb = round(wal_p.stat().st_size / 1024.0, 1) if wal_p.exists() else 0.0
    return {
        "mem_items": mem_cnt,
        "mem_cap": MAX_MEM_ITEMS,
        "disk_rows": disk_rows,
        "disk_cap": MAX_DISK_ROWS,
        "expired_rows": expired_rows,
        "payload_kb": payload_kb,
        "db_kb": db_kb,
        "wal_kb": wal_kb,
        "hits_mem": hm,
        "hits_disk": hd,
        "hits_swr": hs,
        "misses": ms,
        "hit_rate_pct": hit_rate,
    }


def cleanup(max_age_days: int = 2, max_files: int = MAX_DISK_ROWS) -> int:
    """清理过期 SQLite 缓存条目、历史遗留 `.pkl`/`.tmp` 散文件，并执行 LRU 容量封顶与 WAL 截断。"""
    n = 0
    now = time.time()

    with _mem_lock:
        if max_age_days <= 0:
            _mem.clear()
        else:
            expired_keys = [k for k, (exp, _) in _mem.items() if exp <= now]
            for k in expired_keys:
                _mem.pop(k, None)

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
                    "DELETE FROM cache_entries WHERE updated_at < ? OR exp <= ?",
                    (cutoff, now),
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
            try:
                con.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
    except Exception as e:
        log.debug("SQLite 缓存清理跳过: %s", e)

    return n


def prune_app_db_bloat(
    news_keep_rows: int = 2500,
    task_log_keep_rows: int = 500,
    snapshot_keep_days: int = 5,
    vacuum: bool = False,
) -> dict[str, int]:
    """安全瘦身 `data/app.db` 中的临时膨胀表，绝不触碰研报归档、自选、模拟盘、账本与用户配置。

    仅清理：
    1. `kv_cache` 中已过期的推送去重键；
    2. `news_items` 中超出最近 2500 条且无 AI 精读摘要的旧电报；
    3. `task_logs` 中超出最近 500 条的旧运行日志；
    4. `settings` 中超过 5 天的逐日盘中/盘前临时快照键（`intraday_ths_ind_series_v1:*` / `morning_curated_last:*`）。
    """
    app_db = DATA_DIR / "app.db"
    res = {"kv_cache": 0, "news_items": 0, "task_logs": 0, "stale_settings": 0}
    if not app_db.exists():
        return res
    try:
        con = sqlite3.connect(str(app_db), timeout=15.0)
        con.execute("PRAGMA busy_timeout=15000;")
        now_dt = datetime.now()
        now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")

        cur = con.execute("DELETE FROM kv_cache WHERE expires_at IS NOT NULL AND expires_at < ?", (now_str,))
        res["kv_cache"] = int(cur.rowcount or 0)

        news_cols = {r[1] for r in con.execute("PRAGMA table_info(news_items)")}
        if "id" in news_cols:
            if "ai_summary" in news_cols:
                cur = con.execute(
                    """
                    DELETE FROM news_items
                    WHERE id NOT IN (SELECT id FROM news_items ORDER BY id DESC LIMIT ?)
                      AND (ai_summary IS NULL OR ai_summary = '')
                    """,
                    (int(news_keep_rows),),
                )
            else:
                cur = con.execute(
                    "DELETE FROM news_items WHERE id NOT IN (SELECT id FROM news_items ORDER BY id DESC LIMIT ?)",
                    (int(news_keep_rows),),
                )
            res["news_items"] = int(cur.rowcount or 0)

        cur = con.execute(
            "DELETE FROM task_logs WHERE id NOT IN (SELECT id FROM task_logs ORDER BY id DESC LIMIT ?)",
            (int(task_log_keep_rows),),
        )
        res["task_logs"] = int(cur.rowcount or 0)

        snap_cutoff = (now_dt - timedelta(days=snapshot_keep_days)).strftime("%Y-%m-%d")
        stale_keys: list[str] = []
        for (k,) in con.execute(
            "SELECT key FROM settings WHERE key LIKE 'intraday_ths_ind_series_v1:%' OR key LIKE 'morning_curated_last:%'"
        ):
            parts = str(k).split(":", 1)
            if len(parts) == 2 and len(parts[1]) >= 10:
                d_part = parts[1][:10]
                if d_part < snap_cutoff:
                    stale_keys.append(str(k))
        if stale_keys:
            placeholders = ",".join("?" for _ in stale_keys)
            cur = con.execute(f"DELETE FROM settings WHERE key IN ({placeholders})", tuple(stale_keys))
            res["stale_settings"] = int(cur.rowcount or 0)
            try:
                from ..db import invalidate_settings_cache
                for k in stale_keys:
                    invalidate_settings_cache(k)
            except Exception:
                pass

        ts_tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='intraday_timeseries'")}
        if "intraday_timeseries" in ts_tables:
            cur_ts = con.execute(
                "DELETE FROM intraday_timeseries WHERE kind = 'ths_ind_series' AND series_date < ?",
                (snap_cutoff,),
            )
            res["intraday_timeseries"] = int(cur_ts.rowcount or 0)

        con.commit()
        if vacuum and sum(res.values()) > 0:
            con.execute("VACUUM;")
        con.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        con.close()
    except Exception as e:
        log.debug("app.db 安全瘦身跳过: %s", e)
    return res
