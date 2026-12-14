"""使用临时 ASTOCK_DATA_DIR 执行，所有外部接口均由本地数据替代。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

import pandas as pd

from app.services import cache, market_facts as facts, periodic_data_ledger as ledger
from app.services import morning_brief_service as morning, sim_portfolio_service as sim


class MarketFactsTests(TestCase):
    def setUp(self):
        self.session = uuid4().hex
        self.provider = Mock()
        for target, value in (("session_key", lambda: self.session), ("source", self.provider)):
            patcher = patch.object(facts, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(cache.invalidate_prefix, "market:v1:" + self.session + ":")

    def test_cockpit_review_and_industry_share(self):
        group = facts.snapshot_facts("2026-12-11")
        for fact in group.values():
            getattr(self.provider, fact.method).side_effect = lambda *args: pd.DataFrame({"n": [1]})
        with ThreadPoolExecutor(8) as pool:
            jobs = [pool.submit(fact.read, ttl) for ttl in (25, 90) for fact in group.values()]
            frames = [j.result() for j in jobs]
        frames[0].iloc[0, 0] = 42
        self.assertEqual(frames[7].iloc[0, 0], 1)
        self.assertEqual(len(self.provider.method_calls), 7)
        group["idx"].read(45)
        self.assertEqual(self.provider.index_spot.call_count, 1)
        facts.snapshot_facts("2026-12-10")["zt"].read(45)
        self.assertEqual(self.provider.limit_up_pool.call_count, 2)

    def test_per_reader_age_disk_force_and_error(self):
        fact = facts.snapshot_facts("2026-12-11")["idx"]
        source = self.provider.index_spot
        source.side_effect = [pd.DataFrame({"n": [n]}) for n in (1, 2, 3)] + [TimeoutError(), TimeoutError()]
        with patch.object(facts.time, "time", return_value=2000000000) as clock:
            fact.read(1800)
            with cache._mem_lock:
                cache._mem.pop(fact.key)
            clock.return_value += 26
            self.assertEqual(fact.read(90).iat[0, 0], 1)
            self.assertEqual(fact.read(25).iat[0, 0], 2)
            self.assertEqual(fact.read(90, force=True).iat[0, 0], 3)
            clock.return_value += 100
            self.assertEqual(fact.read(25).iat[0, 0], 3)
            with self.assertRaises(TimeoutError):
                fact.read(25, stale_on_error=False)
        self.assertEqual(source.call_count, 5)

    def test_live_simulation_ignores_cached_index(self):
        self.provider.index_spot.side_effect = [
            pd.DataFrame({"code": ["000300"], "price": [v], "pct": [1.]}) for v in (10, 12)]
        facts.snapshot_facts("2026-12-11")["idx"].read(90)
        self.assertEqual(sim._fetch_benchmark_point(), (12., 1.))
        self.assertEqual(self.provider.index_spot.call_count, 2)

    def test_rolling_session_and_basket(self):
        self.provider.spot_quotes.side_effect = lambda codes: pd.DataFrame({"code": codes})
        for codes in (["1", "2"], ["1", "1", "2"], ["2", "1"], ["2", "3"]):
            self.assertEqual(facts.basket(codes, 25)["code"].tolist(),
                             list(dict.fromkeys(c.zfill(6) for c in codes)))
        self.assertEqual(self.provider.spot_quotes.call_count, 3)
        old = facts.snapshot_facts("2026-12-11")["idx"]
        self.provider.index_spot.side_effect = [pd.DataFrame({"x": [1]}), TimeoutError()]
        old.read(1800)
        with patch.object(facts, "session_key", return_value=self.session + ":next"):
            with self.assertRaises(TimeoutError):
                facts.snapshot_facts("2026-12-11")["idx"].read(1800)

    def test_fallback_does_not_replace_primary(self):
        backup = pd.DataFrame({"name": ["backup"]})
        backup.attrs["fallback"] = "sina"
        self.provider.industry_boards.side_effect = [pd.DataFrame({"name": ["primary"]}), backup]
        fact = facts.snapshot_facts("2026-12-11")["ind"]
        fact.read(60)
        self.assertEqual(fact.read(60, force=True).iat[0, 0], "backup")
        self.assertEqual(fact.read(60).iat[0, 0], "primary")

    def test_period_backfill_is_date_scoped_and_industry_only(self):
        self.provider.industry_boards.return_value = pd.DataFrame({"name": ["测试"], "pct": [1.]})
        with (
            patch.object(ledger, "market_store") as store,
            patch.object(ledger, "_l2_to_l1_map", return_value={}),
            patch.object(ledger, "_closed_industry_date", return_value="2026-12-11"),
        ):
            store.query_industry_period_rollup.return_value = {"days_count": 0}
            ledger.get_industry_period_ranking("2026-12-01", "2026-12-10")
            self.provider.industry_boards.assert_not_called()
            ledger.get_industry_period_ranking("2026-12-01", "2026-12-13")
            store.upsert_industry_daily_facts.assert_not_called()
            self.provider.industry_boards.assert_not_called()
            ledger.get_industry_period_ranking("2026-12-01", "2026-12-13", allow_network=True)
            store.upsert_market_daily_fact.assert_not_called()
            store.upsert_industry_daily_facts.assert_called_once()
            self.assertEqual(store.upsert_industry_daily_facts.call_args.args[0], "2026-12-11")

    def test_session_boundaries(self):
        with patch.object(ledger, "is_trade_date", return_value=True), patch.object(
                ledger, "latest_trade_date", return_value="2026-12-11"):
            for h, m in [(9, 15), (11, 40), (15, 4)]:
                self.assertIsNone(ledger._closed_industry_date(datetime(2026, 12, 11, h, m)))
            self.assertEqual(ledger._closed_industry_date(datetime(2026, 12, 11, 15, 5)), "2026-12-11")

    def test_morning_uses_archived_then_shared_industry(self):
        archive = {"industry_top": [{"name": "归档", "pct": 1.}]}
        self.assertEqual(morning._yesterday_industry_rank(archive)["top"][0]["name"], "归档")
        self.provider.industry_boards.assert_not_called()
        self.provider.industry_boards.return_value = pd.DataFrame({"name": ["甲","乙"], "pct": [-1.,2.]})
        facts.snapshot_facts("2026-12-11")["ind"].read(60)
        self.assertEqual(morning._yesterday_industry_rank({})["top"][0]["name"], "乙")
        self.provider.industry_boards.assert_called_once()

    def test_late_duplicate_is_excluded_until_corrected(self):
        from app.market_store import MarketStore
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder, patch("app.market_store.DUCKDB_PATH", Path(folder)/"unused"):
            store = MarketStore(Path(folder)/"isolated.db")
            try:
                old, new = "2026-11-30", "2026-12-11"
                rows = [dict(board_name=name, pct=n, amount_yi=n*10.) for n, name in enumerate(["甲","乙"], 1)]
                for day in (old, new):
                    store.upsert_industry_daily_facts(day, rows)
                with store._write_conn() as con:
                    con.execute("UPDATE industry_daily_facts SET updated_at=? WHERE date=?", (new+" 16:00:00", old))
                result = store.query_industry_period_rollup(old, new)
                self.assertEqual((result["days_count"], result["excluded_dates"]), (1, [old]))
                self.assertEqual(store.query_industry_period_rollup(old, old)["days_count"], 0)
                with store._write_conn() as con:
                    self.assertEqual(con.execute("SELECT COUNT(*) FROM industry_daily_facts").fetchone()[0], 4)
                    con.execute("UPDATE industry_daily_facts SET pct=-1 WHERE date=? AND board_name='甲'", (old,))
                self.assertEqual(store.query_industry_period_rollup(old, new)["days_count"], 2)
            finally:
                store.close()
