"""离线并发与基本面版本回归，数据源全部使用本地替身。"""
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from unittest.mock import Mock, patch

import pandas as pd

from app.datasource import akshare_source as adapter, inflight
from app.services import stock_deep_fundamentals as deep, stock_research_service as research


class SharedReads(unittest.TestCase):
    def _overlap(self, call, fail=False):
        # 等到全部跟随者已经进入 result，再让唯一的上游完成。
        joined = threading.Barrier(8, timeout=5)
        original = inflight._Read.result

        def result(request):
            if not request.future.done():
                joined.wait()
            return original(request)

        def fetch(*args, **kwargs):
            joined.wait()
            if fail:
                raise TimeoutError("upstream")
            return pd.DataFrame({"price": [1.]})

        with (
            patch.object(adapter, "_call", side_effect=fetch) as actual,
            patch.object(inflight._Read, "result", result),
            ThreadPoolExecutor(8) as pool,
        ):
            futures = [pool.submit(call) for _ in range(8)]
            if fail:
                for f in futures:
                    with self.assertRaises(TimeoutError):
                        f.result()
            else:
                frames = [f.result() for f in futures]
                frames[0].iloc[0, 0] = 9.
                self.assertTrue(all(frame.iloc[0, 0] == 1. for frame in frames[1:]))
            self.assertEqual(actual.call_count, 1)
        with patch.object(adapter, "_call", return_value=pd.DataFrame()) as next_read:
            call()
            next_read.assert_called_once()

    def test_concurrent_reads(self):
        self._overlap(lambda: adapter.source.spot_quotes(["600000", "600001"]))
        self._overlap(lambda: adapter.source.financial_abstract("600000"))
        self._overlap(lambda: adapter.source.consensus_eps_forecast("600000"), fail=True)

    def test_distinct_keys(self):
        barrier = threading.Barrier(4, timeout=5)
        def fetch(*args, **kwargs):
            barrier.wait()
            return pd.DataFrame()
        with patch.object(adapter, "_call", side_effect=fetch), ThreadPoolExecutor(4) as pool:
            jobs = [pool.submit(adapter.source.spot_quotes, codes) for codes in (["1","2"], ["2","1"])]
            jobs += [pool.submit(adapter.source.financial_abstract, "1"),
                     pool.submit(adapter.source.consensus_eps_forecast, "1")]
            for job in jobs:
                job.result()

    def test_period_and_failure(self):
        stored = {"is_financial": False, "financial_period": "2026-06-30"}
        store = Mock()
        store.get_fundamental_ledger.return_value = stored
        partial = {"failed_sources": ["income_statement"], "business_canvas": {"products": ["a"]}}
        with (
            patch.object(deep, "market_store", store),
            patch.object(deep, "_fetch_raw_deep_bundle", return_value=partial) as fetch,
            patch.object(deep, "_build_industry_macro_context", return_value={}),
            patch.object(deep, "_build_client_plain_verdict", return_value={}),
        ):
            deep.get_stock_deep_fundamentals("600000", "公司", financial_period="2026-06-30")
            fetch.assert_not_called()
            deep.get_stock_deep_fundamentals("600000", "公司", financial_period="2026-09-30")
            fetch.assert_called_once()
            store.upsert_fundamental_ledger.assert_not_called()
            deep.get_stock_deep_fundamentals("600000", "银行", financial_period="2026-06-30")
            self.assertEqual(fetch.call_count, 2)

    def test_batch(self):
        targets = [dict(code=str(600000+i), market="A", name="公司", canonical=f"A:{600000+i}") for i in range(8)]
        lock = threading.Lock()
        active = peak = 0
        def leaf(*args):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(.005)
            with lock:
                active -= 1
            return pd.DataFrame()

        source = Mock()
        source.spot_quotes.return_value = pd.DataFrame([dict(code=t["code"], name="公司", price=10) for t in targets])
        source.financial_abstract.return_value = pd.DataFrame()
        source.consensus_eps_forecast.return_value = pd.DataFrame({"年度":["2027","2028"],"均值":[2.,3.]})
        for name in ("business_breakdown","restricted_releases","balance_sheet_ths","income_statement_ths","cashflow_statement_ths"):
            getattr(source, name).side_effect = leaf
        source.main_business.return_value = {}
        source.top10_free_holders.return_value = ("", pd.DataFrame())
        with ExitStack() as stack:
            for module in (research, deep):
                stack.enter_context(patch.object(module, "source", source))
            stack.enter_context(patch.object(research.cache, "cached", side_effect=lambda key, ttl, fn: fn()))
            stack.enter_context(patch.object(research.cache, "set"))
            stack.enter_context(patch("app.services.valuation_paradigms.get_setting", side_effect=lambda key, default=None: default))
            stack.enter_context(patch("app.services.stock_research_analytics.get_setting", side_effect=lambda key, default=None: default))
            stack.enter_context(patch.object(research.llm, "available", return_value=False))
            store = stack.enter_context(patch.object(deep, "market_store"))
            stack.enter_context(patch.object(deep, "_build_industry_macro_context", return_value={}))
            for name, value in {
                "resolve_client_stocks_text": {"items": targets, "unresolved": []},
                "get_stock_assumptions": {}, "_fetch_a_valuation_history_stats": {},
                "compute_a_ttm_dividend_yield": {}, "_fetch_stock_external_evidence": [],
            }.items():
                stack.enter_context(patch.object(research, name, return_value=value))
            out = research.analyze_client_stock_list("offline", force=True)
        self.assertEqual([i["code"] for i in out["items"]], [t["code"] for t in targets])
        self.assertTrue(all(i["deep_fundamentals"]["consensus_forecast"]["available"] for i in out["items"]))
        store.query_industry_period_rollup.assert_called_once()
        self.assertEqual(source.consensus_eps_forecast.call_count, 8)
        self.assertEqual(source.balance_sheet_ths.call_count, 8)
        self.assertLessEqual(peak, 32)
        self.assertEqual([research._source_workers(n) for n in (1, 2, 8, 30)], [6, 12, 32, 32])
        self.assertGreater(peak, 1)

    def test_partial_and_misaligned_statements(self):
        empty = pd.DataFrame()
        self.assertFalse(deep._parse_three_statements(empty, empty, empty).get("red_flags"))
        periods = ["2026-09-30", "2025-09-30"]
        bs = pd.DataFrame({"报告期": periods, "商誉": [4e8, 1e8], "所有者权益合计": [1e9, 1e9],
                           "应收账款": [2e8, 1e8], "货币资金": [5e8, 4e8]})
        inc = pd.DataFrame({"报告期": periods, "营业收入": [1e9, 1e9], "净利润": [1e8, 1e8]})
        cf = pd.DataFrame({"报告期": ["2026-06-30"], "经营现金流量净额": [5e7]})
        flags = deep._parse_three_statements(bs, inc, cf)["red_flags"]
        self.assertEqual([i["key"] for i in flags["items"]], ["goodwill_ratio", "ar_rev_scissors"])
        self.assertEqual(flags["evaluated_count"], 2)
        self.assertFalse(deep._parse_three_statements(bs, inc, cf, is_financial=True).get("red_flags"))
