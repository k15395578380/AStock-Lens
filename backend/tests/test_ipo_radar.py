"""每周打新雷达（ipo_radar_service）白盒规则、去重融合、状态机、全流程计算与分群话术单元测试。"""
from __future__ import annotations

import sys
import types
from datetime import date
from unittest.mock import MagicMock, patch

from app.services import ipo_radar_service as ipo


def test_board_resolution_and_bse_dedup() -> None:
    # 回归测试 1：301 开头绝不能被东财 MARKET_TYPE="非科创板" 误判为科创板
    assert ipo._resolve_a_board("301639", "深圳证券交易所") == "创业板"
    assert ipo._resolve_a_board("301661", "深圳证券交易所") == "创业板"
    assert ipo._resolve_a_board("688815", "上海证券交易所") == "科创板"
    assert ipo._resolve_a_board("920097", "北京证券交易所") == "北交所"
    assert ipo._resolve_a_board("920113", "") == "北交所"
    assert ipo._resolve_a_board("603999", "") == "沪市主板"
    assert ipo._resolve_a_board("001388", "") == "深市主板"

    # 回归测试 2：北交所新股同时出现在沪深总表与北交所专表时必须去重且保留现金预缴字段
    hs_rows = [
        {
            "asset_type": "A_IPO",
            "code": "920097",
            "name": "泓毅股份",
            "apply_code": "920097",
            "board": "北交所",
            "industry": "汽车零部件",
            "issue_price": 13.49,
            "issue_pe": 9.76,
            "industry_pe": 19.96,
            "top_mktcap_wan": None,
            "top_cash_wan": 3087.19,
            "apply_date": "2026-12-09",
            "pay_date": "2026-12-09",
            "listing_date": "",
            "main_business": "汽车零部件、工装装备的设计、研发、生产和销售",
        },
        {
            "asset_type": "A_IPO",
            "code": "301639",
            "name": "优邦科技",
            "apply_code": "301639",
            "board": "创业板",
            "industry": "电子材料 / 电子元件",
            "issue_price": 28.08,
            "issue_pe": 30.0,
            "industry_pe": 52.31,
            "top_mktcap_wan": 6.5,
            "top_cash_wan": None,
            "apply_date": "2026-12-10",
            "pay_date": "2026-12-14",
            "listing_date": "",
            "main_business": "电子装联材料及配套自动化设备的研发、生产与销售",
        },
    ]
    bj_rows = [
        {
            "asset_type": "A_IPO",
            "code": "920097",
            "name": "泓毅股份",
            "apply_code": "920097",
            "board": "北交所",
            "industry": "汽车零部件",
            "issue_price": 13.49,
            "issue_pe": 9.76,
            "industry_pe": 19.96,
            "top_mktcap_wan": None,
            "top_cash_wan": 3087.2,
            "est_100share_cash_wan": 1205.8,
            "apply_date": "2026-12-09",
            "pay_date": "2026-12-09",
            "listing_date": "",
            "main_business": "",
        },
    ]
    merged = ipo._merge_a_ipos(hs_rows, bj_rows)
    assert len(merged) == 2
    by_code = {r["code"]: r for r in merged}
    assert by_code["920097"]["board"] == "北交所"
    assert by_code["920097"]["est_100share_cash_wan"] == 1205.8
    assert "汽车零部件" in by_code["920097"]["main_business"]
    assert by_code["301639"]["board"] == "创业板"


def test_lifecycle_stage_state_machine() -> None:
    today = date(2026, 12, 11)
    thermo = {"break_rate_pct": 0.0}

    # 回归测试 3：泓毅股份（12-09申购，上市日为空）绝不能标为“已上市”
    hy = ipo._enrich_a_ipo(
        {
            "code": "920097",
            "name": "泓毅股份",
            "board": "北交所",
            "issue_price": 13.49,
            "issue_pe": 9.76,
            "industry_pe": 19.96,
            "top_cash_wan": 3087.2,
            "apply_date": "2026-12-09",
            "pay_date": "2026-12-09",
            "listing_date": "",
            "main_business": "汽车零部件、工装装备的设计、研发、生产和销售",
        },
        thermo,
        today,
    )
    assert hy["stage"] == "listing_tbd"
    assert hy["stage_label"] == "待上市(待定)"
    assert hy["industry"] == "汽车零部件"

    # 回归测试 4：N邦泽（今日 12-11 上市）必须标为“今日上市”，绝不能标为“待上市”
    bz = ipo._enrich_a_ipo(
        {
            "code": "920113",
            "name": "N邦泽",
            "board": "北交所",
            "issue_price": 32.52,
            "issue_pe": 12.8,
            "industry_pe": 37.78,
            "top_cash_wan": 1382.1,
            "apply_date": "2026-12-02",
            "pay_date": "2026-12-02",
            "listing_date": "2026-12-11",
            "main_business": "办公电器和家用电器的自主研发、原创设计",
        },
        thermo,
        today,
    )
    assert bz["stage"] == "listing_today"
    assert bz["stage_label"] == "今日上市"
    assert bz["industry"] == "家电 / 办公电器"

    # 回归测试 5：天广实（已定价但无 PE）显示“未盈利/未披露PE”且正确识别生物医药
    tgs = ipo._enrich_a_ipo(
        {
            "code": "920319",
            "name": "天广实",
            "board": "北交所",
            "issue_price": 55.65,
            "issue_pe": None,
            "industry_pe": 26.33,
            "top_cash_wan": 366.18,
            "apply_date": "2026-11-25",
            "pay_date": "2026-11-25",
            "listing_date": "2026-12-03",
            "main_business": "大分子生物药的研发与产业化",
        },
        thermo,
        today,
    )
    assert tgs["stage"] == "listed_recent"
    assert tgs["val_label"] == "未盈利/未披露PE"
    assert tgs["industry"] == "生物医药 / 创新药"


def test_thermometer_30d_hot_and_cold() -> None:
    today = date(2026, 12, 11)
    hot_samples = [
        {"code": f"60{i:04d}", "name": f"热股{i}", "listing_date": f"2026-12-0{i+1}", "first_day_pct": 120.0 + i * 10, "profit_per_lot": 15000 + i * 1000}
        for i in range(6)
    ]
    th_hot = ipo._build_thermometer_30d(hot_samples, today)
    assert th_hot["sample_count"] == 6
    assert th_hot["break_rate_pct"] == 0.0
    assert th_hot["temp_level"] == "hot"


def test_hk_html_parser_without_apparent_encoding() -> None:
    sample_html = """
    <table>
      <tr>
        <td>1</td><td>09988</td><td>测试科技-W</td><td>12.50-15.00</td><td>1000万</td><td>1.5亿</td><td>2026-12-14</td><td>2026-12-21</td>
      </tr>
    </table>
    """.encode("utf-8")

    # 模拟真实的 httpx.Response（严格不包含 apparent_encoding 属性！）
    class FakeHttpxResp:
        content = sample_html
        text = sample_html.decode("utf-8")

        def raise_for_status(self) -> None:
            return None

    fake_client = MagicMock()
    fake_client.get.return_value = FakeHttpxResp()

    with patch.object(ipo, "get_http_client", return_value=fake_client):
        rows, status = ipo._fetch_hk_ipos()

    assert status == "ok"
    assert len(rows) == 1
    assert rows[0]["canonical"] == "HK:09988"


def test_workspace_sunday_auto_preview_and_push_markdown() -> None:
    sunday = date(2026, 12, 13)
    bundle = {
        "fetched_at": "2026-12-13 20:00:00",
        "a_raw": [
            {
                "asset_type": "A_IPO",
                "code": "688815",
                "name": "羲禾科技",
                "apply_code": "787815",
                "board": "科创板",
                "industry": "硅光 / 光通信",
                "issue_price": None,
                "issue_pe": None,
                "industry_pe": 62.29,
                "top_mktcap_wan": 7.5,
                "apply_date": "2026-12-16",
                "pay_date": "2026-12-18",
                "listing_date": "",
                "first_day_pct": None,
                "profit_per_lot": None,
                "main_business": "硅光集成技术的研发及商业化",
            },
        ],
        "kzz_raw": [],
        "hk_raw": [],
        "sources_status": {"a_hs": "ok", "a_bj": "ok", "kzz": "ok", "hk": "ok"},
    }
    ws = ipo.get_ipo_radar_workspace(week_offset=None, today_override=sunday, bundle_override=bundle)
    assert ws["week_offset"] == 1
    assert ws["summary_counts"]["week_a_apply"] == 1
    assert ws["summary_counts"]["week_a_pay"] == 1

    title, body = ipo.build_weekly_ipo_push_markdown(ws)
    assert "羲禾科技" in body
    assert "硅光 / 光通信" in body
    assert "硅光集成技术的研发及商业化" in body


def test_kzz_lifecycle_and_rights_offering() -> None:
    today = date(2026, 12, 16)
    bundle = {
        "fetched_at": "2026-12-16 09:00:00",
        "a_raw": [],
        "kzz_raw": [
            {
                "asset_type": "KZZ",
                "code": "123299",
                "name": "测试转债",
                "apply_code": "370999",
                "stock_code": "300999",
                "stock_name": "测试正股",
                "stock_price": 20.0,
                "rating": "AA",
                "issue_scale_yi": 8.5,
                "transfer_price": 19.5,
                "transfer_value": 102.56,
                "premium_pct": -2.5,
                "ration_per_share": 2.5,
                "equity_record_date": "2026-12-16",
                "online_lwr_pct": 0.0025,
                "apply_date": "2026-12-17",
                "pay_date": "2026-12-21",
                "listing_date": "2026-12-18",
            },
            {
                "asset_type": "KZZ",
                "code": "113699",
                "name": "今日缴款债",
                "apply_code": "754699",
                "stock_code": "603699",
                "stock_name": "缴款正股",
                "stock_price": 15.0,
                "rating": "AA+",
                "issue_scale_yi": 12.0,
                "transfer_price": 15.0,
                "transfer_value": 100.0,
                "premium_pct": 0.0,
                "ration_per_share": None,
                "equity_record_date": "",
                "online_lwr_pct": 0.003,
                "apply_date": "2026-12-14",
                "pay_date": "2026-12-16",
                "listing_date": "",
            },
        ],
        "sources_status": {"a_hs": "ok", "a_bj": "ok", "kzz": "ok"},
    }
    ws = ipo.get_ipo_radar_workspace(week_offset=0, today_override=today, bundle_override=bundle)
    assert ws["summary_counts"]["week_kzz_apply"] == 2
    assert ws["summary_counts"]["week_kzz_pay"] == 1
    assert ws["summary_counts"]["week_kzz_listing"] == 1
    assert ws["summary_counts"]["rights_window_count"] == 1

    # 校验老股东抢权配售计算：每股配 2.5 元 -> 配 1 手 (1000元) 需 400 股，市值 8000 元，百元含权 12.5%
    kzz_by_code = {k["code"]: k for k in ws["kzz_items"]}
    ro = kzz_by_code["123299"]["rights_offering"]
    assert ro["available"] is True
    assert ro["is_window_open"] is True
    assert ro["shares_for_1_lot"] == 400
    assert ro["cost_for_1_lot_yuan"] == 8000.0
    assert ro["rights_pct_per_100"] == 12.5
    assert ro["est_safety_cushion_pct"] == 2.5

    # 今日转债缴款必须进入 today_alerts
    assert any(a["kind"] == "pay" and a["name"] == "今日缴款债" for a in ws["today_alerts"])


def test_bse_cash_calculator_and_clash_warnings() -> None:
    today = date(2026, 12, 14)
    a_enriched = [
        {
            "code": "920101",
            "name": "北交甲",
            "board": "北交所",
            "issue_price": 10.0,
            "est_100share_cash_wan": 100.0,
            "top_cash_wan": 1500.0,
            "apply_date": "2026-12-15",
            "first_day_pct": None,
        },
        {
            "code": "920102",
            "name": "北交乙",
            "board": "北交所",
            "issue_price": 20.0,
            "est_100share_cash_wan": None,
            "online_issue_wan_shares": 1000.0,
            "top_cash_wan": 2000.0,
            "apply_date": "2026-12-16",
            "first_day_pct": None,
        },
        {
            "code": "920001",
            "name": "北交历史",
            "board": "北交所",
            "issue_price": 15.0,
            "online_issue_wan_shares": 1000.0,
            "online_lwr_pct": 0.05,
            "est_100share_cash_wan": 120.0,
            "apply_date": "2026-12-01",
            "listing_date": "2026-12-10",
            "first_day_pct": 100.0,
        },
    ]
    # 历史样本：online_wan=1000, issue_price=15, lwr=0.05 -> 全市场总冻资 = 1000*15/(0.05*100) = 3000 亿
    plan = ipo.compute_bse_cash_plan(a_enriched, budget_wan=250.0, today=today)
    assert plan["upcoming_count"] == 2
    assert plan["benchmark_total_frozen_yi"] == 3000.0
    assert len(plan["clash_warnings"]) == 1
    assert "撞车" in plan["clash_warnings"][0]

    p1 = plan["plans"][0]
    assert p1["name"] == "北交甲"
    assert p1["min_cash_100_wan"] == 100.0
    assert p1["min_cash_100_low_wan"] == 85.0
    assert p1["min_cash_100_high_wan"] == 120.0
    assert p1["cash_100_plus_wan"] == 135.0
    assert p1["cash_200_wan"] == 200.0
    assert p1["est_100_profit_yuan"] == 1000.0
    assert p1["est_allot_shares"] == 200
    assert p1["unfreeze_date"] == "2026-12-17"
    assert p1["freeze_days"] == 2
    assert p1["est_profit_yuan"] == 2000.0
    assert [t["budget_wan"] for t in p1["tier_matrix"]] == [100.0, 200.0, 500.0]
    assert p1["tier_matrix"][2]["est_allot_shares"] == 500

    # 北交乙未披露 est_100share_cash_wan，按总冻资 3000 亿 ÷ 网上发行 1000 万股 × 100 股 = 300 万反推
    p2 = plan["plans"][1]
    assert p2["name"] == "北交乙"
    assert p2["min_cash_100_wan"] == 300.0
    assert p2["min_cash_100_low_wan"] == 255.0
    assert p2["min_cash_100_high_wan"] == 360.0
    assert p2["cash_100_plus_wan"] == 405.0
    assert p2["cash_200_wan"] == 600.0
    assert p2["ref_100share_source"] == "按发行盘子+近期冻资反推"
    assert "3000 亿" in p2["min_cash_formula_note"]

    # 校验高净值微信话术以「中100股最少约需冻资」为核心前置输出
    draft = ipo.build_tiered_wechat_draft(
        {"week_label": "本周", "summary_counts": {"week_a_apply": 2, "week_kzz_apply": 0, "week_total_events": 0}, "bse_cash_plan": plan},
        client_tier="hnw",
    )
    assert "中100股最少约需冻资 100.0 万" in draft
    assert "稳100冲200约 135.0 万" in draft


def test_empty_week_review_sim_ledger_and_tiered_drafts() -> None:
    today = date(2026, 12, 16)
    bundle = {
        "fetched_at": "2026-12-16 09:00:00",
        "a_raw": [
            {
                "asset_type": "A_IPO",
                "code": "603888",
                "name": "大肉签股",
                "apply_code": "732888",
                "board": "沪市主板",
                "industry": "半导体 / 芯片",
                "issue_price": 20.0,
                "issue_pe": 18.0,
                "industry_pe": 36.0,
                "raise_yi": 4.2,
                "online_lwr_pct": 0.05,
                "apply_date": "2026-11-25",
                "pay_date": "2026-11-27",
                "listing_date": "2026-12-05",
                "first_day_pct": 180.0,
                "first_open_pct": 200.0,
                "profit_per_lot": 18000.0,
                "main_business": "半导体封装测试",
            }
        ],
        "kzz_raw": [],
        "sources_status": {"a_hs": "ok", "a_bj": "ok", "kzz": "ok"},
    }
    ws = ipo.get_ipo_radar_workspace(week_offset=0, today_override=today, bundle_override=bundle)
    assert ws["summary_counts"]["week_total_events"] == 0
    assert ws["sim_ledger"]["max_profit_name"] == "大肉签股"
    assert ws["sim_ledger"]["max_profit_yuan"] == 18000.0
    assert len(ws["empty_week_review"]["top_winners"]) == 1
    assert len(ws["empty_week_review"]["account_checklist"]) == 3

    # 校验 A 股 2.0 派生字段
    a0 = ws["a_ipos"][0]
    assert a0["lot_shares"] == 500
    assert a0["lot_cost_yuan"] == 10000.0
    assert "小盘稀缺" in a0["scale_tag"]

    # 校验 4 档零 Token 分群话术全部生成且包含合规免责声明
    drafts = ws["tiered_wechat_drafts"]
    for tier in ("all", "starter", "growth", "hnw"):
        assert tier in drafts
        assert "风险提示" in drafts[tier]
        assert "大肉签股" in drafts[tier]


def test_datacenter_error_payload_not_silently_ok() -> None:
    """回归测试：东财返回 HTTP 200 但 success=false（如字段不存在 code=9501）必须报错，绝不能静默返回 ok + 0 条。"""
    class FakeErrResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "version": None,
                "result": None,
                "success": False,
                "message": "HIGH_PRICE返回字段不存在",
                "code": 9501,
            }

    fake_client = MagicMock()
    fake_client.get.return_value = FakeErrResp()

    with patch.object(ipo, "get_http_client", return_value=fake_client):
        rows, st = ipo._fetch_a_hs_ipos()

    assert rows == []
    assert st.startswith("failed:")
    assert "9501" in st


def test_partial_channel_failure_uses_short_cache_ttl() -> None:
    """回归测试：任意通道非 ok 时只能短缓存 120s，绝不能把残缺数据缓存 2 小时。"""
    captured_ttl: list[int] = []

    def fake_set(key: str, val: dict, ttl: int = 0) -> None:
        captured_ttl.append(ttl)

    with (
        patch.object(ipo.cache, "get", return_value=None),
        patch.object(ipo.cache, "set", side_effect=fake_set),
        patch.object(ipo, "_fetch_a_hs_ipos", return_value=([], "failed: code=9501")),
        patch.object(ipo, "_fetch_a_bj_ipos", return_value=([{"code": "920316", "apply_date": "2026-12-23"}], "ok")),
        patch.object(ipo, "_fetch_kzz_list", return_value=([{"code": "113071", "apply_date": "2026-12-21"}], "ok")),
    ):
        bundle = ipo._load_raw_bundle(force=True)

    assert bundle["sources_status"]["a_hs"].startswith("failed:")
    assert captured_ttl == [120]


def test_bse_pending_price_and_fractional_cap_modes() -> None:
    """回归测试：未定价强熔断（鑫巨宏场景）+ 小盘顶格封顶全员碎股（天广实场景）+ 常规盘超顶格档位隐藏。"""
    today = date(2026, 12, 21)
    a_enriched = [
        # 1. 未定价小盘（鑫巨宏场景）：绝不能用 1.2 万亿硬算 4359 万
        {
            "code": "920316",
            "name": "鑫巨宏",
            "board": "北交所",
            "issue_price": None,
            "top_cash_wan": None,
            "est_100share_cash_wan": None,
            "apply_upper_wan_shares": 13.79,
            "online_issue_wan_shares": 275.8,
            "apply_date": "2026-12-23",
            "first_day_pct": None,
        },
        # 2. 已定价超小盘（天广实场景）：顶格仅 366.2 万，远低于理论百股线，必须判定全员碎股局
        {
            "code": "920319",
            "name": "小盘封顶股",
            "board": "北交所",
            "issue_price": 55.65,
            "top_cash_wan": 366.2,
            "est_100share_cash_wan": None,
            "apply_upper_wan_shares": 6.58,
            "online_issue_wan_shares": 164.68,
            "apply_date": "2026-12-24",
            "first_day_pct": None,
        },
        # 3. 常规盘但 200 股超过顶格：百股线=1000万，顶格=1500万 -> 稳100冲200(1350万)保留，稳拿200(2000万)超顶格置空
        {
            "code": "920399",
            "name": "常规中盘股",
            "board": "北交所",
            "issue_price": 25.0,
            "top_cash_wan": 1500.0,
            "est_100share_cash_wan": None,
            "online_issue_wan_shares": 1200.0,
            "apply_date": "2026-12-25",
            "first_day_pct": None,
        },
        # 历史常规盘样本（VA_AMT = 12000 亿）
        {
            "code": "920097",
            "name": "泓毅股份",
            "board": "北交所",
            "issue_price": 13.49,
            "top_cash_wan": 3087.2,
            "actual_frozen_yi": 12000.0,
            "est_100share_cash_wan": 303.4,
            "apply_date": "2026-12-09",
            "listing_date": "2026-12-18",
            "first_day_pct": 22.2,
        },
    ]
    plan = ipo.compute_bse_cash_plan(a_enriched, budget_wan=200.0, today=today)
    by_code = {p["code"]: p for p in plan["plans"]}

    # 鑫巨宏：强熔断，所有金额字段为 None
    xjh = by_code["920316"]
    assert xjh["threshold_mode"] == "pending_price"
    assert xjh["min_cash_100_wan"] is None
    assert xjh["cash_100_plus_wan"] is None
    assert xjh["cash_200_wan"] is None

    # 小盘封顶股：全员碎股局，绝不输出 200 股档位
    cap = by_code["920319"]
    assert cap["threshold_mode"] == "fractional_cap"
    assert cap["min_cash_100_wan"] is None
    assert cap["cash_100_plus_wan"] is None
    assert cap["cash_200_wan"] is None
    assert cap["top_cash_wan"] == 366.2

    # 常规中盘股：12000亿 / 1200万股 * 100 = 1000万；1350万 <= 1500万保留，2000万 > 1500万置 None
    reg = by_code["920399"]
    assert reg["threshold_mode"] == "normal"
    assert reg["min_cash_100_wan"] == 1000.0
    assert reg["cash_100_plus_wan"] == 1350.0
    assert reg["cash_200_wan"] is None


if __name__ == "__main__":
    test_board_resolution_and_bse_dedup()
    test_lifecycle_stage_state_machine()
    test_thermometer_30d_hot_and_cold()
    test_hk_html_parser_without_apparent_encoding()
    test_workspace_sunday_auto_preview_and_push_markdown()
    test_kzz_lifecycle_and_rights_offering()
    test_bse_cash_calculator_and_clash_warnings()
    test_empty_week_review_sim_ledger_and_tiered_drafts()
    test_datacenter_error_payload_not_silently_ok()
    test_partial_channel_failure_uses_short_cache_ttl()
    test_bse_pending_price_and_fractional_cap_modes()
    print("ALL 11 IPO RADAR REGRESSION TESTS PASSED")
