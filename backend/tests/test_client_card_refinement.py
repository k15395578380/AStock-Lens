from unittest import TestCase
from unittest.mock import patch

from app.services import dakang as dk
from app.services.intraday_brief_curator import _is_fresh_intraday_cache
from app.services.intraday_snapshot_service import _is_same_fresh_session, _override_is_fresh
from app.services.morning_brief_service import (
    _build_rule_morning_verdict,
    _is_relevant_morning_macro_event,
)


class ClientCardRefinementTests(TestCase):
    def test_pure_data_card_confirm_and_minimal_polish(self):
        db: dict = {}
        with patch.object(dk, "get_setting", db.get), patch.object(dk, "set_setting", db.__setitem__):
            payload = dict(
                day="2027-01-05",
                phase="morning",
                at="",
                versions=0,
                metrics=["纳斯达克 -0.96%", "前日成交 1.32万亿"],
                draft=dict(title="纳指小幅回调，今天纯看盘面承接", view="", reason="", watch=""),
                original=dict(title="纳指小幅回调，今天纯看盘面承接", view="", reason="", watch=""),
            )
            res = dk.confirm(payload)
            self.assertEqual(res["versions"], 1)
            self.assertEqual(res["latest"]["view"], "")
            # 纯数据卡不含主观观点，不应污染后续时段的“此前确认判断”
            self.assertEqual(dk.approved("2027-01-05", "review"), [])

            # 合规微调：保持自由手记单段，不强行塞入 reason / watch
            note_payload = dict(
                day="2027-01-05",
                phase="review",
                at="",
                action="合规微调",
                facts="成交13186亿",
                draft=dict(
                    title="27年看好内需，地产航空只看不买",
                    view="早上两小时最适合减仓，科技继续远离。",
                    reason="",
                    watch="",
                ),
            )
            with patch(
                "app.services.llm.chat_json",
                return_value=(
                    {
                        "title": "27年看好内需，地产航空只看不买",
                        "view": "早上两小时更适合控节奏兑现，科技继续远离。",
                        "reason": "多余字段应被忽略",
                        "watch": "多余路标应被忽略",
                    },
                    "",
                ),
            ):
                out = dk.edit(note_payload)
                self.assertIn("控节奏兑现", out["view"])
                self.assertEqual(out["reason"], "")
                self.assertEqual(out["watch"], "")

    def test_intraday_stale_morning_override_and_cache_blocked(self):
        # 跨半场（09:38 -> 15:00）必须判过期
        self.assertFalse(_is_same_fresh_session("09:38", "15:00"))
        self.assertFalse(_is_fresh_intraday_cache({"snapshot_time": "09:38", "catalysts": []}, "15:00"))
        # 同半场超时（>45分钟）必须判过期
        self.assertFalse(_is_fresh_intraday_cache({"snapshot_time": "13:30", "catalysts": []}, "15:00"))
        # 同半场新鲜缓存放行
        self.assertTrue(_is_fresh_intraday_cache({"snapshot_time": "14:40", "catalysts": []}, "15:00"))
        self.assertTrue(_is_same_fresh_session("14:20", "15:00"))
        # 历史未存 snapshot_time 的旧早盘覆盖稿在午后必须判过期
        self.assertFalse(
            _override_is_fresh(
                {"stage_verdict": "早盘三大指数翻红，预计全天缩量近千亿"},
                "15:00",
            )
        )

    def test_macro_calendar_filters_us_rig_counts(self):
        self.assertFalse(_is_relevant_morning_macro_event("美国", "截至1月1日当周混杂钻井总数(口)", "1"))
        self.assertFalse(_is_relevant_morning_macro_event("美国", "截至1月1日当周全美钻井总数(口)", "2"))
        self.assertFalse(_is_relevant_morning_macro_event("美国", "截至1月1日当周石油钻井总数(口)", "2"))
        self.assertFalse(_is_relevant_morning_macro_event("美国", "截至1月1日当周天然气钻井总数(口)", "1"))
        # 核心中美宏观事件必须保留
        self.assertTrue(_is_relevant_morning_macro_event("美国", "美联储利率决议", "3"))
        self.assertTrue(_is_relevant_morning_macro_event("美国", "12月季调后非农就业人口", "3"))
        self.assertTrue(_is_relevant_morning_macro_event("中国", "12月官方制造业PMI", "2"))

    def test_holiday_morning_verdict_is_quiet(self):
        verdict, _vars, sigs, _ = _build_rule_morning_verdict(
            temp=50,
            turnover_yi=13186.0,
            diff_pct=4.8,
            sh_pct=0.76,
            themes=["软件开发"],
            anchors=[{"name": "纳斯达克", "pct": -0.96}],
            selected_news=[],
            today_events=[],
            is_holiday=True,
        )
        self.assertIn("休市", verdict)
        self.assertNotIn("开盘半小时", " ".join(sigs))
