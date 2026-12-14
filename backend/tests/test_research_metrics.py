import unittest
from unittest.mock import patch

import httpx
import pandas as pd

from app.services import research_metrics as metrics
from app.services.stock_deep_fundamentals import _parse_three_statements


class EvidenceTests(unittest.TestCase):
    def test_absent_and_zero(self):
        bs = {"报告期": "2025-12-31", "货币资金": "3亿"}
        cf = {"报告期": "2025-12-31", "经营活动产生的现金流量净额": "1亿"}

        def parse():
            return _parse_three_statements(pd.DataFrame([bs]), pd.DataFrame(), pd.DataFrame([cf]))

        x = parse()
        self.assertIsNone(x["fcf"]["fcf_yi"])
        self.assertIsNone(x["net_cash"]["net_cash_yi"])
        cf["购建固定资产、无形资产和其他长期资产支付的现金"] = 0
        bs.update(dict.fromkeys(["短期借款","一年内到期的非流动负债","长期借款","应付债券"], 0))
        x = parse()
        self.assertEqual(x["fcf"]["fcf_yi"], 1)
        self.assertEqual(x["net_cash"]["net_cash_yi"], 3)

    def test_counters(self):
        def respond(request):
            if request.url.path == "/fail":
                raise httpx.ReadTimeout("test")
            return httpx.Response(200, stream=httpx.ByteStream(b"abc"))
        with patch.object(metrics, "_days", {}), patch.object(metrics, "ENABLED", True):
            with metrics.MeteredClient(transport=httpx.MockTransport(respond)) as client:
                self.assertEqual(client.get("https://example.invalid/private").content, b"abc")
                with self.assertRaises(httpx.ReadTimeout):
                    client.get("https://example.invalid/fail")
            metrics.timed(lambda g: {"cached": True})()
            list(metrics.timed_stream(lambda g: iter(['event: result\ndata: {"cached": false}']))())
            day = next(iter(metrics.snapshot()["days"].values()))
            self.assertEqual(day["http"], dict(sends=2, failed=1, peak=1, redirects=0,
                                                incomplete=1, downloaded_bytes=3))
            self.assertEqual(set(day["reports"]), {"weekly/sync/cached", "weekly/stream/generated"})
            self.assertNotIn("private", str(day))


if __name__ == "__main__":
    unittest.main()
