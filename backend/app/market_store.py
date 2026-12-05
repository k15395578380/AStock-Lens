"""DuckDB 行情与基础字典时序仓库。
设计要点：
- 本地免安装、列式压缩，几万条 K 线与全市场快照仅占数 MB，8GB 内存友好。
- 预置核心关注标的字典（银行、长江电力、半导体链、代表性龙头），即使首次离线启动也可秒搜。
- 支持拼音首字母检索（如 cjdl -> 600900 长江电力）。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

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
        self._init_schema()

    def _connect(self) -> duckdb.DuckDBPyConnection:
        return duckdb.connect(str(self.db_path))

    def _init_schema(self) -> None:
        with _db_lock:
            con = self._connect()
            try:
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
                now = datetime.now()
                rows = [(c, n, make_pinyin(n), classify_board(c, n), now) for c, n in SEED_STOCKS]
                con.executemany(
                    "INSERT OR IGNORE INTO stocks (code, name, pinyin, board_type, updated_at) VALUES (?, ?, ?, ?, ?)",
                    rows,
                )
            finally:
                con.close()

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
        with _db_lock:
            con = self._connect()
            try:
                con.register("tmp_stocks", work)
                con.execute("""
                    INSERT OR REPLACE INTO stocks (code, name, pinyin, board_type, updated_at)
                    SELECT code, name, pinyin, board_type, updated_at FROM tmp_stocks
                """)
                return len(work)
            finally:
                con.close()

    def search_stocks(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            with _db_lock:
                con = self._connect()
                try:
                    df = con.execute(
                        "SELECT code, name, pinyin, board_type FROM stocks ORDER BY code LIMIT ?",
                        [limit],
                    ).fetchdf()
                    return df.to_dict(orient="records")
                finally:
                    con.close()
        ql = q.lower()
        like_pat = f"%{ql}%"
        prefix_pat = f"{ql}%"
        with _db_lock:
            con = self._connect()
            try:
                df = con.execute(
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
                ).fetchdf()
                return [
                    {"code": r["code"], "name": r["name"], "pinyin": r["pinyin"], "board_type": r["board_type"]}
                    for _, r in df.iterrows()
                ]
            finally:
                con.close()

    def get_stock_meta(self, code: str) -> dict[str, Any] | None:
        c = str(code).zfill(6)
        with _db_lock:
            con = self._connect()
            try:
                row = con.execute(
                    "SELECT code, name, pinyin, board_type FROM stocks WHERE code = ?", [c]
                ).fetchone()
                if row:
                    return {"code": row[0], "name": row[1], "pinyin": row[2], "board_type": row[3]}
                return None
            finally:
                con.close()

    def stock_count(self) -> int:
        with _db_lock:
            con = self._connect()
            try:
                return int(con.execute("SELECT COUNT(*) FROM stocks").fetchone()[0])
            finally:
                con.close()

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
        with _db_lock:
            con = self._connect()
            try:
                con.register("tmp_spot", work)
                con.execute("""
                    INSERT OR REPLACE INTO spot_snapshot
                    SELECT * FROM tmp_spot
                """)
                return len(work)
            finally:
                con.close()

    def get_spot_snapshot(self, codes: list[str] | None = None) -> pd.DataFrame:
        with _db_lock:
            con = self._connect()
            try:
                if codes:
                    norm = [str(c).zfill(6) for c in codes]
                    placeholders = ",".join(["?"] * len(norm))
                    return con.execute(
                        f"SELECT * FROM spot_snapshot WHERE code IN ({placeholders})", norm
                    ).fetchdf()
                return con.execute("SELECT * FROM spot_snapshot").fetchdf()
            finally:
                con.close()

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
        with _db_lock:
            con = self._connect()
            try:
                con.register("tmp_bars", work)
                con.execute("""
                    INSERT OR REPLACE INTO daily_bars
                    SELECT code, date, open, high, low, close, volume, amount, pct, turnover
                    FROM tmp_bars
                """)
                return len(work)
            finally:
                con.close()

    def get_daily_bars(self, code: str, start: str = "2020-01-01", end: str = "2099-12-31") -> pd.DataFrame:
        c = str(code).zfill(6)
        with _db_lock:
            con = self._connect()
            try:
                return con.execute(
                    """
                    SELECT date, open, high, low, close, volume, amount, pct, turnover
                    FROM daily_bars
                    WHERE code = ? AND date >= ? AND date <= ?
                    ORDER BY date ASC
                    """,
                    [c, start, end],
                ).fetchdf()
            finally:
                con.close()

    def last_bar_date(self, code: str) -> str | None:
        c = str(code).zfill(6)
        with _db_lock:
            con = self._connect()
            try:
                row = con.execute("SELECT MAX(date) FROM daily_bars WHERE code = ?", [c]).fetchone()
                return row[0] if row and row[0] else None
            finally:
                con.close()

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
        with _db_lock:
            con = self._connect()
            try:
                con.register("tmp_qbars", work)
                con.execute("""
                    INSERT OR REPLACE INTO quant_bars
                    SELECT code, adjust, date, open, high, low, close, volume, amount, pct, turnover
                    FROM tmp_qbars
                """)
                return len(work)
            finally:
                con.close()

    def get_quant_bars(self, code: str, adjust: str = "hfq", start: str = "2018-01-01", end: str = "2099-12-31") -> pd.DataFrame:
        c = str(code).zfill(6)
        adj = (adjust or "hfq").lower()
        with _db_lock:
            con = self._connect()
            try:
                return con.execute(
                    """
                    SELECT date, open, high, low, close, volume, amount, pct, turnover
                    FROM quant_bars
                    WHERE code = ? AND adjust = ? AND date >= ? AND date <= ?
                    ORDER BY date ASC
                    """,
                    [c, adj, start, end],
                ).fetchdf()
            finally:
                con.close()

    def quant_bar_bounds(self, code: str, adjust: str = "hfq") -> tuple[str | None, str | None, int]:
        c = str(code).zfill(6)
        adj = (adjust or "hfq").lower()
        with _db_lock:
            con = self._connect()
            try:
                row = con.execute(
                    "SELECT MIN(date), MAX(date), COUNT(*) FROM quant_bars WHERE code = ? AND adjust = ?",
                    [c, adj],
                ).fetchone()
                if row and row[2]:
                    return row[0], row[1], int(row[2])
                return None, None, 0
            finally:
                con.close()

    # ---------- 磁盘与统计 ----------
    def storage_stats(self) -> dict[str, Any]:
        def _size_mb(p: Path) -> float:
            if not p.exists():
                return 0.0
            if p.is_file():
                return round(p.stat().st_size / (1024 * 1024), 2)
            return round(sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / (1024 * 1024), 2)

        stock_n = bar_n = bar_codes = spot_n = 0
        try:
            with _db_lock:
                con = self._connect()
                try:
                    stock_n = int(con.execute("SELECT COUNT(*) FROM stocks").fetchone()[0])
                    bar_n = int(con.execute("SELECT COUNT(*) FROM daily_bars").fetchone()[0])
                    bar_codes = int(con.execute("SELECT COUNT(DISTINCT code) FROM daily_bars").fetchone()[0])
                    spot_n = int(con.execute("SELECT COUNT(*) FROM spot_snapshot").fetchone()[0])
                finally:
                    con.close()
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
        }


market_store = MarketStore()
