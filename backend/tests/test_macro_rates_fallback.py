import unittest
from unittest.mock import patch

import pandas as pd

from app.datasource import macro_rates_fallback as mrf


class MacroRatesFallbackTests(unittest.TestCase):
    def test_parse_cfets_lpr(self):
        payload = {
            "records": [
                {"showDateCN": "2026-12-21", "1Y": "3.00", "5Y": "3.50"},
                {"showDateCN": "2026-11-20", "1Y": "3.10", "5Y": "3.60"},
            ]
        }
        df = mrf.parse_cfets_lpr_payload(payload)
        self.assertEqual(list(df.columns), ["date", "lpr_1y", "lpr_5y"])
        self.assertEqual(df.iloc[0]["date"], "2026-11-20")
        self.assertEqual(df.iloc[-1]["lpr_1y"], 3.0)
        self.assertEqual(df.iloc[-1]["lpr_5y"], 3.5)

    def test_parse_em_lpr(self):
        payload = {
            "result": {
                "data": [
                    {"TRADE_DATE": "2026-12-21 00:00:00", "LPR1Y": 3.0, "LPR5Y": 3.5},
                ]
            }
        }
        df = mrf.parse_em_lpr_payload(payload)
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]["date"], "2026-12-21")
        self.assertEqual(df.iloc[0]["lpr_5y"], 3.5)

    def test_parse_em_bond_yields(self):
        payload = {
            "result": {
                "data": [
                    {
                        "SOLAR_DATE": "2026-12-28 00:00:00",
                        "EMM00588704": 1.117,
                        "EMM00166466": 1.5456,
                        "EMM00166469": 1.9337,
                        "EMG00001310": None,
                    },
                    {
                        "SOLAR_DATE": "2026-12-25 00:00:00",
                        "EMM00588704": 1.12,
                        "EMM00166466": 1.55,
                        "EMM00166469": 1.94,
                        "EMG00001310": 4.21,
                    },
                ]
            }
        }
        df = mrf.parse_em_bond_yields_payload(payload)
        self.assertEqual(list(df.columns), ["date", "cn_2y", "cn_10y", "cn_30y", "us_10y"])
        self.assertEqual(df.iloc[0]["date"], "2026-12-25")
        self.assertEqual(df.iloc[0]["us_10y"], 4.21)
        self.assertEqual(df.iloc[-1]["cn_10y"], 1.5456)

    def test_parse_em_money_supply(self):
        payload = {
            "result": {
                "data": [
                    {"TIME": "2026年11月份", "CURRENCY_SAME": 4.2, "BASIC_CURRENCY_SAME": 7.1},
                    {"TIME": "2026年10月份", "CURRENCY_SAME": 3.8, "BASIC_CURRENCY_SAME": 7.0},
                ]
            }
        }
        df = mrf.parse_em_money_supply_payload(payload)
        self.assertEqual(list(df.columns), ["month", "m1_yoy", "m2_yoy", "scissors"])
        self.assertEqual(df.iloc[0]["month"], "2026年10月份")
        self.assertAlmostEqual(df.iloc[-1]["scissors"], -2.9, places=4)

    def test_parse_em_pmi(self):
        payload = {
            "result": {
                "data": [
                    {"TIME": "2026年11月份", "MAKE_INDEX": 49.4, "NMAKE_INDEX": 49.7},
                ]
            }
        }
        df = mrf.parse_em_pmi_payload(payload)
        self.assertEqual(list(df.columns), ["month", "mfg_pmi", "non_mfg_pmi"])
        self.assertEqual(df.iloc[0]["mfg_pmi"], 49.4)
        self.assertEqual(df.iloc[0]["non_mfg_pmi"], 49.7)

    def test_akshare_source_macro_fallbacks(self):
        from app.datasource import akshare_source as aks

        src = aks.AkShareSource()

        def fake_call(name, fn, push2=False, retries=1):
            if "(直连备用)" not in name:
                raise aks.SourceUnavailable(f"{name} mock fail")
            return fn()

        fake_bonds = pd.DataFrame([
            {"date": "2025-12-31", "cn_2y": 1.1, "cn_10y": 1.5, "cn_30y": 1.9, "us_10y": 4.2},
            {"date": "2026-12-28", "cn_2y": 1.117, "cn_10y": 1.5456, "cn_30y": 1.9337, "us_10y": None},
        ])
        fake_lpr = pd.DataFrame([{"date": "2026-12-21", "lpr_1y": 3.0, "lpr_5y": 3.5}])
        fake_ms = pd.DataFrame([{"month": "2026年11月份", "m1_yoy": 4.2, "m2_yoy": 7.1, "scissors": -2.9}])
        fake_pmi = pd.DataFrame([{"month": "2026年11月份", "mfg_pmi": 49.4, "non_mfg_pmi": 49.7}])

        with patch.object(aks, "_call", side_effect=fake_call), \
             patch.object(mrf, "fetch_bond_yields", return_value=fake_bonds), \
             patch.object(mrf, "fetch_lpr_history", return_value=fake_lpr), \
             patch.object(mrf, "fetch_money_supply", return_value=fake_ms), \
             patch.object(mrf, "fetch_pmi", return_value=fake_pmi):
            bonds = src.macro_bond_yields(start_date="20260101")
            lpr = src.macro_lpr()
            ms = src.macro_money_supply()
            pmi = src.macro_pmi()

        self.assertEqual(len(bonds), 1)
        self.assertEqual(bonds.iloc[0]["date"], "2026-12-28")
        self.assertEqual(bonds.attrs.get("fallback"), "macro_rates_fallback")
        self.assertEqual(lpr.iloc[0]["lpr_1y"], 3.0)
        self.assertEqual(lpr.attrs.get("fallback"), "macro_rates_fallback")
        self.assertAlmostEqual(ms.iloc[0]["scissors"], -2.9, places=4)
        self.assertEqual(ms.attrs.get("fallback"), "macro_rates_fallback")
        self.assertEqual(pmi.iloc[0]["mfg_pmi"], 49.4)
        self.assertEqual(pmi.attrs.get("fallback"), "macro_rates_fallback")
