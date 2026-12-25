"""Phase 2 单元测试：三套独立周期深度 Schema、假说确认门过滤与分周期路由预算。"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from app.services.periodic_research_schema import (
    build_brief_proposal_prompt,
    build_period_draft_prompt,
    format_confirmed_brief_block,
    get_period_profile,
    normalize_deep_sections,
    normalize_research_brief,
)


def _bounds(label: str) -> dict:
    return {
        "review_start": "2026-04-06",
        "review_end": "2026-04-10",
        "review_label": label,
        "forecast_start": "2026-04-13",
        "forecast_end": "2026-04-17",
        "forecast_label": "04.13–04.17",
    }


class TestPeriodicPhase2Schema(unittest.TestCase):
    def test_three_periods_have_distinct_schemas_and_escalating_budgets(self) -> None:
        w = get_period_profile("weekly")
        m = get_period_profile("monthly")
        a = get_period_profile("annual")

        self.assertEqual(len({w["schema_id"], m["schema_id"], a["schema_id"]}), 3)
        self.assertLess(w["draft_max_tokens"], m["draft_max_tokens"])
        self.assertLess(m["draft_max_tokens"], a["draft_max_tokens"])

        w_ids = [s["id"] for s in w["deep_sections"]]
        m_ids = [s["id"] for s in m["deep_sections"]]
        a_ids = [s["id"] for s in a["deep_sections"]]
        self.assertIn("rhythm_verdict", w_ids)
        self.assertIn("macro_second_derivative", m_ids)
        self.assertIn("valuation_anchor_odds", a_ids)
        self.assertTrue(set(w_ids).isdisjoint(set(m_ids)))
        self.assertTrue(set(m_ids).isdisjoint(set(a_ids)))

    def test_confirmed_brief_filters_disabled_hypotheses(self) -> None:
        raw = {
            "core_contradiction": "流动性扩张与盈利修复错位 [E01]",
            "non_consensus_insight": "市场低估了ERP分位保护 [E05]",
            "hypotheses": [
                {
                    "id": "H1",
                    "title": "红利低波继续占优",
                    "thesis": "10Y中债维持低位 [E06]",
                    "verify_signal": "红利相对沪深300超额为正",
                    "falsify_line": "10Y中债上破2.2%",
                    "enabled": True,
                },
                {
                    "id": "H2",
                    "title": "被投顾取消的假说",
                    "thesis": "不应出现在最终锁定骨架中",
                    "enabled": False,
                },
            ],
            "confirmed": True,
        }
        norm = normalize_research_brief(raw)
        self.assertEqual(len(norm["hypotheses"]), 2)
        block = format_confirmed_brief_block(norm)
        self.assertIn("红利低波继续占优", block)
        self.assertNotIn("被投顾取消的假说", block)

    def test_prompts_embed_period_schema_and_citation_rules(self) -> None:
        b = _bounds("2026年3月")
        brief_p = build_brief_proposal_prompt("monthly", b)
        self.assertIn("fact_ledger", brief_p)
        self.assertIn("hypotheses", brief_p)

        draft_p = build_period_draft_prompt(
            "monthly",
            b,
            {"label": "见微 · 研究月刊"},
            "",
            confirmed_brief={"core_contradiction": "宏观斜率回升 [E08]", "confirmed": True},
        )
        self.assertIn("monthly_macro_rotation_v1", draft_p)
        self.assertIn("macro_second_derivative", draft_p)
        self.assertIn("100% 忠实承接并深度展开已确认假说", draft_p)

    def test_normalize_deep_sections_and_propose_brief_end_to_end(self) -> None:
        secs = normalize_deep_sections(
            [
                {
                    "id": "valuation_anchor_odds",
                    "title": "5年ERP高位封杀深跌空间",
                    "body": "当前沪深300 ERP 6.08% [E07]，处于近5年高位。",
                    "bullets": ["PE 12.6倍 [E07]"],
                    "key_metric": "ERP > 6%",
                }
            ],
            "annual",
        )
        self.assertEqual(len(secs), 1)
        self.assertEqual(secs[0]["kicker"], "02 · 5年估值锚与 3×3 赔率矩阵定价")

        # 端到端 mock 测试 propose_periodic_research_brief（零外网、零真实 LLM 消耗）
        from app.services import periodic_report_service as prs

        fake_ctx = {
            "g_key": "monthly",
            "key_date": "2026-03-31",
            "bounds": _bounds("2026年3月"),
            "profile": get_period_profile("monthly"),
            "user_content": "mock_user_content",
            "fact_graph": {
                "nodes": [
                    {
                        "id": "E01",
                        "entity": "沪深300",
                        "aliases": ["沪深300"],
                        "numbers": [{"value": -2.4, "unit": "%", "bucket": "pct"}],
                    }
                ],
                "material_nodes": [],
            },
        }
        fake_llm_resp = (
            {
                "core_contradiction": "沪深300回调 -2.40% [E01] 反映估值消化。",
                "non_consensus_insight": "盈利端尚未失速。",
                "client_interaction_angle": "聊下月仓位再平衡",
                "hypotheses": [
                    {
                        "id": "H1",
                        "title": "估值消化接近尾声",
                        "thesis": "沪深300下跌 2.40% [E01] 后赔率改善。",
                        "verify_signal": "月度成交维持万亿以上",
                        "falsify_line": "跌破前低",
                    }
                ],
            },
            "mock-model",
        )
        with (
            patch.object(prs.llm, "available", return_value=True),
            patch.object(prs, "_prepare_ai_inputs", return_value=fake_ctx),
            patch.object(prs.llm, "chat_json", return_value=fake_llm_resp),
        ):
            res = prs.propose_periodic_research_brief("monthly", "2026-03-31")
        self.assertTrue(res["ok"])
        self.assertEqual(res["schema_id"], "monthly_macro_rotation_v1")
        self.assertTrue(res["grounding"]["passed"])
        self.assertEqual(len(res["brief"]["hypotheses"]), 1)


if __name__ == "__main__":
    unittest.main()
