"""DuckDB 行情与基础字典时序仓库。
设计要点：
- 本地免安装、列式压缩，几万条 K 线与全市场快照仅占数 MB，8GB 内存友好。
- 预置核心关注标的字典（银行、长江电力、半导体链、代表性龙头），即使首次离线启动也可秒搜。
- 支持拼音首字母检索（如 cjdl -> 600900 长江电力）。
"""
from __future__ import annotations

import atexit
from contextlib import contextmanager
import json
import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import duckdb
import pandas as pd
from pypinyin import Style, lazy_pinyin

from .config import CACHE_DIR_DEFAULT, DATA_DIR, DUCKDB_PATH, SQLITE_PATH

log = logging.getLogger(__name__)

_db_lock = threading.RLock()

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


class MarketStore:
    def __init__(self, db_path: Path = DUCKDB_PATH) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self._con: duckdb.DuckDBPyConnection | None = None
        atexit.register(self.close)
        self._init_schema()

    def _get_con(self) -> duckdb.DuckDBPyConnection:
        with self._lock:
            if self._con is None:
                self._con = duckdb.connect(str(self.db_path))
            return self._con

    @contextmanager
    def _read_cursor(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """派生轻量线程独立游标用于无锁并发读（DuckDB 官方推荐的多线程读模式）。"""
        with self._lock:
            con = self._get_con()
            cur = con.cursor()
        try:
            yield cur
        finally:
            try:
                cur.close()
            except Exception:
                pass

    @contextmanager
    def _write_conn(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """持锁串行化写操作，保证并发写安全。"""
        with self._lock:
            yield self._get_con()

    def close(self) -> None:
        with self._lock:
            if self._con is not None:
                try:
                    self._con.close()
                except Exception:
                    pass
                self._con = None

    def _init_schema(self) -> None:
        with self._write_conn() as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS stocks (
                    code VARCHAR PRIMARY KEY,
                    name VARCHAR,
                    pinyin VARCHAR,
                    board_type VARCHAR,
                    updated_at TIMESTAMP
                );
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS daily_bars (
                    code VARCHAR,
                    date VARCHAR,
                    open DOUBLE,
                    high DOUBLE,
                    low DOUBLE,
                    close DOUBLE,
                    volume DOUBLE,
                    amount DOUBLE,
                    pct DOUBLE,
                    turnover DOUBLE,
                    PRIMARY KEY (code, date)
                );
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS spot_snapshot (
                    code VARCHAR PRIMARY KEY,
                    name VARCHAR,
                    price DOUBLE,
                    pct DOUBLE,
                    chg DOUBLE,
                    open DOUBLE,
                    high DOUBLE,
                    low DOUBLE,
                    pre_close DOUBLE,
                    volume DOUBLE,
                    amount DOUBLE,
                    turnover DOUBLE,
                    vol_ratio DOUBLE,
                    pe DOUBLE,
                    pb DOUBLE,
                    mkt_cap DOUBLE,
                    float_cap DOUBLE,
                    updated_date VARCHAR,
                    updated_at TIMESTAMP
                );
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS quant_bars (
                    code VARCHAR,
                    adjust VARCHAR,
                    date VARCHAR,
                    open DOUBLE,
                    high DOUBLE,
                    low DOUBLE,
                    close DOUBLE,
                    volume DOUBLE,
                    amount DOUBLE,
                    pct DOUBLE,
                    turnover DOUBLE,
                    PRIMARY KEY (code, adjust, date)
                );
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS market_daily_facts (
                    date VARCHAR PRIMARY KEY,
                    sh_close DOUBLE,
                    sh_pct DOUBLE,
                    sz_pct DOUBLE,
                    cy_pct DOUBLE,
                    hs300_close DOUBLE,
                    hs300_pct DOUBLE,
                    kc50_pct DOUBLE,
                    total_turnover_yi DOUBLE,
                    up_count INTEGER,
                    down_count INTEGER,
                    limit_up INTEGER,
                    limit_down INTEGER,
                    sentiment_temp INTEGER,
                    hs300_pe DOUBLE,
                    cn10y_yield DOUBLE,
                    erp_pct DOUBLE,
                    margin_balance_yi DOUBLE,
                    updated_at TIMESTAMP
                );
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS industry_daily_facts (
                    date VARCHAR,
                    board_name VARCHAR,
                    l1_name VARCHAR,
                    pct DOUBLE,
                    amount_yi DOUBLE,
                    net_inflow_yi DOUBLE,
                    up_count INTEGER,
                    down_count INTEGER,
                    leader VARCHAR,
                    leader_pct DOUBLE,
                    crowding_pct DOUBLE,
                    updated_at TIMESTAMP,
                    PRIMARY KEY (date, board_name)
                );
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS macro_series (
                    series_key VARCHAR,
                    period VARCHAR,
                    val1 DOUBLE,
                    val2 DOUBLE,
                    val3 DOUBLE,
                    meta_json VARCHAR,
                    updated_at TIMESTAMP,
                    PRIMARY KEY (series_key, period)
                );
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS fundamental_ledger (
                    canonical VARCHAR,
                    dataset VARCHAR,
                    report_period VARCHAR,
                    payload_json VARCHAR,
                    updated_at TIMESTAMP,
                    PRIMARY KEY (canonical, dataset)
                );
            """)
            now = datetime.now()
            rows = [(c, n, make_pinyin(n), classify_board(c, n), now) for c, n in SEED_STOCKS]
            con.executemany(
                "INSERT OR IGNORE INTO stocks (code, name, pinyin, board_type, updated_at) VALUES (?, ?, ?, ?, ?)",
                rows,
            )

    # ---------- 股票字典与拼音搜索 ----------
    def upsert_stocks(self, df: pd.DataFrame) -> int:
        if df is None or df.empty:
            return 0
        work = df[["code", "name"]].dropna().drop_duplicates(subset=["code"]).copy()
        work["code"] = work["code"].astype(str).str.zfill(6)
        work["name"] = work["name"].astype(str).str.strip()
        work["pinyin"] = work["name"].map(make_pinyin)
        work["board_type"] = [classify_board(c, n) for c, n in zip(work["code"], work["name"])]
        work["updated_at"] = datetime.now()
        with self._write_conn() as con:
            con.register("tmp_stocks", work)
            try:
                con.execute("""
                    INSERT OR REPLACE INTO stocks (code, name, pinyin, board_type, updated_at)
                    SELECT code, name, pinyin, board_type, updated_at FROM tmp_stocks
                """)
            finally:
                con.unregister("tmp_stocks")
            return len(work)

    def search_stocks(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            with self._read_cursor() as cur:
                rows = cur.execute(
                    "SELECT code, name, pinyin, board_type FROM stocks ORDER BY code LIMIT ?",
                    [limit],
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
                [q, ql, ql, prefix_pat, prefix_pat, prefix_pat, like_pat, like_pat, like_pat, limit],
            ).fetchall()
            return [
                {"code": r[0], "name": r[1], "pinyin": r[2], "board_type": r[3]}
                for r in rows
            ]

    def get_stock_meta(self, code: str) -> dict[str, Any] | None:
        c = str(code).zfill(6)
        with self._read_cursor() as cur:
            row = cur.execute(
                "SELECT code, name, pinyin, board_type FROM stocks WHERE code = ?", [c]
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
        work = work[cols].drop_duplicates(subset=["code"]).copy()
        work["updated_date"] = trade_date
        work["updated_at"] = datetime.now()
        with self._write_conn() as con:
            con.register("tmp_spot", work)
            try:
                con.execute("""
                    INSERT OR REPLACE INTO spot_snapshot
                    SELECT * FROM tmp_spot
                """)
            finally:
                con.unregister("tmp_spot")
            return len(work)

    def get_spot_snapshot(self, codes: list[str] | None = None) -> pd.DataFrame:
        with self._read_cursor() as cur:
            if codes:
                norm = [str(c).zfill(6) for c in codes]
                placeholders = ",".join(["?"] * len(norm))
                return cur.execute(
                    f"SELECT * FROM spot_snapshot WHERE code IN ({placeholders})", norm
                ).fetchdf()
            return cur.execute("SELECT * FROM spot_snapshot").fetchdf()

    # ---------- 日线 K 线存储 ----------
    def save_daily_bars(self, code: str, df: pd.DataFrame) -> int:
        if df is None or df.empty:
            return 0
        c = str(code).zfill(6)
        cols = ["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"]
        work = df.copy()
        for col in cols:
            if col not in work.columns:
                work[col] = None
        work["code"] = c
        work["date"] = pd.to_datetime(work["date"]).dt.strftime("%Y-%m-%d")
        for num_col in cols[1:]:
            work[num_col] = pd.to_numeric(work[num_col], errors="coerce")
        work = work[["code"] + cols].dropna(subset=["date", "close"]).drop_duplicates(subset=["code", "date"])
        with self._write_conn() as con:
            con.register("tmp_bars", work)
            try:
                con.execute("""
                    INSERT OR REPLACE INTO daily_bars
                    SELECT code, date, open, high, low, close, volume, amount, pct, turnover
                    FROM tmp_bars
                """)
            finally:
                con.unregister("tmp_bars")
            return len(work)

    def get_daily_bars(self, code: str, start: str = "2020-01-01", end: str = "2099-12-31") -> pd.DataFrame:
        c = str(code).zfill(6)
        with self._read_cursor() as cur:
            return cur.execute(
                """
                SELECT date, open, high, low, close, volume, amount, pct, turnover
                FROM daily_bars
                WHERE code = ? AND date >= ? AND date <= ?
                ORDER BY date ASC
                """,
                [c, start, end],
            ).fetchdf()

    def last_bar_date(self, code: str) -> str | None:
        c = str(code).zfill(6)
        with self._read_cursor() as cur:
            row = cur.execute("SELECT MAX(date) FROM daily_bars WHERE code = ?", [c]).fetchone()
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
        work["code"] = c
        work["adjust"] = adj
        work["date"] = pd.to_datetime(work["date"]).dt.strftime("%Y-%m-%d")
        for num_col in cols[1:]:
            work[num_col] = pd.to_numeric(work[num_col], errors="coerce")
        work = work[["code", "adjust"] + cols].dropna(subset=["date", "close"]).drop_duplicates(subset=["code", "adjust", "date"])
        with self._write_conn() as con:
            con.register("tmp_qbars", work)
            try:
                con.execute("""
                    INSERT OR REPLACE INTO quant_bars
                    SELECT code, adjust, date, open, high, low, close, volume, amount, pct, turnover
                    FROM tmp_qbars
                """)
            finally:
                con.unregister("tmp_qbars")
            return len(work)

    def get_quant_bars(self, code: str, adjust: str = "hfq", start: str = "2018-01-01", end: str = "2099-12-31") -> pd.DataFrame:
        c = str(code).zfill(6)
        adj = (adjust or "hfq").lower()
        with self._read_cursor() as cur:
            return cur.execute(
                """
                SELECT date, open, high, low, close, volume, amount, pct, turnover
                FROM quant_bars
                WHERE code = ? AND adjust = ? AND date >= ? AND date <= ?
                ORDER BY date ASC
                """,
                [c, adj, start, end],
            ).fetchdf()

    def quant_bar_bounds(self, code: str, adjust: str = "hfq") -> tuple[str | None, str | None, int]:
        c = str(code).zfill(6)
        adj = (adjust or "hfq").lower()
        with self._read_cursor() as cur:
            row = cur.execute(
                "SELECT MIN(date), MAX(date), COUNT(*) FROM quant_bars WHERE code = ? AND adjust = ?",
                [c, adj],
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
        vals = [dt] + [fact.get(c) for c in cols[1:]] + [datetime.now()]
        placeholders = ",".join("?" for _ in vals)
        with self._write_conn() as con:
            con.execute(
                f"INSERT OR REPLACE INTO market_daily_facts ({','.join(cols)}, updated_at) VALUES ({placeholders})",
                vals,
            )

    def get_market_daily_facts(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        with self._read_cursor() as cur:
            df = cur.execute(
                """
                SELECT date, sh_close, sh_pct, sz_pct, cy_pct, hs300_close, hs300_pct, kc50_pct,
                       total_turnover_yi, up_count, down_count, limit_up, limit_down, sentiment_temp,
                       hs300_pe, cn10y_yield, erp_pct, margin_balance_yi
                FROM market_daily_facts
                WHERE date >= ? AND date <= ?
                ORDER BY date ASC
                """,
                [start_date, end_date],
            ).fetchdf()
        return df.to_dict("records") if df is not None and not df.empty else []

    def upsert_industry_daily_facts(self, date_str: str, rows: list[dict[str, Any]]) -> int:
        dt = str(date_str or "")[:10]
        if not dt or not rows:
            return 0
        now = datetime.now()
        clean_rows = []
        for r in rows:
            bn = str(r.get("board_name") or r.get("name") or "").strip()
            if not bn:
                continue
            clean_rows.append((
                dt,
                bn,
                str(r.get("l1_name") or "").strip(),
                r.get("pct"),
                r.get("amount_yi"),
                r.get("net_inflow_yi"),
                int(r.get("up_count") or r.get("up") or 0),
                int(r.get("down_count") or r.get("down") or 0),
                str(r.get("leader") or "").strip(),
                r.get("leader_pct"),
                r.get("crowding_pct"),
                now,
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
        """DuckDB 毫秒级全量 90 行业区间复利上卷（彻底消除周五幸存者偏差）。"""
        with self._read_cursor() as cur:
            cov = cur.execute(
                """
                SELECT COUNT(DISTINCT date) AS days_cnt,
                       COUNT(DISTINCT board_name) AS boards_cnt,
                       MIN(date) AS min_dt,
                       MAX(date) AS max_dt
                FROM industry_daily_facts
                WHERE date >= ? AND date <= ?
                """,
                [start_date, end_date],
            ).fetchone()
            days_cnt = int(cov[0] or 0) if cov else 0
            boards_cnt = int(cov[1] or 0) if cov else 0
            if days_cnt == 0:
                return {"days_count": 0, "boards_count": 0, "items": []}

            df = cur.execute(
                """
                SELECT
                    board_name AS name,
                    MAX(l1_name) AS l1_name,
                    COUNT(*) AS sample_days,
                    ROUND((EXP(SUM(LN(GREATEST(0.5, 1.0 + COALESCE(pct, 0.0) / 100.0)))) - 1.0) * 100.0, 2) AS period_pct,
                    SUM(CASE WHEN pct > 0 THEN 1 ELSE 0 END) AS up_days,
                    ROUND(AVG(amount_yi), 1) AS avg_amount_yi,
                    ROUND(SUM(COALESCE(net_inflow_yi, 0.0)), 2) AS sum_net_inflow_yi,
                    ROUND(AVG(crowding_pct), 2) AS avg_crowding_pct,
                    ROUND(MAX(crowding_pct), 2) AS max_crowding_pct
                FROM industry_daily_facts
                WHERE date >= ? AND date <= ?
                GROUP BY board_name
                ORDER BY period_pct DESC
                """,
                [start_date, end_date],
            ).fetchdf()
        items = df.to_dict("records") if df is not None and not df.empty else []
        return {
            "days_count": days_cnt,
            "boards_count": boards_cnt,
            "min_date": cov[2] if cov else None,
            "max_date": cov[3] if cov else None,
            "items": items,
        }

    def upsert_macro_series(self, series_key: str, rows: list[dict[str, Any]]) -> int:
        if not series_key or not rows:
            return 0
        now = datetime.now()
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
                r.get("val1"),
                r.get("val2"),
                r.get("val3"),
                meta_s,
                now,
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
                [series_key, limit],
            ).fetchall()
        out = []
        for r in reversed(rows):
            out.append({
                "period": r[0],
                "val1": r[1],
                "val2": r[2],
                "val3": r[3],
                "meta": r[4] or "",
                "updated_at": r[5].strftime("%Y-%m-%d %H:%M:%S") if hasattr(r[5], "strftime") else str(r[5] or ""),
            })
        return out

    def macro_series_age_hours(self, series_key: str) -> float | None:
        with self._read_cursor() as cur:
            row = cur.execute(
                "SELECT MAX(updated_at) FROM macro_series WHERE series_key = ?",
                [series_key],
            ).fetchone()
        if not row or not row[0]:
            return None
        ts = row[0]
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts)
            except Exception:
                return None
        return max(0.0, (datetime.now() - ts).total_seconds() / 3600.0)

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
        with self._write_conn() as con:
            con.execute(
                """
                INSERT OR REPLACE INTO fundamental_ledger
                (canonical, dataset, report_period, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                [key, ds, str(report_period or ""), json.dumps(payload, ensure_ascii=False), datetime.now()],
            )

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
                [key, ds],
            ).fetchone()
        if not row or not row[1]:
            return None
        ts = row[2]
        if max_age_hours > 0 and ts is not None:
            if isinstance(ts, str):
                try:
                    ts = datetime.fromisoformat(ts)
                except Exception:
                    ts = None
            if ts is not None and (datetime.now() - ts) > timedelta(hours=max_age_hours):
                return None
        try:
            data = json.loads(row[1])
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return None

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
            log.debug("DuckDB storage_stats 查询跳过（可能存在并发进程锁）: %s", e)

        sqlite_mb = _size_mb(SQLITE_PATH)
        duckdb_mb = _size_mb(self.db_path)
        cache_mb = _size_mb(CACHE_DIR_DEFAULT)
        total_mb = _size_mb(DATA_DIR)
        return {
            "sqlite_mb": sqlite_mb,
            "duckdb_mb": duckdb_mb,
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
