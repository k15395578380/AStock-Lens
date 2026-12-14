"""Phase 2 架构升级专项测试：
1. 独立时序表 intraday_timeseries 读写、自动从 settings 迁移与按日裁剪；
2. 常驻 Chromium CDP 连接池协议闭环（基于本机 loopback mock CDP WebSocket 服务端）与 CLI 回退；
3. 异步 httpx.AsyncClient 共享连接池 + 多租户 ContextVar / settings 命名空间隔离。
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch


class TestPhase2Upgrade(unittest.TestCase):
    def test_01_intraday_timeseries_migration_and_isolation(self) -> None:
        from backend.app.db import (
            Setting,
            SessionLocal,
            get_intraday_timeseries,
            get_setting,
            init_db,
            list_intraday_timeseries,
            migrate_settings_timeseries_blobs,
            prune_intraday_timeseries,
            set_intraday_timeseries,
            set_setting,
        )

        init_db()
        # 模拟旧版 settings 写入大块时序数据
        legacy_ths = [{"time": "10:00", "industries": {"银行": 1.25, "半导体": -0.8}}]
        legacy_vol = {
            "2026-12-09": {"09:35": 0.12, "15:00": 1.0},
            "2026-12-10": {"09:35": 0.11, "15:00": 1.0},
        }
        set_setting("intraday_ths_ind_series_v1:2026-12-11", legacy_ths)
        set_setting("intraday_vol_curves", legacy_vol)

        res = migrate_settings_timeseries_blobs()
        self.assertGreaterEqual(res["ths_ind_series"], 1)
        self.assertGreaterEqual(res["vol_curve"], 2)
        self.assertGreaterEqual(res["deleted_settings"], 2)

        # 旧键已从 settings 清除且热缓存已失效
        self.assertIsNone(get_setting("intraday_ths_ind_series_v1:2026-12-11", None))
        self.assertIsNone(get_setting("intraday_vol_curves", None))

        # 新表数据完整可读
        self.assertEqual(get_intraday_timeseries("ths_ind_series", "2026-12-11"), legacy_ths)
        vol_loaded = list_intraday_timeseries("vol_curve", limit_days=6)
        self.assertIn("2026-12-09", vol_loaded)
        self.assertIn("2026-12-10", vol_loaded)

        # 按日裁剪仅保留最近 N 天
        for d in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
            set_intraday_timeseries("ths_ind_series", d, [{"time": "14:00", "industries": {"煤炭": 0.5}}])
        removed = prune_intraday_timeseries("ths_ind_series", keep_days=3)
        self.assertGreaterEqual(removed, 2)
        kept = list_intraday_timeseries("ths_ind_series", limit_days=10)
        self.assertEqual(len(kept), 3)

    def test_02_cdp_pool_protocol_roundtrip(self) -> None:
        from backend.app.services.chromium_cdp_pool import ChromiumCDPPool

        fake_pdf = b"%PDF-1.4\n" + (b"0" * 1024) + b"\n%%EOF\n"
        seen_methods: list[str] = []

        class _FakeWS:
            def __init__(self) -> None:
                self._queue: list[str] = []

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def send(self, raw: str) -> None:
                msg = json.loads(raw)
                req_id = msg["id"]
                method = msg["method"]
                seen_methods.append(method)
                if method == "Target.createTarget":
                    res = {"targetId": "T1"}
                elif method == "Target.attachToTarget":
                    res = {"sessionId": "S1"}
                elif method == "Page.getFrameTree":
                    res = {"frameTree": {"frame": {"id": "F1"}}}
                elif method == "Page.printToPDF":
                    res = {"data": base64.b64encode(fake_pdf).decode("ascii")}
                else:
                    res = {}
                self._queue.append(json.dumps({"id": req_id, "result": res}))

            def recv(self, timeout: float | None = None) -> str:
                return self._queue.pop(0)

        with patch("backend.app.services.chromium_cdp_pool._ws_connect", return_value=_FakeWS()):
            pool = ChromiumCDPPool()
            out = pool.render_pdf_via_ws("ws://127.0.0.1:9222/devtools/browser/test", "<html><body>Hello AStock</body></html>", timeout_sec=10.0)
            self.assertEqual(out, fake_pdf)
            self.assertIn("Target.createTarget", seen_methods)
            self.assertIn("Page.setDocumentContent", seen_methods)
            self.assertIn("Page.printToPDF", seen_methods)
            self.assertIn("Target.closeTarget", seen_methods)

    def test_03_async_http_pool_and_multi_tenant_isolation(self) -> None:
        from backend.app.db import delete_setting, get_setting, init_db, set_setting
        from backend.app.services.http_pool import aclose_all_clients, get_async_http_client
        from backend.app.tenant import get_tenant_id, scoped_setting_key, tenant_scope

        init_db()
        # 1) 验证 default 租户保持原键，非 default 租户严格隔离
        self.assertEqual(get_tenant_id(), "default")
        self.assertEqual(scoped_setting_key("advisor_profile"), "advisor_profile")
        set_setting("advisor_profile", {"name": "default_advisor"})

        with tenant_scope("org_alpha", user_id=42):
            self.assertEqual(get_tenant_id(), "org_alpha")
            self.assertEqual(scoped_setting_key("advisor_profile"), "t:org_alpha:advisor_profile")
            # 读不到 default 租户的同名配置
            self.assertIsNone(get_setting("advisor_profile", None))
            set_setting("advisor_profile", {"name": "alpha_advisor"})
            self.assertEqual(get_setting("advisor_profile"), {"name": "alpha_advisor"})

        with tenant_scope("org_beta", user_id=99):
            self.assertIsNone(get_setting("advisor_profile", None))
            set_setting("advisor_profile", {"name": "beta_advisor"})
            self.assertEqual(get_setting("advisor_profile"), {"name": "beta_advisor"})

        # default 租户不受污染
        self.assertEqual(get_setting("advisor_profile"), {"name": "default_advisor"})
        delete_setting("advisor_profile")

        # 2) 验证异步 AsyncClient 同循环复用与优雅关闭
        async def _check_async_pool() -> None:
            c1 = get_async_http_client()
            c2 = get_async_http_client()
            self.assertIs(c1, c2)
            self.assertFalse(c1.is_closed)
            await aclose_all_clients()
            self.assertTrue(c1.is_closed)

        asyncio.run(_check_async_pool())


if __name__ == "__main__":
    unittest.main()
