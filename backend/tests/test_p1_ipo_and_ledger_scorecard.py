"""P1 核心升级单元测试：
1. 打新雷达强熔断与精细分层：
   - A 股新股缺发行价/发行PE/行业PE时严禁落入 low，必须进入 unknown 暂缺熔断态；
   - A 股完整估值下精准区分折价低破发、中性常规、高价/高PE预警与画像标签；
   - 可转债缺转股价值时进入 unknown 熔断态；结合评级(AAA/AA+/AA-/A+)与规模区分精细层级。
2. 台账真实命中率计分卡 + 盲区自动暴露 + AI 自校准提示词注入：
   - 严格按 hit/(hit+miss) 计算真实胜率，neutral 单独统计不充数，零样本返回 None；
   - 准确聚合分维度(by_metric)、分市况(by_regime)、TimelineBetVerdict、HumanDeltaLedger；
   - 命中率 < 50% 且有效样本 >= 2 时自动暴露盲区并产出可执行 AI 自校准提示词；
   - build_verification_ledger 返回内嵌 scorecard 与真实命中率指标。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import date

_TMP_DIR = tempfile.mkdtemp(prefix="astock_p1_test_")
os.environ["ASTOCK_DATA_DIR"] = _TMP_DIR

_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.db import HumanDeltaLedger, SessionLocal, TimelineBetVerdict, init_db
from app.services.ipo_radar_service import _enrich_a_ipo, _enrich_kzz, get_ipo_radar_workspace
from app.services.ledger_scorecard_service import (
    build_ai_self_calibration_prompt,
    compute_ledger_scorecard,
)
from app.services.scenario_tracker_service import build_verification_ledger

init_db()


class TestIpoFailClosedAndFineTags(unittest.TestCase):
    def setUp(self) -> None:
        self.today = date(2026, 6, 15)
        self.thermo_normal = {"break_rate_pct": 5.0}
        self.thermo_cold = {"break_rate_pct": 25.0}

    def test_a_ipo_missing_pe_must_fail_closed_unknown(self) -> None:
        item = {
            "code": "688999",
            "name": "未盈利科技",
            "apply_code": "787999",
            "issue_price": 28.5,
            "issue_pe": None,
            "industry_pe": 32.0,
            "apply_date": "2026-06-15",
            "pay_date": "2026-06-17",
            "listing_date": "",
            "main_business": "从事人工智能芯片研发",
        }
        res = _enrich_a_ipo(item, self.thermo_normal, self.today)
        self.assertFalse(res["data_complete"])
        self.assertEqual(res["risk_level"], "unknown")
        self.assertIn("暂缺", res["risk_label"])
        self.assertEqual(res["tier_code"], "data_missing")
        self.assertIn("估值暂缺", res["profile_tags"])
        self.assertIn("双创高波动", res["profile_tags"])

    def test_a_ipo_discount_vs_high_val_tiers(self) -> None:
        cheap = _enrich_a_ipo(
            {
                "code": "603123",
                "name": "折价制造",
                "issue_price": 18.0,
                "issue_pe": 16.0,
                "industry_pe": 25.0,
                "apply_date": "2026-06-15",
                "pay_date": "2026-06-17",
            },
            self.thermo_normal,
            self.today,
        )
        self.assertTrue(cheap["data_complete"])
        self.assertEqual(cheap["risk_level"], "low")
        self.assertEqual(cheap["tier_code"], "discount_low_risk")
        self.assertIn("显著折价", cheap["profile_tags"])

        expensive = _enrich_a_ipo(
            {
                "code": "301888",
                "name": "高价溢价",
                "issue_price": 68.0,
                "issue_pe": 45.0,
                "industry_pe": 30.0,
                "apply_date": "2026-06-15",
                "pay_date": "2026-06-17",
            },
            self.thermo_cold,
            self.today,
        )
        self.assertTrue(expensive["data_complete"])
        self.assertEqual(expensive["risk_level"], "high")
        self.assertEqual(expensive["tier_code"], "cautious_high_val")
        self.assertIn("溢价发行", expensive["profile_tags"])
        self.assertIn("高单签成本", expensive["profile_tags"])

    def test_kzz_missing_tv_and_credit_scale_tiers(self) -> None:
        missing = _enrich_kzz(
            {
                "code": "123999",
                "name": "缺值转债",
                "rating": "AA",
                "issue_scale_yi": 6.0,
                "transfer_value": None,
                "apply_date": "2026-06-15",
            },
            self.today,
        )
        self.assertFalse(missing["data_complete"])
        self.assertEqual(missing["risk_level"], "unknown")
        self.assertIn("暂缺", missing["risk_label"])

        weak = _enrich_kzz(
            {
                "code": "123888",
                "name": "弱评级转债",
                "rating": "A+",
                "issue_scale_yi": 3.2,
                "transfer_value": 92.0,
                "apply_date": "2026-06-15",
            },
            self.today,
        )
        self.assertTrue(weak["data_complete"])
        self.assertEqual(weak["risk_level"], "high")
        self.assertIn("A+弱评级警示", weak["profile_tags"])
        self.assertIn("小盘高弹性(<5亿)", weak["profile_tags"])

        solid = _enrich_kzz(
            {
                "code": "113001",
                "name": "高评级大盘转债",
                "rating": "AAA",
                "issue_scale_yi": 50.0,
                "transfer_value": 102.5,
                "apply_date": "2026-06-15",
            },
            self.today,
        )
        self.assertEqual(solid["risk_level"], "low")
        self.assertIn("AAA高评级", solid["profile_tags"])
        self.assertIn("大盘稳健(≥30亿)", solid["profile_tags"])

    def test_workspace_propagates_profile_tags_to_timeline(self) -> None:
        ws = get_ipo_radar_workspace(
            week_offset=0,
            today_override=self.today,
            bundle_override={
                "fetched_at": "2026-06-15 08:00:00",
                "a_raw": [
                    {
                        "asset_type": "A_IPO",
                        "code": "920100",
                        "name": "北交测试",
                        "apply_code": "920100",
                        "board": "北交所",
                        "industry": "工控 / 工业自动化",
                        "issue_price": 12.0,
                        "issue_pe": None,
                        "industry_pe": 28.0,
                        "apply_date": "2026-06-15",
                        "pay_date": "2026-06-15",
                        "listing_date": "",
                        "main_business": "PLC控制器",
                    }
                ],
                "kzz_raw": [],
                "sources_status": {"a_hs": "ok", "a_bj": "ok", "kzz": "ok"},
            },
        )
        monday_events = ws["week_timeline"][0]["events"]
        self.assertEqual(len(monday_events), 1)
        self.assertEqual(monday_events[0]["risk_level"], "unknown")
        self.assertIn("北交所现金冻资", monday_events[0]["profile_tags"])
        self.assertFalse(monday_events[0]["data_complete"])


class TestLedgerScorecardAndBlindspots(unittest.TestCase):
    def setUp(self) -> None:
        with SessionLocal() as s:
            s.query(TimelineBetVerdict).delete()
            s.query(HumanDeltaLedger).delete()
            s.commit()

    def test_zero_sample_fails_closed(self) -> None:
        sc = compute_ledger_scorecard(days=30, archive_override={}, review_map_override={})
        self.assertEqual(sc["status"], "insufficient_sample")
        self.assertIsNone(sc["overall"]["hit_rate_pct"])
        self.assertEqual(build_ai_self_calibration_prompt(scorecard_override=sc), "")

    def test_real_hit_rate_blindspot_detection_and_prompt_injection(self) -> None:
        archive = {
            "2026-06-10": {
                "morning": {
                    "source_mode": "ai",
                    "stage_verdict": "昨日放量后维持结构轮动。",
                    "watch_signals": ["两市成交额站稳 18000 亿以上", "主线关注【半导体】延续"],
                    "propositions": [
                        {"id": "turnover", "label": "成交>=18000亿", "metric": "turnover_yi", "operator": ">=", "target": 18000},
                        {"id": "sector", "label": "半导体领涨", "metric": "top_sector", "operator": "in_top", "target": "半导体"},
                    ],
                }
            },
            "2026-06-11": {
                "morning": {
                    "source_mode": "ai",
                    "stage_verdict": "防守控回撤阶段。",
                    "watch_signals": ["两市成交额站稳 17000 亿以上"],
                    "propositions": [
                        {"id": "turnover", "label": "成交>=17000亿", "metric": "turnover_yi", "operator": ">=", "target": 17000},
                        {"id": "regime", "label": "防守基调", "metric": "regime", "operator": "regime_match", "target": "cautious_or_base"},
                    ],
                }
            },
            "2026-06-12": {
                "morning": {
                    "source_mode": "custom",
                    "stage_verdict": "防守控回撤阶段。",
                    "watch_signals": ["两市成交额站稳 16500 亿以上"],
                    "propositions": [
                        {"id": "turnover", "label": "成交>=16500亿", "metric": "turnover_yi", "operator": ">=", "target": 16500},
                        {"id": "regime", "label": "防守基调", "metric": "regime", "operator": "regime_match", "target": "cautious_or_base"},
                    ],
                }
            },
        }
        reviews = {
            "2026-06-10": {
                "indices": [{"name": "上证指数", "pct": -0.8}, {"name": "创业板指", "pct": -1.2}],
                "total_turnover_yi": 14000,
                "turnover_diff_pct": -12.0,
                "breadth": {"up": 1200, "down": 3800},
                "industry_top": [{"name": "银行"}],
                "industry_bottom": [{"name": "半导体"}],
            },
            "2026-06-11": {
                "indices": [{"name": "上证指数", "pct": -0.6}, {"name": "创业板指", "pct": -0.9}],
                "total_turnover_yi": 13500,
                "turnover_diff_pct": -4.0,
                "breadth": {"up": 1500, "down": 3500},
                "industry_top": [{"name": "电力"}],
                "industry_bottom": [{"name": "计算机"}],
            },
            "2026-06-12": {
                "indices": [{"name": "上证指数", "pct": 0.1}, {"name": "创业板指", "pct": 0.2}],
                "total_turnover_yi": 14500,
                "turnover_diff_pct": 7.0,
                "breadth": {"up": 2600, "down": 2400},
                "industry_top": [{"name": "通信"}],
                "industry_bottom": [{"name": "地产"}],
            },
        }

        # 写入真实暗房验真与人工纠偏样本
        with SessionLocal() as s:
            s.add_all([
                TimelineBetVerdict(
                    trade_date="2026-06-10",
                    branch_code="A",
                    hypothesis_text="半小时放量反包",
                    verdict_status="FALSIFIED",
                    culprit_industries=json.dumps([{"name": "半导体"}]),
                ),
                TimelineBetVerdict(
                    trade_date="2026-06-11",
                    branch_code="A",
                    hypothesis_text="午后科技修复",
                    verdict_status="FALSIFIED",
                    culprit_industries=json.dumps([{"name": "半导体"}]),
                ),
                HumanDeltaLedger(
                    trade_date="2026-06-10",
                    slot="review",
                    market_regime="缩量阴跌",
                    ai_stance="optimistic",
                    human_stance="cautious",
                    stance_shifted=1,
                    next_3d_return_pct=-2.1,
                ),
                HumanDeltaLedger(
                    trade_date="2026-06-11",
                    slot="review",
                    market_regime="缩量阴跌",
                    ai_stance="optimistic",
                    human_stance="cautious",
                    stance_shifted=1,
                    next_3d_return_pct=-1.5,
                ),
            ])
            s.commit()

        sc = compute_ledger_scorecard(
            days=30,
            archive_override=archive,
            review_map_override=reviews,
        )
        # 6 propositions total: turnover missed 3/3, top_sector missed 1/1, regime hit 2/2 => 2 hit, 4 miss => 33.3%
        self.assertEqual(sc["status"], "ready")
        self.assertEqual(sc["overall"]["hit"], 2)
        self.assertEqual(sc["overall"]["miss"], 4)
        self.assertEqual(sc["overall"]["hit_rate_pct"], 33.3)

        # turnover_yi must be detected as a high-severity blindspot (0% hit rate on 3 samples)
        bs_ids = {b["id"] for b in sc["blindspots"]}
        self.assertIn("metric:turnover_yi", bs_ids)
        self.assertIn("bet_verdict:falsified", bs_ids)
        self.assertIn("human_delta:override", bs_ids)

        prompt_block = build_ai_self_calibration_prompt(scorecard_override=sc)
        self.assertIn("33.3%", prompt_block)
        self.assertIn("成交额绝对阈值", prompt_block)
        self.assertIn("纠偏纪律", prompt_block)

    def test_verification_ledger_includes_scorecard(self) -> None:
        ledger = build_verification_ledger(days=30)
        self.assertTrue(ledger["ok"])
        self.assertIn("scorecard", ledger)
        self.assertIn("proposition_hit_rate_pct", ledger["stats"])


if __name__ == "__main__":
    unittest.main()
