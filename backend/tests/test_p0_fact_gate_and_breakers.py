"""P0 强熔断与「结论要在质检后」核心回归测试。

覆盖：
1. 宽基 ETF 双重熔断（8/8 完整度门控 + 单日 >10% 突变隔离）。
2. 盘后/盘前/盘中三大模块前置质检门控（Fail-Closed）与 AI Prompt 隔离。
3. 个股历史分位标签解耦（真次新 / 范式切换 / 港股同业锚 / 历史样本暂缺），杜绝老公司误标次新。
"""
from __future__ import annotations

import os
import sys
import types
import unittest

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.db import init_db
from app.services.etf_flow_service import (
    ETF_MAX_DAILY_CHANGE_PCT,
    SSE_BROAD_ETFS,
    _parse_sse_scale_total_yi,
    sanitize_etf_shares_series,
)
from app.services.fact_gate import (
    build_blocked_intraday_brief,
    build_blocked_intraday_verdict,
    build_blocked_morning_drafts,
    build_blocked_review_client_card,
    gate_intraday_cockpit_facts,
    gate_morning_brief_facts,
    gate_market_review_facts,
)
from app.services.review_ai_service import (
    _assert_review_gate_passed,
    _build_review_ai_messages,
)
from app.services.stock_research_analytics import compute_whitebox_valuation
from app.services.valuation_paradigms import DEFAULT_PARADIGMS

init_db()


def _get_paradigm(pid: str) -> dict:
    return next(p for p in DEFAULT_PARADIGMS if p["id"] == pid)


class TestEtfCircuitBreaker(unittest.TestCase):
    def test_sse_completeness_requires_all_8_etfs(self):
        self.assertEqual(len(SSE_BROAD_ETFS), 8)
        codes = list(SSE_BROAD_ETFS.keys())
        # 仅返回 7/8 只 ETF -> 必须返回 None 拦截
        partial_df = pd.DataFrame([{"基金代码": c, "总份额(万份)": 100000} for c in codes[:7]])
        self.assertIsNone(_parse_sse_scale_total_yi(partial_df))

        # 8/8 全部存在但其中 1 只份额为 0 -> 必须拦截
        zero_rows = [{"基金代码": c, "总份额(万份)": 100000} for c in codes]
        zero_rows[0]["总份额(万份)"] = 0
        self.assertIsNone(_parse_sse_scale_total_yi(pd.DataFrame(zero_rows)))

        # 8/8 全部有效正数 -> 正常汇总（100000 万份 = 10 亿份，8 只共 80 亿份）
        full_df = pd.DataFrame([{"基金代码": c, "总份额(万份)": 100000} for c in codes])
        self.assertEqual(_parse_sse_scale_total_yi(full_df), 80.0)

    def test_etf_daily_jump_drop_quarantine(self):
        self.assertEqual(ETF_MAX_DAILY_CHANGE_PCT, 10.0)
        # 模拟单日骤降 -25.7% 的历史异常点
        series = {
            "2026-04-01": 2000.0,
            "2026-04-02": 2020.0,
            "2026-04-03": 1500.0,  # 骤降 -25.7%，必须隔离
            "2026-04-06": 2035.0,
        }
        cleaned, quarantined = sanitize_etf_shares_series(series)
        self.assertEqual(sorted(cleaned.keys()), ["2026-04-01", "2026-04-02", "2026-04-06"])
        self.assertEqual([q["date"] for q in quarantined], ["2026-04-03"])

        # 最新一日骤降 -> 最新日也在 quarantined 中
        series_latest_bad = {
            "2026-04-01": 2000.0,
            "2026-04-02": 2010.0,
            "2026-04-03": 1700.0,  # -15.4%
        }
        cleaned2, quarantined2 = sanitize_etf_shares_series(series_latest_bad)
        self.assertEqual(sorted(cleaned2.keys()), ["2026-04-01", "2026-04-02"])
        self.assertEqual([q["date"] for q in quarantined2], ["2026-04-03"])


class TestFactGateFailClosed(unittest.TestCase):
    def test_market_review_gate_blocks_on_core_failure_and_passes_healthy(self):
        broken_data = {
            "market_status": {"is_market_open": False},
            "indices": [],
            "total_turnover_yi": 0,
            "breadth": {"up": 0, "down": 0, "limit_up": 0},
            "industry_top": [{"name": "银行", "pct": 0.0}],
        }
        gate = gate_market_review_facts(broken_data)
        self.assertFalse(gate["conclusion_allowed"])
        self.assertEqual(gate["status"], "blocked")
        self.assertGreaterEqual(len(gate["blocked_reasons"]), 3)

        card = build_blocked_review_client_card("2026-04-10", gate)
        self.assertTrue(card["gate_blocked"])
        self.assertEqual(card["wechat_text"], "")

        # AI 入口遇到 blocked 必须抛出 ValueError
        broken_data["fact_gate"] = gate
        with self.assertRaises(ValueError):
            _assert_review_gate_passed(broken_data)

        # 健康数据 + ETF 熔断：允许主干结论，但 ETF 记入 quarantined_fields 且从 AI Prompt 移除
        healthy_data = {
            "date": "2026-04-10",
            "market_status": {"is_market_open": False},
            "indices": [{"name": f"idx{i}", "price": 3000 + i, "pct": 0.5} for i in range(6)],
            "total_turnover_yi": 15200.0,
            "breadth": {"up": 3200, "down": 1800, "limit_up": 65, "limit_down": 5},
            "sentiment": {"score": 68, "label": "偏暖"},
            "main_themes": ["半导体"],
            "industry_top": [{"name": "半导体", "pct": 3.2}],
            "industry_bottom": [{"name": "煤炭", "pct": -1.1}],
            "etf_flow_summary": {
                "available": False,
                "quarantined": True,
                "message": "最新交易日宽基ETF份额突变超过10%已隔离",
            },
        }
        gate_ok = gate_market_review_facts(healthy_data)
        self.assertTrue(gate_ok["conclusion_allowed"])
        self.assertIn("etf_flow_summary", gate_ok["quarantined_fields"])
        healthy_data["fact_gate"] = gate_ok
        _assert_review_gate_passed(healthy_data)

        msgs = _build_review_ai_messages("2026-04-10", healthy_data)
        full_prompt = "\n".join(m.get("content", "") for m in msgs)
        self.assertNotIn("宽基ETF资金动向", full_prompt)
        self.assertNotIn("宽基ETF份额动向", full_prompt)

    def test_morning_brief_gate_blocks_zero_industry_rank(self):
        gate = gate_morning_brief_facts(
            today_str="2026-04-10",
            overseas_intraday=[],
            yesterday_snapshot={"industry_rank": {"top": [{"name": "银行", "pct": 0.0}], "bottom": []}},
            overnight_news=[],
        )
        self.assertFalse(gate["conclusion_allowed"])
        drafts = build_blocked_morning_drafts({"column_title": "早盘速递"}, "2026-04-10", gate)
        self.assertTrue(drafts["gate_blocked"])
        self.assertEqual(drafts["wechat_short"], "")

    def test_intraday_cockpit_gate_blocks_missing_indices_and_breadth(self):
        gate = gate_intraday_cockpit_facts(
            curve_date="2026-04-10",
            latest_hhmm="10:30",
            indices_bar=[],
            five_gauges={
                "volume_pulse": {"current_turnover_yi": 0, "est_full_day_yi": None},
                "money_effect": {"up_count": 0, "down_count": 0},
            },
            breadth={"available": False},
            sector_rows=[],
        )
        self.assertFalse(gate["conclusion_allowed"])
        verdict = build_blocked_intraday_verdict(gate)
        brief = build_blocked_intraday_brief("2026-04-10", "10:30", gate)
        self.assertTrue(verdict["gate_blocked"])
        self.assertTrue(brief["gate_blocked"])


class TestStockLabelDecoupling(unittest.TestCase):
    def test_mature_paradigm_shift_not_labeled_new_sample(self):
        """上市多年老公司因高波动/增速换挡触发范式切换时，绝不能标成 new_sample（次新）。"""
        paradigm = _get_paradigm("cyclical_pb_ebitda")
        item = {
            "canonical": "SH:601919",
            "name": "中远海控",
            "market": "A",
            "currency_symbol": "¥",
            "price": 14.2,
            "pe": 5.5,
            "pb": 1.05,
            "profit_yoy": 20.0,
            "roe": 18.0,
        }
        val_hist = {
            "sample_days": 1180,
            "pb_pct_5y": 15.0,
            "pb_p25": 1.1,
            "pb_p50": 1.8,
            "pb_p75": 2.9,
            "pb_cv": 0.62,
        }
        trends = {
            "series": [
                {"period": "2024-12-31", "label": "2024A", "profit_yoy": 180.0, "roe": 25.0, "ocf_to_np": 1.1},
                {"period": "2025-12-31", "label": "2025A", "profit_yoy": 20.0, "roe": 18.0, "ocf_to_np": 1.0},
            ],
            "trend_code": "decelerating",
            "quality_grade": "A",
            "ocf_to_np": 1.0,
            "roe_avg": 21.5,
            "ocf_exempt": False,
        }
        va = compute_whitebox_valuation(item, val_hist, paradigm, trends)
        self.assertFalse(va["history_valid"])
        self.assertEqual(va["watermark_code"], "paradigm_shift")
        self.assertNotIn("次新", va["watermark_label"])

    def test_data_gap_and_hk_px_only_and_true_new_sample(self):
        paradigm = _get_paradigm("consumer_cashcow")
        base_item = {
            "canonical": "SH:600519",
            "name": "测试老股",
            "market": "A",
            "currency_symbol": "¥",
            "price": 100.0,
            "pe": 20.0,
            "pb": 5.0,
            "profit_yoy": 10.0,
            "roe": 20.0,
        }
        base_trends = {
            "series": [
                {"period": "2024-12-31", "label": "2024A", "profit_yoy": 12.0, "roe": 20.0, "ocf_to_np": 1.0},
                {"period": "2025-12-31", "label": "2025A", "profit_yoy": 10.0, "roe": 20.0, "ocf_to_np": 1.0},
            ],
            "trend_code": "resilient",
            "quality_grade": "A",
            "ocf_to_np": 1.0,
            "roe_avg": 20.0,
            "ocf_exempt": False,
        }

        # 1) sample_days == 0 -> data_gap（历史样本暂缺，而非次新）
        va_gap = compute_whitebox_valuation(base_item, {"sample_days": 0}, paradigm, base_trends)
        self.assertEqual(va_gap["watermark_code"], "data_gap")
        self.assertNotIn("次新", va_gap["watermark_label"])

        # 2) is_price_position_only == True -> hk_px_only（港股同业锚，而非次新）
        hk_item = dict(base_item, canonical="HK:00700", name="腾讯控股", market="HK", currency_symbol="HK$")
        va_hk = compute_whitebox_valuation(
            hk_item,
            {"sample_days": 1200, "is_price_position_only": True, "pe_pct_5y": 35.0},
            paradigm,
            base_trends,
        )
        self.assertEqual(va_hk["watermark_code"], "hk_px_only")
        self.assertNotIn("次新", va_hk["watermark_label"])

        # 3) 0 < sample_days < 750 -> 真次新 new_sample
        va_new = compute_whitebox_valuation(
            base_item,
            {"sample_days": 320, "pe_pct_5y": 40.0, "pe_p25": 15.0, "pe_p50": 20.0, "pe_p75": 25.0},
            paradigm,
            base_trends,
        )
        self.assertEqual(va_new["watermark_code"], "new_sample")
        self.assertIn("次新", va_new["watermark_label"])


if __name__ == "__main__":
    unittest.main()
