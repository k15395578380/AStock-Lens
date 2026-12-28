import unittest
from unittest.mock import patch

import pandas as pd

from app.datasource import tencent_fallback as tf


class TencentFallbackTests(unittest.TestCase):
    def test_symbol_prefix(self):
        self.assertEqual(tf.to_tencent_symbol("600519"), "sh600519")
        self.assertEqual(tf.to_tencent_symbol("510300"), "sh510300")
        self.assertEqual(tf.to_tencent_symbol("000001"), "sz000001")
        self.assertEqual(tf.to_tencent_symbol("300750"), "sz300750")
        self.assertEqual(tf.to_tencent_symbol("920001"), "bj920001")
        self.assertEqual(tf.to_tencent_symbol("830799"), "bj830799")
        self.assertEqual(tf.to_tencent_symbol("sz000858"), "sz000858")
        self.assertEqual(tf.to_tencent_symbol("invalid"), "")

    def test_parse_quote_text(self):
        fields = [""] * 52
        fields[1] = "贵州茅台"
        fields[2] = "600519"
        fields[3] = "1500.50"
        fields[4] = "1490.00"
        fields[5] = "1495.00"
        fields[6] = "25000"
        fields[31] = "10.50"
        fields[32] = "0.70"
        fields[33] = "1510.00"
        fields[34] = "1490.00"
        fields[37] = "375000"  # 万元 -> 37.5 亿
        fields[38] = "0.20"
        fields[39] = "22.5"
        fields[43] = "1.34"
        fields[44] = "18800.0"
        fields[45] = "18800.0"
        fields[46] = "8.1"
        fields[47] = "1639.00"
        fields[48] = "1341.00"
        fields[49] = "1.15"
        raw = f'v_sh600519="{"~".join(fields)}";\n'
        rows = tf.parse_tencent_quote_text(raw)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["code"], "600519")
        self.assertEqual(row["price"], 1500.50)
        self.assertAlmostEqual(row["amount_yi"], 37.5)
        self.assertEqual(row["pe_ttm"], 22.5)
        self.assertEqual(row["pb"], 8.1)
        self.assertFalse(row["suspended"])

    def test_parse_kline_payload(self):
        payload = {
            "data": {
                "sh600519": {
                    "qfqday": [
                        ["2026-12-24", "1480.0", "1490.0", "1495.0", "1475.0", "20000"],
                        ["2026-12-25", "1495.0", "1500.5", "1510.0", "1490.0", "25000"],
                    ]
                }
            }
        }
        rows = tf.parse_tencent_kline_payload(payload, "sh600519", period="day", adjust="qfq")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["close"], 1500.5)

    def test_spot_all_batches_and_dedupes(self):
        def fake_batch(chunk, timeout=8.0):
            return pd.DataFrame(
                [{"code": s[2:], "name": f"N{s}", "price": 10.0} for s in chunk]
            )

        with patch.object(tf, "fetch_tencent_batch_quotes", side_effect=fake_batch):
            df = tf.fetch_tencent_spot_all(["600519", "000001", "600519", "920001"], batch_size=2, max_workers=2)
        self.assertEqual(len(df), 3)
        self.assertEqual(set(df["code"]), {"600519", "000001", "920001"})

    def test_daily_bars_falls_back_to_direct_tencent_klines(self):
        from app.datasource import akshare_source as aks

        fake_klines = pd.DataFrame(
            [
                {"date": "2026-12-24", "open": 1480.0, "high": 1495.0, "low": 1475.0, "close": 1490.0, "volume": 20000.0},
                {"date": "2026-12-25", "open": 1495.0, "high": 1510.0, "low": 1490.0, "close": 1500.0, "volume": 25000.0},
            ]
        )

        def fake_call(name, fn, push2=False, retries=1):
            if name in ("个股日线(东财)", "个股日线(腾讯)"):
                raise aks.SourceUnavailable(f"{name} mock fail")
            return fn()

        with patch.object(aks, "_call", side_effect=fake_call), patch.object(
            tf, "fetch_tencent_klines", return_value=fake_klines
        ) as mock_fetch:
            df = aks.AkShareSource().daily_bars("600519", "2026-12-24", "2026-12-25", adjust="qfq")

        mock_fetch.assert_called_once_with("600519", period="day", adjust="qfq", count=640)
        self.assertEqual(
            list(df.columns),
            ["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"],
        )
        self.assertEqual(len(df), 2)
        self.assertEqual(df.iloc[-1]["volume"], 2500000.0)
        self.assertAlmostEqual(df.iloc[-1]["pct"], (1500.0 - 1490.0) / 1490.0 * 100.0, places=4)
        self.assertEqual(df.attrs.get("fallback"), "tencent_direct")
