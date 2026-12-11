"""Phase 2 盘中驾驶舱快照物化直出、降级容灾、智能调度与轻量 ai-brief 自动化测试。"""
from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

PROJ_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJ_ROOT / "backend"))

# 隔离 DuckDB 路径，避免与本地运行中的后端进程争抢 data/market.duckdb 文件锁
import app.config as _cfg  # noqa: E402
_cfg.DUCKDB_PATH = Path("/tmp/astock_bench/test_phase2_market.duckdb")
_cfg.DUCKDB_PATH.parent.mkdir(parents=True, exist_ok=True)

from app.main import app  # noqa: E402
from app.services import cockpit_snapshot_service as css  # noqa: E402


def _make_sample_cockpit(as_of: str = "2026-12-09 10:15:00", curve_date: str = "2026-12-09") -> dict:
    return {
        "updated_at": as_of,
        "curve_date": curve_date,
        "symbol": "sh000001",
        "symbol_name": "上证指数",
        "market_status": {"is_market_open": True, "status_label": "盘中交易"},
        "indices_bar": [
            {"symbol": "sh000001", "name": "上证指数", "price": 3405.12, "pct": 0.65, "amount_yi": 5120.5},
            {"symbol": "sz399001", "name": "深证成指", "price": 10820.3, "pct": 0.88, "amount_yi": 6890.2},
        ],
        "five_gauges": {"money_effect": {"limit_up_count": 62, "limit_down_count": 3}},
        "breadth": {"available": True, "up_total": 3520, "down_total": 1620, "flat_total": 210, "median_pct": 0.45, "buckets": []},
        "index_drivers": {"top_lifters": [], "top_draggers": [], "sector_lifters": [], "sector_draggers": []},
        "intraday_chart": {"times": ["09:30", "10:15"], "series": [], "markers": [], "timeline": []},
        "instant_brief": {"stage_verdict": "放量普涨", "key_variables": "科技领涨", "watch_signals": ["量能"], "ai_pending": True},
        "ai_pending": True,
        "saved_snapshots": [],
    }


def test_1_cache_hit_p99_under_50ms() -> None:
    css.reset_memory_snapshots_for_test()
    sample = _make_sample_cockpit("2026-12-09 10:15:00")
    with tempfile.TemporaryDirectory() as td:
        disk_path = Path(td) / "cockpit_latest_snapshot.json"
        with (
            patch.object(css, "SNAPSHOT_DISK_PATH", disk_path),
            patch.object(css, "get_intraday_cockpit", return_value=sample) as mock_fetch,
        ):
            # 预热一次
            first = css.get_cockpit_snapshot(force=False, disk_path=disk_path)
            assert first["as_of"] == "2026-12-09 10:15:00"
            assert first["stale"] is False
            assert mock_fetch.call_count == 1

            client = TestClient(app)
            latencies_ms: list[float] = []
            for _ in range(100):
                t0 = time.perf_counter()
                resp = client.get("/api/intraday/cockpit")
                latencies_ms.append((time.perf_counter() - t0) * 1000)
                assert resp.status_code == 200
                body = resp.json()
                assert body["as_of"] == "2026-12-09 10:15:00"
                assert body["stale"] is False
                assert body["snapshot_source"] == "memory"

            assert mock_fetch.call_count == 1  # 100 次请求零上游爬取
            latencies_ms.sort()
            p50 = statistics.median(latencies_ms)
            p95 = latencies_ms[94]
            p99 = latencies_ms[98]
            print(f"[PASS] test_1_cache_hit_p99_under_50ms: P50={p50:.2f}ms, P95={p95:.2f}ms, P99={p99:.2f}ms")
            assert p99 < 50.0, f"P99 {p99:.2f}ms >= 50ms"


def test_2_upstream_failure_graceful_degradation() -> None:
    css.reset_memory_snapshots_for_test()
    sample = _make_sample_cockpit("2026-12-09 10:20:00")
    with tempfile.TemporaryDirectory() as td:
        disk_path = Path(td) / "cockpit_latest_snapshot.json"
        with (
            patch.object(css, "SNAPSHOT_DISK_PATH", disk_path),
            patch.object(css, "get_intraday_cockpit", return_value=sample),
        ):
            css.refresh_cockpit_snapshot(disk_path=disk_path)
            assert disk_path.exists()

        # 上游全部挂掉
        client = TestClient(app)
        with (
            patch.object(css, "SNAPSHOT_DISK_PATH", disk_path),
            patch.object(css, "get_intraday_cockpit", side_effect=ConnectionError("upstream down")),
        ):
            # (a) force=True 优雅降级返回 200 + stale=True
            r_force = client.get("/api/intraday/cockpit?force=true")
            assert r_force.status_code == 200
            b_force = r_force.json()
            assert b_force["stale"] is True
            assert b_force["snapshot_source"] == "degraded_fallback"
            assert b_force["as_of"] == "2026-12-09 10:20:00"
            assert len(b_force["indices_bar"]) == 2
            assert b_force["stale_reason"]

            # (b) force=False 同样返回降级快照
            r_norm = client.get("/api/intraday/cockpit?force=false")
            assert r_norm.status_code == 200
            assert r_norm.json()["stale"] is True
            assert r_norm.json()["as_of"] == "2026-12-09 10:20:00"

            # (c) 模拟重启冷启动（清空内存后从磁盘恢复，上游仍挂）
            css.reset_memory_snapshots_for_test()
            r_cold = client.get("/api/intraday/cockpit?force=true")
            assert r_cold.status_code == 200
            b_cold = r_cold.json()
            assert b_cold["stale"] is True
            assert b_cold["as_of"] == "2026-12-09 10:20:00"
            assert len(b_cold["indices_bar"]) == 2
    print("[PASS] test_2_upstream_failure_graceful_degradation")


def test_3_market_schedule_intelligence() -> None:
    with (
        patch.object(css, "is_trade_date", side_effect=lambda d: d == "2026-12-09"),
        patch.object(css, "latest_trade_date", return_value="2026-12-09"),
    ):
        # 10:15 盘中：超过 20s 应刷新，20s 内不刷
        t_open = datetime(2026, 12, 9, 10, 15, 0)
        need, reason = css.should_refresh_now(
            now=t_open,
            last_as_of="2026-12-09 10:14:30",
            last_curve_date="2026-12-09",
            last_refresh_ts=t_open.timestamp() - 25.0,
        )
        assert need is True and reason == "intraday_active_window"

        need2, reason2 = css.should_refresh_now(
            now=t_open,
            last_as_of="2026-12-09 10:14:55",
            last_curve_date="2026-12-09",
            last_refresh_ts=t_open.timestamp() - 5.0,
        )
        assert need2 is False and reason2 == "intraday_within_interval"

        # 12:15 午休：已有当日快照，停止高频轮询
        t_noon = datetime(2026, 12, 9, 12, 15, 0)
        need_noon, reason_noon = css.should_refresh_now(
            now=t_noon,
            last_as_of="2026-12-09 11:30:05",
            last_curve_date="2026-12-09",
            last_refresh_ts=t_noon.timestamp() - 2700.0,
        )
        assert need_noon is False and reason_noon == "market_idle_cached"

        # 16:30 盘后：若最后快照停在 14:50，则补刷定格 1 次；若已是 15:05 收盘快照，则休眠
        t_close = datetime(2026, 12, 9, 16, 30, 0)
        need_fin, reason_fin = css.should_refresh_now(
            now=t_close,
            last_as_of="2026-12-09 14:50:00",
            last_curve_date="2026-12-09",
            last_refresh_ts=t_close.timestamp() - 6000.0,
        )
        assert need_fin is True and reason_fin == "post_close_finalize"

        need_done, reason_done = css.should_refresh_now(
            now=t_close,
            last_as_of="2026-12-09 15:05:10",
            last_curve_date="2026-12-09",
            last_refresh_ts=t_close.timestamp() - 5000.0,
        )
        assert need_done is False and reason_done == "market_idle_cached"

        # 周六 10:15：非交易日且已有最近交易日快照 -> 不空转
        t_sat = datetime(2026, 12, 12, 10, 15, 0)
        need_sat, reason_sat = css.should_refresh_now(
            now=t_sat,
            last_as_of="2026-12-09 15:05:10",
            last_curve_date="2026-12-09",
            last_refresh_ts=t_sat.timestamp() - 200000.0,
        )
        assert need_sat is False and reason_sat == "market_idle_cached"
    print("[PASS] test_3_market_schedule_intelligence")


def test_4_lightweight_ai_brief_endpoint() -> None:
    css.reset_memory_snapshots_for_test()
    sample = _make_sample_cockpit("2026-12-09 10:25:00")
    with tempfile.TemporaryDirectory() as td:
        disk_path = Path(td) / "cockpit_latest_snapshot.json"
        with (
            patch.object(css, "SNAPSHOT_DISK_PATH", disk_path),
            patch.object(css, "get_intraday_cockpit", return_value=sample) as mock_cockpit,
        ):
            css.refresh_cockpit_snapshot(disk_path=disk_path)
            assert mock_cockpit.call_count == 1

            updated_brief = {
                "stage_verdict": "AI 定调：放量普涨主线清晰",
                "key_variables": "半导体资金回流",
                "watch_signals": ["关注午后量能维持"],
                "ai_pending": False,
            }
            with patch.object(css, "build_intraday_instant_brief", return_value=updated_brief):
                client = TestClient(app)
                resp = client.get("/api/intraday/cockpit/ai-brief")
                assert resp.status_code == 200
                body = resp.json()
                assert body["ai_pending"] is False
                assert body["as_of"] == "2026-12-09 10:25:00"
                assert body["instant_brief"]["stage_verdict"] == "AI 定调：放量普涨主线清晰"
                # 严格验证绝不触发上游行情爬取
                assert mock_cockpit.call_count == 1

                # 验证已回写内存快照
                snap = client.get("/api/intraday/cockpit").json()
                assert snap["ai_pending"] is False
                assert snap["instant_brief"]["stage_verdict"] == "AI 定调：放量普涨主线清晰"
    print("[PASS] test_4_lightweight_ai_brief_endpoint")


def test_5_user_mutations_sync_memory_and_disk() -> None:
    css.reset_memory_snapshots_for_test()
    sample = _make_sample_cockpit("2026-12-09 10:30:00", curve_date="2026-12-09")
    with tempfile.TemporaryDirectory() as td:
        disk_path = Path(td) / "cockpit_latest_snapshot.json"
        with (
            patch.object(css, "SNAPSHOT_DISK_PATH", disk_path),
            patch.object(css, "get_intraday_cockpit", return_value=sample),
        ):
            css.refresh_cockpit_snapshot(disk_path=disk_path)

            # 1. 测试 sync_saved_snapshots_to_memory 同步内存与磁盘
            fake_snaps = [{"snap_time": "10:30", "sh_pct": 0.65}]
            with patch.object(css, "list_intraday_snapshots", return_value=fake_snaps):
                css.sync_saved_snapshots_to_memory("2026-12-09", disk_path=disk_path)
            disk_obj = json.loads(disk_path.read_text(encoding="utf-8"))
            assert disk_obj["data"]["saved_snapshots"] == fake_snaps

            # 2. 测试 sync_ai_brief_to_memory 重建完整 instant_brief（含 wechat_flash_text & afternoon_watchpoints）并落盘
            rebuilt_ib = {
                "stage_verdict": "AI新定调",
                "key_variables": "AI核心变量",
                "watch_signals": ["信号1", "信号2"],
                "afternoon_watchpoints": ["信号1", "信号2"],
                "wechat_flash_text": "【盘中快报】AI新定调",
                "ai_pending": False,
            }
            with patch.object(css, "build_intraday_instant_brief", return_value=dict(rebuilt_ib)):
                css.sync_ai_brief_to_memory({"stage_verdict": "AI新定调"}, disk_path=disk_path)
            disk_obj = json.loads(disk_path.read_text(encoding="utf-8"))
            assert disk_obj["data"]["instant_brief"]["wechat_flash_text"] == "【盘中快报】AI新定调"
            assert disk_obj["data"]["instant_brief"]["afternoon_watchpoints"] == ["信号1", "信号2"]
            assert disk_obj["data"]["ai_pending"] is False

            # 3. 测试 sync_scenarios_to_memory 重建并落盘
            rebuilt_ib2 = dict(rebuilt_ib, stage_verdict="手工定调", wechat_flash_text="【盘中快报】手工定调")
            with patch.object(css, "build_intraday_instant_brief", return_value=rebuilt_ib2):
                css.sync_scenarios_to_memory(
                    "2026-12-09",
                    {"stage_verdict": "手工定调", "watch_signals": ["手工信号A"]},
                    disk_path=disk_path,
                )
            disk_obj = json.loads(disk_path.read_text(encoding="utf-8"))
            assert disk_obj["data"]["instant_brief"]["stage_verdict"] == "手工定调"
            assert disk_obj["data"]["instant_brief"]["wechat_flash_text"] == "【盘中快报】手工定调"
            assert disk_obj["data"]["instant_brief"]["afternoon_watchpoints"] == ["手工信号A"]
    print("[PASS] test_5_user_mutations_sync_memory_and_disk")


if __name__ == "__main__":
    test_1_cache_hit_p99_under_50ms()
    test_2_upstream_failure_graceful_degradation()
    test_3_market_schedule_intelligence()
    test_4_lightweight_ai_brief_endpoint()
    test_5_user_mutations_sync_memory_and_disk()
    print("=== ALL PHASE 2 TESTS PASSED ===")
