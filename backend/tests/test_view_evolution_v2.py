"""观点演进 2.0（P1-P4）端到端单测：概率预测与结算、条件树、红蓝对抗、类比检索、分歧账本、学习周报与对客稿隔离。"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta


class TestViewEvolutionV2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="astock_evo_v2_")
        os.environ["ASTOCK_DATA_DIR"] = self.tmpdir
        from app.db import init_db
        init_db()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_full_cognition_and_weekly_report_pipeline(self) -> None:
        import app.services.dakang_card_engine as engine
        from app.services.dakang_card_engine import build_phase_dakang_pack
        from app.services.unified_memory_service import (
            list_pending_stance_suggestions,
            record_edit_and_learn_triple,
            resolve_stance_suggestion,
        )
        from app.services.view_cognition_service import get_cognition_overview, save_tree
        from app.services.view_debate_service import disagreement_summary
        from app.services.view_weekly_report_service import build_weekly_learning_report

        d1 = datetime.now().strftime("%Y-%m-%d")
        d2 = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")

        def mk_anchors(**kw):
            base = dict(
                sh_close=3620,
                sh_int=3620,
                sh_pct=0.12,
                cy_pct=1.45,
                turnover_yi=14000,
                turnover_wanyi=1.40,
                dist_shrink_round100_yi=1000,
                up_count=2000,
                down_count=2800,
                diff_prev_yi=-300,
                limit_up=50,
                limit_down=3,
                is_closed=True,
            )
            base.update(kw)
            return base

        orig_fn = engine.compute_deterministic_fact_anchors
        try:
            # 1) D1 早报 + 盘后（破位缩量触发条件树与建议，置信度下降促使对客稿自动降调，且对客稿不含内部演进句）
            engine.compute_deterministic_fact_anchors = lambda **_: mk_anchors()
            p_m1 = build_phase_dakang_pack("morning", d1, {})
            self.assertNotIn("早报判断", p_m1["card_a"]["body"])
            self.assertEqual(len(p_m1["cognition"]["predictions"]), 3)

            engine.compute_deterministic_fact_anchors = lambda **_: mk_anchors(
                sh_close=3585, sh_int=3585, sh_pct=-1.25, turnover_yi=12800, turnover_wanyi=1.28,
                up_count=700, down_count=4200,
            )
            p_r1 = build_phase_dakang_pack("review", d1, {})
            self.assertGreaterEqual(p_r1["cognition"]["settled_now"], 3)
            self.assertNotIn("未兑现", p_r1["card_a"]["body"])  # 对客稿不放内部演进句
            self.assertTrue(p_r1["card_a"]["number_trace"]["passed"])
            self.assertLess(p_r1["cognition"]["debate"]["confidence"], 55)

            # 用户驳回 AI 建议 + 提交改稿学习
            for sug in list_pending_stance_suggestions():
                resolve_stance_suggestion(sug["id"], accept=False)
            record_edit_and_learn_triple(
                date_str=d1,
                phase="review",
                regime_key=p_r1["regime"]["regime_key"],
                before_headline=p_r1["card_a"]["headline"],
                before_body=p_r1["card_a"]["body"],
                final_headline=p_r1["card_a"]["headline"],
                final_body="值得注意的是，" + p_r1["card_a"]["body"].replace("值得注意的是，", "") + "守住先手底线。",
                chosen_variant="B",
            )

            # 2) D2 盘后反弹结算前日「明日」题与分歧账本
            engine.compute_deterministic_fact_anchors = lambda **_: mk_anchors(
                sh_close=3645, sh_int=3645, sh_pct=0.65, turnover_yi=13600, turnover_wanyi=1.36,
                up_count=3500, down_count=1500,
            )
            p_r2 = build_phase_dakang_pack("review", d2, {})
            self.assertTrue(p_r2["card_a"]["number_trace"]["passed"])

            ov = get_cognition_overview()
            self.assertGreaterEqual(ov["scorecard"]["settled"], 6)

            dis = disagreement_summary()
            self.assertGreaterEqual(dis["total"], 1)

            # 3) 条件树自定义保存校验
            saved = save_tree(ov["tree"])
            self.assertFalse(saved["auto"])

            # 4) 生成周末学习周报
            rep = build_weekly_learning_report(as_of=d2, persist=True)
            self.assertIn("week_id", rep)
            self.assertGreaterEqual(rep["scorecard"]["pred_settled"], 6)
            self.assertTrue(len(rep["absorbed"]) >= 1)
            self.assertTrue(len(rep["next_actions"]) >= 1)
        finally:
            engine.compute_deterministic_fact_anchors = orig_fn


if __name__ == "__main__":
    unittest.main()
