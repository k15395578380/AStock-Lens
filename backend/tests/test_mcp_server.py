from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import mcp_server  # noqa: E402


class McpServerTests(unittest.TestCase):
    def test_initialize_and_ping(self) -> None:
        resp = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIsNotNone(resp)
        assert resp is not None
        self.assertEqual(resp["id"], 1)
        self.assertEqual(resp["result"]["serverInfo"]["name"], "astock-lens-mcp")
        self.assertIn("tools", resp["result"]["capabilities"])
        self.assertIn("prompts", resp["result"]["capabilities"])

        ping = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_tools_list_all_read_only(self) -> None:
        resp = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        assert resp is not None
        tools = resp["result"]["tools"]
        self.assertGreaterEqual(len(tools), 8)
        for t in tools:
            self.assertTrue(t["annotations"]["readOnlyHint"], f"{t['name']} must be readOnlyHint=True")

    def test_prompts_list_and_get(self) -> None:
        plist = mcp_server.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 4, "method": "prompts/list"})
        assert plist is not None
        names = [p["name"] for p in plist["result"]["prompts"]]
        self.assertIn("pre-market-plan", names)
        self.assertIn("post-market-review", names)
        self.assertIn("theme-deep-dive", names)

        pget = mcp_server.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "prompts/get",
                "params": {"name": "theme-deep-dive", "arguments": {"theme": "半导体"}},
            }
        )
        assert pget is not None
        text = pget["result"]["messages"][0]["content"]["text"]
        self.assertIn("半导体", text)

    def test_tools_call_screener(self) -> None:
        sample = pd.DataFrame(
            [
                {
                    "code": "600036",
                    "name": "招商银行",
                    "price": 38.5,
                    "pct": 4.5,
                    "pre_close": 36.84,
                    "high": 38.8,
                    "low": 37.0,
                    "amount": 15.0e8,
                    "turnover": 2.1,
                    "vol_ratio": 1.5,
                    "mkt_cap": 9500e8,
                    "pe": 6.5,
                }
            ]
        )
        with patch("app.services.client_screener_service._load_universe_snapshot", return_value=(sample, "live")):
            resp = mcp_server.handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {"name": "screen_a_share_realtime_stocks", "arguments": {"preset": "main_up"}},
                }
            )
        assert resp is not None
        self.assertFalse(resp["result"]["isError"])
        payload = json.loads(resp["result"]["content"][0]["text"])
        self.assertTrue(payload["ok"])
        self.assertEqual([x["code"] for x in payload["items"]], ["600036"])


if __name__ == "__main__":
    unittest.main()
