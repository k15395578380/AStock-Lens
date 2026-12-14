"""周期研报 V2 真实数据副本性能基准脚本（绝不修改生产库）。"""
from __future__ import annotations

import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    src_data = root / "data"
    tmp_dir = Path(tempfile.mkdtemp(prefix="astock_bench_v2_"))
    try:
        for fn in ("market.db", "app.db"):
            if (src_data / fn).exists():
                shutil.copy2(src_data / fn, tmp_dir / fn)
        os.environ["ASTOCK_DATA_DIR"] = str(tmp_dir)
        sys.path.insert(0, str(root / "backend"))

        from fastapi.testclient import TestClient
        from app.db import init_db
        from app.main import app
        from app.services import pdf_export_service, periodic_report_service

        init_db()
        periodic_report_service.invalidate_periodic_cache()

        def _p95(vals: list[float]) -> float:
            s = sorted(vals)
            return round(s[min(len(s) - 1, int(len(s) * 0.95))], 2)

        # 预热一次交易日历离线兜底，避免首次冷算混入一次性离线探测耗时
        periodic_report_service.resolve_natural_period_bounds("weekly")

        # 1. 纯本地冷算（无快照、无读缓存、0 外网）
        cold_ms: dict[str, float] = {}
        for g in ("weekly", "monthly", "annual"):
            samples = []
            for _ in range(7):
                periodic_report_service.invalidate_periodic_cache()
                t0 = time.perf_counter()
                ws = periodic_report_service.get_periodic_report_workspace(granularity=g, force=True)
                samples.append((time.perf_counter() - t0) * 1000.0)
            cold_ms[g] = _p95(samples)

        # 2. 预计算写入版本化快照 -> 测量快照读取 P95（绕过内存缓存）
        periodic_report_service.precompute_periodic_snapshots(granularities=("weekly", "monthly", "annual"))
        snap_ms: dict[str, float] = {}
        for g in ("weekly", "monthly", "annual"):
            samples = []
            for _ in range(15):
                periodic_report_service.invalidate_periodic_cache()
                t0 = time.perf_counter()
                ws = periodic_report_service.get_periodic_report_workspace(granularity=g, force=False)
                assert ws["fact_snapshot"]["source"] == "versioned_snapshot"
                samples.append((time.perf_counter() - t0) * 1000.0)
            snap_ms[g] = _p95(samples)

        # 3. 前置轻量 ETag 304 P95
        client = TestClient(app)
        etag_ms: dict[str, float] = {}
        for g in ("weekly", "monthly", "annual"):
            r0 = client.get(f"/api/periodic-reports?granularity={g}")
            assert r0.status_code == 200
            etag = r0.headers["etag"]
            samples = []
            for _ in range(20):
                t0 = time.perf_counter()
                r = client.get(f"/api/periodic-reports?granularity={g}", headers={"If-None-Match": etag})
                assert r.status_code == 304
                samples.append((time.perf_counter() - t0) * 1000.0)
            etag_ms[g] = _p95(samples)

        # 4. AI 极简事实包 Prompt 字符数对比（V1 基线: weekly 11838 / monthly 7831 / annual 9170）
        prompt_chars: dict[str, int] = {}
        for g in ("weekly", "monthly", "annual"):
            ctx = periodic_report_service._prepare_ai_inputs(g, None, "")
            prompt_chars[g] = len(ctx["sys_prompt"]) + len(ctx["user_content"])

        # 5. PDF 磁盘缓存命中 P95
        fake_pdf = b"%PDF-1.4\n" + b"A" * 80_000
        pdf_dir = tmp_dir / "pdf_cache_bench"
        with (
            patch.object(pdf_export_service, "_pdf_cache_dir", return_value=pdf_dir),
            patch.object(pdf_export_service, "_render_uncached", return_value=(fake_pdf, "mock_chrome")),
        ):
            pdf_export_service.render_html_to_pdf_bytes("<html><body>bench</body></html>", template_ver="classic")
            pdf_samples = []
            for _ in range(30):
                t0 = time.perf_counter()
                b, eng = pdf_export_service.render_html_to_pdf_bytes("<html><body>bench</body></html>", template_ver="classic")
                assert eng == "disk_cache"
                pdf_samples.append((time.perf_counter() - t0) * 1000.0)
            pdf_hit_p95 = _p95(pdf_samples)

        print("=== Periodic Reports V2 Real-DB Benchmark ===")
        print(f"Pure Local Compute P95 (ms):   {cold_ms}")
        print(f"Versioned Snapshot P95 (ms):   {snap_ms}")
        print(f"Early ETag 304 P95 (ms):       {etag_ms}")
        print(f"AI Prompt Chars (sys+user):    {prompt_chars}")
        print(f"PDF Disk Cache Hit P95 (ms):   {pdf_hit_p95}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
