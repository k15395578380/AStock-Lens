"""回归测试：盘前速递质检哨兵对白盒版与 AI 版微信话术的段落结构识别。"""
from __future__ import annotations

from app.services.data_watchdog import audit_morning_brief
from app.services.morning_brief_service import DEFAULT_BRIEF_CONFIG, _compose_structured_client_copy


def _base_ws(wechat_short: str) -> dict:
    return {
        "today_date": "2026-12-21",
        "overseas_intraday": [
            {"code": "hkHSI", "name": "恒生指数", "session_date": "2026-12-21", "points": [{"t": "09:30", "v": 20000, "pct": 0.5}, {"t": "09:35", "v": 20050, "pct": 0.75}]},
            {"code": "hkHSTECH", "name": "恒生科技", "session_date": "2026-12-21", "points": [{"t": "09:30", "v": 4500, "pct": 0.8}, {"t": "09:35", "v": 4520, "pct": 1.2}]},
        ],
        "yesterday_snapshot": {
            "industry_rank": {
                "top": [{"name": "半导体", "pct": 2.35}],
                "bottom": [{"name": "煤炭", "pct": -1.12}],
            }
        },
        "overnight_news": [
            {"headline": "测试要闻", "source": "财联社", "pub_time": "2026-12-21 08:00:00"}
        ],
        "drafts": {"wechat_short": wechat_short},
    }


def test_whitebox_template_passes_watchdog() -> None:
    drafts = _compose_structured_client_copy(
        cfg=DEFAULT_BRIEF_CONFIG,
        date_label="2026-12-21",
        anchors=[{"name": "纳斯达克", "value": 20000.0, "pct": 0.8}],
        selected_news=[{"headline": "测试政策要闻", "sentiment": "利好", "sector": "半导体", "watchpoint": "看开盘承接"}],
        rev={
            "indices": [{"name": "上证指数", "pct": 0.45}],
            "sentiment": {"temperature": 55},
            "total_turnover_yi": 16200.0,
            "turnover_diff_pct": 5.2,
            "main_themes": [{"name": "半导体"}],
        },
        today_events=[],
    )
    report = audit_morning_brief(_base_ws(drafts["wechat_short"]))
    codes = [w["code"] for w in report["warnings"]]
    assert "wechat_anchor_missing" not in codes, f"白盒模板不应触发 wechat_anchor_missing: {report}"


def test_ai_template_passes_watchdog() -> None:
    ai_txt = (
        "【盘前速递｜2026-12-21 晨间视点】\n\n"
        "🎯 【当前盘面定调】\n震荡轮动为主。\n\n"
        "⚡ 【今日核心变量】\n隔夜外盘偏强。\n\n"
        "👀 【关键观察与应对路标】\n1. 看开盘半小时量能。\n\n"
        "📰 【昨夜今晨重点资讯】\n1. 测试要闻"
    )
    report = audit_morning_brief(_base_ws(ai_txt))
    codes = [w["code"] for w in report["warnings"]]
    assert "wechat_anchor_missing" not in codes, f"AI 模板不应触发 wechat_anchor_missing: {report}"


def test_missing_watch_section_still_warns() -> None:
    broken_txt = "【盘前速递】\n\n🎯 【当前盘面定调】\n震荡轮动。\n\n📰 【昨夜精选】\n1. 测试要闻"
    report = audit_morning_brief(_base_ws(broken_txt))
    codes = [w["code"] for w in report["warnings"]]
    assert "wechat_anchor_missing" in codes, f"真正缺少观察路标时必须告警: {report}"


if __name__ == "__main__":
    test_whitebox_template_passes_watchdog()
    test_ai_template_passes_watchdog()
    test_missing_watch_section_still_warns()
    print("ALL 3 MORNING WATCHDOG REGRESSION TESTS PASSED")
