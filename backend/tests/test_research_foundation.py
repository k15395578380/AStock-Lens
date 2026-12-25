"""统一研究底座 Phase 1 测试。

测试应在临时 ASTOCK_DATA_DIR 中执行，避免触碰真实业务库。
"""
from __future__ import annotations

import unittest
import uuid

from app.db import Report, SessionLocal, init_db
from app.services import research_base_service as research
from app.tenant import tenant_scope


class ResearchFoundationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_db()
        cls.prefix = "test:" + uuid.uuid4().hex[:10]

    def test_old_report_table_and_new_foundation_can_coexist(self) -> None:
        with SessionLocal() as session:
            self.assertIsNotNone(session.query(Report).first() or True)
            table_names = {
                row[0]
                for row in session.execute(
                    __import__("sqlalchemy").text("select name from sqlite_master where type='table'")
                ).all()
            }
        self.assertIn("reports", table_names)
        self.assertIn("research_sources", table_names)
        self.assertIn("research_facts", table_names)
        self.assertIn("research_snapshots", table_names)
        self.assertIn("research_report_versions", table_names)

    def test_end_to_end_task_snapshot_claim_report_and_publish(self) -> None:
        p = self.prefix + ":e2e"
        source = research.register_source(
            {
                "source_key": p + ":source",
                "name": "测试官方源",
                "domain": "china_macro",
                "source_kind": "official",
                "status": "planned",
            }
        )
        document = research.save_document(
            {
                "document_key": p + ":doc",
                "source_id": source["id"],
                "source_name": source["name"],
                "title": "测试宏观资料",
                "published_at": "2026-12-20 10:00:00",
                "raw_content": "原始资料内容",
            }
        )
        fact = research.record_fact(
            {
                "fact_key": p + ":fact",
                "domain": "china_macro",
                "indicator": "测试指标",
                "entity": "中国",
                "value_float": 49.8,
                "unit": "点",
                "period": "2026-11",
                "published_at": "2026-12-20 10:00:00",
                "source_document_id": document["id"],
                "status": "verified",
            }
        )
        metric = research.record_metric(
            {
                "metric_key": p + ":metric",
                "domain": "china_macro",
                "name": "测试变化",
                "value_float": -0.2,
                "unit": "点",
                "period": "2026-11",
                "formula": "本期减上期",
                "input_fact_ids": [fact["id"]],
            }
        )
        snapshot = research.create_snapshot(
            {
                "snapshot_key": p + ":snapshot",
                "name": "测试封账快照",
                "domain": "china_macro",
                "as_of_time": "2026-12-20 16:00:00",
                "fact_ids": [fact["id"]],
                "metric_ids": [metric["id"]],
            }
        )
        sealed = research.seal_snapshot(snapshot["id"])
        self.assertEqual(sealed["status"], "sealed")
        self.assertEqual(sealed["is_sealed"], 1)

        task = research.create_task(
            {
                "task_key": p + ":task",
                "report_type": "monthly",
                "period_start": "2026-11-01",
                "period_end": "2026-11-30",
                "as_of_time": "2026-12-20 16:00:00",
                "scope": ["china_macro"],
                "core_question": "测试宏观问题",
                "snapshot_id": sealed["id"],
            }
        )
        claim = research.create_claim(
            task["id"],
            {
                "claim_text": "测试景气仍然偏弱",
                "fact_ids": [fact["id"]],
                "support_conditions": ["指标低于50"],
                "falsification_conditions": ["指标连续回到50以上"],
            },
        )
        self.assertEqual(claim["task_id"], task["id"])

        report = research.create_report_version(
            task["id"],
            {
                "snapshot_id": sealed["id"],
                "output_format": "internal",
                "content_text": "测试报告正文",
            },
        )
        with self.assertRaises(research.ResearchValidationError):
            research.publish_report_version(report["id"])
        approved = research.review_report_version(
            report["id"],
            {"decision": "approved", "reviewer": "测试审核人", "review_notes": "事实和快照均已核对"},
        )
        self.assertEqual(approved["status"], "approved")
        published = research.publish_report_version(report["id"])
        self.assertEqual(published["status"], "published")
        self.assertEqual(research.get_overview()["counts"]["sealed_snapshots"] >= 1, True)

    def test_raw_fact_cannot_be_sealed_and_future_fact_is_rejected(self) -> None:
        p = self.prefix + ":guard"
        raw_fact = research.record_fact(
            {
                "fact_key": p + ":raw",
                "domain": "a_share",
                "indicator": "测试行情",
                "value_float": 1.0,
                "published_at": "2026-12-20 09:00:00",
                "status": "raw",
            }
        )
        raw_snapshot = research.create_snapshot(
            {
                "snapshot_key": p + ":raw-snapshot",
                "as_of_time": "2026-12-20 16:00:00",
                "fact_ids": [raw_fact["id"]],
            }
        )
        with self.assertRaises(research.ResearchValidationError):
            research.seal_snapshot(raw_snapshot["id"])

        future_fact = research.record_fact(
            {
                "fact_key": p + ":future",
                "domain": "us_macro",
                "indicator": "测试未来数据",
                "value_float": 1.0,
                "published_at": "2026-12-21 09:00:00",
                "status": "verified",
            }
        )
        with self.assertRaises(research.ResearchValidationError):
            research.create_snapshot(
                {
                    "snapshot_key": p + ":future-snapshot",
                    "as_of_time": "2026-12-20 16:00:00",
                    "fact_ids": [future_fact["id"]],
                }
            )

    def test_tenant_rows_are_isolated(self) -> None:
        p = self.prefix + ":tenant"
        with tenant_scope("tenant-a", 11):
            a = research.register_source(
                {"source_key": p, "name": "租户 A", "domain": "a_share", "source_kind": "official"}
            )
            self.assertEqual(research.list_sources()[0]["name"], "租户 A")
        with tenant_scope("tenant-b", 12):
            self.assertEqual(research.list_sources(), [])
            b = research.register_source(
                {"source_key": p, "name": "租户 B", "domain": "a_share", "source_kind": "official"}
            )
            self.assertNotEqual(a["id"], b["id"])


if __name__ == "__main__":
    unittest.main()
