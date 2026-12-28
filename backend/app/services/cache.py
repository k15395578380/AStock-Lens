"""高性能两级本地缓存（Phase 3 零阻塞 SWR + 异步落盘版，零额外资源消耗）：
- L1：有界内存 LRU（OrderedDict，0.05ms 级命中，上限 256 条）
- L2：单一 SQLite WAL + 自适应 zlib 压缩缓存库（`data/cache/cache.db`，上限 240 条 + 单条 512KB 封顶）
- SWR（Stale-While-Revalidate）：`cached_swr()` 软过期毫秒级秒返旧值 + 单飞后台静默刷新，彻底消灭 TTL 到期卡顿
- 异步写合并（Write-Behind）：`set()` 零磁盘阻塞，单守护线程合并同键批量落盘并异步 GC，绝不拖慢接口热路径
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

MAX_MEM_ITEMS = 256
MAX_DISK_ROWS = 240
MAX_ENTRY_BYTES = 512 * 1024  # 单条压缩上限 512KB，防止超大表膨胀缓存库
_AUTO_GC_EVERY = 50
_MAX_PENDING_WRITES = 128

_mem: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_mem_lock = threading.Lock()
_locks: dict[str, threading.Lock] = {}
_glock = threading.Lock()
_stats_lock = threading.Lock()
_hits_mem = 0
_hits_disk = 0
_hits_swr = 0
_misses = 0
_writes_since_gc = 0

# SWR 后台单飞去重集合 + 极轻量 2 线程共享刷新池（不随请求建销毁线程）
_swr_inflight: set[str] = set()
_swr_lock = threading.Lock()
_swr_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="cache_swr")

# L2 SQLite 异步合并写队列（热路径 0ms 磁盘阻塞）
_write_queue_lock = threading.Lock()
_write_queue_cond = threading.Condition(_write_queue_lock)
_pending_writes: dict[str, tuple[float, float, Any]] = {}
_writer_stop = threading.Event()
_writer_thread: threading.Thread | None = None

_db_write_lock = threading.Lock()
_db_con: sqlite3.Connection | None = None
_READ_POOL_SIZE = 8
_read_pool: "queue.LifoQueue[sqlite3.Connection]" = __import__("queue").LifoQueue(maxsize=_READ_POOL_SIZE)
_read_conns_all: list[sqlite3.Connection] = []
_read_conns_lock = threading.Lock()


def _open_cache_conn() -> sqlite3.Connection:
    con = sqlite3.connect(str(CACHE_DB_PATH), timeout=15.0, check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute("PRAGMA synchronous=NORMAL;")
    con.execute("PRAGMA busy_timeout=15000;")
    con.execute("PRAGMA temp_store=MEMORY;")
    con.execute("PRAGMA cache_size=-4000;")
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


@__import__("contextlib").contextmanager
def _checkout_read_conn():
    """有界 SQLite WAL 读连接池（上限 8 条），彻底根除短命线程池触发 Errno 24 句柄泄漏。"""
    import queue as _q

    _ensure_db()
    con: sqlite3.Connection | None = None
    try:
        con = _read_pool.get_nowait()
    except _q.Empty:
        with _read_conns_lock:
            if len(_read_conns_all) < _READ_POOL_SIZE:
                con = _open_cache_conn()
                _read_conns_all.append(con)
        if con is None:
            con = _read_pool.get(timeout=15.0)
    try:
        yield con
    finally:
        if con is not None:
            try:
                _read_pool.put_nowait(con)
            except _q.Full:
                try:
                    con.close()
                except Exception:
                    pass


def _drain_pending_writes_once() -> int:
    global _writes_since_gc
    with _write_queue_lock:
        if not _pending_writes:
            return 0
        batch = list(_pending_writes.items())
        _pending_writes.clear()

    rows_to_insert: list[tuple[str, float, float, sqlite3.Binary]] = []
    for key, (exp, now_ts, val) in batch:
        try:
            raw = pickle.dumps(val, protocol=5)
            comp_level = 6 if len(raw) > 16384 else 1
            blob = zlib.compress(raw, level=comp_level)
            if len(blob) > MAX_ENTRY_BYTES:
                log.debug("SQLite 缓存跳过超大对象(%s, %.1fKB)", key, len(blob) / 1024)
                continue
            rows_to_insert.append((key, exp, now_ts, sqlite3.Binary(blob)))
        except Exception as e:
            log.debug("SQLite 缓存序列化跳过(%s): %s", key, e)

    if not rows_to_insert:
        return 0

    need_gc = False
    try:
        con = _ensure_db()
        with _db_write_lock:
            con.executemany(
                "INSERT OR REPLACE INTO cache_entries (key, exp, updated_at, payload) VALUES (?, ?, ?, ?)",
                rows_to_insert,
            )
            con.commit()
            _writes_since_gc += len(rows_to_insert)
            if _writes_since_gc >= _AUTO_GC_EVERY:
                _writes_since_gc = 0
                need_gc = True
        if need_gc:
            cleanup(max_age_days=2, max_files=MAX_DISK_ROWS)
    except Exception as e:
        log.debug("SQLite 缓存批量落盘跳过: %s", e)
    return len(rows_to_insert)


def _writer_loop() -> None:
    while not _writer_stop.is_set():
        with _write_queue_cond:
            if not _pending_writes:
                _write_queue_cond.wait(timeout=1.0)
        if _writer_stop.is_set():
            break
        # 微批合并窗口 40ms，把并发写入合并为单次 SQLite 事务
        time.sleep(0.04)
        _drain_pending_writes_once()


def _ensure_writer_started() -> None:
    global _writer_thread
    if _writer_thread is not None and _writer_thread.is_alive():
        return
    with _write_queue_lock:
        if _writer_thread is None or not _writer_thread.is_alive():
            _writer_stop.clear()
            _writer_thread = threading.Thread(target=_writer_loop, name="cache-l2-writer", daemon=True)
            _writer_thread.start()


def flush_writes() -> None:
    """将待写入 L2 SQLite 的内存缓存立即刷盘（供退出钩子或需要强一致落盘的测试调用）。"""
    _drain_pending_writes_once()


def _close_all() -> None:
    global _db_con, _writer_thread
    _writer_stop.set()
    with _write_queue_cond:
        _write_queue_cond.notify_all()
    t = _writer_thread
    if t is not None and t.is_alive() and t is not threading.current_thread():
        try:
            t.join(timeout=2.0)
        except Exception:
            pass
    try:
        _drain_pending_writes_once()
    except Exception:
        pass
    try:
        _swr_pool.shutdown(wait=False, cancel_futures=True)
    except Exception:
        pass
    with _db_write_lock:
        if _db_con is not None:
            try:
                _db_con.close()
            except Exception:
                pass
            _db_con = None
    import queue as _q
    with _read_conns_lock:
        while True:
            try:
                _read_pool.get_nowait()
            except _q.Empty:
                break
        for c in _read_conns_all:
            try:
                c.close()
            except Exception:
                pass
        _read_conns_all.clear()


atexit.register(_close_all)


def _lookup_with_exp(key: str) -> tuple[bool, float, Any, str]:
    """内部查询：返回 (found, exp, val, tier['mem'|'disk'|''])，绝不在此删除软过期条目。"""
    with _mem_lock:
        if key in _mem:
            exp, val = _mem[key]
            _mem.move_to_end(key)
            return True, exp, val, "mem"

    # 读己所写一致：若仍在异步落盘队列中，直接回填 L1 并返回（零等待）
    with _write_queue_lock:
        pending = _pending_writes.get(key)
    if pending is not None:
        exp, _now_ts, val = pending
        with _mem_lock:
            _mem[key] = (exp, val)
            _mem.move_to_end(key)
            while len(_mem) > MAX_MEM_ITEMS:
                _mem.popitem(last=False)
        return True, exp, val, "disk"

    try:
        with _checkout_read_conn() as con:
            row = con.execute("SELECT exp, payload FROM cache_entries WHERE key = ?", (key,)).fetchone()
        if row is not None:
            exp, blob = float(row[0]), row[1]
            val = pickle.loads(zlib.decompress(blob))
            with _mem_lock:
                _mem[key] = (exp, val)
                _mem.move_to_end(key)
                while len(_mem) > MAX_MEM_ITEMS:
                    _mem.popitem(last=False)
            return True, exp, val, "disk"
    except Exception:
        pass
    return False, 0.0, None, ""


def get(key: str, allow_stale: bool = False) -> Any:
    global _hits_mem, _hits_disk, _misses
    now = time.time()
    found, exp, val, tier = _lookup_with_exp(key)
    if found and (exp > now or allow_stale):
        with _stats_lock:
            if tier == "mem":
                _hits_mem += 1
            else:
                _hits_disk += 1
        return val
    with _stats_lock:
        _misses += 1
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

    # 异步合并写入 L2 SQLite，不阻塞当前请求线程
    _ensure_writer_started()
    with _write_queue_cond:
        if len(_pending_writes) >= _MAX_PENDING_WRITES and key not in _pending_writes:
            # 队列满时淘汰最早待写项，严格限制内存占用
            oldest = next(iter(_pending_writes))
            _pending_writes.pop(oldest, None)
        _pending_writes[key] = (exp, now, val)
        _write_queue_cond.notify()


def invalidate(key: str) -> None:
    with _mem_lock:
        _mem.pop(key, None)
    with _write_queue_lock:
        _pending_writes.pop(key, None)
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
    with _write_queue_lock:
        for k in keys:
            _pending_writes.pop(k, None)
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
    with _write_queue_lock:
        for k in [k for k in _pending_writes if k.startswith(prefix)]:
            _pending_writes.pop(k, None)
    try:
        con = _ensure_db()
        with _db_write_lock:
            cur = con.execute("DELETE FROM cache_entries WHERE key LIKE ?", (f"{prefix}%",))
            con.commit()
            removed = max(removed, int(cur.rowcount or 0))
    except Exception:
        pass
    return removed


def _get_key_lock(key: str) -> threading.Lock:
    with _glock:
        if len(_locks) > 256:
            idle_keys = [k for k, lk in _locks.items() if not lk.locked()]
            for k in idle_keys[:128]:
                _locks.pop(k, None)
        return _locks.setdefault(key, threading.Lock())


def cached(
    key: str,
    ttl: float,
    fn: Callable[[], Any],
    stale_on_error: bool = True,
    force_refresh: bool = False,
    valid: Callable[[Any], bool] | None = None,
) -> Any:
    if not force_refresh:
        v = get(key)
        if v is not None and (valid is None or valid(v)):
            return v
    lock = _get_key_lock(key)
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
    fn: Callable[[], Any],
    *,
    stale_ttl: float | None = None,
    stale_on_error: bool = True,
    force_refresh: bool = False,
    valid: Callable[[Any], bool] | None = None,
) -> Any:
    """Stale-While-Revalidate 高速缓存：
    - 新鲜期（now < exp）：0.05ms 内存直出；
    - 软过期期（exp <= now < exp + stale_ttl）：0.1ms 秒返旧值 + 单飞后台异步刷新，请求零等待；
    - 硬失效或 force_refresh=True：单飞同步拉取，异常时自动回退旧值。
    """
    global _hits_mem, _hits_disk, _hits_swr, _misses
    eff_stale = float(stale_ttl) if stale_ttl is not None else max(float(ttl) * 6.0, 300.0)
    now = time.time()

    if not force_refresh:
        found, exp, val, tier = _lookup_with_exp(key)
        if found and val is not None and (valid is None or valid(val)):
            if exp > now:
                with _stats_lock:
                    if tier == "mem":
                        _hits_mem += 1
                    else:
                        _hits_disk += 1
                return val
            if (exp + eff_stale) > now:
                with _stats_lock:
                    _hits_swr += 1
                _schedule_swr_refresh(key, ttl, fn, valid)
                return val

    return cached(
        key,
        ttl=ttl,
        fn=fn,
        stale_on_error=stale_on_error,
        force_refresh=force_refresh,
        valid=valid,
    )


def _schedule_swr_refresh(
    key: str,
    ttl: float,
    fn: Callable[[], Any],
    valid: Callable[[Any], bool] | None,
) -> None:
    with _swr_lock:
        if key in _swr_inflight:
            return
        _swr_inflight.add(key)

    def _run() -> None:
        try:
            lock = _get_key_lock(key)
            if not lock.acquire(blocking=False):
                return
            try:
                v = fn()
                if v is not None and (valid is None or valid(v)):
                    set(key, v, ttl)
            finally:
                lock.release()
        except Exception as e:  # noqa: BLE001
            log.debug("SWR 后台静默刷新跳过(%s): %s", key, e)
        finally:
            with _swr_lock:
                _swr_inflight.discard(key)

    try:
        _swr_pool.submit(_run)
    except Exception:
        with _swr_lock:
            _swr_inflight.discard(key)


def stats() -> dict[str, Any]:
    """返回 L1 内存、SWR 软命中与 L2 SQLite 缓存精确运行指标。"""
    now = time.time()
    with _mem_lock:
        mem_cnt = len(_mem)
    with _write_queue_lock:
        pending_w = len(_pending_writes)
    with _stats_lock:
        hm, hd, hs, ms = _hits_mem, _hits_disk, _hits_swr, _misses
    tot_req = hm + hd + hs + ms
    hit_rate = round((hm + hd + hs) / tot_req * 100.0, 1) if tot_req > 0 else 0.0
    disk_rows = 0
    expired_rows = 0
    payload_kb = 0.0
    try:
        with _checkout_read_conn() as con:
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
        "pending_disk_writes": pending_w,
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

    with _write_queue_lock:
        if max_age_days <= 0:
            _pending_writes.clear()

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
