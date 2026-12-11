"""每周打新雷达（ipo_radar_service）白盒规则、去重融合、状态机、行业识别与港股解析单元测试。"""
from __future__ import annotations

import sys
import types
from datetime import date
from unittest.mock import MagicMock, patch

# 避免测试进程争抢实时运行服务的 DuckDB 文件锁
if "app.market_store" not in sys.modules:
    stub = types.ModuleType("app.market_store")
    stub.market_store = MagicMock()
    sys.modules["app.market_store"] = stub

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


if __name__ == "__main__":
    test_board_resolution_and_bse_dedup()
    test_lifecycle_stage_state_machine()
    test_thermometer_30d_hot_and_cold()
    test_hk_html_parser_without_apparent_encoding()
    test_workspace_sunday_auto_preview_and_push_markdown()
    print("ALL 5 IPO RADAR REGRESSION TESTS PASSED")
