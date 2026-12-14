"""Offline workbench benchmark. Use the same --date and data directory for both revisions."""
import argparse
import os
import resource
import shutil
import socket
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def benchmark(directory, day):
    os.environ["ASTOCK_DATA_DIR"] = str(directory)
    for name in ("app.db", "market.db"):
        source = sqlite3.connect(f"file:{ROOT}/data/{name}?mode=ro", uri=True)
        target = sqlite3.connect(directory / name)
        try:
            source.backup(target)
        finally:
            source.close()
            target.close()
    if (ROOT / "data/market.duckdb").exists():
        shutil.copy2(ROOT / "data/market.duckdb", directory)
    sys.path.insert(0, str(ROOT / "backend"))
    from app.services import periodic_report_service as reports

    for g in ("weekly", "monthly", "annual"):
        reports.get_periodic_report_workspace(g, day, force=True)
        for mode in ("live", "warm"):
            values, cpu = [], []
            for _ in range(41):
                if mode == "live":
                    reports.invalidate_periodic_cache()
                start, process = time.perf_counter(), time.process_time()
                result = reports.get_periodic_report_workspace(g, day, force=mode == "live")
                values.append((time.perf_counter() - start) * 1000)
                cpu.append((time.process_time() - process) * 1000)
            print(g, result["period_end"], mode, "ms P50/P95 CPU-median",
                  *(round(v, 3) for v in (statistics.median(values[1:]), sorted(values[1:])[37], statistics.median(cpu[1:]))))
        ctx = reports._prepare_ai_inputs(g, day, "")
        print("input characters", len(ctx["sys_prompt"]) + len(ctx["user_content"]))
    print("ru_maxrss (platform units)", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, patch.object(socket.socket, "connect", side_effect=OSError("offline")):
        benchmark(Path(folder), args.date)
