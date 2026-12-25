from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from app.main import app
from app.services.client_screener_service import screen_a_share_stocks


def _sample_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "code": "600036",
                "name": "招商银行",
                "price": 38.5,
                "pct": 4.2,
                "pre_close": 36.95,
                "high": 38.9,
                "low": 37.1,
                "amount": 18.5e8,
                "turnover": 1.8,
                "vol_ratio": 1.6,
                "mkt_cap": 9700e8,
                "pe": 6.8,
            },
            {
                "code": "300308",
                "name": "中际旭创",
                "price": 145.0,
                "pct": 9.8,
                "pre_close": 132.06,
                "high": 146.5,
                "low": 133.0,
                "amount": 42.0e8,
                "turnover": 9.5,
                "vol_ratio": 2.4,
                "mkt_cap": 1600e8,
                "pe": 28.5,
            },
            {
                "code": "688981",
                "name": "中芯国际",
                "price": 92.0,
                "pct": -3.1,
                "pre_close": 94.94,
                "high": 95.2,
                "low": 91.5,
                "amount": 31.2e8,
                "turnover": 4.2,
                "vol_ratio": 1.3,
                "mkt_cap": 7200e8,
                "pe": 82.0,
            },
            {
                "code": "000001",
                "name": "*ST示范",
                "price": 2.1,
                "pct": 5.0,
                "pre_close": 2.0,
                "high": 2.1,
                "low": 2.0,
                "amount": 6.0e8,
                "turnover": 12.0,
                "vol_ratio": 3.0,
                "mkt_cap": 20e8,
                "pe": -10.0,
            },
        ]
    )


class ClientScreenerTests(unittest.TestCase):
    def test_preset_main_up_excludes_st_and_filters_range(self) -> None:
        res = screen_a_share_stocks(preset="main_up", df_override=_sample_df())
        self.assertTrue(res["ok"])
        codes = [x["code"] for x in res["items"]]
        self.assertEqual(codes, ["600036"])
        self.assertEqual(res["matched_count"], 1)

    def test_preset_limit_surge_and_pullback(self) -> None:
        surge = screen_a_share_stocks(preset="limit_surge", df_override=_sample_df())
        self.assertEqual([x["code"] for x in surge["items"]], ["300308"])

        pull = screen_a_share_stocks(preset="pullback", df_override=_sample_df())
        self.assertEqual([x["code"] for x in pull["items"]], ["688981"])

    def test_custom_board_and_keyword(self) -> None:
        res = screen_a_share_stocks(board="kcb", keyword="中芯", df_override=_sample_df())
        self.assertEqual([x["code"] for x in res["items"]], ["688981"])

    def test_cloud_client_can_call_screener_endpoint(self) -> None:
        with patch.dict(os.environ, {"ASTOCK_DEPLOY_MODE": "cloud", "ASTOCK_ADVISOR_TOKEN": "secret-token"}):
            with patch("app.services.client_screener_service._load_universe_snapshot", return_value=(_sample_df(), "live")):
                client = TestClient(app)
                resp = client.get("/api/client/screener?preset=main_up")
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                self.assertTrue(body["ok"])
                self.assertEqual([x["code"] for x in body["items"]], ["600036"])


if __name__ == "__main__":
    unittest.main()
