"""对外数字必须先通过出处核验；全部使用离线快照。"""

from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import client_writer_service as writer
from app.services import notifier, periodic_report_service as periodic
from app.services import review_ai_service as review
from app.services.fact_guard import NumericGroundingError, grounded_stream, require_numeric_grounding
from app.services.pdf_export_service import render_html_to_pdf_bytes
from cloud_kit.cloud_runner import send_notifications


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


def test_manual_morning_fact_requires_source_before_save():
    from app.services import morning_brief_service as morning

    with patch.object(morning, "set_setting") as save:
        with pytest.raises(NumericGroundingError, match="headline"):
            morning.add_custom_morning_news({"headline": "股价20元", "source": "外媒快讯"})
        save.assert_not_called()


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


def test_manual_report_checks_hidden_fields_and_copy_before_db():
    bounds = {"review_key_date": "2026-12-11"}
    with (
        patch.object(periodic, "resolve_natural_period_bounds", return_value=bounds),
        patch.object(periodic, "get_periodic_config", return_value={}),
        patch.object(periodic, "get_periodic_report_workspace", return_value={"indices": [{"pct": 1}]}),
        patch.object(periodic, "SessionLocal") as db,
    ):
        with pytest.raises(NumericGroundingError, match="output.advice.anchor"):
            periodic.save_periodic_five_lenses(
                {
                    "period_key_date": "2026-12-11",
                    "advice": {"anchor": "成交额999亿"},
                    "wechat_copy": "涨1%",
                    "grounding": {"passed": True},
                }
            )
        db.assert_not_called()


def test_auction_can_be_rechecked_from_response():
    import pandas as pd

    from app.services import intraday_p2_enhancements as auction

    quotes = pd.DataFrame([
        {"name": "甲", "open": 103, "pre_close": 100},
        {"name": "乙", "open": 99, "pre_close": 100},
    ])
    with patch.object(auction.cache, "cached", return_value=quotes):
        result = auction.build_opening_auction_digest(
            "2026-12-11", None, pd.DataFrame([{"代码": "600519", "名称": "甲"}]),
            pd.DataFrame([{"name": "银行", "pct": 4.56}]), "09:25",
        )
    assert "1/2 家" in result["wechat_brief"]
    require_numeric_grounding(result["wechat_brief"], result)


def test_sector_save_checks_spread_independently_of_draft():
    from app.services import sector_lens_service as sector

    payload = {"target_key": "pk", "comparison": {"spread_pct": 4.5}, "stage_verdict": "差距4.5%"}
    with patch.object(sector, "save_sector_insight", return_value={}) as save:
        sector.save_sector_lens_custom_insight(payload)
        with pytest.raises(NumericGroundingError):
            sector.save_sector_lens_custom_insight({**payload, "stage_verdict": "差距4.9%"})
        save.assert_called_once()


def test_rejected_trade_never_opens_transaction():
    from app.services import sim_portfolio_service as sim

    with patch.object(sim, "_fetch_live_quotes", return_value={}), patch.object(sim, "SessionLocal") as db:
        with pytest.raises(NumericGroundingError, match="9%"):
            sim.execute_sim_trade({"code": "600519", "price": 1500, "shares": 100, "reason": "上涨9%"})
        db.assert_not_called()


def test_dispatch_and_direct_transports_block_before_side_effects():
    with patch.object(notifier, "get_notify_config") as config, patch.object(notifier, "_record_log") as log:
        for send in (
            notifier.dispatch_notification,
            notifier.send_feishu,
            notifier.send_email,
            send_notifications,
        ):
            with pytest.raises(NumericGroundingError, match="100元"):
                send("现价100元", "涨幅1%", facts={"pct": 1})
        config.assert_not_called()
        log.assert_not_called()


def test_pdf_validates_split_text_before_creating_file():
    with patch("app.services.pdf_export_service.find_headless_browser") as browser:
        with pytest.raises(NumericGroundingError, match="12.34元"):
            render_html_to_pdf_bytes("<style>p{width:100%}</style><p>现价<b>12.34</b>元</p>")
        browser.assert_not_called()


def test_export_api_limits_and_invalid_payload():
    client = TestClient(app)
    url = "/api/compliance/numeric-grounding"
    assert client.post(url, json={"text": "a" * 100_001}).status_code == 413
    assert client.post(url, json={"text": "ok", "facts": "a" * 4_194_304}).status_code == 413
    assert client.post(url, json={"text": {}}).status_code == 422


def test_export_api_rechecks_edits_against_independent_facts():
    client = TestClient(app)
    url = "/api/compliance/numeric-grounding"
    facts = {"price": 15, "wechat_copy": "现价99元"}
    assert client.post(url, json={"text": "现价15元", "facts": facts}).json() == {"passed": True}
    response = client.post(url, json={"text": "现价99元", "facts": facts})
    assert response.status_code == 422 and "99元" in response.json()["detail"]
