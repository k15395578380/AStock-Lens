"""三大支柱单元测试：
1. 看盘情绪周期与盘口异动生态（tape_radar_service）
2. 四大投资研究大师白盒体检矩阵（master_frameworks_service）
3. 对客人话三句话与近 5 日观点连续性闭环（client_continuity_service）
4. 云端 client 角色只读访问校验（/api/client/tape-radar & /api/client/continuity-brief）
"""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from app.main import app
from app.services.client_continuity_service import get_client_continuity_brief
from app.services.master_frameworks_service import evaluate_master_frameworks
from app.services.tape_radar_service import _compute_sentiment_cycle, get_tape_sentiment_radar


class TestThreePillars(unittest.TestCase):
    def test_sentiment_cycle_bullish_and_ladder(self) -> None:
        zt_df = pd.DataFrame([
            {"代码": "000001", "名称": "领涨龙头", "连板数": 5, "所属行业": "半导体", "涨跌幅": 10.0, "最新价": 25.0, "成交额": 1.2e9},
            {"代码": "000002", "名称": "三板先锋", "连板数": 3, "所属行业": "算力", "涨跌幅": 10.0, "最新价": 18.0, "成交额": 8e8},
            {"代码": "000003", "名称": "二板跟风", "连板数": 2, "所属行业": "机器人", "涨跌幅": 10.0, "最新价": 12.0, "成交额": 5e8},
            {"代码": "000004", "名称": "首板补涨", "连板数": 1, "所属行业": "消费电子", "涨跌幅": 10.0, "最新价": 9.5, "成交额": 3e8},
        ])
        dt_df = pd.DataFrame()
        zb_df = pd.DataFrame([{"代码": "000005", "名称": "炸板股"}])
        prev_zt_df = pd.DataFrame([{"涨跌幅": 3.5}, {"涨跌幅": 2.1}, {"涨跌幅": -0.5}])

        sent = _compute_sentiment_cycle(zt_df, dt_df, zb_df, prev_zt_df)
        self.assertEqual(sent["limit_up_count"], 4)
        self.assertEqual(sent["limit_down_count"], 0)
        self.assertEqual(sent["broken_count"], 1)
        self.assertEqual(sent["seal_rate_pct"], 80.0)
        self.assertEqual(sent["max_height"], 5)
        self.assertGreater(sent["prev_zt_avg_pct"], 1.5)
        self.assertEqual(len(sent["ladder"]), 4)
        self.assertEqual(sent["ladder"][0]["tier"], "4板+")
        self.assertEqual(sent["ladder"][0]["count"], 1)
        self.assertTrue(sent["plain_summary"])

    def test_master_frameworks_high_quality_value_stock(self) -> None:
        item = {
            "code": "600519",
            "name": "测试龙头",
            "pe": 14.5,
            "pb": 1.4,
            "div_yield_pct": 4.8,
            "roe": 22.0,
            "gross_margin": 52.0,
            "rev_yoy": 18.0,
            "profit_yoy": 24.0,
            "debt_ratio": 32.0,
            "ocf_to_ni": 1.05,
        }
        val_anchors = {"pe_percentile": 18.0, "watermark_code": "low"}
        res = evaluate_master_frameworks(item, val_anchors, {}, [])
        self.assertGreaterEqual(res["overall_score"], 85)
        self.assertEqual(len(res["masters"]), 6)
        self.assertIn("大师高共识", res["consensus_label"])
        self.assertIn("测试龙头", res["plain_verdict"])
        for m in res["masters"]:
            self.assertGreaterEqual(m["score"], 80)
            self.assertEqual(m["grade"], "A")
            self.assertGreaterEqual(len(m["checks"]), 2)

    def test_master_frameworks_weak_overvalued_stock(self) -> None:
        item = {
            "code": "300999",
            "name": "高估测试",
            "pe": 85.0,
            "pb": 9.2,
            "div_yield_pct": 0.2,
            "roe": 4.0,
            "gross_margin": 12.0,
            "rev_yoy": -8.0,
            "profit_yoy": -25.0,
            "debt_ratio": 78.0,
        }
        val_anchors = {"pe_percentile": 92.0, "watermark_code": "high"}
        red_flags = [{"level": "danger", "text": "商誉高企"}, {"level": "warn", "text": "解禁临近"}]
        res = evaluate_master_frameworks(item, val_anchors, {}, red_flags)
        self.assertLess(res["overall_score"], 45)
        self.assertIn("防守观察", res["consensus_label"])

    def test_client_continuity_brief_plain_and_timeline(self) -> None:
        fake_archive = {
            "2026-04-20": {
                "review": {
                    "headline": "结构性分化加剧，科技主线继续领跑",
                    "stage_verdict": "盘面震荡修复，重点看成交量能否稳住",
                    "watch_signals": ["成交额稳在1.2万亿上方", "封板率高于70%"],
                    "sh_pct": 0.62,
                }
            },
            "2026-04-19": {
                "review": {
                    "headline": "缩量回踩支撑位，防守观察为主",
                    "stage_verdict": "防守谨慎，等待放量信号",
                    "watch_signals": ["跌停家数缩减至10家以内"],
                    "sh_pct": -0.45,
                }
            },
        }
        fake_radar = {
            "ok": True,
            "sentiment": {
                "cycle_phase": "震荡修复",
                "limit_up_count": 68,
                "limit_down_count": 3,
                "seal_rate_pct": 76.5,
                "max_height": 5,
                "plain_summary": "情绪温和偏暖，适合回踩低吸。",
            },
            "main_fund_top": [
                {"code": "600519", "name": "贵州茅台", "pct": 1.8},
                {"code": "300750", "name": "宁德时代", "pct": 2.4},
            ],
        }
        with (
            patch("app.services.client_continuity_service._load_archive", return_value=fake_archive),
            patch("app.services.client_continuity_service.get_tape_sentiment_radar", return_value=fake_radar),
        ):
            brief = get_client_continuity_brief(date_str="2026-04-20", force=True)

        self.assertTrue(brief["ok"])
        tp = brief["today_plain_brief"]
        self.assertNotIn("结构性分化加剧", tp["one_liner"])  # 已去黑话
        self.assertEqual(len(tp["three_points"]), 3)
        self.assertTrue(tp["compliance_ok"])
        self.assertIn("贵州茅台", tp["three_points"][1]["text"])
        self.assertEqual(len(brief["continuity_timeline"]), 2)
        self.assertEqual(brief["continuity_timeline"][0]["status_tag"], "修正")

    def test_cloud_client_can_read_new_endpoints(self) -> None:
        fake_radar = {
            "ok": True,
            "trade_date": "2026-04-20",
            "updated_at": "10:30:00",
            "sentiment": {
                "cycle_phase": "震荡修复",
                "cycle_score": 65,
                "cycle_color": "#d97706",
                "plain_summary": "情绪温和偏暖。",
                "limit_up_count": 50,
                "limit_down_count": 4,
                "broken_count": 12,
                "seal_rate_pct": 80.6,
                "max_height": 4,
                "prev_zt_count": 40,
                "prev_zt_avg_pct": 1.2,
                "prev_zt_red_rate_pct": 62.5,
                "ladder": [],
            },
            "main_fund_top": [],
            "tape_changes": [],
        }
        fake_brief = {
            "ok": True,
            "trade_date": "2026-04-20",
            "updated_at": "10:30:00",
            "continuity_badge": "已连续留档跟踪 2 个交易日",
            "today_plain_brief": {
                "one_liner": "震荡修复，看前排承接。",
                "cycle_phase": "震荡修复",
                "continuity_intro": "延续昨日节奏。",
                "three_points": [],
                "copy_text": "测试文案",
                "compliance_ok": True,
            },
            "continuity_timeline": [],
        }
        with (
            patch.dict(os.environ, {"ASTOCK_DEPLOY_MODE": "cloud", "ASTOCK_ADVISOR_TOKEN": "secret-token"}),
            patch("app.services.tape_radar_service.get_tape_sentiment_radar", return_value=fake_radar),
            patch("app.services.client_continuity_service.get_client_continuity_brief", return_value=fake_brief),
        ):
            client = TestClient(app)
            r1 = client.get("/api/client/tape-radar")
            r2 = client.get("/api/client/continuity-brief")
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertTrue(r1.json()["ok"])
            self.assertTrue(r2.json()["ok"])

    def test_client_kline_technicals_and_endpoint(self) -> None:
        from app.services.client_kline_service import compute_kline_technicals

        rows = []
        base = 10.0
        for i in range(30):
            close = round(base + i * 0.25, 2)
            rows.append({
                "date": f"2026-03-{i + 1:02d}" if i < 28 else f"2026-04-{i - 27:02d}",
                "open": round(close - 0.1, 2),
                "close": close,
                "high": round(close + 0.15, 2),
                "low": round(close - 0.15, 2),
                "volume": 100000.0 if i < 29 else 220000.0,
            })
        res = compute_kline_technicals(pd.DataFrame(rows), days=60)
        self.assertEqual(len(res["bars"]), 30)
        s = res["summary"]
        self.assertEqual(s["trend_tag"], "多头排列")
        self.assertGreater(s["ma5"], s["ma10"])
        self.assertGreater(s["ma10"], s["ma20"])
        self.assertGreaterEqual(s["vol_ratio_5d"], 2.0)
        self.assertIn("多头排列", s["plain_verdict"])

        fake_kline = {"ok": True, "symbol": "sz300750", "code": "300750", "is_index": False, "updated_at": "10:30:00", **res}
        with (
            patch.dict(os.environ, {"ASTOCK_DEPLOY_MODE": "cloud", "ASTOCK_ADVISOR_TOKEN": "secret-token"}),
            patch("app.services.client_kline_service.get_client_kline", return_value=fake_kline),
        ):
            client = TestClient(app)
            rk = client.get("/api/client/kline?symbol=300750&period=week&days=60")
            self.assertEqual(rk.status_code, 200)
            self.assertTrue(rk.json()["ok"])
            self.assertEqual(rk.json()["summary"]["trend_tag"], "多头排列")
            self.assertIn("long_term", rk.json()["summary"])
            self.assertIsNotNone(rk.json()["summary"]["support_px"])

    def test_client_panorama_endpoint_and_verdict(self) -> None:
        from app.services.client_panorama_service import get_client_panorama

        fake_macro = {
            "available": True,
            "regime_label": "估值性价比占优 · PMI扩张(边际改善)",
            "erp": {"erp_percentile_5y": 78.5, "hs300_pe": 12.1, "cn10y_yield": 1.85, "us10y_yield": 4.12},
            "compass": {"pillars": [], "core_contradiction": "权益赔率占优"},
            "transmission_matrix": [],
        }
        fake_etf = {
            "available": True,
            "phase_label": "回升修复阶段",
            "summary_text": "宽基ETF份额稳步回补。",
            "stats": {"latest_shares_yi": 1820.5},
            "cross_market_spot": [{"code": "510300", "name": "华泰柏瑞沪深300ETF", "pct": 0.8}],
        }
        fake_ind = {
            "l1": [{"name": "半导体", "pct": 2.6, "stock_count": 120}, {"name": "电力", "pct": 1.2, "stock_count": 80}],
            "l2": [{"name": "芯片设计", "pct": 3.1, "net_inflow_yi": 18.5, "amount_yi": 220.0}],
        }
        with (
            patch("app.services.client_panorama_service.compute_macro_regime_snapshot", return_value=fake_macro),
            patch("app.services.client_panorama_service._fetch_global_overnight_anchors", return_value=[{"name": "纳斯达克", "value": 19500, "pct": 1.1}]),
            patch("app.services.client_panorama_service.get_etf_flow_overview", return_value=fake_etf),
            patch("app.services.client_panorama_service.list_ths_industries_catalog", return_value=fake_ind),
        ):
            pano = get_client_panorama(force=True)
            self.assertTrue(pano["ok"])
            self.assertIn("半导体", pano["panorama_verdict"])
            self.assertEqual(len(pano["industries"]["l2_top"]), 1)

        with (
            patch.dict(os.environ, {"ASTOCK_DEPLOY_MODE": "cloud", "ASTOCK_ADVISOR_TOKEN": "secret-token"}),
            patch("app.services.client_panorama_service.get_client_panorama", return_value=pano),
        ):
            client = TestClient(app)
            rp = client.get("/api/client/panorama")
            self.assertEqual(rp.status_code, 200)
            self.assertTrue(rp.json()["ok"])

    def test_cache_swr_zero_block_speedup(self) -> None:
        import time
        from app.services import cache

        key = "test:swr:speedup_v1"
        cache.invalidate(key)
        calls = {"n": 0}

        def slow_upstream() -> dict[str, int]:
            calls["n"] += 1
            time.sleep(0.15)
            return {"ver": calls["n"]}

        # 1. 冷启动首拉
        t0 = time.perf_counter()
        v1 = cache.cached_swr(key, ttl=0.05, stale_ttl=30.0, fn=slow_upstream)
        cold_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(v1["ver"], 1)
        self.assertGreaterEqual(cold_ms, 120.0)

        # 2. 等待软过期后读取：必须毫秒级秒返旧值（零阻塞），并单飞触发后台异步更新
        time.sleep(0.08)
        t1 = time.perf_counter()
        v_swr = cache.cached_swr(key, ttl=0.05, stale_ttl=30.0, fn=slow_upstream)
        swr_ms = (time.perf_counter() - t1) * 1000.0
        self.assertEqual(v_swr["ver"], 1)
        self.assertLess(swr_ms, 20.0)

        # 3. 后台刷新完成后自动返回最新 v2
        time.sleep(0.25)
        v2 = cache.cached_swr(key, ttl=60.0, stale_ttl=300.0, fn=slow_upstream)
        self.assertEqual(v2["ver"], 2)
        self.assertEqual(calls["n"], 2)

        # 4. 异步落盘刷盘校验
        cache.flush_writes()
        st = cache.stats()
        self.assertGreaterEqual(st["hits_swr"], 1)
        cache.invalidate(key)


if __name__ == "__main__":
    unittest.main()
