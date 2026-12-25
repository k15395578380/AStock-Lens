"""ETF 资产热度表与多因子轮动回测引擎单元测试（零外网依赖）。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from app.access_control import is_client_api_allowed
from app.services.etf_heat_service import (
    ETF_ASSET_CLASSES,
    STABILITY_PERIODS,
    align_class_panels,
    compute_heat_matrix,
    compute_stability_audit,
    run_etf_rotation_backtest,
)


def _make_synthetic_bars(n_days: int = 320) -> dict[str, pd.DataFrame]:
    """构造 8 大类确定性模拟行情：
    - 前半段 gold 领涨、其他横盘或微跌
    - 后半段 overseas 领涨、gold 回落、bond 稳健微涨
    """
    base_dt = datetime(2025, 1, 2)
    dates = [(base_dt + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n_days)]
    rng = np.random.default_rng(42)

    bars: dict[str, pd.DataFrame] = {}
    for cls in ETF_ASSET_CLASSES:
        cid = cls["id"]
        daily_rets = np.zeros(n_days, dtype=float)
        for i in range(1, n_days):
            noise = float(rng.normal(0.0, 0.004))
            if cid == "gold":
                drift = 0.0035 if i < n_days // 2 else -0.0018
            elif cid == "overseas":
                drift = -0.0008 if i < n_days // 2 else 0.0040
            elif cid == "bond":
                drift = 0.00025
                noise *= 0.15
            elif cid == "broad":
                drift = 0.0004
            else:
                drift = -0.0006
            daily_rets[i] = drift + noise

        closes = 1.0 * np.cumprod(1.0 + daily_rets)
        amounts = np.full(n_days, 5e8, dtype=float)
        if cid == "overseas":
            amounts[n_days // 2 :] = 9e8
        bars[cid] = pd.DataFrame(
            {
                "date": dates,
                "close": closes,
                "amount": amounts,
                "volume": amounts / closes,
                "pct": daily_rets * 100.0,
            }
        )
    return bars


class TestEtfHeatService(unittest.TestCase):
    def setUp(self) -> None:
        self.bars = _make_synthetic_bars(320)
        self.dates, self.close_df, self.ret_df, self.amount_df = align_class_panels(self.bars)

    def test_heat_matrix_bounds_and_leader(self) -> None:
        heat_df, mom_df, vol_df = compute_heat_matrix(self.close_df, self.ret_df, self.amount_df, lookback_days=20)
        self.assertEqual(len(heat_df), len(self.dates))
        valid = heat_df.iloc[25:]
        self.assertGreaterEqual(float(valid.min().min()), 5.0)
        self.assertLessEqual(float(valid.max().max()), 99.0)
        # 后半段 overseas 强势领涨且放量，期末应为热度第 1
        latest_leader = str(heat_df.iloc[-1].idxmax())
        self.assertEqual(latest_leader, "overseas")
        self.assertGreater(float(mom_df.iloc[-1]["overseas"]), 0.0)
        self.assertGreater(float(vol_df.iloc[-1]["overseas"]), 0.0)

    def test_three_modes_and_fee_deduction(self) -> None:
        bt_top1_free = run_etf_rotation_backtest(
            self.close_df, self.ret_df, self.amount_df, lookback_days=20, window="1y", mode="top1", fee_bps=0.0
        )
        bt_top1_cost = run_etf_rotation_backtest(
            self.close_df, self.ret_df, self.amount_df, lookback_days=20, window="1y", mode="top1", fee_bps=10.0
        )
        self.assertTrue(bt_top1_free["ok"])
        self.assertTrue(bt_top1_cost["ok"])
        # 有交易成本时累计收益必须严格低于零成本
        self.assertLess(
            bt_top1_cost["metrics"]["total_return_pct"],
            bt_top1_free["metrics"]["total_return_pct"],
        )
        self.assertGreater(bt_top1_cost["metrics"]["total_cost_pct"], 0.0)

        bt_top2 = run_etf_rotation_backtest(
            self.close_df, self.ret_df, self.amount_df, lookback_days=20, window="1y", mode="top2", fee_bps=5.0
        )
        bt_def = run_etf_rotation_backtest(
            self.close_df, self.ret_df, self.amount_df, lookback_days=20, window="1y", mode="top2_defense", fee_bps=5.0
        )
        self.assertTrue(bt_top2["ok"])
        self.assertTrue(bt_def["ok"])
        self.assertEqual(len(bt_def["curve"]["dates"]), bt_def["metrics"]["trading_days"])
        # 收益曲线与基准曲线长度严格一致
        self.assertEqual(len(bt_def["curve"]["strategy_pct"]), len(bt_def["curve"]["benchmark_pct"]))

    def test_defense_mode_rotates_to_bond_in_bear_market(self) -> None:
        # 构造全市场下跌、唯独债券稳健微涨的熊市行情
        n_days = 120
        base_dt = datetime(2025, 6, 1)
        dates = [(base_dt + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n_days)]
        bear_bars: dict[str, pd.DataFrame] = {}
        for cls in ETF_ASSET_CLASSES:
            cid = cls["id"]
            if cid == "bond":
                rets = np.full(n_days, 0.0003)
            else:
                rets = np.full(n_days, -0.005)
            rets[0] = 0.0
            closes = np.cumprod(1.0 + rets)
            bear_bars[cid] = pd.DataFrame(
                {"date": dates, "close": closes, "amount": np.full(n_days, 2e8), "pct": rets * 100.0}
            )
        _, c_df, r_df, a_df = align_class_panels(bear_bars)
        bt_def = run_etf_rotation_backtest(
            c_df, r_df, a_df, lookback_days=15, window="1y", mode="top2_defense", fee_bps=5.0
        )
        self.assertTrue(bt_def["ok"])
        # 绝对动量防守应把仓位全部切到国债，取得正收益且避险天数占比接近 100%
        self.assertGreater(bt_def["metrics"]["defense_days_pct"], 90.0)
        self.assertGreater(bt_def["metrics"]["total_return_pct"], 0.0)

    def test_stability_audit_covers_all_periods(self) -> None:
        audit = compute_stability_audit(
            self.close_df, self.ret_df, self.amount_df, window="1y", mode="top2_defense", fee_bps=5.0
        )
        self.assertEqual(len(audit["rows"]), len(STABILITY_PERIODS))
        self.assertIn(audit["grade"], ("robust", "moderate", "overfit_risk"))
        self.assertIn(audit["best_lookback"], STABILITY_PERIODS)

    def test_client_access_control_allows_etf_heat(self) -> None:
        self.assertTrue(is_client_api_allowed("GET", "/api/etf-heat"))
        self.assertTrue(is_client_api_allowed("POST", "/api/etf-heat/backtest"))

    def test_full_workspace_and_api_route_with_cache(self) -> None:
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from app.main import app
        from app.services import cache

        cache.invalidate_prefix("etf_heat:")
        anchor_map = {cls["anchor_code"]: self.bars[cls["id"]] for cls in ETF_ASSET_CLASSES}
        default_df = next(iter(self.bars.values()))

        def _fake_bars(code: str, start: str, end: str, adjust: str = "hfq") -> pd.DataFrame:
            return anchor_map.get(code, default_df).copy()

        def _fake_spots(codes: list[str]) -> pd.DataFrame:
            return pd.DataFrame(
                [{"code": c, "price": 1.234, "pct": 0.85, "amount": 3.5e8} for c in codes]
            )

        with patch("app.services.etf_heat_service.source.security_daily_bars", side_effect=_fake_bars), \
             patch("app.services.etf_heat_service.source.spot_quotes", side_effect=_fake_spots):
            client = TestClient(app)
            resp = client.post(
                "/api/etf-heat/backtest",
                json={
                    "lookback_days": 20,
                    "window": "1y",
                    "mode": "top2_defense",
                    "fee_bps": 3.0,
                    "min_fee_yuan": 5.0,
                    "capital_wan": 10.0,
                    "rebalance_days": 1,
                },
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            body = resp.json()
            self.assertTrue(body["ok"])
            self.assertEqual(len(body["asset_classes"]), len(ETF_ASSET_CLASSES))
            total_members = sum(len(c["members"]) for c in body["asset_classes"])
            self.assertGreaterEqual(total_members, 70)
            self.assertEqual(len(body["stability_audit"]["rows"]), len(STABILITY_PERIODS))
            fc = body["fee_comparison"]
            self.assertGreater(fc["default_cost_yuan"], fc["vip_cost_yuan"])
            self.assertGreater(fc["saved_ratio_pct"], 70.0)

            # 第二次请求命中缓存，依然 200
            resp2 = client.get("/api/etf-heat?lookback_days=20&window=1y&mode=top1&fee_bps=0.5&min_fee_yuan=0.2&capital_wan=5")
            self.assertEqual(resp2.status_code, 200, resp2.text)


if __name__ == "__main__":
    unittest.main()
