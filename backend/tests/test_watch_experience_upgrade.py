"""客户看盘依赖度与体验升级（6步方案）单元测试：
1. 价格预警触发、同日去重与客观合规文案（零买卖建议）
2. 自选股与持仓服务端 SQLite 持久化与 migrate_only 防覆盖保护
3. 本地零外传依赖度埋点按日聚合与 30 天封顶
4. 自选行情 SSE 首帧 snapshot + 增量 delta 推送流
5. 云端 client 角色允许读写自身自选与本地埋点接口
"""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from app.access_control import is_client_api_allowed
from app.db import delete_setting, init_db
from app.main import app
from app.services import cache
from app.services.client_watch_service import (
    TELEMETRY_SETTING_KEY,
    WATCHLIST_SETTING_KEY,
    evaluate_price_alerts,
    get_persisted_watchlist,
    record_watch_telemetry,
    save_persisted_watchlist,
    stream_watchlist_quotes_sse,
)


class WatchExperienceUpgradeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_db()

    def setUp(self) -> None:
        delete_setting(WATCHLIST_SETTING_KEY)
        delete_setting(TELEMETRY_SETTING_KEY)

    def tearDown(self) -> None:
        delete_setting(WATCHLIST_SETTING_KEY)
        delete_setting(TELEMETRY_SETTING_KEY)

    def test_price_alert_triggers_once_per_day_and_is_compliant(self) -> None:
        watchlist = [
            {"code": "300750", "name": "宁德时代", "alertHigh": 210.0, "alertLow": 180.0},
            {"code": "600036", "name": "招商银行", "alertHigh": 40.0, "alertLow": 32.0},
        ]
        quotes_1 = {
            "300750": {"code": "300750", "name": "宁德时代", "price": 212.5, "pct": 3.2},
            "600036": {"code": "600036", "name": "招商银行", "price": 35.0, "pct": 0.5},
        }
        fired: set[str] = set()
        hit_1 = evaluate_price_alerts(watchlist, quotes_1, fired, date_str="2026-12-23")
        self.assertEqual(len(hit_1), 1)
        self.assertEqual(hit_1[0]["code"], "300750")
        self.assertEqual(hit_1[0]["direction"], "high")
        self.assertIn("已触及设定高价线", hit_1[0]["message"])
        for forbidden in ("买入", "卖出", "加仓", "减仓", "止盈", "止损"):
            self.assertNotIn(forbidden, hit_1[0]["message"])

        # 同一天重复刷新不会二次骚扰
        hit_dup = evaluate_price_alerts(watchlist, quotes_1, fired, date_str="2026-12-23")
        self.assertEqual(len(hit_dup), 0)

        # 次日可重新提醒，且另一标的跌破低价线正常触发
        quotes_2 = {
            "300750": {"code": "300750", "name": "宁德时代", "price": 213.0, "pct": 0.2},
            "600036": {"code": "600036", "name": "招商银行", "price": 31.8, "pct": -2.5},
        }
        hit_next_day = evaluate_price_alerts(watchlist, quotes_2, fired, date_str="2026-12-24")
        self.assertEqual(len(hit_next_day), 2)

    def test_watchlist_persistence_and_migrate_only_guard(self) -> None:
        initial = get_persisted_watchlist()
        self.assertFalse(initial["initialized"])
        self.assertGreaterEqual(len(initial["items"]), 3)

        # 首次从浏览器 localStorage 迁移成功
        local_items = [
            {"code": "600519", "name": "贵州茅台", "cost": 1450.5, "shares": 100, "alertHigh": 1600, "alertLow": 1380}
        ]
        mig = save_persisted_watchlist(local_items, migrate_only=True)
        self.assertTrue(mig["initialized"])
        self.assertTrue(mig["migrated"])
        self.assertEqual(mig["items"][0]["code"], "600519")
        self.assertEqual(mig["items"][0]["cost"], 1450.5)

        # 已初始化后再次 migrate_only 不会覆盖服务端数据
        other_browser = [{"code": "000001", "name": "平安银行"}]
        mig2 = save_persisted_watchlist(other_browser, migrate_only=True)
        self.assertFalse(mig2["migrated"])
        self.assertEqual(mig2["items"][0]["code"], "600519")

        # 用户主动保存则正常更新
        saved = save_persisted_watchlist(other_browser, migrate_only=False)
        self.assertEqual(saved["items"][0]["code"], "000001")

    def test_local_telemetry_aggregation_and_api(self) -> None:
        record_watch_telemetry("page_open", watchlist_count=6, date_str="2026-12-23")
        record_watch_telemetry("dwell", dwell_sec=60, watchlist_count=6, date_str="2026-12-23")
        res = record_watch_telemetry("alert_triggered", alert_count=2, date_str="2026-12-23")
        today_b = res["today"]
        self.assertEqual(today_b["open_count"], 1)
        self.assertEqual(today_b["dwell_seconds"], 60)
        self.assertEqual(today_b["alert_triggered_count"], 2)
        self.assertEqual(today_b["watchlist_count"], 6)

        client = TestClient(app)
        r_wl = client.post("/api/client/watchlist", json={"items": [{"code": "510300", "name": "沪深300ETF"}]})
        self.assertEqual(r_wl.status_code, 200)
        r_get = client.get("/api/client/watchlist")
        self.assertEqual(r_get.status_code, 200)
        self.assertTrue(r_get.json()["initialized"])
        self.assertEqual(r_get.json()["items"][0]["code"], "510300")

        self.assertTrue(is_client_api_allowed("GET", "/api/client/watchlist"))
        self.assertTrue(is_client_api_allowed("POST", "/api/client/watchlist"))
        self.assertTrue(is_client_api_allowed("GET", "/api/client/quotes/stream"))
        self.assertTrue(is_client_api_allowed("POST", "/api/client/telemetry"))

    def test_sse_quotes_stream_snapshot_and_delta(self) -> None:
        cache.invalidate("client:quotes_v1:300750,600519")
        frames = [
            pd.DataFrame([
                {"code": "300750", "name": "宁德时代", "price": 200.0, "pre_close": 198.0, "high": 201.0, "low": 197.0, "pct": 1.01, "amount": 5e8},
                {"code": "600519", "name": "贵州茅台", "price": 1500.0, "pre_close": 1500.0, "high": 1505.0, "low": 1495.0, "pct": 0.0, "amount": 8e8},
            ]),
            pd.DataFrame([
                {"code": "300750", "name": "宁德时代", "price": 202.5, "pre_close": 198.0, "high": 203.0, "low": 197.0, "pct": 2.27, "amount": 6e8},
                {"code": "600519", "name": "贵州茅台", "price": 1500.0, "pre_close": 1500.0, "high": 1505.0, "low": 1495.0, "pct": 0.0, "amount": 8e8},
            ]),
        ]
        idx = {"i": 0}

        def _fake_spot(_codes):
            cache.invalidate("client:quotes_v1:300750,600519")
            out = frames[min(idx["i"], len(frames) - 1)]
            idx["i"] += 1
            return out

        with (
            patch("app.datasource.akshare_source.source.spot_quotes", side_effect=_fake_spot),
            patch("app.services.client_watch_service.market_phase_label", return_value={"is_market_open": True}),
        ):
            gen = stream_watchlist_quotes_sse(["300750", "600519"], interval_open_sec=0.5, max_events=2)
            ev1 = next(gen).decode("utf-8")
            cache.invalidate("client:quotes_v1:300750,600519")
            ev2 = next(gen).decode("utf-8")

        self.assertTrue(ev1.startswith("event: snapshot\n"))
        d1 = json.loads(ev1.split("data: ", 1)[1].strip())
        self.assertEqual(len(d1["items"]), 2)

        self.assertTrue(ev2.startswith("event: delta\n"))
        d2 = json.loads(ev2.split("data: ", 1)[1].strip())
        # 只有宁德时代价格变动，贵州茅台未变不应重复推送
        self.assertEqual(len(d2["items"]), 1)
        self.assertEqual(d2["items"][0]["code"], "300750")
        self.assertEqual(d2["items"][0]["price"], 202.5)


if __name__ == "__main__":
    unittest.main()
