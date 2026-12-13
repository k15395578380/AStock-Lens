"""从只读旧库按主键补缺。已有值以 SQLite 为准，整批核验后才提交。"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

TABLES = (
    "stocks", "daily_bars", "spot_snapshot", "quant_bars",
    "market_daily_facts", "industry_daily_facts", "macro_series", "fundamental_ledger",
)
MARKER = "duckdb_verified_v2"


def _normalize(value):
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    return value


def reconcile(con: sqlite3.Connection, path: Path) -> dict[str, int]:
    """调用方负责提交和回滚。仅在首次升级时扫描旧库，避免重启复活已清理的数据。"""
    if not path.is_file() or con.execute(
        "SELECT 1 FROM _store_meta WHERE key=? AND value='1'", (MARKER,)
    ).fetchone():
        return {}

    import duckdb

    inserted = {}
    with duckdb.connect(str(path), read_only=True) as old:
        available = {row[0] for row in old.execute("SHOW TABLES").fetchall()}
        if not available.intersection(TABLES):
            raise ValueError("旧库中未找到市场表")
        for table in TABLES:
            if table not in available:
                continue
            schema = con.execute(f"PRAGMA table_info({table})").fetchall()
            cols = [r[1] for r in schema]
            keys = [r[1] for r in schema if r[5]]
            source = old.execute(f"SELECT * FROM {table}")
            names = [r[0] for r in source.description]
            if not keys or set(names) != set(cols):
                raise ValueError(f"{table} 表结构不匹配")
            key_idx = [names.index(k) for k in keys]
            marks = ",".join("?" for _ in names)
            sql = (f"INSERT INTO {table} ({','.join(names)}) VALUES ({marks}) "
                   f"ON CONFLICT ({','.join(keys)}) DO NOTHING")
            check = f"SELECT 1 FROM {table} WHERE " + " AND ".join(f"{k}=?" for k in keys)
            inserted[table] = 0
            while batch := source.fetchmany(512):
                rows = [tuple(map(_normalize, row)) for row in batch]
                inserted[table] += con.executemany(sql, rows).rowcount
                for row in rows:
                    if not con.execute(check, tuple(row[i] for i in key_idx)).fetchone():
                        raise ValueError(f"{table} 主键核验失败")
        con.execute("INSERT OR REPLACE INTO _store_meta VALUES (?, '1')", (MARKER,))
    return inserted
