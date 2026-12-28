"""Phase 1 回归测试：不可变每日成品、读写分离、ETag/304、非盘前冻结快照与个股研判返回解包。"""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from app.db import Report, SessionLocal, init_db
from app.main import api_get_review
from app.services import (
    cache,
    morning_brief_service,
    review_extras_service,
    review_service,
    sim_portfolio_service,
    stock_research_service,
)


class Phase1ImmutableReadsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_db()

    def setUp(self) -> None:
        review_service.invalidate_review_cache()

    def test_review_v2_immutable_artifact_zero_recompute(self) -> None:
        date_str = "2026-12-11"
        v2_payload = {
            "_artifact_version": review_service.REVIEW_ARTIFACT_VERSION,
            "date": date_str,
            "indices": [
                {"symbol": "sh000001", "name": "上证指数", "pct": 0.5, "price": 3400.0},
                {"symbol": "sh000680", "name": "科创综指", "pct": 0.8, "price": 1200.0},
                {"symbol": "sz399001", "name": "深证成指", "pct": 0.6, "price": 10500.0},
                {"symbol": "sz399006", "name": "创业板指", "pct": 0.9, "price": 2200.0},
                {"symbol": "sh000300", "name": "沪深300", "pct": 0.4, "price": 3950.0},
                {"symbol": "sh000852", "name": "中证1000", "pct": 0.7, "price": 6200.0},
                {"symbol": "bj899050", "name": "北证50", "pct": 1.1, "price": 1350.0},
            ],
            "total_turnover_yi": 18000.0,
            "breadth": {"up": 3200, "down": 1800, "limit_up": 65, "limit_down": 5},
            "industry_top": [{"name": "半导体", "pct": 3.1}],
            "industry_bottom": [{"name": "煤炭", "pct": -1.1}],
            "fact_gate": {"status": "passed", "conclusion_allowed": True, "blocked_reasons": [], "quarantined_fields": []},
            "client_card": {"stage_verdict": "测试定调", "watch_signals": ["信号1"]},
            "watchdog": {"ok": True, "warnings": []},
            "prior_verification": None,
        }
        with SessionLocal() as s:
            existing = s.query(Report).filter_by(kind="market_review", ref="daily", date=date_str).one_or_none()
            if existing:
                existing.data = v2_payload
            else:
                s.add(Report(kind="market_review", ref="daily", date=date_str, data=v2_payload))
            s.commit()

        with (
            mock.patch.object(review_service, "latest_trade_date", return_value=date_str),
            mock.patch.object(review_service, "market_phase_label", return_value={"is_market_open": False}),
            mock.patch.object(review_service, "build_review_extras") as m_extras,
            mock.patch.object(review_service, "audit_market_review") as m_audit,
        ):
            r1 = review_service.build_market_review_data(date_str, force=False)
            r2 = review_service.build_market_review_data(date_str, force=False)

        self.assertEqual(r1["date"], date_str)
        self.assertEqual(r2["client_card"]["stage_verdict"], "测试定调")
        m_extras.assert_not_called()
        m_audit.assert_not_called()

    def test_review_extras_persist_false_skips_db_write(self) -> None:
        payload = {
            "date": "2026-12-10",
            "indices": [{"symbol": "sh000001", "name": "上证指数", "pct": 0.3, "price": 3350.0}],
            "total_turnover_yi": 15000.0,
            "breadth": {"up": 3000, "down": 1800, "limit_up": 55, "limit_down": 3, "broken": 10, "seal_rate_pct": 84.6},
            "sentiment": {"temperature": 62, "stage": "多头活跃"},
            "industry_top": [{"name": "半导体", "pct": 3.1}],
            "industry_bottom": [{"name": "煤炭", "pct": -1.2}],
            "ladder": [],
        }
        with (
            mock.patch.object(review_extras_service, "get_etf_flow_overview", return_value={"available": False}),
            mock.patch.object(review_extras_service, "extract_market_catalysts_async", return_value=([], "", False)),
            mock.patch.object(review_extras_service, "get_saved_review_scenarios", return_value={}),
            mock.patch.object(review_extras_service, "record_review_scenarios") as m_rec,
        ):
            out = review_extras_service.build_review_extras(payload, force=False, persist=False)

        self.assertIn("client_card", out)
        m_rec.assert_not_called()

    def test_api_review_etag_returns_304(self) -> None:
        fake_review = {"date": "2026-12-11", "indices": [{"symbol": "sh000001", "pct": 0.5}]}
        with mock.patch("app.main.build_market_review_data", return_value=fake_review):
            req1 = SimpleNamespace(headers={})
            resp1 = api_get_review(request=req1, date="2026-12-11", force=False)
            self.assertEqual(resp1.status_code, 200)
            etag = resp1.headers.get("etag")
            self.assertTrue(etag)
            self.assertEqual(json.loads(resp1.body)["date"], "2026-12-11")

            req2 = SimpleNamespace(headers={"if-none-match": etag})
            resp2 = api_get_review(request=req2, date="2026-12-11", force=False)
            self.assertEqual(resp2.status_code, 304)
            self.assertEqual(resp2.body, b"")

    def test_morning_brief_offhours_frozen_snapshot(self) -> None:
        today_str = "2026-12-13"
        cache.set(f"morning:workspace_frozen_v1:{today_str}", None, -1)
        fake_rev = {
            "date": "2026-12-11",
            "indices": [{"name": "上证指数", "pct": 0.4}],
            "total_turnover_yi": 16000.0,
            "sentiment": {"temperature": 55},
            "main_themes": [{"name": "半导体"}],
            "industry_top": [{"name": "半导体", "pct": 2.5}],
            "industry_bottom": [{"name": "银行", "pct": -0.5}],
        }
        with (
            mock.patch.object(morning_brief_service, "_is_morning_live_window", return_value=False),
            mock.patch.object(morning_brief_service, "latest_trade_date", return_value="2026-12-11"),
            mock.patch.object(morning_brief_service, "_fetch_overseas_intraday", return_value=[{"name": "标普500", "code": "us.INX", "last": 6000.0, "prev_close": 5970.0, "pct": 0.5, "points": [{"t": "09:30", "v": 6000.0, "pct": 0.5}]}]) as m_intra,
            mock.patch.object(morning_brief_service, "_fetch_global_overnight_anchors", return_value=[]) as m_anc,
            mock.patch.object(morning_brief_service, "_fetch_overnight_public_news", return_value=([], False)) as m_news,
            mock.patch.object(morning_brief_service, "build_market_review_data", return_value=fake_rev) as m_rev,
            mock.patch.object(morning_brief_service, "_fetch_today_macro_events", return_value=[]),
            mock.patch("app.services.ipo_radar_service.get_today_ipo_banner", return_value={"has_events": False, "summary_line": "", "items": []}),
            mock.patch.object(morning_brief_service, "record_morning_scenarios") as m_rec,
        ):
            ws1 = morning_brief_service.get_morning_brief_workspace(force=False)
            ws2 = morning_brief_service.get_morning_brief_workspace(force=False)

        self.assertEqual(ws1["benchmark_review_date"], "2026-12-11")
        self.assertEqual(ws2["benchmark_review_date"], "2026-12-11")
        self.assertEqual(m_intra.call_count, 1)
        self.assertEqual(m_anc.call_count, 1)
        self.assertEqual(m_news.call_count, 1)
        self.assertEqual(m_rev.call_count, 1)
        self.assertLessEqual(m_rec.call_count, 1)

    def test_sim_portfolio_closed_market_read_write_separation(self) -> None:
        with (
            mock.patch.object(sim_portfolio_service, "market_phase_label", return_value={"is_market_open": False}),
            mock.patch.object(sim_portfolio_service, "_fetch_benchmark_point", return_value=(4000.0, 0.2)) as m_bench,
            mock.patch.object(sim_portfolio_service, "_upsert_today_nav", wraps=sim_portfolio_service._upsert_today_nav) as m_upsert,
        ):
            # 第一次无今日净值，写入一次
            sim_portfolio_service.get_portfolio_dashboard()
            self.assertEqual(m_upsert.call_count, 1)
            first_bench_calls = m_bench.call_count

            # 第二次空仓+休市+已有今日净值 -> 0 外部拉取，0 写库
            sim_portfolio_service.get_portfolio_dashboard()
            self.assertEqual(m_upsert.call_count, 1)
            self.assertEqual(m_bench.call_count, first_bench_calls)

            # 显式 persist_nav=True -> 强制写一次
            sim_portfolio_service.get_portfolio_dashboard(persist_nav=True)
            self.assertEqual(m_upsert.call_count, 2)

    def test_stock_research_ai_digest_unpacks_tuple(self) -> None:
        fake_items = [
            {
                "canonical": "A:600519",
                "name": "贵州茅台",
                "market": "A",
                "currency": "CNY",
                "price": 1500.0,
                "valuation_anchors": {"quick_anchor": "PE 20x"},
                "trends": {"trend_label": "稳健"},
                "red_flags": [],
                "external_evidence": [],
            }
        ]
        fake_json = {
            "stocks": {"A:600519": {"one_liner": "现金流稳健，关注批价节奏"}},
            "client_reply_draft": "当前组合整体稳健，可重点跟踪现金流覆盖度与行业批价变化。",
        }
        with (
            mock.patch.object(stock_research_service.llm, "available", return_value=True),
            mock.patch.object(stock_research_service.llm, "chat_json", return_value=(fake_json, "DeepSeek/deepseek-flash")),
        ):
            out = stock_research_service.generate_stock_deep_ai_digest(fake_items, custom_focus="关注现金流")

        self.assertTrue(out["ok"])
        self.assertEqual(out["model"], "DeepSeek/deepseek-flash")
        self.assertIn("A:600519", out["stocks"])
        self.assertIn("现金流", out["client_reply_draft"])


if __name__ == "__main__":
    unittest.main()
