"""Phase 3 专项回归测试：
1. 宏观与 ERP 台账并发同步全局超时非阻塞（杜绝串行超时叠加与 shutdown(wait=True) 卡死）
2. 盘后定时同步流水线非阻塞超时保护 + 分步耗时观测写入 TaskLog
3. 复盘扩展模块（ETF / 次日硬防线 / 龙虎榜）并发加速与超时降级兜底
4. 旧版 market.duckdb 迁移核验守卫、安全清理与 storage_stats 透明度
"""
from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from app.db import init_db
from app.market_store import MarketStore
from app.services import periodic_data_ledger, review_extras_service, scheduler


class TestPhase3SyncAndStorage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_db()

    def test_macro_ledger_global_timeout_non_blocking(self) -> None:
        release_evt = threading.Event()

        def _hung_bonds(start_date: str = "") -> pd.DataFrame:
            release_evt.wait(timeout=4.0)
            return pd.DataFrame()

        def _fast_fx() -> float:
            return 7.21

        def _empty_df() -> pd.DataFrame:
            return pd.DataFrame()

        with (
            patch.object(periodic_data_ledger.source, "macro_bond_yields", side_effect=_hung_bonds),
            patch.object(periodic_data_ledger.source, "macro_fx_usdcny", side_effect=_fast_fx),
            patch.object(periodic_data_ledger.source, "csi300_pe_history", side_effect=_empty_df),
            patch.object(periodic_data_ledger.source, "macro_margin_total", side_effect=_empty_df),
            patch.object(periodic_data_ledger.source, "macro_pmi", side_effect=_empty_df),
            patch.object(periodic_data_ledger.source, "macro_money_supply", side_effect=_empty_df),
            patch.object(periodic_data_ledger.source, "macro_cpi_ppi", side_effect=_empty_df),
            patch.object(periodic_data_ledger.source, "macro_social_financing", side_effect=_empty_df),
            patch.object(periodic_data_ledger.source, "macro_lpr", side_effect=_empty_df),
            patch.object(periodic_data_ledger.source, "macro_exports", side_effect=_empty_df),
        ):
            t0 = time.monotonic()
            res = periodic_data_ledger.sync_macro_and_erp_ledger(force=True, timeout_sec=0.35)
            elapsed = time.monotonic() - t0
            release_evt.set()

        self.assertLess(elapsed, 1.5, f"宏观同步应受全局超时控制而非等待挂起线程，实际耗时 {elapsed:.2f}s")
        self.assertFalse(res["skipped_all"])
        self.assertIn("fx_usdcny", res["synced"])
        self.assertGreaterEqual(res["synced"]["fx_usdcny"], 1)
        self.assertIn("bond_yields", res["errors"])
        self.assertIn("timeout", res["errors"]["bond_yields"])

    def test_scheduler_sync_after_market_non_blocking_and_timed(self) -> None:
        release_evt = threading.Event()

        def _hung_macro(force: bool = False) -> dict:
            release_evt.wait(timeout=4.0)
            return {"synced": {}, "errors": {}}

        fake_review = {
            "date": "2026-12-11",
            "sentiment": {"temperature": 62},
            "indices": [{"name": "上证指数", "pct": 0.5}],
        }

        with (
            patch.object(scheduler, "latest_trade_date", return_value="2026-12-11"),
            patch.object(scheduler, "build_market_review_data", return_value=fake_review),
            patch.object(scheduler, "poll_telegraph_news", return_value={"inserted": 3}),
            patch.object(periodic_data_ledger, "sync_macro_and_erp_ledger", side_effect=_hung_macro),
            patch("app.services.sim_portfolio_service.get_portfolio_dashboard", return_value={"account": {"nav": 1.0523}}),
            patch.object(scheduler.llm, "get_llm_config", return_value={"auto_review_ai": False}),
            patch.object(scheduler, "flush_p2_alert_digest", return_value={"sent": False}),
            patch.object(scheduler.cache, "cleanup", return_value=0),
            patch.object(scheduler.cache, "prune_app_db_bloat", return_value={}),
        ):
            t0 = time.monotonic()
            res = scheduler.sync_after_market_job(manual=True, aux_timeout_sec=0.35)
            elapsed = time.monotonic() - t0
            release_evt.set()

        self.assertLess(elapsed, 1.5, f"盘后同步应非阻塞跳过挂起的辅助任务，实际耗时 {elapsed:.2f}s")
        self.assertEqual(res["status"], "success")
        msg = res["message"]
        self.assertIn("盘后复盘(2026-12-11, 情绪62℃", msg)
        self.assertIn("快讯+3(", msg)
        self.assertIn("模拟盘净值(1.0523", msg)
        self.assertIn("宏观与ERP台账(超时跳过>0.35s)", msg)
        self.assertIn("总耗时", msg)

    def test_review_extras_parallel_execution_and_timeout(self) -> None:
        payload = {
            "date": "2026-12-11",
            "indices": [
                {"name": "上证指数", "price": 3400.0, "pct": 0.6},
                {"name": "创业板指", "price": 2200.0, "pct": 1.2},
            ],
            "total_turnover_yi": 18500.0,
            "turnover_diff_yi": 1200.0,
            "turnover_diff_pct": 6.9,
            "breadth": {
                "up": 3600,
                "down": 1500,
                "limit_up": 75,
                "limit_down": 6,
                "broken": 18,
                "seal_rate_pct": 80.6,
                "max_board": 5,
                "prev_zt_premium_pct": 2.3,
                "prev_zt_red_rate_pct": 68.0,
                "promotion_rate_pct": 22.0,
            },
            "sentiment": {"temperature": 66, "stage": "温和偏强"},
            "industry_top": [{"name": "半导体", "pct": 3.2}],
            "industry_bottom": [{"name": "煤炭", "pct": -1.1}],
            "ladder": [],
        }

        def _slow_etf(**kwargs):
            time.sleep(0.25)
            return {
                "available": True,
                "stats": {"latest_date": "2026-12-11", "latest_shares_yi": 320.5, "recovery_ratio_pct": 85.0},
                "series": [{"shares_yi": 318.0}, {"shares_yi": 320.5}],
                "phase_label": "持续净申购",
                "summary_text": "宽基ETF净申购",
            }

        def _slow_hd(**kwargs):
            time.sleep(0.25)
            return {"date": "2026-12-11", "indices": [], "volume": {}, "signposts": [], "numeric_anchors": {}}

        def _slow_lhb(*args, **kwargs):
            time.sleep(0.25)
            return {"available": True, "date": "2026-12-11", "conclusion": "机构净买入2.1亿"}

        with (
            patch.object(review_extras_service, "get_etf_flow_overview", side_effect=_slow_etf),
            patch("app.services.hard_defense_service.compute_next_day_hard_defenses", side_effect=_slow_hd),
            patch("app.services.lhb_service.get_daily_lhb_summary", side_effect=_slow_lhb),
            patch.object(review_extras_service, "extract_market_catalysts_async", return_value=([], "", False)),
            patch.object(review_extras_service, "get_saved_review_scenarios", return_value={}),
        ):
            t0 = time.monotonic()
            out = review_extras_service.build_review_extras(payload, force=False, persist=False, extras_timeout_sec=2.0)
            elapsed = time.monotonic() - t0

        # 3 个 0.25s 任务串行需 >=0.75s，并发应显著低于 0.6s
        self.assertLess(elapsed, 0.60, f"复盘扩展项应并发执行，实际耗时 {elapsed:.2f}s")
        self.assertTrue(out["etf_flow_summary"]["available"])
        self.assertEqual(out["etf_flow_summary"]["latest_diff_yi"], 2.5)
        self.assertTrue(out["lhb_summary"]["available"])
        self.assertIn("client_card", out)

        # 测试单项挂起时超时兜底，不卡死主流程
        release_evt = threading.Event()

        def _hung_lhb(*args, **kwargs):
            release_evt.wait(timeout=4.0)
            return {"available": True}

        with (
            patch.object(review_extras_service, "get_etf_flow_overview", return_value={"available": False}),
            patch("app.services.hard_defense_service.compute_next_day_hard_defenses", return_value={"date": "2026-12-11", "indices": [], "volume": {}, "signposts": [], "numeric_anchors": {}}),
            patch("app.services.lhb_service.get_daily_lhb_summary", side_effect=_hung_lhb),
            patch.object(review_extras_service, "extract_market_catalysts_async", return_value=([], "", False)),
            patch.object(review_extras_service, "get_saved_review_scenarios", return_value={}),
        ):
            t1 = time.monotonic()
            out2 = review_extras_service.build_review_extras(payload, force=False, persist=False, extras_timeout_sec=0.25)
            elapsed2 = time.monotonic() - t1
            release_evt.set()

        self.assertLess(elapsed2, 1.2, f"挂起的龙虎榜应触发非阻塞超时降级，实际耗时 {elapsed2:.2f}s")
        self.assertFalse(out2["lhb_summary"]["available"])

    def test_legacy_duckdb_cleanup_verification_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            store = MarketStore(db_path=tmp_dir / "market.db")
            try:
                fake_duck = tmp_dir / "market.duckdb"
                fake_wal = tmp_dir / "market.duckdb.wal"
                fake_duck.write_bytes(b"0" * (2 * 1024 * 1024))
                fake_wal.write_bytes(b"1" * (256 * 1024))

                # 1) 未记录 duckdb_verified_v2='1' 前，必须拒绝清理
                stats_before = store.storage_stats()
                self.assertGreaterEqual(stats_before["legacy_duckdb_mb"], 2.2)
                self.assertFalse(stats_before["legacy_duckdb_verified"])

                refused = store.cleanup_verified_legacy_duckdb()
                self.assertFalse(refused["cleaned"])
                self.assertEqual(refused["reason"], "unverified")
                self.assertTrue(fake_duck.exists())
                self.assertTrue(fake_wal.exists())

                # 2) 写入核验标记后，允许安全清理并释放空间
                with store._write_conn() as con:
                    con.execute("INSERT OR REPLACE INTO _store_meta VALUES ('duckdb_verified_v2', '1')")

                self.assertTrue(store.is_legacy_duckdb_verified())
                cleaned = store.cleanup_verified_legacy_duckdb()
                self.assertTrue(cleaned["cleaned"])
                self.assertEqual(cleaned["reason"], "ok")
                self.assertGreaterEqual(cleaned["freed_mb"], 2.2)
                self.assertIn("market.duckdb", cleaned["removed_files"])
                self.assertIn("market.duckdb.wal", cleaned["removed_files"])
                self.assertFalse(fake_duck.exists())
                self.assertFalse(fake_wal.exists())

                stats_after = store.storage_stats()
                self.assertEqual(stats_after["legacy_duckdb_mb"], 0.0)
                self.assertTrue(stats_after["legacy_duckdb_verified"])
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
