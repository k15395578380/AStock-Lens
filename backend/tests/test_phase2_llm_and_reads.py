"""Phase 2 回归测试：LLM 本地 Prompt 缓存、并发 Single-Flight 去重、finish_reason=length 自动扩容、
热路径配置/月度花费短缓存，以及周期研报与行业目录的只读缓存 + ETag/304。"""
from __future__ import annotations

import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import pandas as pd

from app.db import init_db
from app.main import api_get_periodic_report, api_sector_lens_catalog
from app.services import (
    cache,
    llm,
    periodic_report_service,
    sector_lens_data,
)


def _mock_llm_cfg() -> dict:
    return {
        "providers": {
            "deepseek": {
                "label": "DeepSeek（默认推荐）",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-flash",
                "api_key": "sk-test-key-123456",
                "price_in": 2.0,
                "price_out": 8.0,
                "prefer_stream": False,
                "proxy_mode": "direct",
                "has_key": True,
                "ready": True,
            }
        },
        "default_provider": "deepseek",
        "fallback_provider": "none",
        "auto_fallback_on_free": True,
        "scene_models": {},
        "monthly_budget": 150.0,
        "auto_review_ai": True,
        "proxy": "",
        "scenes": llm.SCENES,
    }


class Phase2LlmAndReadsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_db()

    def setUp(self) -> None:
        # This suite exercises the API adapter, independent of the personal subscription.
        route=mock.patch("app.services.ai_router.policy",return_value={"channel":"api"})
        route.start()
        self.addCleanup(route.stop)
        llm.invalidate_llm_runtime_caches()
        llm.invalidate_llm_prompt_cache()
        periodic_report_service.invalidate_periodic_cache()
        sector_lens_data.invalidate_sector_catalog_cache()

    def test_chat_json_prompt_cache_hit_and_bypass(self) -> None:
        before = llm.get_llm_cache_stats()
        msgs = [{"role": "user", "content": "phase2_cache_test_prompt_unique"}]
        calls: list[int] = []

        def fake_invoke(**kwargs):
            calls.append(1)
            return ('{"verdict":"稳健"}', 1000, 500, "deepseek-flash")

        with (
            mock.patch.object(llm, "get_llm_config", return_value=_mock_llm_cfg()),
            mock.patch.object(llm, "month_cost", return_value=1.0),
            mock.patch.object(llm, "_invoke_provider_once", side_effect=fake_invoke),
            mock.patch.object(llm, "_record_usage"),
        ):
            r1, tag1 = llm.chat_json(msgs, scene="review_catalyst", temperature=0.1)
            r2, tag2 = llm.chat_json(msgs, scene="review_catalyst", temperature=0.1)
            r3, tag3 = llm.chat_json(msgs, scene="review_catalyst", temperature=0.1, bypass_cache=True)

        self.assertEqual(r1, {"verdict": "稳健"})
        self.assertEqual(r2, {"verdict": "稳健"})
        self.assertEqual(r3, {"verdict": "稳健"})
        self.assertEqual(tag1, tag2)
        self.assertEqual(tag1, tag3)
        # 1st miss + 2nd hit (0 upstream) + 3rd bypass = 2 upstream calls
        self.assertEqual(len(calls), 2)

        after = llm.get_llm_cache_stats()
        self.assertEqual(after["cache_hits"] - before["cache_hits"], 1)
        self.assertGreaterEqual(after["saved_prompt_tokens"] - before["saved_prompt_tokens"], 1000)
        self.assertGreaterEqual(after["saved_completion_tokens"] - before["saved_completion_tokens"], 500)
        self.assertGreater(after["saved_cost_cny"] - before["saved_cost_cny"], 0.0)

    def test_chat_concurrent_singleflight_dedup(self) -> None:
        before = llm.get_llm_cache_stats()
        msgs = [{"role": "user", "content": "phase2_singleflight_prompt_unique"}]
        started = threading.Event()
        release = threading.Event()
        invoke_count = 0
        count_lock = threading.Lock()

        def slow_invoke(**kwargs):
            nonlocal invoke_count
            with count_lock:
                invoke_count += 1
            started.set()
            release.wait(timeout=3.0)
            return ("并发共享结果", 800, 200, "deepseek-flash")

        results: list[tuple[str, str]] = []
        errors: list[Exception] = []

        def worker():
            try:
                results.append(llm.chat(msgs, scene="general", temperature=0.3, cache_ttl=0.0))
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        with (
            mock.patch.object(llm, "get_llm_config", return_value=_mock_llm_cfg()),
            mock.patch.object(llm, "month_cost", return_value=1.0),
            mock.patch.object(llm, "_invoke_provider_once", side_effect=slow_invoke),
            mock.patch.object(llm, "_record_usage"),
        ):
            t1 = threading.Thread(target=worker)
            t2 = threading.Thread(target=worker)
            t1.start()
            self.assertTrue(started.wait(timeout=2.0))
            t2.start()
            time.sleep(0.08)
            release.set()
            t1.join(timeout=3.0)
            t2.join(timeout=3.0)

        self.assertFalse(errors)
        self.assertEqual(invoke_count, 1)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0], results[1])

        after = llm.get_llm_cache_stats()
        self.assertEqual(after["singleflight_hits"] - before["singleflight_hits"], 1)

    def test_chat_finish_reason_length_auto_bump_recovers(self) -> None:
        msgs = [{"role": "user", "content": "phase2_length_bump_unique"}]
        seen_max_tokens: list[int | None] = []

        def flaky_invoke(**kwargs):
            seen_max_tokens.append(kwargs.get("max_tokens"))
            if len(seen_max_tokens) == 1:
                raise llm.LLMError("模型未返回有效正文（finish_reason=length），请重试。")
            return ("扩容后完整正文", 600, 400, "deepseek-flash")

        with (
            mock.patch.object(llm, "get_llm_config", return_value=_mock_llm_cfg()),
            mock.patch.object(llm, "month_cost", return_value=1.0),
            mock.patch.object(llm, "_invoke_provider_once", side_effect=flaky_invoke),
            mock.patch.object(llm, "_record_usage"),
        ):
            text, tag = llm.chat(msgs, scene="review_catalyst", max_tokens=1000, cache_ttl=0.0)

        self.assertEqual(text, "扩容后完整正文")
        self.assertIn("deepseek-flash", tag)
        self.assertEqual(len(seen_max_tokens), 2)
        self.assertEqual(seen_max_tokens[0], 1000)
        self.assertIsNotNone(seen_max_tokens[1])
        self.assertGreaterEqual(int(seen_max_tokens[1] or 0), 2048)

    def test_llm_config_and_month_cost_hot_cache_and_invalidation(self) -> None:
        with mock.patch.object(llm, "get_setting", return_value={"monthly_budget": 188.0}) as m_get:
            c1 = llm.get_llm_config(masked=True)
            c2 = llm.get_llm_config(masked=True)
            self.assertEqual(c1["monthly_budget"], 188.0)
            self.assertEqual(c2["monthly_budget"], 188.0)
            self.assertEqual(m_get.call_count, 1)

        # save_llm_config 应立刻失效配置缓存
        saved_cfg = llm.save_llm_config({"monthly_budget": 260.0})
        self.assertEqual(saved_cfg["monthly_budget"], 260.0)
        self.assertEqual(llm.get_llm_config(masked=True)["monthly_budget"], 260.0)

        # month_cost 应命中短内存缓存
        llm.invalidate_llm_runtime_caches()
        with mock.patch.object(llm, "SessionLocal", wraps=llm.SessionLocal) as m_sess:
            v1 = llm.month_cost()
            v2 = llm.month_cost()
            self.assertEqual(v1, v2)
            self.assertEqual(m_sess.call_count, 1)

    def test_periodic_reports_cache_etag_and_invalidation(self) -> None:
        fake_ws = {"granularity": "weekly", "period": {"end_date": "2026-12-11"}, "kpis": {"ok": True}}
        with (
            mock.patch("app.services.market_calendar.market_phase_label", return_value={"is_market_open": False}),
            mock.patch.object(
                periodic_report_service,
                "_build_periodic_report_workspace_uncached",
                return_value=fake_ws,
            ) as m_build,
        ):
            req1 = SimpleNamespace(headers={})
            resp1 = api_get_periodic_report(request=req1, granularity="weekly", end_date="2026-12-11", force=False)
            self.assertEqual(resp1.status_code, 200)
            etag = resp1.headers.get("etag")
            self.assertTrue(etag)
            self.assertEqual(json.loads(resp1.body)["granularity"], "weekly")

            # 第二次命中缓存 + ETag 返回 304，且未重新计算
            req2 = SimpleNamespace(headers={"if-none-match": etag})
            resp2 = api_get_periodic_report(request=req2, granularity="weekly", end_date="2026-12-11", force=False)
            self.assertEqual(resp2.status_code, 304)
            self.assertEqual(resp2.body, b"")
            self.assertEqual(m_build.call_count, 1)

            # 保存配置后缓存失效，再次读取触发重建
            periodic_report_service.save_periodic_config({"card_theme": "paper"})
            req3 = SimpleNamespace(headers={})
            resp3 = api_get_periodic_report(request=req3, granularity="weekly", end_date="2026-12-11", force=False)
            self.assertEqual(resp3.status_code, 200)
            self.assertEqual(m_build.call_count, 2)

    def test_sector_catalog_cache_etag_and_invalidation(self) -> None:
        fake_mapping = {
            "by_l2": {
                "半导体": [{"l1": "电子", "code": "688981"}, {"l1": "电子", "code": "688041"}],
                "国有大型银行": [{"l1": "银行", "code": "601398"}],
            }
        }
        fake_df = pd.DataFrame(
            [
                {"name": "半导体", "pct": 2.1, "amount": 5.0e10, "net_inflow": 1.2e9},
                {"name": "国有大型银行", "pct": -0.3, "amount": 2.0e10, "net_inflow": -3.0e8},
            ]
        )
        fake_fact = mock.MagicMock()
        fake_fact.read.return_value = fake_df
        with (
            mock.patch("app.services.market_calendar.market_phase_label", return_value={"is_market_open": False}),
            mock.patch.object(sector_lens_data, "_load_ths_mapping", return_value=fake_mapping) as m_map,
            mock.patch.object(sector_lens_data.market_facts, "Fact", return_value=fake_fact),
        ):
            req1 = SimpleNamespace(headers={})
            resp1 = api_sector_lens_catalog(request=req1)
            self.assertEqual(resp1.status_code, 200)
            etag = resp1.headers.get("etag")
            self.assertTrue(etag)
            body1 = json.loads(resp1.body)
            self.assertEqual(len(body1["industries"]["l2"]), 2)
            self.assertEqual(body1["industries"]["l2"][0]["name"], "半导体")

            # 第二次命中缓存 + ETag 返回 304，且未重新组装
            req2 = SimpleNamespace(headers={"if-none-match": etag})
            resp2 = api_sector_lens_catalog(request=req2)
            self.assertEqual(resp2.status_code, 304)
            self.assertEqual(resp2.body, b"")
            self.assertEqual(m_map.call_count, 1)

            # 写入配置后缓存失效
            sector_lens_data.save_sector_lens_config({"template": "blackgold"})
            req3 = SimpleNamespace(headers={})
            resp3 = api_sector_lens_catalog(request=req3)
            self.assertEqual(resp3.status_code, 200)
            self.assertEqual(m_map.call_count, 2)


if __name__ == "__main__":
    unittest.main()
