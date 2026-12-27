"""无出处数字拦截与同口径对照，使用离线快照。"""
import json
from unittest.mock import Mock, patch

import pytest

from app.services import client_writer_service as writer
from app.services import review_ai_service as review
from app.services.fact_gate import NumericGroundingError, grounded_stream, require_numeric_grounding


def test_paths_units_and_display_precision():
    facts = {
        "quote": {"price": 42.126, "pct": -1.21, "volume": 4500, "code": "600519"},
        "valuation": {"pe": 14, "roe": 20.3},
        "total_turnover_yi": 14802,
        "trace": [{"metric": "上涨家数", "value": 3100, "source": "收盘快照", "as_of": "2026-12-11"}],
    }
    result = require_numeric_grounding(
        "600519 现价42.13元，下跌1.21%，成交量4500股，PE 14倍，ROE 20.3%。两市1.48万亿元，3100家上涨。",
        facts,
    )
    assert result["passed"]
    assert {e["matched_path"] for e in result["grounded_evidence"]} == {
        "quote.code",
        "quote.price",
        "quote.pct",
        "quote.volume",
        "valuation.pe",
        "valuation.roe",
        "total_turnover_yi",
        "trace[0].value",
    }


@pytest.mark.parametrize(
    "text",
    [
        "现价 10.23",
        "PE 32",
        "持仓3600股",
        "成交量10万手",
        "净利润1.3亿元",
        "ROE 22％",
        "资金净流入 8 亿",
        "总市值 123",
        "仓位 80%",
        "收盘300点",
        "收益率 3.2%",
        "估值15倍",
    ],
)
def test_missing_fact(text):
    with pytest.raises(NumericGroundingError, match="缺少同单位事实出处"):
        require_numeric_grounding(text)


def test_every_occurrence_has_output_location_and_missing_reason():
    with pytest.raises(NumericGroundingError) as error:
        require_numeric_grounding(
            {"review": "现价10元\n涨幅9%", "outlook": ["成交量900股", "涨幅9%"]},
            {"price": 10, "pct": 8, "custom_focus": "涨幅9%", "ai_report": {"content": "900股"}},
        )
    message = str(error.value)
    assert "output.review 第2行第3列「9%」" in message
    assert "output.outlook[0] 第1行第4列「900股」" in message
    assert "output.outlook[1]" in message
    assert "10元" not in message


def test_direction_and_unqualified_ratio():
    facts = {"pct": 2.3, "pe": 18}
    require_numeric_grounding("涨跌幅 2.3%，市盈率 18", facts)
    with pytest.raises(NumericGroundingError):
        require_numeric_grounding("跌幅 2.3%", facts)


def test_no_generic_date_unit_sign_or_approximate_match():
    facts = {"date": "2026-12-11", "temperature": 50, "pct": -2.2, "price": 100, "note": "50℃"}
    for text in ["12%", "50%", "+2.2%", "104元", "100倍", "沪深300涨300点"]:
        with pytest.raises(NumericGroundingError):
            require_numeric_grounding(text, facts)


def test_non_factual_numbers_do_not_exempt_neighboring_claims():
    text = "2026-12-11 08:25\n1. 第2章 3.1 沪深300 科创50，阈值 ≥ 5%，配置参数为10倍，常量=600519"
    assert require_numeric_grounding(text)["checked_count"] == 0
    with pytest.raises(NumericGroundingError, match="5%"):
        require_numeric_grounding(text + "，实际上涨5%")


def test_placeholder_source_and_configuration_cannot_ground_a_fact():
    for facts in (
        {"metric": "涨幅", "value": "9%", "source": "", "formula": "9%"},
        {"is_custom": True, "source": "手工补充线索", "headline": "上涨9%"},
        {"config": {"pct": 9}, "threshold_pct": 9, "constant": "MAX_GAIN = 9%"},
    ):
        with pytest.raises(NumericGroundingError, match="9%"):
            require_numeric_grounding("上涨9%", facts)
    assert require_numeric_grounding({"config": {"pct": 9}, "text": "MAX_GAIN = 9%"})["passed"]
    with pytest.raises(NumericGroundingError, match="9%"):
        require_numeric_grounding("ROE = 9%")


def test_stream_waits_for_whole_number_before_sending_or_saving():
    events = [
        'data: {"type":"delta","text":"现价12"}\n\n',
        'data: {"type":"delta","text":".30元"}\n\n',
        'data: {"type":"done","model":"demo"}\n\n',
    ]
    save = Mock()
    blocked = list(grounded_stream(iter(events), {}, save))
    assert len(blocked) == 1 and '"error"' in blocked[0] and "12.30元" in blocked[0]
    save.assert_not_called()
    allowed = list(grounded_stream(iter(events), {"price": 12.3}, save))
    save.assert_called_once_with("现价12.30元", "demo")
    assert '"delta"' in allowed[0] and '"done"' in allowed[1]


def test_sync_drafts_and_review_fail_before_persistence():
    with (
        patch.object(writer, "_prepare_client_write_messages", return_value=("2026-12-11", {}, [])),
        patch.object(writer.llm, "chat", return_value=("上涨9%", "demo")),
    ):
        with pytest.raises(NumericGroundingError):
            writer.generate_client_write_draft(custom_focus="上涨9%")
    with (
        patch("app.services.review_service.build_market_review_data", return_value={"indices": [{}]}),
        patch.object(review, "_build_review_ai_messages", return_value=[]),
        patch.object(review.llm, "chat", return_value=("上涨9%", "demo")),
        patch.object(review, "_persist_review_ai_report") as save,
    ):
        with pytest.raises(NumericGroundingError):
            review.generate_review_ai_report(target_date="2026-12-11")
        save.assert_not_called()


@pytest.mark.parametrize(
    "text, facts",
    [
        ("现价 10.23", {"price": 10.23}),
        ("PE 32", {"pe": 32}),
        ("持仓3600股", {"shares": 3600}),
        ("成交量10万手", {"lots_wan": 10}),
        ("净利润1.3亿元", {"profit_yi": 1.3}),
        ("ROE 22％", {"roe": 22}),
        ("资金净流入 8 亿", {"net_flow_yi": 8}),
        ("总市值 123", {"market_cap_yi": 123}),
        ("仓位 80%", {"position_ratio": 80}),
        ("收盘300点", {"index_pts": 300}),
        ("收益率 3.2%", {"yield_pct": 3.2}),
        ("估值15倍", {"pe": 15}),
    ],
)
def test_sourced_fact(text, facts):
    result = require_numeric_grounding(text, facts)
    assert result["passed"]
    assert result["checked_count"] == 1
    assert result["grounded_evidence"][0]["matched_path"] == next(iter(facts))


def test_quarantined_data_cannot_support_a_claim():
    for facts in (
        {"etf_flow_summary": {"available": False, "pct": 9}},
        {"etf_flow_summary": {"quarantined": True, "pct": 9}},
        {"etf_flow_summary": {"pct": 9}, "fact_gate": {"quarantined_fields": ["etf_flow_summary"]}},
    ):
        with pytest.raises(NumericGroundingError, match="9%"):
            require_numeric_grounding("上涨9%", facts)


def test_historical_report_cannot_supply_its_own_evidence():
    from app import main

    data = {"indices": [{"pct": 1}], "ai_report": {"content": "上涨9%"}}
    with patch.object(main, "build_market_review_data", return_value=data):
        response = main.api_get_review(Mock(headers={}), date="2026-12-11", force=False)

    body = json.loads(response.body)
    assert body["ai_report"] is None
    assert "无出处数字" in body["ai_report_error"]
    assert body["indices"] == data["indices"]


def test_manual_report_checks_hidden_fields_before_db():
    from app.services import periodic_report_service as periodic

    bounds = {"review_start": "2026-12-07", "review_key_date": "2026-12-11", "review_end": "2026-12-11"}
    snapshot = {"as_of_date": "2026-12-11", "facts": {"pct": 1}}
    with (
        patch.object(periodic, "resolve_natural_period_bounds", return_value=bounds),
        patch.object(periodic, "get_periodic_config", return_value={}),
        patch.object(periodic, "load_latest_fact_snapshot", return_value=snapshot),
        patch.object(periodic, "_collect_period_key_news", return_value=[]),
        patch.object(periodic, "get_period_materials", return_value={}),
        patch.object(periodic, "SessionLocal") as db,
    ):
        with pytest.raises(NumericGroundingError, match="output.advice.anchor"):
            periodic.save_periodic_five_lenses({
                "period_key_date": "2026-12-11",
                "advice": {"anchor": "成交额999亿"},
                "wechat_copy": "涨1%",
                "wechat_outreach": {"broadcast": "涨1%"},
            })
        db.assert_not_called()


def test_periodic_stream_rejects_before_partial_output_or_save():
    from app.services import periodic_report_service as periodic

    ctx = {
        "g_key": "weekly", "sys_prompt": "", "user_content": "", "facts": {"pct": 1},
        "prior_verif": {}, "cfg": {}, "bounds": {}, "key_date": "2026-12-11", "ai_fingerprint": "test",
    }
    events = [("delta", '{"review":{"headline":"上涨9'), ("delta", '%"}}'), ("done", {})]
    with (
        patch.object(periodic.llm, "available", return_value=True),
        patch.object(periodic, "_prepare_ai_inputs", return_value=ctx),
        patch.object(periodic.llm, "chat_stream", return_value=iter(events)),
        patch.object(periodic, "_normalize_ai_narrative", return_value=({}, {})),
        patch.object(periodic, "_assemble_wechat_copy", return_value=""),
        patch.object(periodic, "_persist_ai_report") as save,
    ):
        output = "".join(periodic.stream_periodic_ai_report(force=True))
        assert "event: error" in output and "无出处数字" in output
        assert "event: partial" not in output and "event: delta" not in output
        save.assert_not_called()


@pytest.mark.parametrize("stream", [False, True], ids=["sync", "sse"])
@pytest.mark.parametrize("protected", [False, True], ids=["saved-ai", "protected-cache"])
@pytest.mark.parametrize("supported", [False, True], ids=["stale", "grounded"])
def test_periodic_generation_revalidates_fingerprint_cache(stream, protected, supported):
    from app.services import periodic_report_service as periodic

    ctx = {
        "g_key": "weekly",
        "key_date": "2026-12-11",
        "bounds": {"review_start": "2026-12-07", "review_end": "2026-12-11"},
        "ai_fingerprint": "test",
        "fact_hash": "test-fact",
        "facts": {"pct": 7.49},
        "ws": {"materials": {"items": [{"ai_distilled": True, "digest": "ROE 8%"}]}},
        "sys_prompt": "",
        "user_content": "",
        "prior_verif": {},
        "cfg": {},
    }
    parsed = {"review": {"headline": "ROE 7.49%"}}
    cached_headline = "ROE 7.5%" if supported else "ROE 8%"
    cached = {
        "source_mode": "ai",
        "ai_fingerprint": "test",
        "review": {"headline": cached_headline},
        "wechat_outreach": {"broadcast": cached_headline},
        "grounding": {"passed": True},
        "model": "cached",
    }
    row = Mock(data={"source_mode": "custom"} if protected else cached, updated_at=None)
    with (
        patch.object(periodic, "SessionLocal") as db,
        patch.object(periodic.cache, "get", return_value=cached) as protected_cache,
        patch.object(periodic, "_prepare_ai_inputs", return_value=ctx),
        patch.object(periodic.llm, "available", return_value=True),
        patch.object(periodic.llm, "chat_json", return_value=(parsed, "fresh")) as chat_json,
        patch.object(periodic.llm, "chat_stream", return_value=iter([("delta", json.dumps(parsed))])) as chat_stream,
        patch.object(periodic, "_normalize_ai_narrative", return_value=(parsed, {})),
        patch.object(periodic, "_assemble_wechat_copy", return_value="ROE 7.49%"),
        patch.object(periodic, "_persist_ai_report") as save,
        patch.object(periodic, "_list_periodic_history", return_value=[]),
    ):
        db.return_value.__enter__.return_value.execute.return_value.scalar_one_or_none.return_value = row
        if stream:
            output = "".join(periodic.stream_periodic_ai_report())
            assert "event: error" not in output
            result = json.loads(output.rsplit("event: result\ndata: ", 1)[1])
        else:
            result = periodic.generate_periodic_ai_report()
        assert result["cached"] is supported
        assert result["report"]["review"]["headline"] == (cached_headline if supported else "ROE 7.49%")
        if protected:
            protected_cache.assert_called_once_with("periodic:protected:test")
        if supported:
            chat_json.assert_not_called()
            chat_stream.assert_not_called()
            save.assert_not_called()
        else:
            (chat_stream if stream else chat_json).assert_called_once()
            save.assert_called_once()


def test_sector_rejects_placeholder_morning_sources():
    from app.services import sector_lens_ai_service as sector

    notes = [
        {"headline": "上涨9%", "source": "手工补充线索"},
        {"headline": "上涨3%", "source": "交易所公告"},
    ]
    with patch.object(sector, "list_custom_morning_news", return_value=notes), patch.object(sector, "SessionLocal"):
        related, macro = sector._collect_recent_catalyst_context("5d", "", "", [], "")
    assert require_numeric_grounding("上涨3%", related)["passed"]
    with pytest.raises(NumericGroundingError):
        require_numeric_grounding("上涨9%", [related, macro])


def test_periodic_edit_uses_same_news_and_materials_as_generation():
    from app.services import periodic_report_service as periodic

    bounds = {"review_start": "2026-12-07", "review_key_date": "2026-12-11", "review_end": "2026-12-11"}
    snapshot = {"as_of_date": "2026-12-11", "facts": {}, "fact_hash": "test"}
    materials = {"items": [{"title": "行业研报", "digest": "营收增长7%"}]}
    with (
        patch.object(periodic, "resolve_natural_period_bounds", return_value=bounds),
        patch.object(periodic, "get_periodic_config", return_value={}),
        patch.object(periodic, "load_latest_fact_snapshot", return_value=snapshot),
        patch.object(periodic, "_collect_period_key_news", return_value=["成交额123亿"]) as news,
        patch.object(periodic, "get_period_materials", return_value=materials),
        patch.object(periodic, "SessionLocal") as db,
    ):
        db.return_value.__enter__.return_value.execute.return_value.scalar_one_or_none.return_value = None
        result = periodic.save_periodic_five_lenses({
            "period_key_date": "2026-12-11",
            "wechat_copy": "成交额123亿",
            "wechat_outreach": {"broadcast": "营收增长7%"},
        })
        news.assert_called_once_with(start_date="2026-12-07", end_date="2026-12-11", limit=10)
        assert result["grounding"]["checked_count"] == 2
        db.return_value.__enter__.return_value.commit.assert_called_once()


def test_partial_edit_cannot_overwrite_hidden_periodic_sections():
    from app.services import periodic_report_service as periodic

    bounds = {"review_start": "2026-12-07", "review_key_date": "2026-12-11", "review_end": "2026-12-11"}
    snapshot = {"as_of_date": "2026-12-11", "facts": {}, "fact_hash": "test"}
    previous = {"review": {"headline": "上涨9%"}, "advice": {"primary_playbook": "保持观察"}}
    row = Mock(data=previous)
    with (
        patch.object(periodic, "resolve_natural_period_bounds", return_value=bounds),
        patch.object(periodic, "get_periodic_config", return_value={}),
        patch.object(periodic, "load_latest_fact_snapshot", return_value=snapshot),
        patch.object(periodic, "_collect_period_key_news", return_value=[]),
        patch.object(periodic, "get_period_materials", return_value={}),
        patch.object(periodic, "SessionLocal") as db,
    ):
        session = db.return_value.__enter__.return_value
        session.execute.return_value.scalar_one_or_none.return_value = row
        with pytest.raises(NumericGroundingError, match="局部覆盖"):
            periodic.save_periodic_five_lenses({
                "period_key_date": "2026-12-11", "review": {}, "advice": {"primary_playbook": "等待"},
                "wechat_copy": "等待", "wechat_outreach": {"broadcast": "等待"},
            })
        session.commit.assert_not_called()
        assert row.data == previous


@pytest.mark.parametrize("figure, expected_ai", [("7.490%", True), ("7.5%", False), ("99%", False)])
def test_periodic_ai_digest_must_ground_numbers_in_original(figure, expected_ai):
    from app.services import periodic_materials_service as materials

    original = "公司营收增长7.49%。" + "业务经营稳定，风险仍需观察。" * 120
    digest = f"公司营收增长{figure}。" + "结合公开业绩和风险因素继续观察。" * 5
    with (
        patch.object(materials, "get_period_materials", return_value={"items": []}),
        patch.object(materials, "_save_period_materials"),
        patch.object(materials.llm, "available", return_value=True),
        patch.object(materials.llm, "chat", return_value=(digest, "test")),
    ):
        result = materials.add_period_material("weekly", "2026-12-11", content=original)
    assert result["item"]["ai_distilled"] == expected_ai
    sources = materials.material_numeric_sources(result["materials"])
    require_numeric_grounding("公司营收增长7.5%", sources)
    for unsupported in ("8%", "99%"):
        with pytest.raises(NumericGroundingError, match=unsupported):
            require_numeric_grounding(f"公司营收增长{unsupported}", sources)


@pytest.mark.parametrize("verified", [{}, {"numeric_verified": True}], ids=["unverified", "legacy-verified"])
def test_old_ai_digest_cannot_supply_numeric_evidence(verified):
    from app.services.periodic_materials_service import material_numeric_sources

    materials = {"items": [{"digest": "营收增长7.5%", "ai_distilled": True, **verified}]}
    with pytest.raises(NumericGroundingError, match="8%"):
        require_numeric_grounding("营收增长8%", material_numeric_sources(materials))
