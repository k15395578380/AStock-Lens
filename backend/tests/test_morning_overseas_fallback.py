from __future__ import annotations

import unittest
from unittest.mock import patch

from app.services import cache
from app.services.morning_brief_service import (
    OVERSEAS_TENCENT_TARGETS,
    _fetch_overseas_intraday,
    _synthesize_curve_from_quote,
)


class MorningOverseasFallbackTests(unittest.TestCase):
    def setUp(self) -> None:
        cache.set("morning:overseas_intraday:tx_v2", None, -1)
        cache.set("morning:overseas_quotes:tx_v1", None, -1)

    def test_missing_minute_items_fallback_to_tx_batch_quotes(self) -> None:
        fake_batch = {
            it["code"]: {
                "name": it["name"],
                "code": it["code"],
                "last": 10000.0 + idx * 100,
                "prev_close": 10000.0,
                "high": 10200.0,
                "low": 9900.0,
                "pct": round(idx * 0.5, 2),
            }
            for idx, it in enumerate(OVERSEAS_TENCENT_TARGETS)
        }
        with patch("app.services.morning_brief_service._fetch_tx_overseas_minute", return_value=None):
            with patch("app.services.morning_brief_service._load_saved_overseas_curve", return_value=None):
                with patch("app.services.morning_brief_service._fetch_tx_overseas_quotes_batch", return_value=fake_batch):
                    res = _fetch_overseas_intraday()
        self.assertEqual(len(res), len(OVERSEAS_TENCENT_TARGETS))
        self.assertEqual([x["code"] for x in res], [it["code"] for it in OVERSEAS_TENCENT_TARGETS])
        for row in res:
            self.assertGreaterEqual(len(row["points"]), 2)

    def test_synthesize_curve_from_quote_computes_pct(self) -> None:
        item = {"name": "标普500", "code": "us.INX"}
        out = _synthesize_curve_from_quote(item, {"last": 6060.0, "prev_close": 6000.0, "pct": None})
        self.assertEqual(out["pct"], 1.0)
        self.assertEqual(len(out["points"]), 2)


if __name__ == "__main__":
    unittest.main()
