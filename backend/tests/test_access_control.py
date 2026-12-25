"""云端对客看盘端 / 主理人端 双轨访问控制测试。"""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.access_control import is_client_api_allowed
from app.db import init_db
from app.main import app


class AccessControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
    def test_client_api_allowlist_and_blocklist(self):
        # 客户看盘与只读研究应放行
        self.assertTrue(is_client_api_allowed("GET", "/api/health"))
        self.assertTrue(is_client_api_allowed("GET", "/api/intraday/cockpit"))
        self.assertTrue(is_client_api_allowed("GET", "/api/review"))
        self.assertTrue(is_client_api_allowed("GET", "/api/morning-brief"))
        self.assertTrue(is_client_api_allowed("GET", "/api/ipo-radar"))
        self.assertTrue(is_client_api_allowed("POST", "/api/ipo-radar/bse-calculator"))
        self.assertTrue(is_client_api_allowed("POST", "/api/stock-research/analyze"))
        self.assertTrue(is_client_api_allowed("POST", "/api/sector-lens/compare"))
        self.assertTrue(is_client_api_allowed("GET", "/api/sim-portfolio"))

        # 系统设置、客户档案、AI 写作与改稿、模拟盘下单等必须拦截
        self.assertFalse(is_client_api_allowed("GET", "/api/settings/llm"))
        self.assertFalse(is_client_api_allowed("PUT", "/api/settings/llm"))
        self.assertFalse(is_client_api_allowed("GET", "/api/system/status"))
        self.assertFalse(is_client_api_allowed("GET", "/api/stock-research/watchlists"))
        self.assertFalse(is_client_api_allowed("POST", "/api/stock-research/ai-digest"))
        self.assertFalse(is_client_api_allowed("POST", "/api/dakang/edit"))
        self.assertFalse(is_client_api_allowed("POST", "/api/dakang/confirm"))
        self.assertFalse(is_client_api_allowed("POST", "/api/sim-portfolio/trade"))
        self.assertFalse(is_client_api_allowed("POST", "/api/ipo-radar/send-push"))
        self.assertFalse(is_client_api_allowed("DELETE", "/api/stock-research/watchlists/abc"))

    def test_cloud_mode_blocks_client_and_unlocks_advisor_via_cookie(self):
        with patch.dict(
            os.environ,
            {"ASTOCK_DEPLOY_MODE": "cloud", "ASTOCK_ADVISOR_TOKEN": "secret-k-2026"},
            clear=False,
        ):
            client = TestClient(app)
            # 未登录访客为 client 角色
            r_me = client.get("/api/access/me")
            self.assertEqual(r_me.status_code, 200)
            self.assertEqual(r_me.json()["deploy_mode"], "cloud")
            self.assertEqual(r_me.json()["role"], "client")

            # 敏感接口返回 403
            self.assertEqual(client.get("/api/settings/llm").status_code, 403)
            self.assertEqual(client.get("/api/stock-research/watchlists").status_code, 403)
            self.assertEqual(client.post("/api/dakang/confirm", json={}).status_code, 403)

            # 错误口令返回 401
            r_bad = client.post("/api/access/advisor-login", json={"token": "wrong"})
            self.assertEqual(r_bad.status_code, 401)

            # 正确口令登录并写入 HttpOnly Cookie
            r_ok = client.post("/api/access/advisor-login", json={"token": "secret-k-2026"})
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.json()["role"], "advisor")

            # 登录后可正常访问主理人接口
            r_me2 = client.get("/api/access/me")
            self.assertEqual(r_me2.json()["role"], "advisor")
            r_llm = client.get("/api/settings/llm")
            self.assertEqual(r_llm.status_code, 200)

            # 退出登录恢复为 client 角色
            r_out = client.post("/api/access/advisor-logout")
            self.assertEqual(r_out.status_code, 200)
            self.assertEqual(r_out.json()["role"], "client")
            self.assertEqual(client.get("/api/settings/llm").status_code, 403)

            # 客户看盘大厅批量行情接口对 client 角色正常放行
            r_q = client.get("/api/client/quotes?codes=invalid")
            self.assertEqual(r_q.status_code, 200)
            self.assertEqual(r_q.json()["items"], [])


if __name__ == "__main__":
    unittest.main()
