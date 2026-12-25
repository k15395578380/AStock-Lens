from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from app.services import hot_aggregator_service as hot_svc
from app.services.tape_radar_service import _parse_tape_changes


class TestHotAggregatorAndTapeChanges(unittest.TestCase):
    def test_xq_hot_tweet_uses_api_domain_and_parses_items(self) -> None:
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.headers = {"content-type": "application/json;charset=UTF-8"}
        fake_resp.text = '{"data":{"items":[{"symbol":"SZ300308","name":"中际旭创","current":365.61,"percent":-3.18}]}}'
        fake_resp.json.return_value = {
            "data": {
                "items": [
                    {"symbol": "SZ300308", "name": "中际旭创", "current": 365.61, "percent": -3.18},
                    {"symbol": "SZ000002", "name": "万科A", "current": 7.12, "percent": 1.25},
                ]
            }
        }
        fake_client = MagicMock()
        fake_client.get.return_value = fake_resp

        with patch.object(hot_svc, "get_setting", return_value="xq_a_token=abc123; u=123"), \
             patch.object(hot_svc, "get_http_client", return_value=fake_client):
            items = hot_svc._fetch_xq_hot_tweet()

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["code"], "300308")
        self.assertEqual(items[0]["name"], "中际旭创")
        self.assertEqual(items[0]["price"], 365.61)
        self.assertEqual(items[0]["pct"], -3.18)
        called_url = fake_client.get.call_args[0][0]
        self.assertEqual(called_url, hot_svc.XQ_HOT_API_URL)

    def test_xq_hot_tweet_waf_html_raises_cookie_required_not_json_error(self) -> None:
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.headers = {"content-type": "text/html; charset=utf-8"}
        fake_resp.text = "<!doctype html><html><title>Security Verification</title></html>"
        fake_client = MagicMock()
        fake_client.get.return_value = fake_resp

        with patch.object(hot_svc, "get_setting", return_value="xq_a_token=expired"), \
             patch.object(hot_svc, "get_http_client", return_value=fake_client):
            with self.assertRaises(hot_svc.CookieRequiredError):
                hot_svc._fetch_xq_hot_tweet()

    def test_xq_hot_tweet_retries_clean_token_on_400(self) -> None:
        resp_400 = MagicMock()
        resp_400.status_code = 400
        resp_400.json.return_value = {"error_code": "400016", "error_description": "请重新登录"}

        resp_200 = MagicMock()
        resp_200.status_code = 200
        resp_200.headers = {"content-type": "application/json"}
        resp_200.text = '{"data":{"items":[{"symbol":"SH600519","name":"贵州茅台","current":1500.0,"percent":0.5}]}}'
        resp_200.json.return_value = {
            "data": {"items": [{"symbol": "SH600519", "name": "贵州茅台", "current": 1500.0, "percent": 0.5}]}
        }

        fake_client = MagicMock()
        fake_client.get.side_effect = [resp_400, resp_200]

        with patch.object(hot_svc, "get_setting", return_value="stale=1; xq_a_token=goodtok; acw_tc=old"), \
             patch.object(hot_svc, "get_http_client", return_value=fake_client):
            items = hot_svc._fetch_xq_hot_tweet()

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["code"], "600519")
        self.assertEqual(fake_client.get.call_count, 2)
        second_cookie = fake_client.get.call_args_list[1].kwargs["headers"]["Cookie"]
        self.assertEqual(second_cookie, "xq_a_token=goodtok")

    def test_parse_tape_changes_supports_both_english_and_chinese_columns(self) -> None:
        df_en = pd.DataFrame([
            {"time": "09:35:10", "code": "002101", "name": "广东鸿图", "change_type": "封涨停板", "info": "封单2.1亿"},
            {"time": "13:38:02", "code": "600036", "name": "招商银行", "change_type": "大笔买入", "info": "买入8500手"},
        ])
        df_cn = pd.DataFrame([
            {"时间": "13:37:55", "代码": "300750", "名称": "宁德时代", "板块": "火箭发射", "相关信息": "拉升2.3%"},
        ])
        res = _parse_tape_changes([("封涨停板", "red", df_en), ("火箭发射", "volcano", df_cn)], limit=24)
        self.assertEqual(len(res), 3)
        self.assertEqual([r["code"] for r in res], ["600036", "300750", "002101"])


if __name__ == "__main__":
    unittest.main()
