"""Phase 0 & Phase 1 固定 Fixture 基准测试与 Golden Diff 回归脚本。

用法：
  # 1. 改动前建立基线（保存 Golden JSON 与基准耗时）
  .venv/bin/python backend/tests/verify_phase1_baseline.py --record

  # 2. 改动后验证（Golden Diff 零差异 + 性能对比 + 并发/边界单测）
  .venv/bin/python backend/tests/verify_phase1_baseline.py --verify
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import shutil
import statistics
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pandas as pd

PROJ_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJ_ROOT / "backend"))

BENCH_DIR = Path("/tmp/astock_bench")
BENCH_DIR.mkdir(parents=True, exist_ok=True)
BASELINE_METRICS_FILE = BENCH_DIR / "baseline_metrics.json"

import app.config as _cfg  # noqa: E402
_cfg.DUCKDB_PATH = BENCH_DIR / "verify_phase1_market.duckdb"

IGNORE_KEYS = {
    "updated_at", "generated_at", "ts", "timestamp", "server_time", "cost_ms", "checked_at",
    "as_of", "stale", "stale_reason", "snapshot_source",
}


def _make_fixed_spot_df(n: int = 5350) -> pd.DataFrame:
    rng = np.random.default_rng(20261209)
    prefixes = ["00", "30", "60", "68", "83", "43", "92"]
    codes = [f"{prefixes[i % len(prefixes)]}{i:04d}" for i in range(n)]
    pcts = rng.normal(0.15, 4.2, size=n).round(2)
    # 注入边界值用于严格测试
    boundary_pcts = [-30.0, -29.5, -19.6, -10.0, -9.7, -5.0, -2.0, -0.01, 0.0, 0.01, 2.0, 5.0, 9.7, 10.0, 19.6, 29.5, 30.0, np.nan]
    for i, val in enumerate(boundary_pcts):
        pcts[i] = val
    return pd.DataFrame({
        "code": codes,
        "name": [f"股票{i}" for i in range(n)],
        "price": np.round(rng.uniform(5.0, 120.0, size=n), 2),
        "pct": pcts,
        "amount": np.round(rng.uniform(1e7, 5e9, size=n), 2),
        "turnover": np.round(rng.uniform(0.2, 15.0, size=n), 2),
    })


def _diff_json(a: Any, b: Any, path: str = "$", tol: float = 1e-9, diffs: list[str] | None = None) -> list[str]:
    if diffs is None:
        diffs = []
    if len(diffs) >= 20:
        return diffs
    if isinstance(a, dict) and isinstance(b, dict):
        ka, kb = set(a.keys()) - IGNORE_KEYS, set(b.keys()) - IGNORE_KEYS
        if ka != kb:
            diffs.append(f"{path}: keys mismatch only_in_a={sorted(ka - kb)} only_in_b={sorted(kb - ka)}")
            return diffs
        for k in sorted(ka):
            _diff_json(a[k], b[k], f"{path}.{k}", tol, diffs)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            diffs.append(f"{path}: len mismatch {len(a)} != {len(b)}")
            return diffs
        for i, (va, vb) in enumerate(zip(a, b)):
            _diff_json(va, vb, f"{path}[{i}]", tol, diffs)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        if math.isnan(a) and math.isnan(b):
            return diffs
        if abs(float(a) - float(b)) > tol:
            diffs.append(f"{path}: float mismatch {a} != {b}")
    else:
        if a != b:
            diffs.append(f"{path}: value mismatch {a!r} != {b!r}")
    return diffs


def bench_duckdb() -> dict[str, float]:
    from app.market_store import MarketStore

    tmp_duck = BENCH_DIR / "bench_market.duckdb"
    shutil.copy2(PROJ_ROOT / "data" / "market.duckdb", tmp_duck)
    store = MarketStore(db_path=tmp_duck)
    try:
        # 1. 50 次串行查询
        t0 = time.perf_counter()
        for _ in range(50):
            res = store.search_stocks("600519", limit=5)
            assert res and res[0]["code"] == "600519"
        serial_ms = (time.perf_counter() - t0) * 1000

        # 2. 8 线程并发 40 次查询
        t0 = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(store.search_stocks, "yh" if i % 2 else "600900", 5) for i in range(40)]
            for f in futs:
                r = f.result(timeout=15)
                assert isinstance(r, list)
        concurrent_ms = (time.perf_counter() - t0) * 1000
    finally:
        if hasattr(store, "close"):
            store.close()
        tmp_duck.unlink(missing_ok=True)
    return {"duckdb_50_serial_ms": round(serial_ms, 2), "duckdb_40_concurrent_ms": round(concurrent_ms, 2)}


def bench_breadth() -> tuple[dict[str, Any], float]:
    from app.services import cache
    from app.services.intraday_cockpit_service import _build_breadth_distribution

    fixed_df = _make_fixed_spot_df(5350)
    times: list[float] = []
    out: dict[str, Any] = {}
    with patch.object(cache, "get", side_effect=lambda k, **kw: fixed_df if k == "intraday:spot_all" else None):
        for _ in range(7):
            t0 = time.perf_counter()
            out = _build_breadth_distribution(ttl_sec=300, force=False)
            times.append((time.perf_counter() - t0) * 1000)
    return out, round(statistics.median(times), 2)


def bench_cockpit_offline() -> tuple[dict[str, Any], float]:
    from app.datasource import akshare_source as aks
    from app.services import cache, intraday_cockpit_service as ics, llm

    fixed_spot = _make_fixed_spot_df(5350)
    fixed_idx = pd.DataFrame([
        {"symbol": "sh000001", "code": "000001", "name": "上证指数", "price": 3400.0, "pct": 0.52, "amount": 5.2e11},
        {"symbol": "sz399001", "code": "399001", "name": "深证成指", "price": 10800.0, "pct": 0.78, "amount": 7.1e11},
        {"symbol": "sz399006", "code": "399006", "name": "创业板指", "price": 2250.0, "pct": 1.15, "amount": 3.4e11},
        {"symbol": "sh000300", "code": "000300", "name": "沪深300", "price": 3950.0, "pct": 0.48, "amount": 2.8e11},
    ])
    fixed_ind = pd.DataFrame([
        {"name": "半导体", "pct": 2.35, "amount": 8.5e10, "net_inflow": 3.2e9, "up": 95, "down": 15, "leader": "北方华创", "leader_pct": 5.2},
        {"name": "银行", "pct": -0.45, "amount": 4.2e10, "net_inflow": -1.1e9, "up": 8, "down": 34, "leader": "招商银行", "leader_pct": 0.3},
    ])
    def _fake_cache_get(k: str, **kw: Any) -> Any:
        if k == "intraday:spot_all":
            return fixed_spot
        return None

    fixed_phase = {
        "today": "2026-12-09",
        "is_trade_day": True,
        "is_market_open": False,
        "status_label": "已收盘",
        "benchmark_date": "2026-12-08",
    }

    with (
        patch.object(aks, "_call", side_effect=aks.SourceUnavailable("offline fixture")),
        patch.object(aks.source, "index_spot", return_value=fixed_idx),
        patch.object(aks.source, "industry_boards", return_value=fixed_ind),
        patch.object(aks.source, "spot_quotes", return_value=fixed_spot.head(30)),
        patch.object(cache, "get", side_effect=_fake_cache_get),
        patch.object(cache, "set", return_value=None),
        patch.object(llm, "available", return_value=False),
        patch.object(llm, "chat", side_effect=llm.LLMError("offline fixture")),
        patch.object(ics, "market_phase_label", return_value=fixed_phase),
        patch.object(ics, "get_prev_day_turnover_fallback", return_value=15000.0),
        patch.object(ics, "get_intraday_progress_ratio", return_value=(1.0, "closed")),
        patch.object(ics, "get_prev_day_sync_ratio", return_value=1.0),
        patch.object(ics, "get_hot_aggregation", return_value={"top10": [], "platforms": []}),
        patch.object(ics, "build_broad_etf_pulse_radar", return_value={"items": []}),
        patch.object(ics, "fetch_external_asia_us_env", return_value=[]),
        patch.object(ics, "_fetch_overseas_intraday", return_value=[]),
    ):
        times: list[float] = []
        out: dict[str, Any] = {}
        for _ in range(3):
            t0 = time.perf_counter()
            out = ics.get_intraday_cockpit(force=False)
            times.append((time.perf_counter() - t0) * 1000)
    return out, round(statistics.median(times), 2)


def bench_review_snapshot() -> tuple[dict[str, Any], float]:
    from sqlalchemy import desc, select
    from app.datasource import akshare_source as aks
    from app.db import Report, SessionLocal
    from app.services.review_service import build_market_review_data

    # 固定选取已有完整历史快照（优先 2026-12-08，避免被当日未收盘/空记录干扰）
    with SessionLocal() as s:
        row = s.execute(
            select(Report)
            .where(Report.kind == "market_review", Report.ref == "daily", Report.date <= "2026-12-08")
            .order_by(desc(Report.date))
            .limit(1)
        ).scalar_one_or_none()
    if not row:
        return {"empty": True}, 0.0
    target_date = row.date
    times: list[float] = []
    out: dict[str, Any] = {}
    with patch.object(aks, "_call", side_effect=aks.SourceUnavailable("offline fixture")):
        for _ in range(5):
            t0 = time.perf_counter()
            out = build_market_review_data(target_date=target_date, force=False)
            times.append((time.perf_counter() - t0) * 1000)
    return out, round(statistics.median(times), 2)


def bench_morning_cached() -> tuple[dict[str, Any], float]:
    from app.datasource import akshare_source as aks
    from app.services import cache, llm, morning_brief_service as mb
    from app.services import morning_news_curator as mnc

    with (
        patch.object(aks, "_call", side_effect=aks.SourceUnavailable("offline fixture")),
        patch.object(mb, "_fetch_overseas_intraday", return_value=[]),
        patch.object(mnc, "get_curated_morning_news_with_status", return_value=([], {"status": "mock"})),
        patch.object(cache, "get", return_value=None),
        patch.object(cache, "set", return_value=None),
        patch.object(llm, "available", return_value=False),
        patch.object(llm, "chat", side_effect=llm.LLMError("offline fixture")),
    ):
        times: list[float] = []
        out: dict[str, Any] = {}
        for _ in range(3):
            t0 = time.perf_counter()
            out = mb.get_morning_brief_workspace(force=False)
            times.append((time.perf_counter() - t0) * 1000)
    return out, round(statistics.median(times), 2)


def run_all(mode: str) -> None:
    print(f"=== Running Phase 1 Benchmark ({mode}) ===")
    duck_metrics = bench_duckdb()
    breadth_out, breadth_ms = bench_breadth()
    cockpit_out, cockpit_ms = bench_cockpit_offline()
    review_out, review_ms = bench_review_snapshot()
    morning_out, morning_ms = bench_morning_cached()

    metrics = {
        **duck_metrics,
        "breadth_5350_p50_ms": breadth_ms,
        "cockpit_offline_p50_ms": cockpit_ms,
        "review_snapshot_p50_ms": review_ms,
        "morning_workspace_p50_ms": morning_ms,
    }
    print("Metrics:", json.dumps(metrics, indent=2, ensure_ascii=False))

    snapshots = {
        "breadth": breadth_out,
        "cockpit": cockpit_out,
        "review": review_out,
        "morning": morning_out,
    }

    if mode == "record":
        BASELINE_METRICS_FILE.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
        for name, data in snapshots.items():
            (BENCH_DIR / f"golden_{name}.json").write_text(
                json.dumps(data, ensure_ascii=False, sort_keys=True, default=str),
                encoding="utf-8",
            )
        print(f"Saved golden snapshots & baseline metrics to {BENCH_DIR}")
    else:
        assert BASELINE_METRICS_FILE.exists(), "Baseline metrics not found; run --record first."
        base_metrics = json.loads(BASELINE_METRICS_FILE.read_text(encoding="utf-8"))
        all_ok = True
        for name, data in snapshots.items():
            golden_path = BENCH_DIR / f"golden_{name}.json"
            golden = json.loads(golden_path.read_text(encoding="utf-8"))
            cur_norm = json.loads(json.dumps(data, ensure_ascii=False, sort_keys=True, default=str))
            diffs = _diff_json(golden, cur_norm)
            if diffs:
                all_ok = False
                print(f"[FAIL] Golden Diff for {name}:")
                for d in diffs[:10]:
                    print("  ", d)
            else:
                print(f"[PASS] Golden Diff for {name}: 0 differences")

        print("\n=== Before vs After Comparison ===")
        for k, after_v in metrics.items():
            before_v = base_metrics.get(k, 0)
            ratio = before_v / after_v if after_v > 0 else 0
            print(f"  {k:28s}: {before_v:8.2f} ms -> {after_v:8.2f} ms ({ratio:6.2f}x)")

        if not all_ok:
            sys.exit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.record:
        run_all("record")
    elif args.verify:
        run_all("verify")
    else:
        parser.error("Specify --record or --verify")
