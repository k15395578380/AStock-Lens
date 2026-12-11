"""Phase 3 内容与转化升级（持牌投顾合规校验 + 4 场景 card_hero + 微信首行去横线）自动化测试。"""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

PROJ_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJ_ROOT / "backend"))

import app.config as _cfg  # noqa: E402
_cfg.DUCKDB_PATH = Path("/tmp/astock_bench/test_phase3_market.duckdb")
_cfg.DUCKDB_PATH.parent.mkdir(parents=True, exist_ok=True)

from app.main import app  # noqa: E402
from app.services.compliance_guard import (  # noqa: E402
    build_intraday_card_hero,
    build_morning_card_hero,
    build_review_card_hero,
    build_sector_card_hero,
    check_advisor_compliance,
    resolve_compliant_headline,
)


def test_1_four_category_compliance_interception() -> None:
    samples = [
        ("推荐买入600519，目标价2000，立刻满仓抄底", ["买入", "抄底", "满仓", "目标价"]),
        ("主升浪开启，铁底已现，闭眼买稳赚翻倍", ["翻倍", "稳赚", "铁底", "主升浪开启", "闭眼买"]),
        ("暴跌预警！股灾血洗，赶紧跑别割肉", ["暴跌预警", "股灾", "血洗", "赶紧跑", "割肉"]),
        ("私信领金股，回复关键词加群免费诊股，主力建仓庄家拉升", ["私信领", "回复关键词", "免费诊股", "加群", "主力建仓", "庄家"]),
    ]
    for text, expected in samples:
        res = check_advisor_compliance(text)
        assert res["passed"] is False, f"Expected fail for: {text}"
        for kw in expected:
            assert kw in res["hits"], f"Missing hit {kw} in {res['hits']}"

    ok_res = check_advisor_compliance("两市成交1.48万亿放量1260亿，沪指收涨0.62%涨多跌少")
    assert ok_res["passed"] is True and ok_res["hits"] == []

    # AI 候选含违规词强制回退模板
    tpl = "两市成交1.48万亿放量1260亿，沪指收涨0.62%涨多跌少"
    hl, comp = resolve_compliant_headline(tpl, ai_candidate="主力建仓暴涨翻倍，立刻满仓抄底")
    assert hl == tpl
    assert comp["source"] == "fallback_template"
    assert comp["passed"] is True
    assert len(comp["hits"]) >= 3

    # AI 候选合规且长度合格 -> ai_polished
    hl2, comp2 = resolve_compliant_headline(tpl, ai_candidate="两市放量至1.48万亿，沪指收涨0.62%结构活跃")
    assert hl2 == "两市放量至1.48万亿，沪指收涨0.62%结构活跃"
    assert comp2["source"] == "ai_polished"
    print("[PASS] test_1_four_category_compliance_interception")


def test_2_four_scenes_card_hero_structure() -> None:
    heroes = {
        "morning": build_morning_card_hero(
            anchors=[{"name": "纳斯达克", "pct": 1.25}, {"name": "恒生指数", "pct": -0.35}],
            prev_turnover_yi=14820.0,
            top_sectors=["半导体", "银行"],
        ),
        "intraday": build_intraday_card_hero(
            indices_bar=[{"symbol": "sh000001", "name": "上证指数", "pct": 0.62}],
            five_gauges={"volume_pulse": {"est_full_day_yi": 15200.0, "vol_diff_yi": 1260.0}},
            breadth={"up_total": 3412, "down_total": 1720},
        ),
        "review": build_review_card_hero(
            indices=[{"symbol": "sh000001", "name": "上证指数", "pct": 0.62}],
            total_turnover_yi=14820.0,
            turnover_diff_yi=1260.0,
            up_count=3412,
            down_count=1720,
            limit_up_count=78,
        ),
        "sector": build_sector_card_hero(
            baskets=[
                {"name": "半导体", "period_return_pct": 12.5, "excess_vs_hs300_pct": 8.2, "fundamentals": {"median_pe": 42.3}},
                {"name": "银行", "period_return_pct": 3.1, "excess_vs_hs300_pct": -1.2, "fundamentals": {"median_pe": 6.2}},
            ],
            period_label="近60日",
        ),
    }
    for scene, h in heroes.items():
        assert h["headline"] and h["template_headline"], f"{scene} empty headline"
        assert len(h["hero_stats"]) == 3, f"{scene} hero_stats len != 3"
        for st in h["hero_stats"]:
            assert st["label"] and st["value"] and st["tone"] in ("up", "down", "neutral")
        chk = check_advisor_compliance(h["headline"])
        assert chk["passed"] is True, f"{scene} headline failed compliance: {chk}"
    print("[PASS] test_2_four_scenes_card_hero_structure")


def test_3_wechat_header_no_divider_and_keep_emoji() -> None:
    from app.services.intraday_snapshot_service import build_intraday_instant_brief
    from app.services.morning_brief_service import _compose_structured_client_copy

    mb = _compose_structured_client_copy(
        {"column_title": "盘前速递", "compliance_footer": "仅供参考"},
        "2026-12-09",
        [{"name": "纳斯达克", "pct": 1.25, "value": 19200}],
        [],
        {"total_turnover_yi": 14820.0, "main_themes": [{"name": "半导体"}]},
        [],
    )
    ws_lines = mb["wechat_short"].splitlines()
    assert "━━━" not in ws_lines[0] and "━━━" not in ws_lines[1], f"Found divider in top lines: {ws_lines[:2]}"
    assert "🔴" in mb["wechat_short"] and "🎯" in mb["wechat_short"]
    assert mb["card_spec"]["card_hero"]["headline"] in ws_lines[0]

    ib = build_intraday_instant_brief(
        curve_date="2026-12-09",
        latest_hhmm="10:30",
        indices_bar=[{"symbol": "sh000001", "name": "上证指数", "price": 3400.0, "pct": 0.62}],
        five_gauges={"volume_pulse": {"current_turnover_yi": 6200.0, "est_full_day_yi": 15200.0, "vol_diff_yi": 1260.0}, "money_effect": {"up_count": 3400, "down_count": 1700}},
        breadth={"up_total": 3400, "down_total": 1700, "median_pct": 0.5},
        sector_lifters=[],
        sector_draggers=[],
        top_lifters=[],
        top_draggers=[],
        allow_sync_ai=False,
    )
    fl_lines = ib["wechat_flash_text"].splitlines()
    assert "━━━" not in fl_lines[0] and "━━━" not in fl_lines[1], f"Found divider in top lines: {fl_lines[:2]}"
    assert "🎯 当前盘面定调：\n  " in ib["wechat_flash_text"]
    assert "⚡ 盘中核心变量：\n  " in ib["wechat_flash_text"]
    assert ib["card_hero"]["headline"] in fl_lines[0]
    print("[PASS] test_3_wechat_header_no_divider_and_keep_emoji")


def test_4_compliance_api_endpoint() -> None:
    client = TestClient(app)
    r1 = client.post("/api/compliance/check-headline", json={"text": "两市放量至1.48万亿，沪指收涨0.62%"})
    assert r1.status_code == 200
    assert r1.json()["passed"] is True

    r2 = client.post("/api/compliance/check-headline", json={"text": "主力建仓必涨翻倍，赶紧满仓抄底"})
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["passed"] is False and len(b2["hits"]) >= 3 and b2["reason"]
    print("[PASS] test_4_compliance_api_endpoint")


def test_5_intraday_curated_polished_headline_wiring() -> None:
    from unittest.mock import patch
    from app.services import intraday_brief_curator as curator
    from app.services import intraday_snapshot_service as snap_svc

    # 1) 验证 curator._execute_curate_pipeline 从 _ai_final_approver 解析并写入 res["polished_headline"]
    fake_llm_resp = (
        '{"catalysts": [], "badge_text": "放量普涨", '
        '"polished_headline": "沪指涨0.62%两市放量，半导体领涨", '
        '"stage_verdict": "资金温和回流。", "key_variables": "关注午后量能。", "watch_signals": ["观察权重承接。"]}',
        {},
    )
    with patch.object(curator.llm, "available", return_value=True), patch.object(
        curator.llm, "chat", return_value=fake_llm_resp
    ), patch.object(curator, "_ai_curate_catalysts", return_value=[]), patch.object(
        curator, "_ai_risk_inspector", return_value=None
    ):
        pipe_res = curator._execute_curate_pipeline(
            curve_date="2026-12-09",
            snapshot_time="10:30",
            candidates=[],
            window=("2026-12-08 15:00:00", "2026-12-09 10:30:59"),
            rule_badge={"text": "放量普涨", "bg": "#dc2626"},
            indices_bar=[{"symbol": "sh000001", "name": "上证指数", "pct": 0.62}],
            me={"up_count": 3400, "down_count": 1700, "up_ratio_pct": 66.0},
            vp={"est_full_day_yi": 15200.0, "vol_diff_yi": 1260.0},
            ss={"scissors_pct": 0.4},
            up_sectors=[],
            down_sectors=[],
            limit=2,
            cache_key="test:curated:headline:v1",
        )
    assert pipe_res["polished_headline"] == "沪指涨0.62%两市放量，半导体领涨"

    common_kwargs = dict(
        curve_date="2026-12-09",
        latest_hhmm="10:30",
        indices_bar=[{"symbol": "sh000001", "name": "上证指数", "price": 3400.0, "pct": 0.62}],
        five_gauges={
            "volume_pulse": {"current_turnover_yi": 6200.0, "est_full_day_yi": 15200.0, "vol_diff_yi": 1260.0},
            "money_effect": {"up_count": 3400, "down_count": 1700},
        },
        breadth={"up_total": 3400, "down_total": 1700, "median_pct": 0.5},
        sector_lifters=[],
        sector_draggers=[],
        top_lifters=[],
        top_draggers=[],
        allow_sync_ai=False,
    )

    # 2) build_intraday_instant_brief 收到合规 polished_headline -> source == "ai_polished"
    with patch.object(
        snap_svc,
        "curate_intraday_flash_brief",
        return_value={
            "verdict_badge": {"text": "放量普涨", "bg": "#dc2626"},
            "catalysts": [],
            "polished_headline": "沪指涨0.62%两市放量，半导体领涨",
        },
    ):
        ib_ok = snap_svc.build_intraday_instant_brief(**common_kwargs)
    assert ib_ok["card_hero"]["headline"] == "沪指涨0.62%两市放量，半导体领涨"
    assert ib_ok["card_hero"]["compliance"]["source"] == "ai_polished"

    # 3) build_intraday_instant_brief 收到含违规禁用词（如 "抄底暴涨"）-> 自动拦截并回退 fallback_template
    with patch.object(
        snap_svc,
        "curate_intraday_flash_brief",
        return_value={
            "verdict_badge": {"text": "放量普涨", "bg": "#dc2626"},
            "catalysts": [],
            "polished_headline": "午后立刻抄底暴涨，满仓主升浪开启",
        },
    ):
        ib_bad = snap_svc.build_intraday_instant_brief(**common_kwargs)
    assert ib_bad["card_hero"]["compliance"]["source"] == "fallback_template"
    assert ib_bad["card_hero"]["headline"] == ib_bad["card_hero"]["template_headline"]
    assert "抄底" in ib_bad["card_hero"]["compliance"]["hits"]
    assert "暴涨" in ib_bad["card_hero"]["compliance"]["hits"]
    print("[PASS] test_5_intraday_curated_polished_headline_wiring")


if __name__ == "__main__":
    test_1_four_category_compliance_interception()
    test_2_four_scenes_card_hero_structure()
    test_3_wechat_header_no_divider_and_keep_emoji()
    test_4_compliance_api_endpoint()
    test_5_intraday_curated_polished_headline_wiring()
    print("=== ALL PHASE 3 TESTS PASSED ===")
