"""SQLite WAL 高性能行情与基础字典时序仓库（Phase 1 取代 DuckDB，彻底根除多进程文件锁冲突）。
设计要点：
- SQLite WAL + 512MB mmap + 64MB 页缓存 + 线程独立只读连接：多进程/多线程 100% 无锁并发读，毫秒级响应。
- 预置核心关注标的字典（银行、长江电力、半导体链、代表性龙头），即使首次离线启动也可秒搜。
- 支持拼音首字母检索（如 cjdl -> 600900 长江电力）。
- 首次启动若检测到旧版 `data/market.duckdb` 且无锁占用，分批补齐历史主键，保留 SQLite 已有值。
"""
from __future__ import annotations

import atexit
from contextlib import contextmanager
import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import pandas as pd
from pypinyin import Style, lazy_pinyin

from .config import CACHE_DIR_DEFAULT, DATA_DIR, DUCKDB_PATH, MARKET_DB_PATH, SQLITE_PATH

log = logging.getLogger(__name__)

SEED_STOCKS: list[tuple[str, str]] = [
    # 银行板块
    ("601398", "工商银行"), ("600036", "招商银行"), ("601166", "兴业银行"),
    ("601288", "农业银行"), ("601939", "建设银行"), ("601988", "中国银行"),
    ("601328", "交通银行"), ("600919", "江苏银行"), ("601169", "北京银行"),
    ("002142", "宁波银行"), ("600926", "杭州银行"), ("601838", "成都银行"),
    # 长江电力 / 公用事业红利
    ("600900", "长江电力"), ("600025", "华能水电"), ("600674", "川投能源"),
    ("600886", "国投电力"), ("601985", "中国核电"), ("003816", "中国广核"),
    ("601088", "中国神华"), ("601225", "陕西煤业"),
    # 国产半导体链
    ("002371", "北方华创"), ("688012", "中微公司"), ("688981", "中芯国际"),
    ("688041", "海光信息"), ("688256", "寒武纪"), ("603501", "韦尔股份"),
    ("603986", "兆易创新"), ("688072", "拓荆科技"), ("688120", "华海清科"),
    ("300661", "圣邦股份"), ("600584", "长电科技"), ("002156", "通富微电"),
    ("688008", "澜起科技"), ("300223", "北京君正"), ("688396", "华润微"),
    # 市场核心白马与热门标的
    ("600519", "贵州茅台"), ("300750", "宁德时代"), ("002594", "比亚迪"),
    ("601318", "中国平安"), ("600030", "中信证券"), ("300059", "东方财富"),
    ("000333", "美的集团"), ("000858", "五粮液"), ("601899", "紫金矿业"),
    ("601138", "工业富联"), ("002475", "立讯精密"), ("300308", "中际旭创"),
    ("300502", "新易盛"), ("002230", "科大讯飞"), ("603019", "中科曙光"),
    ("000977", "浪潮信息"), ("601127", "赛力斯"), ("000063", "中兴通讯"),
    # 核心场内 ETF（第四期量化与哑铃组合回测常用）
    ("512890", "红利低波ETF"), ("515080", "中证红利ETF"), ("510880", "红利ETF"),
    ("512800", "银行ETF"), ("512480", "半导体ETF"), ("159995", "芯片ETF"),
    ("510300", "沪深300ETF"), ("510500", "中证500ETF"), ("511260", "十年国债ETF"),
    ("511010", "国债ETF"), ("518880", "黄金ETF"),
]


def classify_board(code: str, name: str = "") -> str:
    """识别 A 股板块与涨跌停制度类型。"""
    c = str(code).zfill(6)
    uname = (name or "").upper()
    if c.startswith(("51", "56", "58", "159")) or "ETF" in uname:
        return "场内ETF(免印花税)"
    if "ST" in uname:
        return "ST(±5%)"
    if c.startswith("688") or c.startswith("689"):
        return "科创板(±20%)"
    if c.startswith(("300", "301")):
        return "创业板(±20%)"
    if c.startswith(("4", "8", "92")):
        return "北交所(±30%)"
    return "主板(±10%)"


def make_pinyin(name: str) -> str:
    clean = (name or "").replace(" ", "").replace("Ａ", "A")
    initials = "".join(lazy_pinyin(clean, style=Style.FIRST_LETTER))
    return initials.lower()


def _none_if_nan(val: Any) -> Any:
    if val is None:
        return None
    try:
        if pd.isna(val):
            return None
    except Exception:
        pass
    return val


def _apply_sqlite_pragmas(con: sqlite3.Connection) -> None:
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute("PRAGMA synchronous=NORMAL;")
    con.execute("PRAGMA busy_timeout=30000;")
    con.execute("PRAGMA cache_size=-64000;")
    con.execute("PRAGMA temp_store=MEMORY;")
    con.execute("PRAGMA journal_size_limit=67108864;")
    try:
        con.execute("PRAGMA mmap_size=268435456;")
    except Exception:
        pass


class MarketStore:
    def __init__(self, db_path: Path = MARKET_DB_PATH) -> None:
        import queue

        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.RLock()
        self._write_con: sqlite3.Connection | None = None
        self._read_pool_size = 8
        self._read_pool: queue.LifoQueue[sqlite3.Connection] = queue.LifoQueue(maxsize=self._read_pool_size)
        self._read_conns: list[sqlite3.Connection] = []
        self._read_conns_lock = threading.Lock()
        atexit.register(self.close)
        self._init_schema()
        self._try_migrate_from_duckdb()

    def _open_conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        _apply_sqlite_pragmas(con)
        return con

    def _get_write_con(self) -> sqlite3.Connection:
        with self._write_lock:
            if self._write_con is None:
                self._write_con = self._open_conn()
            return self._write_con

    @contextmanager
    def _read_cursor(self) -> Iterator[sqlite3.Cursor]:
        """有界 SQLite WAL 读连接池（上限 8 条），兼顾多线程无锁并发读与零句柄泄漏。"""
        import queue

        con: sqlite3.Connection | None = None
        try:
            con = self._read_pool.get_nowait()
        except queue.Empty:
            with self._read_conns_lock:
                if len(self._read_conns) < self._read_pool_size:
                    con = self._open_conn()
                    self._read_conns.append(con)
            if con is None:
                con = self._read_pool.get(timeout=30.0)
        cur = con.cursor()
        try:
            yield cur
        finally:
            try:
                cur.close()
            except Exception:
                pass
            try:
                self._read_pool.put_nowait(con)
            except queue.Full:
                try:
                    con.close()
                except Exception:
                    pass

    @contextmanager
    def _write_conn(self) -> Iterator[sqlite3.Connection]:
        """持锁串行化写操作并自动提交。"""
        with self._write_lock:
            con = self._get_write_con()
            try:
                yield con
                con.commit()
            except Exception:
                try:
                    con.rollback()
                except Exception:
                    pass
                raise

    def close(self) -> None:
        import queue

        with self._write_lock:
            if self._write_con is not None:
                try:
                    self._write_con.close()
                except Exception:
                    pass
                self._write_con = None
        with self._read_conns_lock:
            while True:
                try:
                    self._read_pool.get_nowait()
                except queue.Empty:
                    break
            for c in self._read_conns:
                try:
                    c.close()
                except Exception:
                    pass
            self._read_conns.clear()

    def _init_schema(self) -> None:
        with self._write_conn() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS _store_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );
                CREATE TABLE IF NOT EXISTS stocks (
                    code TEXT PRIMARY KEY,
                    name TEXT,
                    pinyin TEXT,
                    board_type TEXT,
                    updated_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_stocks_pinyin ON stocks(pinyin);
                CREATE INDEX IF NOT EXISTS idx_stocks_name ON stocks(name);

                CREATE TABLE IF NOT EXISTS daily_bars (
                    code TEXT,
                    date TEXT,
                    open REAL,
                    high REAL,
                    low REAL,
                    close REAL,
                    volume REAL,
                    amount REAL,
                    pct REAL,
                    turnover REAL,
                    PRIMARY KEY (code, date)
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS spot_snapshot (
                    code TEXT PRIMARY KEY,
                    name TEXT,
                    price REAL,
                    pct REAL,
                    chg REAL,
                    open REAL,
                    high REAL,
                    low REAL,
                    pre_close REAL,
                    volume REAL,
                    amount REAL,
                    turnover REAL,
                    vol_ratio REAL,
                    pe REAL,
                    pb REAL,
                    mkt_cap REAL,
                    float_cap REAL,
                    updated_date TEXT,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS quant_bars (
                    code TEXT,
                    adjust TEXT,
                    date TEXT,
                    open REAL,
                    high REAL,
                    low REAL,
                    close REAL,
                    volume REAL,
                    amount REAL,
                    pct REAL,
                    turnover REAL,
                    PRIMARY KEY (code, adjust, date)
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS market_daily_facts (
                    date TEXT PRIMARY KEY,
                    sh_close REAL,
                    sh_pct REAL,
                    sz_pct REAL,
                    cy_pct REAL,
                    hs300_close REAL,
                    hs300_pct REAL,
                    kc50_pct REAL,
                    total_turnover_yi REAL,
                    up_count INTEGER,
                    down_count INTEGER,
                    limit_up INTEGER,
                    limit_down INTEGER,
                    sentiment_temp INTEGER,
                    hs300_pe REAL,
                    cn10y_yield REAL,
                    erp_pct REAL,
                    margin_balance_yi REAL,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS industry_daily_facts (
                    date TEXT,
                    board_name TEXT,
                    l1_name TEXT,
                    pct REAL,
                    amount_yi REAL,
                    net_inflow_yi REAL,
                    up_count INTEGER,
                    down_count INTEGER,
                    leader TEXT,
                    leader_pct REAL,
                    crowding_pct REAL,
                    updated_at TEXT,
                    PRIMARY KEY (date, board_name)
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS idx_ind_facts_board_date ON industry_daily_facts(board_name, date);

                CREATE TABLE IF NOT EXISTS macro_series (
                    series_key TEXT,
                    period TEXT,
                    val1 REAL,
                    val2 REAL,
                    val3 REAL,
                    meta_json TEXT,
                    updated_at TEXT,
                    PRIMARY KEY (series_key, period)
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS fundamental_ledger (
                    canonical TEXT,
                    dataset TEXT,
                    report_period TEXT,
                    payload_json TEXT,
                    updated_at TEXT,
                    PRIMARY KEY (canonical, dataset)
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS lhb_daily_summary (
                    date TEXT PRIMARY KEY,
                    payload_json TEXT,
                    updated_at TEXT
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS unified_calendar_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload_json TEXT,
                    updated_at TEXT
                ) WITHOUT ROWID;
            """)
            now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            rows = [(c, n, make_pinyin(n), classify_board(c, n), now_s) for c, n in SEED_STOCKS]
            con.executemany(
                "INSERT OR IGNORE INTO stocks (code, name, pinyin, board_type, updated_at) VALUES (?, ?, ?, ?, ?)",
                rows,
            )

    def _try_migrate_from_duckdb(self) -> None:
        from .market_migration import reconcile

        try:
            with self._write_conn() as con:
                counts = reconcile(con, DUCKDB_PATH)
            if counts:
                log.info("旧市场库主键核验完成，实际补入行数 %s", counts)
        except Exception:
            log.warning("市场库补缺已回滚，下次启动重试", exc_info=True)

    def upsert_stocks(self, df: pd.DataFrame) -> int:
        if df is None or df.empty:
            return 0
        work = df[["code", "name"]].dropna().drop_duplicates(subset=["code"]).copy()
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rows = []
        for c_raw, n_raw in zip(work["code"].tolist(), work["name"].tolist()):
            c = str(c_raw).zfill(6)
            n = str(n_raw).strip()
            rows.append((c, n, make_pinyin(n), classify_board(c, n), now_s))
        if not rows:
            return 0
        with self._write_conn() as con:
            con.executemany(
                "INSERT OR REPLACE INTO stocks (code, name, pinyin, board_type, updated_at) VALUES (?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def search_stocks(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            with self._read_cursor() as cur:
                rows = cur.execute(
                    "SELECT code, name, pinyin, board_type FROM stocks ORDER BY code LIMIT ?",
                    (limit,),
                ).fetchall()
                return [
                    {"code": r[0], "name": r[1], "pinyin": r[2], "board_type": r[3]}
                    for r in rows
                ]
        ql = q.lower()
        like_pat = f"%{ql}%"
        prefix_pat = f"{ql}%"
        with self._read_cursor() as cur:
            rows = cur.execute(
                """
                SELECT code, name, pinyin, board_type,
                    CASE
                        WHEN code = ? OR LOWER(name) = ? OR pinyin = ? THEN 0
                        WHEN code LIKE ? OR pinyin LIKE ? OR LOWER(name) LIKE ? THEN 1
                        ELSE 2
                    END AS prio
                FROM stocks
                WHERE code LIKE ? OR LOWER(name) LIKE ? OR pinyin LIKE ?
                ORDER BY prio ASC, code ASC
                LIMIT ?
                """,
                (q, ql, ql, prefix_pat, prefix_pat, prefix_pat, like_pat, like_pat, like_pat, limit),
            ).fetchall()
            return [
                {"code": r[0], "name": r[1], "pinyin": r[2], "board_type": r[3]}
                for r in rows
            ]

    def get_stock_meta(self, code: str) -> dict[str, Any] | None:
        c = str(code).zfill(6)
        with self._read_cursor() as cur:
            row = cur.execute(
                "SELECT code, name, pinyin, board_type FROM stocks WHERE code = ?", (c,)
            ).fetchone()
            if row:
                return {"code": row[0], "name": row[1], "pinyin": row[2], "board_type": row[3]}
            return None

    def get_stock_names(self, codes: list[str]) -> dict[str, str]:
        """批量查询本地字典中的股票简称。"""
        norm = list(dict.fromkeys(str(c).zfill(6) for c in codes if c))
        if not norm:
            return {}
        placeholders = ",".join("?" for _ in norm)
        with self._read_cursor() as cur:
            rows = cur.execute(
                f"SELECT code, name FROM stocks WHERE code IN ({placeholders})",
                norm,
            ).fetchall()
            return {str(r[0]).zfill(6): str(r[1]) for r in rows if r[1]}

    def list_all_stock_codes(self) -> list[str]:
        """读取本地字典全部证券代码。"""
        with self._read_cursor() as cur:
            rows = cur.execute("SELECT code FROM stocks ORDER BY code").fetchall()
            return [str(r[0]).zfill(6) for r in rows if r[0]]

    def stock_count(self) -> int:
        with self._read_cursor() as cur:
            return int(cur.execute("SELECT COUNT(*) FROM stocks").fetchone()[0])

    # ---------- 全市场快照 ----------
    def save_spot_snapshot(self, df: pd.DataFrame, trade_date: str) -> int:
        if df is None or df.empty:
            return 0
        cols = [
            "code", "name", "price", "pct", "chg", "open", "high", "low",
            "pre_close", "volume", "amount", "turnover", "vol_ratio",
            "pe", "pb", "mkt_cap", "float_cap",
        ]
        work = df.copy()
        work["code"] = work["code"].astype(str).str.zfill(6)
        for c in cols:
            if c not in work.columns:
                work[c] = None
        for num_col in cols[2:]:
            work[num_col] = pd.to_numeric(work[num_col], errors="coerce")
        work = work[cols].drop_duplicates(subset=["code"])
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rows = [
            tuple(_none_if_nan(v) for v in rec) + (trade_date, now_s)
            for rec in work.itertuples(index=False, name=None)
        ]
        if not rows:
            return 0
        with self._write_conn() as con:
            con.executemany(
                """
                INSERT OR REPLACE INTO spot_snapshot
                (code, name, price, pct, chg, open, high, low, pre_close, volume, amount,
                 turnover, vol_ratio, pe, pb, mkt_cap, float_cap, updated_date, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def get_spot_snapshot(self, codes: list[str] | None = None) -> pd.DataFrame:
        with self._read_cursor() as cur:
            if codes:
                norm = [str(c).zfill(6) for c in codes]
                placeholders = ",".join("?" for _ in norm)
                cur.execute(f"SELECT * FROM spot_snapshot WHERE code IN ({placeholders})", norm)
            else:
                cur.execute("SELECT * FROM spot_snapshot")
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description] if cur.description else []
            return pd.DataFrame(rows, columns=cols)

    # ---------- 日线 K 线存储 ----------
    def save_daily_bars_from_spot_all(self, df: pd.DataFrame, trade_date: str) -> int:
        """盘后单事务批量落库全市场 5500+ 只股票当日 OHLCV 至 daily_bars，彻底消灭看盘/K线冷启动外网请求。"""
        dt = str(trade_date or "")[:10]
        if not dt or df is None or df.empty or "code" not in df.columns:
            return 0
        rows: list[tuple[Any, ...]] = []
        for rec in df.to_dict("records"):
            c = str(rec.get("code") or "").strip().zfill(6)
            cl = _none_if_nan(rec.get("price"))
            if not c or cl is None or float(cl) <= 0:
                continue
            op = _none_if_nan(rec.get("open"))
            hi = _none_if_nan(rec.get("high"))
            lo = _none_if_nan(rec.get("low"))
            vol = _none_if_nan(rec.get("volume"))
            if vol is not None and float(vol) <= 0 and (op is None or float(op) <= 0):
                continue
            cl_f = float(cl)
            rows.append((
                c,
                dt,
                float(op) if (op is not None and float(op) > 0) else cl_f,
                float(hi) if (hi is not None and float(hi) > 0) else cl_f,
                float(lo) if (lo is not None and float(lo) > 0) else cl_f,
                cl_f,
                float(vol) if vol is not None else None,
                float(_none_if_nan(rec.get("amount"))) if _none_if_nan(rec.get("amount")) is not None else None,
                float(_none_if_nan(rec.get("pct"))) if _none_if_nan(rec.get("pct")) is not None else None,
                float(_none_if_nan(rec.get("turnover"))) if _none_if_nan(rec.get("turnover")) is not None else None,
            ))
        if not rows:
            return 0
        with self._write_conn() as con:
            con.executemany(
                """
                INSERT OR REPLACE INTO daily_bars
                (code, date, open, high, low, close, volume, amount, pct, turnover)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def save_daily_bars(self, code: str, df: pd.DataFrame) -> int:
        if df is None or df.empty:
            return 0
        c = str(code).zfill(6)
        cols = ["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"]
        work = df.copy()
        for col in cols:
            if col not in work.columns:
                work[col] = None
        work["date"] = pd.to_datetime(work["date"]).dt.strftime("%Y-%m-%d")
        for num_col in cols[1:]:
            work[num_col] = pd.to_numeric(work[num_col], errors="coerce")
        work = work[cols].dropna(subset=["date", "close"]).drop_duplicates(subset=["date"])
        rows = [
            (c,) + tuple(_none_if_nan(v) for v in rec)
            for rec in work.itertuples(index=False, name=None)
        ]
        if not rows:
            return 0
        with self._write_conn() as con:
            con.executemany(
                """
                INSERT OR REPLACE INTO daily_bars
                (code, date, open, high, low, close, volume, amount, pct, turnover)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def get_daily_bars(self, code: str, start: str = "2020-01-01", end: str = "2099-12-31") -> pd.DataFrame:
        c = str(code).zfill(6)
        cols = ["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"]
        with self._read_cursor() as cur:
            rows = cur.execute(
                """
                SELECT date, open, high, low, close, volume, amount, pct, turnover
                FROM daily_bars
                WHERE code = ? AND date >= ? AND date <= ?
                ORDER BY date ASC
                """,
                (c, start, end),
            ).fetchall()
        return pd.DataFrame(rows, columns=cols)

    def get_daily_bars_batch(
        self,
        codes: list[str],
        start: str = "2020-01-01",
        end: str = "2099-12-31",
        include_prev_close: bool = True,
    ) -> dict[str, list[dict[str, Any]]]:
        """单次批量 SQL 读取多标的日线（可选携带 start 前最近一个有效交易日作为昨收基准，零 DataFrame 开销）。"""
        norm = list(dict.fromkeys(str(c).strip() for c in codes if c))
        if not norm:
            return {}
        start_s = str(start)[:10]
        end_s = str(end)[:10]
        query_start = start_s
        if include_prev_close:
            try:
                query_start = (datetime.strptime(start_s, "%Y-%m-%d") - timedelta(days=15)).strftime("%Y-%m-%d")
            except Exception:
                query_start = start_s

        placeholders = ",".join("?" for _ in norm)
        out: dict[str, list[dict[str, Any]]] = {c: [] for c in norm}
        with self._read_cursor() as cur:
            rows = cur.execute(
                f"""
                SELECT code, date, open, high, low, close, volume, amount, pct, turnover
                FROM daily_bars
                WHERE code IN ({placeholders}) AND date >= ? AND date <= ?
                ORDER BY code ASC, date ASC
                """,
                (*norm, query_start, end_s),
            ).fetchall()
            for r in rows:
                out[str(r[0])].append({
                    "date": str(r[1]),
                    "open": r[2],
                    "high": r[3],
                    "low": r[4],
                    "close": r[5],
                    "volume": r[6],
                    "amount": r[7],
                    "pct": r[8],
                    "turnover": r[9],
                })

            if include_prev_close:
                missing_prev = [
                    c for c, bars in out.items()
                    if bars and not any(b["date"] < start_s for b in bars)
                ]
                for c in missing_prev:
                    prow = cur.execute(
                        """
                        SELECT date, open, high, low, close, volume, amount, pct, turnover
                        FROM daily_bars
                        WHERE code = ? AND date < ?
                        ORDER BY date DESC
                        LIMIT 1
                        """,
                        (c, start_s),
                    ).fetchone()
                    if prow:
                        out[c].insert(0, {
                            "date": str(prow[0]),
                            "open": prow[1],
                            "high": prow[2],
                            "low": prow[3],
                            "close": prow[4],
                            "volume": prow[5],
                            "amount": prow[6],
                            "pct": prow[7],
                            "turnover": prow[8],
                        })
        return out

    def get_daily_bars_bounds_batch(self, codes: list[str]) -> dict[str, tuple[str | None, str | None, int]]:
        """批量查询多标的在 daily_bars 中的起止日期与条数。"""
        norm = list(dict.fromkeys(str(c).strip() for c in codes if c))
        if not norm:
            return {}
        placeholders = ",".join("?" for _ in norm)
        out: dict[str, tuple[str | None, str | None, int]] = {c: (None, None, 0) for c in norm}
        with self._read_cursor() as cur:
            rows = cur.execute(
                f"""
                SELECT code, MIN(date), MAX(date), COUNT(*)
                FROM daily_bars
                WHERE code IN ({placeholders})
                GROUP BY code
                """,
                norm,
            ).fetchall()
        for r in rows:
            out[str(r[0])] = (r[1], r[2], int(r[3] or 0))
        return out

    def last_bar_date(self, code: str) -> str | None:
        c = str(code).zfill(6)
        with self._read_cursor() as cur:
            row = cur.execute("SELECT MAX(date) FROM daily_bars WHERE code = ?", (c,)).fetchone()
            return row[0] if row and row[0] else None

    # ---------- 第四期新增：量化复权时序缓存 ----------
    def save_quant_bars(self, code: str, adjust: str, df: pd.DataFrame) -> int:
        if df is None or df.empty:
            return 0
        c = str(code).zfill(6)
        adj = (adjust or "hfq").lower()
        cols = ["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"]
        work = df.copy()
        for col in cols:
            if col not in work.columns:
                work[col] = None
        work["date"] = pd.to_datetime(work["date"]).dt.strftime("%Y-%m-%d")
        for num_col in cols[1:]:
            work[num_col] = pd.to_numeric(work[num_col], errors="coerce")
        work = work[cols].dropna(subset=["date", "close"]).drop_duplicates(subset=["date"])
        rows = [
            (c, adj) + tuple(_none_if_nan(v) for v in rec)
            for rec in work.itertuples(index=False, name=None)
        ]
        if not rows:
            return 0
        with self._write_conn() as con:
            con.executemany(
                """
                INSERT OR REPLACE INTO quant_bars
                (code, adjust, date, open, high, low, close, volume, amount, pct, turnover)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def get_quant_bars(self, code: str, adjust: str = "hfq", start: str = "2018-01-01", end: str = "2099-12-31") -> pd.DataFrame:
        c = str(code).zfill(6)
        adj = (adjust or "hfq").lower()
        cols = ["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"]
        with self._read_cursor() as cur:
            rows = cur.execute(
                """
                SELECT date, open, high, low, close, volume, amount, pct, turnover
                FROM quant_bars
                WHERE code = ? AND adjust = ? AND date >= ? AND date <= ?
                ORDER BY date ASC
                """,
                (c, adj, start, end),
            ).fetchall()
        return pd.DataFrame(rows, columns=cols)

    def quant_bar_bounds(self, code: str, adjust: str = "hfq") -> tuple[str | None, str | None, int]:
        c = str(code).zfill(6)
        adj = (adjust or "hfq").lower()
        with self._read_cursor() as cur:
            row = cur.execute(
                "SELECT MIN(date), MAX(date), COUNT(*) FROM quant_bars WHERE code = ? AND adjust = ?",
                (c, adj),
            ).fetchone()
            if row and row[2]:
                return row[0], row[1], int(row[2])
            return None, None, 0

    # ---------- P0 统一分析底座：市场日度台账 / 90行业台账 / 宏观序列 / 基本面账本 ----------
    def upsert_market_daily_fact(self, fact: dict[str, Any]) -> None:
        dt = str(fact.get("date") or "")[:10]
        if not dt:
            return
        cols = [
            "date", "sh_close", "sh_pct", "sz_pct", "cy_pct",
            "hs300_close", "hs300_pct", "kc50_pct", "total_turnover_yi",
            "up_count", "down_count", "limit_up", "limit_down", "sentiment_temp",
            "hs300_pe", "cn10y_yield", "erp_pct", "margin_balance_yi",
        ]
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        vals = [dt] + [_none_if_nan(fact.get(c)) for c in cols[1:]] + [now_s]
        placeholders = ",".join("?" for _ in vals)
        with self._write_conn() as con:
            con.execute(
                f"INSERT OR REPLACE INTO market_daily_facts ({','.join(cols)}, updated_at) VALUES ({placeholders})",
                vals,
            )

    def get_market_daily_facts(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        cols = [
            "date", "sh_close", "sh_pct", "sz_pct", "cy_pct", "hs300_close", "hs300_pct", "kc50_pct",
            "total_turnover_yi", "up_count", "down_count", "limit_up", "limit_down", "sentiment_temp",
            "hs300_pe", "cn10y_yield", "erp_pct", "margin_balance_yi",
        ]
        with self._read_cursor() as cur:
            rows = cur.execute(
                f"""
                SELECT {','.join(cols)}
                FROM market_daily_facts
                WHERE date >= ? AND date <= ?
                ORDER BY date ASC
                """,
                (start_date, end_date),
            ).fetchall()
        return [dict(zip(cols, r)) for r in rows]

    def get_industry_daily_facts(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        """读取本地行业日频台账，供统一研究底座同步使用。只读，不触发外部请求。"""
        cols = [
            "date", "board_name", "l1_name", "pct", "amount_yi", "net_inflow_yi",
            "up_count", "down_count", "leader", "leader_pct", "crowding_pct", "updated_at",
        ]
        with self._read_cursor() as cur:
            rows = cur.execute(
                f"""
                SELECT {','.join(cols)}
                FROM industry_daily_facts
                WHERE date >= ? AND date <= ?
                ORDER BY date ASC, board_name ASC
                """,
                (start_date, end_date),
            ).fetchall()
        return [dict(zip(cols, r)) for r in rows]

    def upsert_industry_daily_facts(self, date_str: str, rows: list[dict[str, Any]]) -> int:
        dt = str(date_str or "")[:10]
        if not dt or not rows:
            return 0
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        clean_rows = []
        for r in rows:
            bn = str(r.get("board_name") or r.get("name") or "").strip()
            if not bn:
                continue
            clean_rows.append((
                dt,
                bn,
                str(r.get("l1_name") or "").strip(),
                _none_if_nan(r.get("pct")),
                _none_if_nan(r.get("amount_yi")),
                _none_if_nan(r.get("net_inflow_yi")),
                _none_if_nan(r.get("up_count", r.get("up"))),
                _none_if_nan(r.get("down_count", r.get("down"))),
                str(r.get("leader") or "").strip(),
                _none_if_nan(r.get("leader_pct")),
                _none_if_nan(r.get("crowding_pct")),
                now_s,
            ))
        if not clean_rows:
            return 0
        with self._write_conn() as con:
            con.executemany(
                """
                INSERT OR REPLACE INTO industry_daily_facts
                (date, board_name, l1_name, pct, amount_yi, net_inflow_yi, up_count, down_count,
                 leader, leader_pct, crowding_pct, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                clean_rows,
            )
        return len(clean_rows)

    def query_industry_period_rollup(self, start_date: str, end_date: str) -> dict[str, Any]:
        """按期汇总。仅隔离晚写且与写入日行情全表完全重合的旧日副本，不修改原始行。"""
        with self._read_cursor() as cur:
            duplicates = cur.execute("""
                SELECT a.date
                FROM industry_daily_facts a
                LEFT JOIN industry_daily_facts b
                  ON b.date = substr(a.updated_at, 1, 10) AND b.board_name = a.board_name
                WHERE a.date BETWEEN ? AND ?
                GROUP BY a.date
                HAVING count(*) >= 2
                   AND min(substr(a.updated_at,1,10)) > a.date
                   AND min(a.updated_at) = max(a.updated_at)
                   AND count(*) = count(b.board_name)
                   AND count(*) = (SELECT count(*) FROM industry_daily_facts c WHERE c.date = b.date)
                   AND min(a.amount_yi > 0) = 1 AND count(a.amount_yi) = count(*)
                   AND max(abs(a.pct)) > 0
                   AND min(a.pct IS b.pct AND a.amount_yi IS b.amount_yi
                       AND a.net_inflow_yi IS b.net_inflow_yi AND a.leader IS b.leader
                       AND a.leader_pct IS b.leader_pct AND a.up_count IS b.up_count
                       AND a.down_count IS b.down_count) = 1
                ORDER BY a.date
            """, (start_date, end_date)).fetchall()
            excluded = [row[0] for row in duplicates]
            where = "date BETWEEN ? AND ?"
            if excluded:
                where += " AND date NOT IN (" + ",".join("?" for _ in excluded) + ")"
            params = (start_date, end_date, *excluded)
            cov = cur.execute(
                f"""
                SELECT COUNT(DISTINCT date), COUNT(DISTINCT board_name), MIN(date), MAX(date)
                FROM industry_daily_facts WHERE {where}
                """, params,
            ).fetchone()
            days_cnt = int(cov[0] or 0) if cov else 0
            boards_cnt = int(cov[1] or 0) if cov else 0
            if days_cnt == 0:
                return {"days_count": 0, "boards_count": 0, "items": [], "excluded_dates": excluded}

            cols = [
                "name", "l1_name", "sample_days", "period_pct", "up_days",
                "avg_amount_yi", "sum_net_inflow_yi", "avg_crowding_pct", "max_crowding_pct",
            ]
            rows = cur.execute(
                f"""
                SELECT
                    board_name AS name,
                    MAX(l1_name) AS l1_name,
                    COUNT(*) AS sample_days,
                    CASE WHEN COUNT(pct)=COUNT(*) AND MIN(pct)>-100 THEN ROUND((EXP(SUM(LN(1.0 + pct / 100.0))) - 1.0) * 100.0, 2) END AS period_pct,
                    SUM(CASE WHEN pct > 0 THEN 1 ELSE 0 END) AS up_days,
                    ROUND(AVG(amount_yi), 1) AS avg_amount_yi,
                    CASE WHEN COUNT(net_inflow_yi)=COUNT(*) THEN ROUND(SUM(net_inflow_yi), 2) END AS sum_net_inflow_yi,
                    ROUND(AVG(crowding_pct), 2) AS avg_crowding_pct,
                    ROUND(MAX(crowding_pct), 2) AS max_crowding_pct
                FROM industry_daily_facts
                WHERE {where}
                GROUP BY board_name
                ORDER BY period_pct DESC
                """,
                params,
            ).fetchall()
        items = [dict(zip(cols, r)) for r in rows]
        return {
            "days_count": days_cnt,
            "boards_count": boards_cnt,
            "min_date": cov[2] if cov else None,
            "max_date": cov[3] if cov else None,
            "items": items,
            "excluded_dates": excluded,
        }

    def upsert_macro_series(self, series_key: str, rows: list[dict[str, Any]]) -> int:
        if not series_key or not rows:
            return 0
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        clean_rows = []
        for r in rows:
            p = str(r.get("period") or "").strip()
            if not p:
                continue
            meta = r.get("meta")
            meta_s = json.dumps(meta, ensure_ascii=False) if isinstance(meta, (dict, list)) else str(meta or "")
            clean_rows.append((
                series_key,
                p,
                _none_if_nan(r.get("val1")),
                _none_if_nan(r.get("val2")),
                _none_if_nan(r.get("val3")),
                meta_s,
                now_s,
            ))
        if not clean_rows:
            return 0
        with self._write_conn() as con:
            con.executemany(
                """
                INSERT OR REPLACE INTO macro_series
                (series_key, period, val1, val2, val3, meta_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                clean_rows,
            )
        return len(clean_rows)

    def erp_observations(self, cutoff):
        """As-of join on the local (series_key, period) index, never a later yield."""
        with self._read_cursor() as cur:
            rows = cur.execute("""
                SELECT p.period, p.val1, (SELECT b.val1 FROM macro_series b
                    WHERE b.series_key='bond_yields' AND b.period <= p.period
                    AND b.period >= date(p.period, '-10 days') AND b.val1 IS NOT NULL
                    ORDER BY b.period DESC LIMIT 1)
                FROM macro_series p WHERE p.series_key='csi300_pe'
                AND p.period BETWEEN date(?, '-5 years') AND ?
                ORDER BY p.period DESC LIMIT 1500""", (cutoff, cutoff)).fetchall()
            bonds = cur.execute("""SELECT period,val1,val2,val3,meta_json FROM macro_series
                WHERE series_key='bond_yields' AND period <= ?
                ORDER BY period DESC LIMIT 6""", (cutoff,)).fetchall()
        return ([dict(period=r[0], val1=r[1], val2=r[2], val3=r[3], meta=r[4]) for r in reversed(bonds)],
                [dict(period=r[0], val1=r[1], yield_at_close=r[2]) for r in reversed(rows)])

    def get_macro_series(self, series_key: str, limit: int = 36) -> list[dict[str, Any]]:
        with self._read_cursor() as cur:
            rows = cur.execute(
                """
                SELECT period, val1, val2, val3, meta_json, updated_at
                FROM macro_series
                WHERE series_key = ?
                ORDER BY period DESC
                LIMIT ?
                """,
                (series_key, limit),
            ).fetchall()
        out = []
        for r in reversed(rows):
            out.append({
                "period": r[0],
                "val1": r[1],
                "val2": r[2],
                "val3": r[3],
                "meta": r[4] or "",
                "updated_at": str(r[5] or ""),
            })
        return out

    def macro_series_age_hours(self, series_key: str) -> float | None:
        with self._read_cursor() as cur:
            row = cur.execute(
                "SELECT MAX(updated_at) FROM macro_series WHERE series_key = ?",
                (series_key,),
            ).fetchone()
        if not row or not row[0]:
            return None
        try:
            ts = datetime.fromisoformat(str(row[0])[:19])
        except Exception:
            return None
        return max(0.0, (datetime.now() - ts).total_seconds() / 3600.0)

    def record_research_change(self, code, kind, values):
        stamp = datetime.now().isoformat(timespec="seconds")
        with self._write_conn() as con:
            row = con.execute("SELECT payload_json FROM fundamental_ledger WHERE canonical=? AND dataset='observations'", (code,)).fetchone()
            data = json.loads(row[0]) if row else {}
            history = data.setdefault(kind, [])
            if history and {k: v for k, v in history[-1].items() if k != "at"} == values:
                return
            data[kind] = history[-7:] + [dict(values, at=stamp)]
            con.execute("INSERT OR REPLACE INTO fundamental_ledger (canonical,dataset,report_period,payload_json,updated_at) VALUES (?,'observations',?,?,?)",
                        (code, values.get("report_period", ""), json.dumps(data, separators=(",", ":"), allow_nan=False), stamp))

    def research_rows(self, codes, cutoff):
        keys = ["A:" + code for code in codes]
        result = {}
        with self._read_cursor() as cur:
            for key, dataset, payload, stamp in cur.execute(
                f"""SELECT canonical,dataset,payload_json,updated_at FROM fundamental_ledger
                    WHERE canonical IN ({",".join("?" for _ in keys)})
                    AND (dataset='observations' OR (dataset IN ('deep_f10_v1','deep_f10_v2')
                    AND length(updated_at)>=10 AND updated_at < ?)) ORDER BY dataset DESC""",
                (*keys, cutoff + "Z")):
                result.setdefault(key, []).append((dataset, payload, stamp))
        return result

    def upsert_fundamental_ledger(
        self,
        canonical: str,
        dataset: str,
        report_period: str,
        payload: dict[str, Any],
    ) -> None:
        key = str(canonical or "").strip().upper()
        ds = str(dataset or "").strip()
        if not key or not ds:
            return
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._write_conn() as con:
            con.execute(
                """
                INSERT OR REPLACE INTO fundamental_ledger
                (canonical, dataset, report_period, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (key, ds, str(report_period or ""), json.dumps(payload, ensure_ascii=False), now_s),
            )

    def get_fundamental_ledger_batch(
        self,
        canonicals: list[str],
        dataset: str = "deep_f10_v2",
        max_age_hours: float = 2160.0,
    ) -> dict[str, dict[str, Any]]:
        """单次 SQL 批量读取自选池/组合的基本面台账（<2ms，零外网），支撑看盘大厅微型投研徽章。"""
        keys = list(dict.fromkeys(str(k or "").strip().upper() for k in canonicals if k))
        ds = str(dataset or "").strip()
        if not keys or not ds:
            return {}
        placeholders = ",".join("?" for _ in keys)
        out: dict[str, dict[str, Any]] = {}
        now = datetime.now()
        with self._read_cursor() as cur:
            rows = cur.execute(
                f"SELECT canonical, report_period, payload_json, updated_at FROM fundamental_ledger WHERE dataset = ? AND canonical IN ({placeholders})",
                (ds, *keys),
            ).fetchall()
        for canon, r_period, raw, ts_raw in rows:
            if not raw:
                continue
            if max_age_hours > 0 and ts_raw:
                try:
                    if (now - datetime.fromisoformat(str(ts_raw)[:19])) > timedelta(hours=max_age_hours):
                        continue
                except Exception:
                    pass
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    data.setdefault("report_period", r_period or "")
                    out[str(canon)] = data
            except Exception:
                continue
        return out

    def get_fundamental_ledger(
        self,
        canonical: str,
        dataset: str,
        max_age_hours: float = 2160.0,
    ) -> dict[str, Any] | None:
        key = str(canonical or "").strip().upper()
        ds = str(dataset or "").strip()
        if not key or not ds:
            return None
        with self._read_cursor() as cur:
            row = cur.execute(
                "SELECT report_period, payload_json, updated_at FROM fundamental_ledger WHERE canonical = ? AND dataset = ?",
                (key, ds),
            ).fetchone()
        if not row or not row[1]:
            return None
        ts_raw = row[2]
        if max_age_hours > 0 and ts_raw:
            try:
                ts = datetime.fromisoformat(str(ts_raw)[:19])
                if (datetime.now() - ts) > timedelta(hours=max_age_hours):
                    return None
            except Exception:
                pass
        try:
            data = json.loads(row[1])
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return None

    # ---------- 龙虎榜与统一日历事实台账 ----------
    def upsert_lhb_daily_summary(self, date_str: str, payload: dict[str, Any]) -> None:
        if not date_str or not isinstance(payload, dict):
            return
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        raw = json.dumps(payload, ensure_ascii=False, default=str)
        with self._write_conn() as con:
            con.execute(
                "INSERT OR REPLACE INTO lhb_daily_summary (date, payload_json, updated_at) VALUES (?, ?, ?)",
                (str(date_str)[:10], raw, now_s),
            )

    def get_lhb_daily_summary(self, date_str: str) -> dict[str, Any] | None:
        with self._read_cursor() as cur:
            row = cur.execute(
                "SELECT payload_json, updated_at FROM lhb_daily_summary WHERE date = ?",
                (str(date_str)[:10],),
            ).fetchone()
        if not row or not row[0]:
            return None
        try:
            data = json.loads(row[0])
            if isinstance(data, dict):
                data.setdefault("_updated_at", row[1])
                return data
        except Exception:
            return None
        return None

    def get_lhb_range_summaries(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        with self._read_cursor() as cur:
            rows = cur.execute(
                "SELECT date, payload_json FROM lhb_daily_summary WHERE date >= ? AND date <= ? ORDER BY date ASC",
                (str(start_date)[:10], str(end_date)[:10]),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for d, raw in rows:
            if not raw:
                continue
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict):
                    obj.setdefault("date", d)
                    out.append(obj)
            except Exception:
                continue
        return out

    def upsert_unified_calendar(self, cache_key: str, payload: dict[str, Any]) -> None:
        if not cache_key or not isinstance(payload, dict):
            return
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        raw = json.dumps(payload, ensure_ascii=False, default=str)
        with self._write_conn() as con:
            con.execute(
                "INSERT OR REPLACE INTO unified_calendar_cache (cache_key, payload_json, updated_at) VALUES (?, ?, ?)",
                (str(cache_key), raw, now_s),
            )

    def get_unified_calendar(self, cache_key: str, max_age_sec: int = 21600) -> dict[str, Any] | None:
        with self._read_cursor() as cur:
            row = cur.execute(
                "SELECT payload_json, updated_at FROM unified_calendar_cache WHERE cache_key = ?",
                (str(cache_key),),
            ).fetchone()
        if not row or not row[0]:
            return None
        if max_age_sec > 0 and row[1]:
            try:
                ts = datetime.strptime(str(row[1])[:19], "%Y-%m-%d %H:%M:%S")
                if (datetime.now() - ts).total_seconds() > max_age_sec:
                    return None
            except Exception:
                pass
        try:
            data = json.loads(row[0])
            if isinstance(data, dict):
                return data
        except Exception:
            return None
        return None

    # ---------- 旧版 DuckDB 核验与安全清理 ----------
    def is_legacy_duckdb_verified(self) -> bool:
        try:
            with self._read_cursor() as cur:
                row = cur.execute(
                    "SELECT 1 FROM _store_meta WHERE key = 'duckdb_verified_v2' AND value = '1'"
                ).fetchone()
                return bool(row)
        except Exception:
            return False

    def cleanup_verified_legacy_duckdb(self, duckdb_path: Path | None = None) -> dict[str, Any]:
        """仅在 _store_meta 已记录 duckdb_verified_v2='1' 时安全删除旧版 market.duckdb 及其伴随文件。"""
        target = Path(duckdb_path) if duckdb_path is not None else (self.db_path.parent / DUCKDB_PATH.name)
        candidates = [target, Path(f"{target}.wal"), Path(f"{target}.tmp")]
        existing = [p for p in candidates if p.exists() and p.is_file()]
        if not existing:
            return {"cleaned": False, "reason": "not_found", "freed_mb": 0.0, "removed_files": []}
        if not self.is_legacy_duckdb_verified():
            return {"cleaned": False, "reason": "unverified", "freed_mb": 0.0, "removed_files": []}

        removed: list[str] = []
        freed_bytes = 0
        for p in existing:
            try:
                sz = p.stat().st_size
                p.unlink(missing_ok=True)
                removed.append(p.name)
                freed_bytes += sz
            except OSError as e:
                log.warning("清理旧版 DuckDB 文件 %s 失败: %s", p, e)
        return {
            "cleaned": bool(removed),
            "reason": "ok" if removed else "remove_failed",
            "freed_mb": round(freed_bytes / (1024 * 1024), 2),
            "removed_files": removed,
        }

    # ---------- 磁盘与统计 ----------
    def storage_stats(self) -> dict[str, Any]:
        def _size_mb(p: Path) -> float:
            if not p.exists():
                return 0.0
            if p.is_file():
                return round(p.stat().st_size / (1024 * 1024), 2)
            return round(sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / (1024 * 1024), 2)

        stock_n = bar_n = bar_codes = spot_n = 0
        ind_fact_days = macro_rows = fund_rows = 0
        try:
            with self._read_cursor() as cur:
                stock_n = int(cur.execute("SELECT COUNT(*) FROM stocks").fetchone()[0])
                bar_n = int(cur.execute("SELECT COUNT(*) FROM daily_bars").fetchone()[0])
                bar_codes = int(cur.execute("SELECT COUNT(DISTINCT code) FROM daily_bars").fetchone()[0])
                spot_n = int(cur.execute("SELECT COUNT(*) FROM spot_snapshot").fetchone()[0])
                ind_fact_days = int(cur.execute("SELECT COUNT(DISTINCT date) FROM industry_daily_facts").fetchone()[0])
                macro_rows = int(cur.execute("SELECT COUNT(*) FROM macro_series").fetchone()[0])
                fund_rows = int(cur.execute("SELECT COUNT(*) FROM fundamental_ledger").fetchone()[0])
        except Exception as e:
            log.debug("MarketStore storage_stats 查询异常: %s", e)

        legacy_duck = self.db_path.parent / DUCKDB_PATH.name
        legacy_duck_mb = round(_size_mb(legacy_duck) + _size_mb(Path(f"{legacy_duck}.wal")), 2)
        legacy_verified = self.is_legacy_duckdb_verified()

        sqlite_mb = _size_mb(SQLITE_PATH)
        market_db_mb = _size_mb(self.db_path)
        cache_mb = _size_mb(CACHE_DIR_DEFAULT)
        total_mb = _size_mb(DATA_DIR)
        return {
            "sqlite_mb": sqlite_mb,
            "duckdb_mb": market_db_mb,  # 兼容前端旧字段名，实际为无锁 SQLite WAL market.db
            "market_db_mb": market_db_mb,
            "market_engine": "sqlite_wal",
            "legacy_duckdb_mb": legacy_duck_mb,
            "legacy_duckdb_verified": legacy_verified,
            "cache_mb": cache_mb,
            "total_data_mb": total_mb,
            "stocks_count": stock_n,
            "daily_bars_count": bar_n,
            "cached_stock_series": bar_codes,
            "spot_snapshot_count": spot_n,
            "industry_fact_days": ind_fact_days,
            "macro_series_rows": macro_rows,
            "fundamental_ledger_rows": fund_rows,
        }


market_store = MarketStore()
