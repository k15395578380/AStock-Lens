"""AStock Lens 100x 第一性原理升级回归测试集。

覆盖：
1. Phase 1: 有界 SQLite WAL 读连接池（cache.py & market_store.py），高并发下 FD 不泄漏；
2. Phase 1: 全市场日线批量沉淀 save_daily_bars_from_spot_all 与 fundamental_ledger 批量零外网读取；
3. Phase 2: K 线本地优先零延迟命中（local_hit=True）+ 安全垫/龙虎榜/解禁叠加层；
4. Phase 2: 连板晋级率（1进2/2进3/3进4+）+ 大面率 + 四路聪明钱共振聚合；
5. Phase 2: ROIC 估算 + 好坏轴×价值轴双轴评分 + 客观安全垫观察带；
6. Phase 2: 3 个新增 FastAPI 路由（enrichment / apply-alert / smart-money）端到端测试。
"""
from __future__ import annotations

import concurrent.futures
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient


class Test100xUpgrade(unittest.TestCase):
    def test_01_bounded_read_pools_under_concurrency(self):
        from app.market_store import market_store
        from app.services import cache

        cache.set("pool_test_key", {"v": 42}, ttl=60)

        def _hit_cache(_i: int):
            val = cache.get("pool_test_key")
            return val and val.get("v") == 42

        def _hit_store(_i: int):
            df = market_store.get_daily_bars("000001", start="2025-01-01")
            return isinstance(df, pd.DataFrame)

        with concurrent.futures.ThreadPoolExecutor(max_workers=24) as ex:
            res_c = list(ex.map(_hit_cache, range(48)))
            res_s = list(ex.map(_hit_store, range(48)))

        self.assertTrue(all(res_c))
        self.assertTrue(all(res_s))
        self.assertLessEqual(cache._read_pool.qsize(), cache._read_pool.maxsize)
        self.assertLessEqual(market_store._read_pool.qsize(), market_store._read_pool.maxsize)

    def test_02_spot_all_daily_bars_and_ledger_batch(self):
        from app.market_store import market_store

        spot_df = pd.DataFrame([
            {"code": "600519", "open": 1500.0, "high": 1525.0, "low": 1495.0, "price": 1520.0, "volume": 28000, "amount": 4.2e9, "pct": 1.33},
            {"code": "300750", "open": 250.0, "high": 258.0, "low": 248.0, "price": 255.0, "volume": 120000, "amount": 3.0e9, "pct": 2.0},
            {"code": "bad", "open": 0, "high": 0, "low": 0, "price": 0, "volume": 0, "amount": 0, "pct": 0},
        ])
        written = market_store.save_daily_bars_from_spot_all(spot_df, "2026-12-23")
        self.assertEqual(written, 2)

        bars = market_store.get_daily_bars("600519", start="2026-12-01")
        self.assertFalse(bars.empty)
        self.assertEqual(str(bars.iloc[-1]["date"]), "2026-12-23")
        self.assertAlmostEqual(float(bars.iloc[-1]["close"]), 1520.0, places=2)

        market_store.upsert_fundamental_ledger("A:600519", "dual_axis_v1", "2026-09-30", {"dual_axis_score": {"quality_score": 88}})
        market_store.upsert_fundamental_ledger("A:300750", "dual_axis_v1", "2026-09-30", {"dual_axis_score": {"quality_score": 82}})
        batch = market_store.get_fundamental_ledger_batch(["A:600519", "A:300750", "A:000001"], "dual_axis_v1")
        self.assertEqual(batch["A:600519"]["dual_axis_score"]["quality_score"], 88)
        self.assertEqual(batch["A:300750"]["dual_axis_score"]["quality_score"], 82)
        self.assertNotIn("A:000001", batch)

    def test_03_local_first_kline_and_overlays(self):
        from app.market_store import market_store
        from app.services import cache
        from app.services.client_kline_service import get_client_kline

        base_dt = datetime(2026, 9, 1)
        rows = []
        for i in range(75):
            dt = (base_dt + timedelta(days=i)).strftime("%Y-%m-%d")
            px = 100.0 + i * 0.5
            rows.append({
                "date": dt,
                "open": px - 0.5,
                "high": px + 1.0,
                "low": px - 1.2,
                "close": px,
                "volume": 100000 + i * 500,
                "amount": px * (100000 + i * 500),
                "pct": 0.5,
            })
        last_dt = rows[-1]["date"]
        market_store.save_daily_bars("600036", pd.DataFrame(rows))
        market_store.upsert_fundamental_ledger(
            "A:600036",
            "deep_f10_v2",
            "2026-09-30",
            {
                "suggested_alerts": {"available": True, "alert_low": 118.5, "alert_high": 148.0},
                "unlocks": {"has_upcoming_6m": True, "next_date": last_dt, "next_ratio_pct": 2.4},
            },
        )
        cache.invalidate("client:kline_v3:sh600036")

        with patch(
            "app.services.client_kline_service.market_phase_label",
            return_value={"is_market_open": False, "benchmark_date": last_dt},
        ):
            res = get_client_kline("600036", is_index=False, days=60, period="day")

        self.assertTrue(res["ok"])
        self.assertTrue(res["local_hit"])
        self.assertEqual(len(res["bars"]), 60)
        kinds = {pl.get("kind") for pl in (res["overlays"].get("price_lines") or [])}
        self.assertIn("support", kinds)
        self.assertIn("resistance", kinds)
        self.assertIn("valuation_floor", kinds)
        ev_kinds = {ev.get("kind") for ev in (res["overlays"].get("event_markers") or [])}
        self.assertIn("unlock", ev_kinds)

    def test_04_sentiment_promotion_rates_and_smart_money(self):
        from app.market_store import market_store
        from app.services.tape_radar_service import _compute_sentiment_cycle, build_smart_money_resonance

        zt_df = pd.DataFrame([
            {"代码": "000001", "名称": "首板甲", "连板数": 1, "所属行业": "银行", "涨跌幅": 10.0, "最新价": 11.0, "成交额": 5e8},
            {"代码": "000002", "名称": "二板甲", "连板数": 2, "所属行业": "电子", "涨跌幅": 10.0, "最新价": 22.0, "成交额": 8e8},
            {"代码": "000003", "名称": "三板甲", "连板数": 3, "所属行业": "通信", "涨跌幅": 10.0, "最新价": 33.0, "成交额": 9e8},
            {"代码": "000004", "名称": "四板龙", "连板数": 4, "所属行业": "通信", "涨跌幅": 10.0, "最新价": 44.0, "成交额": 12e8},
        ])
        dt_df = pd.DataFrame([{"代码": "000099", "名称": "跌停甲"}])
        zb_df = pd.DataFrame([{"代码": "000098", "名称": "炸板甲"}])
        prev_zt_df = pd.DataFrame([
            {"代码": "000002", "涨跌幅": 10.0, "昨日连板数": 1},
            {"代码": "000005", "涨跌幅": -6.5, "昨日连板数": 1},
            {"代码": "000003", "涨跌幅": 10.0, "昨日连板数": 2},
            {"代码": "000006", "涨跌幅": -5.5, "昨日连板数": 2},
            {"代码": "000004", "涨跌幅": 10.0, "昨日连板数": 3},
        ])
        sent = _compute_sentiment_cycle(zt_df, dt_df, zb_df, prev_zt_df)
        self.assertEqual(sent["promotion_rates"]["1_to_2_pct"], 50.0)
        self.assertEqual(sent["promotion_rates"]["2_to_3_pct"], 50.0)
        self.assertEqual(sent["promotion_rates"]["3_to_4p_pct"], 100.0)
        self.assertEqual(sent["promotion_rates"]["overall_pct"], 60.0)
        self.assertEqual(sent["big_noodle_rate_pct"], 40.0)

        market_store.upsert_market_daily_fact(
            {
                "date": "2026-12-23",
                "hs300_pe": 12.5,
                "cn10y_yield": 1.8,
                "erp_pct": 6.2,
                "margin_balance_yi": 18500.0,
                "total_turnover_yi": 16800.0,
            }
        )
        sm = build_smart_money_resonance("2026-12-23")
        self.assertTrue(sm["ok"])
        self.assertAlmostEqual(float(sm["macro_erp"]["erp_pct"]), 6.2, places=2)
        self.assertEqual(sm["resonance_label"], "多路共振偏暖")

    def test_05_roic_and_dual_axis_scoring(self):
        from app.services.stock_deep_fundamentals import _compute_dual_axis_and_alerts, _parse_three_statements

        bs_df = pd.DataFrame([{
            "报告期": "2025-12-31",
            "货币资金": "200亿",
            "短期借款": "20亿",
            "一年内到期的非流动负债": "10亿",
            "长期借款": "30亿",
            "应付债券": "0",
            "所有者权益合计": "500亿",
            "合同负债": "80亿",
        }, {
            "报告期": "2024-12-31",
            "货币资金": "180亿",
            "所有者权益合计": "450亿",
            "合同负债": "60亿",
        }])
        is_df = pd.DataFrame([{
            "报告期": "2025-12-31",
            "营业总收入": "400亿",
            "营业利润": "100亿",
            "归属于母公司所有者的净利润": "85亿",
            "研发费用": "24亿",
        }])
        cf_df = pd.DataFrame([{
            "报告期": "2025-12-31",
            "经营活动产生的现金流量净额": "95亿",
            "购建固定资产、无形资产和其他长期资产支付的现金": "20亿",
        }])
        three = _parse_three_statements(bs_df, is_df, cf_df, is_financial=False)
        self.assertIsNotNone(three["roic_est"])
        # NOPAT = 100 * 0.85 = 85; InvestedCap = 500 + 60 - 200 = 360 -> ROIC ~ 23.61%
        self.assertAlmostEqual(three["roic_est"]["roic_pct"], 23.61, places=1)

        three["fcf"]["fcf_yield_pct"] = 6.25
        three["net_cash"]["to_mkt_cap_pct"] = 11.7
        dual, alerts = _compute_dual_axis_and_alerts(
            name="测试龙头",
            val_anchors={"price": 100.0, "percentile": 22.0, "history_valid": True, "pe_ttm": 15.0, "p25": 13.5, "p75": 18.0},
            trends={"quality_grade": "A"},
            three_stmt=three,
            unlocks={"has_upcoming_6m": False},
            consensus_forecast={"available": True, "peg": 0.85},
            div_yield_pct=4.5,
            mkt_cap_yi=1200.0,
        )
        self.assertEqual(dual["quadrant_tag"], "好公司 · 好价格")
        self.assertGreaterEqual(dual["quality_score"], 75)
        self.assertGreaterEqual(dual["value_score"], 75)
        self.assertTrue(alerts["available"])
        self.assertLess(alerts["alert_low"], 100.0)
        self.assertGreater(alerts["alert_high"], 100.0)

    def test_06_new_client_api_endpoints(self):
        from app.main import app
        from app.market_store import market_store

        market_store.upsert_fundamental_ledger(
            "A:600519",
            "dual_axis_v1",
            "2026-09-30",
            {
                "dual_axis_score": {"quality_score": 90, "value_score": 72, "quadrant_tag": "好公司 · 好价格"},
                "suggested_alerts": {"available": True, "alert_low": 1380.0, "alert_high": 1720.0},
                "red_flag_score": 95,
                "has_upcoming_6m_unlock": False,
                "next_unlock_date": "",
            },
        )
        client = TestClient(app)

        r1 = client.get("/api/client/watchlist/enrichment?codes=600519,000001")
        self.assertEqual(r1.status_code, 200)
        body1 = r1.json()
        self.assertTrue(body1["ok"])
        self.assertEqual(body1["items"]["600519"]["dual_axis_score"]["quadrant_tag"], "好公司 · 好价格")

        r2 = client.post(
            "/api/client/watchlist/apply-alert",
            json={"code": "600519", "name": "贵州茅台", "alert_low": 1380.0, "alert_high": 1720.0},
        )
        self.assertEqual(r2.status_code, 200)
        body2 = r2.json()
        self.assertTrue(body2["ok"])
        hit = next((x for x in body2["items"] if x["code"] == "600519"), None)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["alertLow"], 1380.0)
        self.assertEqual(hit["alertHigh"], 1720.0)

        r3 = client.get("/api/client/smart-money")
        self.assertEqual(r3.status_code, 200)
        body3 = r3.json()
        self.assertTrue(body3["ok"])
        self.assertIn("resonance_label", body3)


if __name__ == "__main__":
    unittest.main()
