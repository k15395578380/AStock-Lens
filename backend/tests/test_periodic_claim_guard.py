"""对抗性单元测试：周期证据图谱（FactGraph）与句级 Claim-Evidence 硬核验。"""
from __future__ import annotations

import unittest

from app.services.periodic_fact_graph import (
    compile_fact_graph,
    format_fact_graph_for_prompt,
    verify_claim_evidence_grounding,
)


def _sample_bounds(review_label: str = "2026.04.06–04.10") -> dict:
    return {
        "review_start": "2026-04-06",
        "review_end": "2026-04-10",
        "review_label": review_label,
        "forecast_start": "2026-04-13",
        "forecast_end": "2026-04-17",
        "forecast_label": "04.13–04.17",
    }


def _sample_facts(*, coverage_ratio: float = 0.8, can_rank: bool = True) -> dict:
    return {
        "indices": [
            {"symbol": "sh000300", "name": "沪深300", "period_pct": -2.40, "end_close": 3820.5, "max_drawdown_pct": -3.10},
            {"symbol": "sz399006", "name": "创业板指", "period_pct": 3.50, "end_close": 2180.2, "max_drawdown_pct": -1.20},
            {"symbol": "sh000001", "name": "上证指数", "period_pct": -0.85, "end_close": 3290.1, "max_drawdown_pct": -1.50},
            {"symbol": "sh000852", "name": "中证1000", "period_pct": 1.60, "end_close": 6120.0, "max_drawdown_pct": -1.80},
        ],
        "cross_assets": [
            {"name": "标普500", "period_pct": 1.25},
            {"name": "COMEX黄金", "period_pct": 2.80},
        ],
        "turnover": {
            "avg_turnover_yi": 14500.0,
            "prev_avg_turnover_yi": 12800.0,
            "diff_pct": 13.3,
            "avg_sentiment_temp": 50.0,
        },
        "industries": {
            "days_covered": 4 if coverage_ratio >= 0.6 else 1,
            "expected_days": 5,
            "coverage_ratio": coverage_ratio,
            "can_rank": can_rank,
            "top": [
                {"name": "半导体", "period_pct": 5.40},
                {"name": "通信设备", "period_pct": 4.10},
            ],
            "bottom": [
                {"name": "煤炭", "period_pct": -3.20},
            ],
        },
        "macro": {
            "regime_label": "宽货币弱信用",
            "erp": {
                "hs300_pe": 12.6,
                "cn10y_yield": 1.85,
                "us10y_yield": 4.25,
                "erp_pct": 6.08,
                "erp_percentile_5y": 78.5,
            },
            "liquidity": {
                "margin_balance_yi": 18250.0,
                "margin_5d_diff_yi": 120.5,
                "m1_m2_scissors": -4.2,
                "m1_m2_3m_slope": 0.6,
            },
            "cycle": {
                "mfg_pmi": 50.5,
                "pmi_3m_slope": 0.4,
                "cpi_yoy": 0.3,
                "ppi_yoy": -1.8,
                "exports_yoy": 6.2,
                "exports_period": "2026-03",
            },
            "data_quality": {"stale_indicators": [{"label": "社融"}]},
        },
        "attribution": {
            "available": True,
            "total_return_pct": -2.40,
            "pe_contrib_pct": -3.10,
            "eps_contrib_pct": 0.70,
        },
        "annual_quarters": [
            {"quarter": "Q1", "hs300_pct": 4.2, "cy_pct": 8.5},
            {"quarter": "Q2", "hs300_pct": -1.5, "cy_pct": -3.2},
        ],
    }


def _sample_materials() -> dict:
    return {
        "items": [
            {
                "id": "mat_1",
                "title": "某头部券商半导体深度纪要",
                "source": "外部纪要",
                "digest": "晶圆厂2026年资本开支预计同比增长 18.5%，先进封装产能利用率升至 92%。",
            }
        ]
    }


class TestPeriodicClaimGuard(unittest.TestCase):
    def setUp(self) -> None:
        self.weekly_fg = compile_fact_graph(
            "weekly", _sample_facts(coverage_ratio=0.8, can_rank=True), _sample_bounds(), materials=_sample_materials()
        )
        self.nodes_by_entity = {n["entity"]: n for n in self.weekly_fg["nodes"]}

    def test_valid_cited_claims_pass(self) -> None:
        hs_id = self.nodes_by_entity["沪深300"]["id"]
        cy_id = self.nodes_by_entity["创业板指"]["id"]
        text = (
            f"本周沪深300回调 -2.40% [{hs_id}]，而创业板指逆势走强 +3.50% [{cy_id}]。"
            "据外部纪要显示，晶圆厂资本开支预计同比增长 18.5% [M01]。"
        )
        res = verify_claim_evidence_grounding(text, self.weekly_fg)
        self.assertTrue(res["passed"], f"预期合法引用通过，实际返回: {res}")
        self.assertGreaterEqual(res["checked_count"], 3)
        self.assertEqual(res["verified_count"], res["checked_count"])
        self.assertIn(hs_id, res["cited_ids"])
        self.assertIn("M01", res["cited_ids"])

    def test_entity_swap_attack_rejected(self) -> None:
        """对抗测试 1：张冠李戴（写沪深300却引用创业板指节点与涨幅）。"""
        cy_id = self.nodes_by_entity["创业板指"]["id"]
        text = f"本周沪深300大涨 +3.50% [{cy_id}]，带动权重修复。"
        res = verify_claim_evidence_grounding(text, self.weekly_fg)
        self.assertFalse(res["passed"])
        self.assertTrue(res["entity_mismatches"], f"应拦截主体错位，实际返回: {res}")

    def test_sign_flip_attack_rejected(self) -> None:
        """对抗测试 2：正负号反转（沪深300实际 -2.40%，写成 +2.40% 或 上涨 2.40%）。"""
        hs_id = self.nodes_by_entity["沪深300"]["id"]
        for bad in (
            f"本周沪深300收涨 +2.40% [{hs_id}]。",
            f"本周沪深300强势上涨 2.40% [{hs_id}]。",
        ):
            res = verify_claim_evidence_grounding(bad, self.weekly_fg)
            self.assertFalse(res["passed"], f"应拦截正负号反转: {bad}")
            self.assertTrue(res["sign_mismatches"], f"应记录 sign_mismatches: {res}")

    def test_unsigned_negative_verb_allowed(self) -> None:
        """对抗测试 3：自然中文负向动词（下跌 2.40%）对应 -2.40% 不误报。"""
        hs_id = self.nodes_by_entity["沪深300"]["id"]
        text = f"本周沪深300下跌 2.40% [{hs_id}]，权重承压。"
        res = verify_claim_evidence_grounding(text, self.weekly_fg)
        self.assertTrue(res["passed"], f"自然中文下跌表述不应误报: {res}")

    def test_unit_confusion_rejected(self) -> None:
        """对抗测试 4：单位混淆（情绪温度 50℃ 错写成 50%）。"""
        temp_node = next(
            (n for n in self.weekly_fg["nodes"] if "温度" in n["entity"] or "情绪" in n["entity"]),
            None,
        )
        self.assertIsNotNone(temp_node)
        text = f"本期市场情绪温度达到 50% [{temp_node['id']}]。"
        res = verify_claim_evidence_grounding(text, self.weekly_fg)
        self.assertFalse(res["passed"])
        self.assertTrue(res["unit_mismatches"] or res["ungrounded_numbers"], f"应拦截单位混淆: {res}")

    def test_invalid_citation_rejected(self) -> None:
        """对抗测试 5：幻觉引用不存在的证据编号 [E99]。"""
        text = "本周沪深300大涨 +5.00% [E99]。"
        res = verify_claim_evidence_grounding(text, self.weekly_fg)
        self.assertFalse(res["passed"])
        self.assertIn("E99", res["invalid_citations"])

    def test_tiered_data_degradation_policy(self) -> None:
        """分级数据口径测试：月报/年报天然省略日频行业；周报覆盖不足 <60% 自动降级且给出说明。"""
        monthly_fg = compile_fact_graph("monthly", _sample_facts(), _sample_bounds("2026年3月"))
        annual_fg = compile_fact_graph("annual", _sample_facts(), _sample_bounds("2025年度"))
        low_cov_weekly_fg = compile_fact_graph(
            "weekly", _sample_facts(coverage_ratio=0.2, can_rank=False), _sample_bounds()
        )

        self.assertFalse(any(n["category"] == "industry" for n in monthly_fg["nodes"]))
        self.assertFalse(any(n["category"] == "industry" for n in annual_fg["nodes"]))
        self.assertTrue(monthly_fg["omitted_reason"])
        self.assertTrue(annual_fg["omitted_reason"])

        self.assertFalse(any(n["category"] == "industry" for n in low_cov_weekly_fg["nodes"]))
        self.assertTrue(low_cov_weekly_fg["omitted_reason"])

        ledger = format_fact_graph_for_prompt(self.weekly_fg)
        self.assertTrue(any(row["id"] == "M01" for row in ledger))


if __name__ == "__main__":
    unittest.main()
