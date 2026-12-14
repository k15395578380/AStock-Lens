"""Run with an isolated ASTOCK_DATA_DIR, no external providers."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from app.main import app
from app.market_store import MarketStore
from app.services import (jianwei, market_calendar, periodic_data_ledger as ledger,
                          research_observations as obs, stock_research_service as stock,
                          sector_lens_data as sector)


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        with patch("app.market_store.DUCKDB_PATH", Path(self.folder.name) / "unused"):
            self.store = MarketStore(Path(self.folder.name) / "market.db")
        self.addCleanup(self.store.close)

    def test_erp_never_backfills_later_yield(self):
        self.store.upsert_macro_series("csi300_pe", [{"period": "2025-01-03", "val1": 10}])
        self.store.upsert_macro_series("bond_yields", [{"period": "2025-01-06", "val1": 2}])
        with patch.object(ledger, "market_store", self.store):
            snap = ledger.compute_macro_regime_snapshot("2025-01-07")
            self.assertIsNone(snap["erp"]["erp_pct"])
            self.assertEqual(snap["erp"]["hs300_pe"], 10)

    def test_history_limit_and_dedup(self):
        for eps in [*range(11), 10]:
            self.store.record_research_change("A:000001", "finance", {"cur_eps": eps, "cur_fy": "2027"})
        raw = self.store.research_rows(["000001"], "2099-01-01")["A:000001"][0]
        self.assertEqual([x["cur_eps"] for x in json.loads(raw[1])["finance"]], list(range(3, 11)))
        with patch.object(obs, "market_store", self.store):
            self.assertEqual(obs.company_facts("2001-01-01", ["000001"]), [])
            fact = obs.company_facts("2099-01-01", ["000001"])[0]["facts"][0]
            self.assertEqual(fact["revision"], 1)

    def test_legacy_not_promoted(self):
        self.store.upsert_fundamental_ledger("A:000001", "deep_f10_v1", "2024-12-31",
            {"three_stmt_raw": {"fcf": {"period": "2024-12-31", "fcf_yi": 0}}})
        with patch.object(obs, "market_store", self.store):
            self.assertEqual(obs.company_facts("2024-12-31", ["000001"]), [])
            fact = obs.company_facts("2099-01-01", ["000001"])[0]["facts"][0]
            self.assertTrue(fact["partial"])
            self.assertEqual(fact["fcf_yi"], 0)

    def test_sector_stock_share_one_read(self):
        cached = {}
        def once(key, ttl, fn):
            if key not in cached:
                cached[key] = fn()
            return cached[key]
        with (patch.object(stock.cache, "cached", side_effect=once), patch.object(stock, "observe"),
              patch.object(stock.source, "financial_abstract", return_value=pd.DataFrame()) as fa,
              patch.object(stock.source, "consensus_eps_forecast", return_value=pd.DataFrame(
                  {"年度": ["2020", "2098", "2099"], "均值": [1, 2, 3]})) as eps):
            quote = {"name": "测试", "price": 20}
            a = sector.fetch_stock_fundamental("000001", quote)
            b, _, frame = stock._fetch_a_fundamental_and_trends("000001", quote)
            self.assertEqual((a["fwd_pe"], b["fwd_pe"], len(frame)), (10, 10, 3))
            self.assertEqual((fa.call_count, eps.call_count), (1, 1))

    def test_public_boundary_and_missing(self):
        rows = [dict(date="2025-01-01", up_count=0, down_count=5, total_turnover_yi=0, note="PRIVATE"),
                dict(date="2025-01-02", up_count=None, down_count=0),
                dict(date="2025-01-03", up_count=999, down_count=1)]
        with patch.object(jianwei, "personal", side_effect=AssertionError):
            for edition in ("brief", "public"):
                issue = jianwei.issue("weekly","2025-01-01","2025-01-02",rows,0,2,edition)
                self.assertEqual(issue["research"]["series"], [["2025-01-01",0,5]])
                self.assertEqual(issue["quality"]["breadth"], 1)
                self.assertNotIn("PRIVATE", str(issue))
                self.assertNotIn("companies", issue["research"])
                self.assertEqual(issue["evidence"][1]["value"], 0)

    def test_participation_sensitivity(self):
        rows = [dict(date=f"2025-01-0{i}", up_count=int(i <= 3), down_count=int(i > 3), total_turnover_yi=v)
                for i, v in enumerate([5, 15, 100, 10, 10, None], 1)]
        def measure(data):
            return jianwei.issue("weekly", "2025-01-01", "2025-01-06", data, 0, 6, "public")
        issue = measure(rows)
        self.assertEqual(issue["research"]["participation"]["gap"], 50)
        self.assertEqual(issue["evidence"][-1]["value"], 0)
        self.assertIsNone(measure(rows[:4])["research"]["participation"])

    def test_route_cutoff_and_editions(self):
        client = TestClient(app)
        url = "/api/periodic-reports?as_of=2025-01-08&edition="
        with patch.object(market_calendar.source, "trade_dates", side_effect=AssertionError) as network:
            for edition in ("public", "brief"):
                res = client.get(url + edition)
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json()["as_of"], "2025-01-08")
                self.assertNotIn("report", res.json())
                self.assertIn("no-store", res.headers["cache-control"])
            self.assertEqual(client.get(url+"unknown").status_code, 422)
            self.assertEqual(client.get("/api/periodic-reports?as_of=2099-01-01").status_code, 422)
            network.assert_not_called()

    def test_holiday_calendar(self):
        with patch.object(market_calendar, "local_dates", return_value=["2025-01-01","2025-01-03"]):
            self.assertEqual(jianwei.sessions("2025-01-01","2025-01-03"), (2, False))

    def test_signal_requires_complete_ex_ante_window(self):
        def evaluate(when="2025-01-01"):
            return jianwei.review_signal("more_up", "2025-01-02", "2025-01-03", "2025-01-04", when)
        with patch.object(jianwei, "sessions", return_value=(2, False)), patch.object(jianwei, "market_store", self.store):
            self.assertEqual(evaluate()["status"], "证据不足")
            for day in ("2025-01-02", "2025-01-03"):
                self.store.upsert_market_daily_fact(dict(date=day, up_count=0, down_count=3))
            self.assertEqual(evaluate()["status"], "信号被证伪")
            self.assertFalse(evaluate("2025-01-02")["verified"])

    def test_missing_industry_return_excluded(self):
        self.store.upsert_industry_daily_facts("2025-01-02", [
            {"board_name": "missing", "pct": None}, {"board_name": "zero", "pct": 0}])
        with patch.object(ledger, "market_store", self.store):
            item = ledger.get_industry_period_ranking("2025-01-02", "2025-01-02", 1)
            self.assertEqual([x["name"] for x in item["top"]], ["zero"])
            self.assertEqual(item["inflow_top"], [])

    def test_missing_style_not_zero(self):
        x = ledger.compute_style_diagnostics([], {}, [])
        self.assertIsNone(x["growth_vs_value"])
        self.assertIn("不足", x["structure_tag"])


if __name__ == "__main__":
    unittest.main()
