import os
import sys
import tempfile
import unittest

# Ensure isolated data directory before importing app modules
_TMP_DIR = tempfile.mkdtemp(prefix="astock_review_card_test_")
os.environ.setdefault("ASTOCK_DATA_DIR", _TMP_DIR)

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from unittest.mock import patch

from app.services.anti_ai_slop import audit_anti_ai_slop
from app.services.advisor_playbook_service import (
    build_playbook_prompt_block,
    delete_learned_memory,
    get_advisor_playbook,
    learn_from_user_edit,
    list_learned_memories,
    save_advisor_playbook,
    save_ai_draft_snapshot,
)
from app.services.review_extras_service import (
    _build_dynamic_rule_review_verdict,
    _build_rule_headline,
    build_review_extras,
)
from app.services.review_service import _compute_sector_vane_and_extremes


class TestReviewClientCardUpgrade(unittest.TestCase):
    def test_anti_ai_slop_blocks_conditional_hedging(self):
        bad_samples = [
            "若明日不能放量站上3400点，则短线继续承压。",
            "明日观察电力板块能否延续强势。",
            "明天先看成交额能否放大到1.5万亿。",
            "只有放量突破才算真正企稳。",
            "需要回踩确认后才能确认底部成立。",
            "核心看龙头能否站稳五日线。",
        ]
        for text in bad_samples:
            res = audit_anti_ai_slop(text)
            self.assertFalse(res["passed"], f"应拦截套话却放行: {text}")
            self.assertGreater(len(res["hits"]), 0)

        good_sample = (
            "沪指缩量微涨0.12%报3632点，1.49万亿还不到地量；"
            "游戏与算力开盘冲高回落、电力逆势走强，望变电气拿下3板。"
            "当前属于存量轮动兑现期，股票继续控仓看戏，不追早盘脉冲。"
        )
        res_ok = audit_anti_ai_slop(good_sample)
        self.assertTrue(res_ok["passed"], f"正常直白观点不应被误杀: {res_ok['hits']}")

    def test_rule_headline_and_verdict_across_regimes(self):
        regimes = [
            # 1. 放量普涨
            dict(
                sh_pct=1.45, cy_pct=2.35, tot_yi=18200.0, diff_yi=2650.0, diff_pct=17.0,
                vol_desc="18,200.0 亿元（较昨日放量 +2,650.0亿 / +17.0%）",
                up_cnt=4200, down_cnt=900, zt_cnt=95, dt_cnt=2, zb_cnt=14,
                seal_rate=87.2, prev_zt_prem=3.4, temp=76,
                top_ind_name="电网设备", top_ind_str="电网设备(+4.20%)",
                bot_ind_name="银行", bot_ind_str="银行(-0.40%)",
                top_leader_name="望变电气", dt_leader_name="",
            ),
            # 2. 缩量震荡
            dict(
                sh_pct=0.10, cy_pct=-0.95, tot_yi=14900.0, diff_yi=-1850.0, diff_pct=-11.0,
                vol_desc="14,900.0 亿元（较昨日缩量 -1,850.0亿 / -11.0%）",
                up_cnt=2100, down_cnt=2950, zt_cnt=48, dt_cnt=9, zb_cnt=22,
                seal_rate=68.5, prev_zt_prem=0.6, temp=46,
                top_ind_name="汽车整车", top_ind_str="汽车整车(+2.80%)",
                bot_ind_name="半导体", bot_ind_str="半导体(-2.40%)",
                top_leader_name="望变电气", dt_leader_name="某高位科技",
            ),
            # 3. 放量普跌分歧
            dict(
                sh_pct=-1.68, cy_pct=-2.90, tot_yi=19500.0, diff_yi=2100.0, diff_pct=12.0,
                vol_desc="19,500.0 亿元（较昨日放量 +2,100.0亿 / +12.0%）",
                up_cnt=680, down_cnt=4520, zt_cnt=24, dt_cnt=38, zb_cnt=29,
                seal_rate=45.3, prev_zt_prem=-2.8, temp=22,
                top_ind_name="贵金属", top_ind_str="贵金属(+1.60%)",
                bot_ind_name="算力", bot_ind_str="算力(-4.80%)",
                top_leader_name="赤峰黄金", dt_leader_name="高标算力A",
            ),
            # 4. 高分歧兑现
            dict(
                sh_pct=0.05, cy_pct=-0.30, tot_yi=16800.0, diff_yi=1800.0, diff_pct=12.0,
                vol_desc="16,800.0 亿元（较昨日放量 +1,800.0亿 / +12.0%）",
                up_cnt=2000, down_cnt=3100, zt_cnt=45, dt_cnt=12, zb_cnt=35,
                seal_rate=56.2, prev_zt_prem=-0.8, temp=44,
                top_ind_name="电力", top_ind_str="电力(+2.10%)",
                bot_ind_name="游戏", bot_ind_str="游戏(-3.20%)",
                top_leader_name="新特电气", dt_leader_name="冰川网络",
            ),
        ]

        for idx, r in enumerate(regimes):
            hl = _build_rule_headline(
                sh_pct=r["sh_pct"], cy_pct=r["cy_pct"], tot_yi=r["tot_yi"], diff_yi=r["diff_yi"],
                up_cnt=r["up_cnt"], down_cnt=r["down_cnt"], zt_cnt=r["zt_cnt"], dt_cnt=r["dt_cnt"],
                seal_rate=r["seal_rate"], prev_zt_prem=r["prev_zt_prem"],
                top_ind_name=r["top_ind_name"], bot_ind_name=r["bot_ind_name"],
            )
            self.assertTrue(10 <= len(hl) <= 32, f"Regime {idx} headline length unexpected: {hl}")
            self.assertTrue(audit_anti_ai_slop(hl)["passed"], f"Regime {idx} headline hit slop: {hl}")

            verdict, vars_txt, sigs = _build_dynamic_rule_review_verdict(
                sh_pct=r["sh_pct"], cy_pct=r["cy_pct"], tot_yi=r["tot_yi"], diff_pct=r["diff_pct"],
                vol_desc=r["vol_desc"], up_cnt=r["up_cnt"], down_cnt=r["down_cnt"],
                zt_cnt=r["zt_cnt"], dt_cnt=r["dt_cnt"], zb_cnt=r["zb_cnt"],
                seal_rate=r["seal_rate"], prev_zt_prem=r["prev_zt_prem"], temp=r["temp"],
                top_ind_name=r["top_ind_name"], top_ind_str=r["top_ind_str"],
                bot_ind_str=r["bot_ind_str"], etf_summary={"available": False},
                top_leader_name=r["top_leader_name"], dt_leader_name=r["dt_leader_name"],
            )
            for name, txt in [("stage_verdict", verdict), ("key_variables", vars_txt)]:
                self.assertTrue(bool(txt), f"Regime {idx} missing {name}")
                chk = audit_anti_ai_slop(txt)
                self.assertTrue(chk["passed"], f"Regime {idx} {name} hit slop {chk['hits']}: {txt}")
            for sig in sigs:
                chk = audit_anti_ai_slop(sig)
                self.assertTrue(chk["passed"], f"Regime {idx} signal hit slop {chk['hits']}: {sig}")

    def test_sector_vane_and_extremes_calculation(self):
        indices = [
            {"name": "上证指数", "pct": 0.20},
            {"name": "沪深300", "pct": -0.30},
            {"name": "创业板指", "pct": 1.10},
            {"name": "科创50", "pct": 0.90},
        ]
        ind_top = [
            {"name": "电网设备", "pct": 3.8, "amount_yi": 1800.0, "zt_count": 6, "leader": "望变电气", "persistence_tag": "主线延续"},
            {"name": "汽车整车", "pct": 2.9, "amount_yi": 1500.0, "zt_count": 4, "leader": "长城汽车", "persistence_tag": "首日爆发"},
            {"name": "农林牧渔", "pct": 1.7, "amount_yi": 900.0, "zt_count": 2, "leader": "东瑞股份", "persistence_tag": "低位轮动"},
        ]
        ind_bottom = [
            {"name": "半导体", "pct": -2.5, "amount_yi": 1100.0, "dt_count": 3, "zb_count": 2, "persistence_tag": "高位回吐"},
            {"name": "游戏", "pct": -1.8, "amount_yi": 600.0, "dt_count": 1, "zb_count": 3, "persistence_tag": "冲高回落"},
        ]
        ladder = [
            {"streak": 3, "stocks": [{"name": "望变电气", "industry": "电网设备"}]},
            {"streak": 1, "stocks": [{"name": "长城汽车", "industry": "汽车整车"}]},
        ]
        limit_down_stocks = [
            {"code": "000001", "name": "芯片高标", "industry": "半导体", "pct": -10.0, "amount_yi": 12.3, "board_tag": "跌停"},
            {"code": "000002", "name": "游戏冲高票", "industry": "游戏", "pct": -10.0, "amount_yi": 8.5, "board_tag": "跌停"},
        ]
        broken_stocks = [
            {"code": "000003", "name": "冰川炸板", "industry": "游戏", "pct": 2.1, "broken_count": 2, "amount_yi": 15.0},
        ]

        res = _compute_sector_vane_and_extremes(
            indices=indices,
            total_turnover_yi=14000.0,
            breadth={"limit_up": 20, "limit_down": 4, "broken": 10},
            industry_top=ind_top,
            industry_bottom=ind_bottom,
            zt_industry_counter={"电网设备": 6, "汽车整车": 4, "农林牧渔": 2},
            dt_industry_counter={"半导体": 3, "游戏": 1},
            zb_industry_counter={"半导体": 2, "游戏": 3},
            ladder=ladder,
            limit_down_stocks=limit_down_stocks,
            broken_stocks=broken_stocks,
        )

        vane = res["sector_vane"]
        self.assertAlmostEqual(vane["top3_amount_share_pct"], 30.0, places=1)
        self.assertAlmostEqual(vane["zt_concentration_pct"], 60.0, places=1)
        self.assertEqual(vane["top_focus_sector"], "电网设备")
        self.assertIn("中小盘", vane["style_label"])
        self.assertGreater(vane["style_spread_pct"], 1.0)

        self.assertEqual(res["zt_sector_top"][0]["name"], "电网设备")
        self.assertEqual(res["zt_sector_top"][0]["leader"], "望变电气")
        self.assertEqual(res["smash_sector_top"][0]["name"], "半导体")
        self.assertIn("芯片高标", res["smash_sector_top"][0]["representative_stocks"])

    def test_advisor_playbook_learning_closed_loop(self):
        pb = get_advisor_playbook()
        self.assertIn("博弈真相", pb["short_term_axis"])
        self.assertTrue(len(pb["forbidden_phrases"]) >= 4)

        updated = save_advisor_playbook({
            **pb,
            "custom_notes": "缩量不到地量不出手，坚决不追开盘8分钟量化脉冲。",
        })
        self.assertIn("量化脉冲", updated["custom_notes"])

        save_ai_draft_snapshot(
            date_str="2026-12-15",
            headline="两市缩量震荡，电网设备领涨",
            stage_verdict="今日市场缩量震荡整理，电网设备板块走强，后续关注量能变化。",
            key_variables="量能不足与板块轮动。",
            watch_signals=["观察明日是否放量。", "关注电力板块持续性。"],
        )
        learned = learn_from_user_edit(
            date_str="2026-12-15",
            final_headline="1.49万亿还不到地量，别急着抄底继续看戏",
            final_verdict="沪指微涨0.1%但科技线冲高回落，量化一步到位兑现后只剩套牢盘；电力望变电气3板独立走强。现在不上不下，股票继续控仓看戏。",
            final_vars="缩量未见地量 + 科技冲高回落抽血",
            final_sigs=["股票控仓看戏，等恐慌盘或极致缩量后再动手。", "严禁追早盘量化8分钟脉冲。"],
        )
        self.assertIsNotNone(learned)
        self.assertTrue(len(learned.get("learned_rules") or []) > 0)

        memories = list_learned_memories()
        self.assertTrue(any(m["id"] == learned["id"] for m in memories))

        prompt_block = build_playbook_prompt_block(max_memories=3)
        self.assertIn("三周期视角", prompt_block)
        self.assertIn("量化脉冲", prompt_block)
        self.assertIn("1.49万亿还不到地量", prompt_block)

        delete_learned_memory(learned["id"])
        memories_after = list_learned_memories()
        self.assertFalse(any(m["id"] == learned["id"] for m in memories_after))

    def test_build_review_extras_6dim_and_new_fields(self):
        payload = {
            "date": "2026-12-15",
            "indices": [
                {"name": "上证指数", "pct": 0.10, "price": 3632.0},
                {"name": "深证成指", "pct": -0.25, "price": 11200.0},
                {"name": "创业板指", "pct": -0.45, "price": 2322.6},
                {"name": "科创50", "pct": -0.98, "price": 980.0},
                {"name": "沪深300", "pct": 0.05, "price": 4100.0},
                {"name": "中证1000", "pct": -0.35, "price": 6200.0},
            ],
            "total_turnover_yi": 14900.0,
            "turnover_diff_yi": -1600.0,
            "turnover_diff_pct": -9.7,
            "breadth": {
                "up": 2150,
                "down": 2880,
                "limit_up": 52,
                "limit_down": 7,
                "broken": 18,
                "seal_rate_pct": 74.3,
                "max_board": 3,
                "prev_zt_premium_pct": 1.2,
            },
            "sentiment": {"temperature": 48, "stage": "存量博弈"},
            "industry_top": [
                {"name": "电网设备", "pct": 3.4, "zt_count": 6, "leader": "望变电气", "persistence_tag": "主线延续"},
                {"name": "汽车整车", "pct": 2.6, "zt_count": 3, "leader": "长城汽车", "persistence_tag": "首日爆发"},
            ],
            "industry_bottom": [
                {"name": "游戏", "pct": -2.1, "dt_count": 1, "zb_count": 3, "persistence_tag": "冲高回落"},
            ],
            "ladder": [
                {"streak": 3, "label": "3连板", "total_count": 1, "stocks": [{"name": "望变电气", "industry": "电网设备", "board_tag": "10cm"}]},
            ],
            "limit_down_stocks": [
                {"code": "300533", "name": "冰川网络", "industry": "游戏", "pct": -10.0, "amount_yi": 11.2, "board_tag": "跌停"},
            ],
            "broken_stocks": [
                {"code": "002555", "name": "三七互娱", "industry": "游戏", "pct": 1.8, "broken_count": 2, "amount_yi": 18.0},
            ],
            "zt_sector_top": [
                {"name": "电网设备", "zt_count": 6, "pct": 3.4, "leader": "望变电气", "leader_streak": 3, "persistence_tag": "主线延续"},
            ],
            "smash_sector_top": [
                {"name": "游戏", "dt_count": 1, "zb_count": 3, "pct": -2.1, "representative_stocks": ["冰川网络", "三七互娱"], "persistence_tag": "冲高回落"},
            ],
            "sector_vane": {
                "top3_amount_share_pct": 29.5,
                "zt_concentration_pct": 42.3,
                "top_focus_sector": "电网设备",
                "style_label": "大盘蓝筹偏强",
                "style_spread_pct": -0.77,
            },
        }
        mock_cats = [
            {
                "tag": "板块催化",
                "title": "华为推进AIDC 800V直流供电方案",
                "sector": "电网设备",
                "reason_hint": "望变电气3连板、新特电气20cm涨停",
                "source": "财联社",
                "pub_time": "10:15",
            }
        ]
        with patch("app.services.review_extras_service.get_etf_flow_overview", return_value={"available": False}), \
             patch("app.services.review_extras_service.extract_market_catalysts_async", return_value=(mock_cats, "", False)), \
             patch("app.services.hard_defense_service.compute_next_day_hard_defenses", return_value={"date": "2026-12-15", "indices": [], "volume": {}, "signposts": [], "numeric_anchors": {}}), \
             patch("app.services.lhb_service.get_daily_lhb_summary", return_value={"available": False, "date": "2026-12-15", "status_note": ""}):
            extras = build_review_extras(payload, force=False, persist=False, extras_timeout_sec=2.0)

        card = extras["client_card"]
        self.assertTrue(bool(card.get("headline")))
        self.assertTrue(bool(card.get("header_summary_line")))
        self.assertEqual(len(card.get("key_points") or []), 6)
        tags = [kp["tag"] for kp in card["key_points"]]
        self.assertEqual(tags, ["大盘与交投", "涨跌停与情绪", "赚钱效应", "领涨爆发", "领跌被砸", "核心消息面"])
        self.assertEqual(card["sector_vane"]["top_focus_sector"], "电网设备")
        self.assertEqual(card["limit_down_stocks"][0]["name"], "冰川网络")
        self.assertEqual(card["zt_sector_top"][0]["leader"], "望变电气")
        self.assertEqual(card["smash_sector_top"][0]["name"], "游戏")
        self.assertIn("当前盘面定调", card["wechat_text"])
        self.assertIn("应对与执行姿态", card["wechat_text"])


if __name__ == "__main__":
    unittest.main()
