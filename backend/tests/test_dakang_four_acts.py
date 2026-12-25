from __future__ import annotations

from difflib import SequenceMatcher
from unittest.mock import patch

from app.services.dakang_card_engine import build_phase_dakang_pack
from app.services.dakang_story_llm import (
    INTERNAL_JARGON_BLACKLIST,
    audit_iceberg_no_leak,
    compute_act_delta,
    evaluate_silence_gatekeeper,
)


def _sample_shrink_raw_data(sh_price: float = 3622.0, sh_pct: float = -0.15, est_yi: float = 13850.0, up: int = 1420, down: int = 3680):
    return {
        "indices": [
            {"name": "上证指数", "symbol": "sh000001", "price": sh_price, "close": sh_price, "pct": sh_pct},
            {"name": "创业板指", "symbol": "sz399006", "price": 2180.0, "close": 2180.0, "pct": -0.35},
        ],
        "yesterday_snapshot": {
            "total_turnover_yi": est_yi,
            "prev_turnover_yi": 14500.0,
            "breadth": {"up": up, "down": down, "limit_up": 42, "limit_down": 8},
            "indices": [
                {"name": "上证指数", "symbol": "sh000001", "price": sh_price, "close": sh_price, "pct": sh_pct},
            ],
        },
        "overseas_intraday": [
            {"name": "纳斯达克", "pct": 1.18, "last_price": 19200.0},
            {"name": "标普500", "pct": 0.76, "last_price": 6050.0},
        ],
        "five_gauges": {
            "volume_pulse": {
                "est_full_day_yi": est_yi,
                "current_turnover_yi": round(est_yi * 0.62, 1),
                "vol_diff_yi": -650.0,
            }
        },
        "total_turnover_yi": est_yi,
        "prev_turnover_yi": 14500.0,
        "breadth": {"up": up, "down": down, "limit_up": 42, "limit_down": 8},
        "industry_top": [{"name": "半导体", "pct": 1.65}, {"name": "消费电子", "pct": 1.12}],
        "industry_bottom": [{"name": "煤炭", "pct": -1.42}],
    }


def test_four_acts_are_distinct_and_iceberg_isolated():
    """同一份缩量震荡行情下，四幕（盘前/午盘/尾盘/盘后）正文必须截然不同，且绝不泄露冰山内部黑话。"""
    date_str = "2026-12-17"
    raw = _sample_shrink_raw_data()

    with patch("app.services.llm.available", return_value=False):
        p_morning = build_phase_dakang_pack("morning", date_str, raw)
        p_midday = build_phase_dakang_pack("midday", date_str, raw, at_hhmm="11:30", prior_acts={"morning": p_morning})
        # 模拟午后出现明显回落与量能变化，测试非静默尾盘稿
        raw_preclose = _sample_shrink_raw_data(sh_price=3605.0, sh_pct=-0.62, est_yi=14600.0, up=1010, down=4090)
        p_preclose = build_phase_dakang_pack(
            "preclose",
            date_str,
            raw_preclose,
            at_hhmm="14:30",
            prior_acts={"morning": p_morning, "midday": p_midday},
        )
        p_review = build_phase_dakang_pack(
            "review",
            date_str,
            raw,
            prior_acts={"morning": p_morning, "midday": p_midday, "preclose": p_preclose},
        )

    packs = [p_morning, p_midday, p_preclose, p_review]
    bodies_a = [p["card_a"]["body"] for p in packs]
    headlines_a = [p["card_a"]["headline"] for p in packs]

    # 1. 任意两幕之间标题和正文均不相同，且文本相似度显著低于雷同阈值
    assert len(set(bodies_a)) == 4
    assert len(set(headlines_a)) == 4
    for i in range(len(bodies_a)):
        for j in range(i + 1, len(bodies_a)):
            sim = SequenceMatcher(None, bodies_a[i], bodies_a[j]).ratio()
            assert sim < 0.58, f"第{i+1}幕与第{j+1}幕过度相似({sim:.2f}):\n{bodies_a[i]}\n---\n{bodies_a[j]}"

    # 2. 冰山内部驾驶舱字段完整，且对客文案/微信版/SVG 零黑话泄露、100%数字可回溯
    expected_client_headers = ["盘前观察", "午盘观察", "尾盘观察", "盘后观察"]
    for idx, p in enumerate(packs):
        ib = p["internal_brief"]
        assert ib["cycle_altitude"]
        assert ib["capital_current"]
        assert ib["retail_trap"]
        assert ib["devil_advocate"]
        assert 1 <= ib["volume_level"] <= 5
        assert "ambiguity" in ib["red_team_lights"]
        assert p["client_header_label"] == expected_client_headers[idx]

        for variant_key in ("card_a", "card_b"):
            card = p[variant_key]
            assert card["number_trace"]["passed"] is True, f"{p['phase']} {variant_key} 数字未回溯: {card['number_trace']}"
            assert audit_iceberg_no_leak(card["headline"] + card["body"]) == []
            for jargon in INTERNAL_JARGON_BLACKLIST:
                assert jargon not in card["formats"]["wechat_text"]
                assert jargon not in card["svg"]


def test_silence_gatekeeper_triggers_on_flat_afternoon():
    """当 14:30 相对 11:30 几乎无增量变化时，静默守门员应触发建议跳过，并收缩为极简短卡。"""
    date_str = "2026-12-17"
    raw_1130 = _sample_shrink_raw_data(sh_price=3622.0, sh_pct=-0.12, est_yi=13900.0, up=1800, down=3100)
    raw_1430 = _sample_shrink_raw_data(sh_price=3623.0, sh_pct=-0.09, est_yi=13980.0, up=1850, down=3050)

    with patch("app.services.llm.available", return_value=False):
        p_mid = build_phase_dakang_pack("midday", date_str, raw_1130, at_hhmm="11:30")
        p_pre = build_phase_dakang_pack("preclose", date_str, raw_1430, at_hhmm="14:30", prior_acts={"midday": p_mid})

    assert p_pre["internal_brief"]["silence_recommended"] is True
    assert p_pre["internal_brief"]["volume_level"] == 1
    assert len(p_pre["card_a"]["body"]) <= 95


def test_llm_guardrail_catches_hallucination_and_retries_cleanly():
    """LLM 第一次输出编造数字或泄露冰山术语时，硬护栏必须拦截并触发第二次修复重试。"""
    from app.services.unified_memory_service import get_stance_params

    date_str = "2026-12-17"
    raw = _sample_shrink_raw_data(sh_price=3622.0, sh_pct=-0.15, est_yi=13850.0, up=1420, down=3680)
    shrink_lbl = str(get_stance_params().get("extreme_shrink_label") or "1.3万亿")

    bad_first_response = {
        "internal_brief": {
            "cycle_altitude": "箱体磨底第15天",
            "capital_current": "资金流向半导体",
            "retail_trap": "盲目割肉",
            "devil_advocate": "留意弹性方向局部回暖",
        },
        "card_a": {
            # 故意放入未溯源数字 9999.9 与禁止泄露术语 "总观效应"
            "headline": "两市成交9999.9亿，总观效应下保持耐心",
            "body": f"周四A股出现总观效应信号，沪指收于3622点，成交9999.9亿，场内1420家上涨、3680家下跌。当前缩量博弈下先涨易诱多，继续耐心等待{shrink_lbl}观察线再动手。",
        },
        "card_b": {
            "headline": "成交9999.9亿缩量拉锯，管住手别追高！",
            "body": f"周四指数收在3622点，成交9999.9亿，3680家个股调整体感偏冷。缩量局里追涨最容易吃面，留足子弹等{shrink_lbl}节点再出击！",
        },
    }

    clean_second_response = {
        "internal_brief": {
            "cycle_altitude": "处于箱体磨底后半段",
            "capital_current": "资金从高股息小幅流向半导体局部试探",
            "retail_trap": "低温区情绪化割在地板",
            "devil_advocate": "次日半导体放量扩散需防踏空",
        },
        "card_a": {
            "headline": "全天成交1.38万亿收于3622点，弱平衡未破静待量能落锚",
            "body": f"周四收盘定调：沪指收于3622点（-0.15%），两市成交1.38万亿，场内1420家上涨、3680家下跌，半导体局部领涨。盘面延续空头砸不深、多头拉不动的存量拉锯，距{shrink_lbl}目标线已近，维持诱多不追策略，留足先手等信号明朗。",
        },
        "card_b": {
            "headline": "沪指-0.15%背后3680股调整，守住纪律别在低温区乱动！",
            "body": f"周四收盘交卷，沪指3622点看似平稳，实则3680家绿盘体感颇为磨人，全天成交1.38万亿。越是接近{shrink_lbl}缩量观察区，越不能顺着闷闷的情绪乱砍筹码，管住追涨杀跌的手，把子弹留到真正出清那一刻！",
        },
    }

    call_count = {"n": 0}

    def _fake_chat_json(messages, **kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return bad_first_response, "mock-model-v1"
        # 验证第二次重试的 user prompt 里明确携带了上次违规反馈
        assert "9999.9" in messages[-1]["content"] or "总观效应" in messages[-1]["content"]
        return clean_second_response, "mock-model-v1"

    with patch("app.services.llm.available", return_value=True), patch("app.services.llm.chat_json", side_effect=_fake_chat_json):
        pack = build_phase_dakang_pack("review", date_str, raw)

    assert call_count["n"] == 2
    assert pack["internal_brief"]["generation_mode"] == "llm_iceberg"
    assert pack["card_a"]["number_trace"]["passed"] is True
    assert pack["card_b"]["number_trace"]["passed"] is True
    assert "总观效应" not in pack["card_a"]["body"]
    assert "9999.9" not in pack["card_a"]["body"]


def test_director_note_injects_core_thesis():
    """导演批注模式下，主理人的一句话定调应融入生成的本幕双稿且保持数字100%可回溯。"""
    date_str = "2026-12-17"
    raw = _sample_shrink_raw_data()
    note = "权重护盘掩盖小盘兑现，别看指数红盘手痒"

    with patch("app.services.llm.available", return_value=False):
        pack = build_phase_dakang_pack("midday", date_str, raw, at_hhmm="11:30", director_note=note)

    assert pack["internal_brief"]["director_note"] == note
    assert "权重护盘掩盖小盘兑现" in pack["card_a"]["body"]
    assert "权重护盘掩盖小盘兑现" in pack["card_b"]["body"]
    assert pack["card_a"]["number_trace"]["passed"] is True


def test_director_rewrite_api_endpoint():
    """验证 /api/dakang/director-rewrite 接口端到端可用并校验空批注拦截。"""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    r_empty = client.post("/api/dakang/director-rewrite", json={"phase": "midday", "director_note": "  "})
    assert r_empty.status_code == 400

    with patch("app.services.cockpit_snapshot_service.get_cockpit_snapshot", return_value=_sample_shrink_raw_data()), patch(
        "app.services.llm.available", return_value=False
    ):
        r_ok = client.post(
            "/api/dakang/director-rewrite",
            json={
                "phase": "midday",
                "date": "2026-12-17",
                "at": "11:30",
                "director_note": "早盘脉冲属量化轮动，午后只看低吸不追高",
            },
        )
    assert r_ok.status_code == 200
    data = r_ok.json()
    assert data["ok"] is True
    assert data["pack"]["act_key"] == "midday"
    assert "量化轮动" in data["pack"]["card_a"]["body"]


import unittest


class DakangFourActsTests(unittest.TestCase):
    def test_four_acts_distinct_and_isolated(self):
        test_four_acts_are_distinct_and_iceberg_isolated()

    def test_silence_gatekeeper(self):
        test_silence_gatekeeper_triggers_on_flat_afternoon()

    def test_llm_guardrail_retry(self):
        test_llm_guardrail_catches_hallucination_and_retries_cleanly()

    def test_director_note(self):
        test_director_note_injects_core_thesis()

    def test_director_rewrite_endpoint(self):
        test_director_rewrite_api_endpoint()


if __name__ == "__main__":
    unittest.main()
