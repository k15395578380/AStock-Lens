"""V3 买方逆向白盒估值与防闭环引擎回归测试（5 类典型标的覆盖）。"""
from __future__ import annotations

import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 避免单测与运行中的主进程争抢 DuckDB 文件锁
if "app.market_store" not in sys.modules:
    _stub = types.ModuleType("app.market_store")
    _stub.market_store = None
    sys.modules["app.market_store"] = _stub

from app.services.stock_research_analytics import (
    MIN_HISTORY_SAMPLE_DAYS,
    compute_whitebox_valuation,
)
from app.services.stock_research_service import _evaluate_red_flags
from app.services.valuation_paradigms import DEFAULT_PARADIGMS


def _get_paradigm(pid: str) -> dict:
    return next(p for p in DEFAULT_PARADIGMS if p["id"] == pid)


def test_laopu_gold_breaks_bubble_loop_and_false_dividend_fortress():
    """场景 1：老铺黄金 HK:06181 — 次新泡沫分位熔断 + 反向隐含预期 + 现金流门控拦截伪高股息防线。"""
    paradigm = _get_paradigm("new_consumption_growth")
    item = {
        "canonical": "HK:06181",
        "name": "老铺黄金",
        "market": "HK",
        "currency_symbol": "HK$",
        "price": 252.6,
        "pe": 6.5,
        "pb": 3.2,
        "fwd_pe": None,
        "fwd_eps_growth": None,
        "dps": 19.7,
        "div_yield_pct": 7.8,
        "div_cash_coverage": 0.62,
        "debt_asset_ratio": 42.5,
        "rev_yoy": 60.3,
        "profit_yoy": 88.2,
        "gross_margin": 41.3,
        "roe": 51.3,
    }
    val_hist = {
        "sample_days": 605,
        "cur_pe_ttm": 6.5,
        "pe_pct_5y": 2.1,
        "pe_p25": 17.1,
        "pe_p50": 31.7,
        "pe_p75": 42.0,
        "pe_cv": 0.68,
        "reconstructed_hk_val": True,
    }
    trends = {
        "series": [
            {"period": "2023-12-31", "label": "2023A", "rev_yoy": 145.7, "profit_yoy": 340.4, "gross_margin": 41.9, "roe": 34.9, "ocf_to_np": -0.07},
            {"period": "2024-12-31", "label": "2024A", "rev_yoy": 167.5, "profit_yoy": 253.9, "gross_margin": 41.2, "roe": 54.2, "ocf_to_np": -0.77},
            {"period": "2025-12-31", "label": "2025A", "rev_yoy": 221.0, "profit_yoy": 230.5, "gross_margin": 37.6, "roe": 64.8, "ocf_to_np": -1.37},
            {"period": "2026-06-30", "label": "2026H1", "rev_yoy": 60.3, "profit_yoy": 88.2, "gross_margin": 41.3, "roe": 70.2, "ocf_to_np": 0.47},
        ],
        "trend_code": "decelerating",
        "trend_label": "增速换挡趋稳",
        "trend_detail": "净利仍维持正增长(+88.2%)，但较前期(+230.5%)明显降速",
        "quality_grade": "B",
        "ocf_to_np": 0.47,
        "roe_avg": 51.3,
        "ocf_exempt": False,
    }

    va = compute_whitebox_valuation(item, val_hist, paradigm, trends)

    assert MIN_HISTORY_SAMPLE_DAYS == 750
    assert va["history_valid"] is False
    assert va["paradigm_shift_triggered"] is True
    assert va["percentile"] is None
    assert va["peg"] is None  # 严禁再用滞后暴涨增速算伪 PEG 0.16
    assert va["quadrant"]["id"] == "high_yield_trap_check"
    assert va["quadrant"]["id"] != "dividend_fortress"

    rev = va["reverse_expectation"]
    assert rev is not None
    assert rev["multiple_label"] == "PE"
    # 6.5 / 12.0 - 1 = -45.8%
    assert rev["mid_implied_change_pct"] == -45.8
    assert "悲观收缩定价" in rev["pricing_tone"]

    # 3×3 矩阵必须切换到同业稳态倍数 (8 / 12 / 18)，而非历史泡沫倍数 (17.1 / 31.7 / 42.0)
    mat = va["sensitivity_matrix"]
    assert mat is not None
    assert [r["multiple"] for r in mat["rows"]] == [8.0, 12.0, 18.0]
    # 任何被标注为 is_current_match 的格子，与现价偏离必须 <= 15%
    for row in mat["rows"]:
        for cell in row["cells"]:
            if cell["is_current_match"]:
                assert abs(cell["upside_pct"]) <= 15.0

    # 健康度排雷灯必须亮红灯
    hc_map = {h["key"]: h for h in va["health_checks"]}
    assert hc_map["ocf_to_np"]["status"] == "red"
    assert hc_map["div_cash_coverage"]["status"] == "red"
    assert hc_map["debt_asset_ratio"]["status"] == "green"

    flags = _evaluate_red_flags(item, paradigm, va, trends)
    assert any("派息现金覆盖率" in f["text"] for f in flags)


def test_cmb_true_dividend_fortress():
    """场景 2：招商银行 SH:600036 — 金融豁免净现比，真实高股息防线不受误伤。"""
    paradigm = _get_paradigm("bank_pb_roe")
    item = {
        "canonical": "SH:600036",
        "name": "招商银行",
        "market": "A",
        "currency_symbol": "¥",
        "price": 38.5,
        "pe": 6.6,
        "pb": 0.85,
        "dps": 2.08,
        "div_yield_pct": 5.4,
        "rev_yoy": 1.2,
        "profit_yoy": 3.5,
        "roe": 14.5,
    }
    val_hist = {
        "sample_days": 1200,
        "pb_pct_5y": 22.0,
        "pb_p25": 0.88,
        "pb_p50": 1.15,
        "pb_p75": 1.48,
        "pb_cv": 0.18,
    }
    trends = {
        "series": [
            {"period": "2024-12-31", "label": "2024A", "profit_yoy": 1.8, "roe": 14.5},
            {"period": "2025-12-31", "label": "2025A", "profit_yoy": 3.5, "roe": 14.5},
        ],
        "trend_code": "resilient",
        "trend_label": "稳健韧性增长",
        "quality_grade": "A",
        "ocf_to_np": None,
        "roe_avg": 14.5,
        "ocf_exempt": True,
    }
    va = compute_whitebox_valuation(item, val_hist, paradigm, trends)
    assert va["history_valid"] is True
    assert va["paradigm_shift_triggered"] is False
    assert va["quadrant"]["id"] == "dividend_fortress"
    assert va["sensitivity_matrix"]["multiple_label"] == "PB"


def test_cyclical_high_variance_triggers_paradigm_shift():
    """场景 3：周期航运高方差 PB + 增速腰斩 — 触发范式切换熔断并切至同业稳态 PB 锚。"""
    paradigm = _get_paradigm("cyclical_pb_ebitda")
    item = {
        "canonical": "SH:601919",
        "name": "中远海控",
        "market": "A",
        "currency_symbol": "¥",
        "price": 14.2,
        "pe": 5.5,
        "pb": 1.05,
        "dps": 0.4,
        "div_yield_pct": 2.8,
        "profit_yoy": 20.0,
        "roe": 18.0,
    }
    val_hist = {
        "sample_days": 1180,
        "pb_pct_5y": 15.0,
        "pb_p25": 1.1,
        "pb_p50": 1.8,
        "pb_p75": 2.9,
        "pb_cv": 0.62,
    }
    trends = {
        "series": [
            {"period": "2024-12-31", "label": "2024A", "profit_yoy": 180.0, "roe": 25.0, "ocf_to_np": 1.1},
            {"period": "2025-12-31", "label": "2025A", "profit_yoy": 20.0, "roe": 18.0, "ocf_to_np": 1.0},
        ],
        "trend_code": "decelerating",
        "trend_label": "增速换挡趋稳",
        "quality_grade": "A",
        "ocf_to_np": 1.0,
        "roe_avg": 21.5,
        "ocf_exempt": False,
    }
    va = compute_whitebox_valuation(item, val_hist, paradigm, trends)
    assert va["history_valid"] is False
    assert va["paradigm_shift_triggered"] is True
    assert va["quadrant"]["id"] == "paradigm_shift_game"
    assert [r["multiple"] for r in va["sensitivity_matrix"]["rows"]] == [0.9, 1.3, 1.8]


def test_moutai_mature_steady_state_preserves_history():
    """场景 4：贵州茅台 SH:600519 — 成熟稳态 (>750日、低CV、健康现金流) 保留历史分位与稳健低估定位。"""
    paradigm = _get_paradigm("consumer_cashcow")
    item = {
        "canonical": "SH:600519",
        "name": "贵州茅台",
        "market": "A",
        "currency_symbol": "¥",
        "price": 1520.0,
        "pe": 20.5,
        "pb": 7.8,
        "fwd_pe": 19.0,
        "fwd_eps_growth": 10.5,
        "dps": 53.2,
        "div_yield_pct": 3.5,
        "div_cash_coverage": 1.45,
        "debt_asset_ratio": 19.2,
        "profit_yoy": 10.8,
        "roe": 31.0,
    }
    val_hist = {
        "sample_days": 1210,
        "cur_pe_ttm": 20.5,
        "pe_pct_5y": 18.0,
        "pe_p25": 22.0,
        "pe_p50": 28.0,
        "pe_p75": 36.0,
        "pe_cv": 0.22,
    }
    trends = {
        "series": [
            {"period": "2024-12-31", "label": "2024A", "profit_yoy": 15.0, "roe": 32.0, "ocf_to_np": 1.02},
            {"period": "2025-12-31", "label": "2025A", "profit_yoy": 10.8, "roe": 31.0, "ocf_to_np": 1.05},
        ],
        "trend_code": "resilient",
        "trend_label": "稳健韧性增长",
        "quality_grade": "A",
        "ocf_to_np": 1.05,
        "roe_avg": 31.5,
        "ocf_exempt": False,
    }
    va = compute_whitebox_valuation(item, val_hist, paradigm, trends)
    assert va["history_valid"] is True
    assert va["paradigm_shift_triggered"] is False
    assert va["percentile"] == 18.0
    assert va["peg"] is not None
    assert va["quadrant"]["id"] == "value_quality"
    assert all(h["status"] == "green" for h in va["health_checks"])


def test_distorted_high_pe_tech_falls_back_to_pb():
    """场景 5：PE>100 失真的重资产科技股 — 自动平滑降级至 PB 矩阵与 PB 反向预期，不崩溃。"""
    paradigm = _get_paradigm("tech_growth_peg")
    item = {
        "canonical": "SH:688981",
        "name": "中芯国际",
        "market": "A",
        "currency_symbol": "¥",
        "price": 82.0,
        "pe": 180.0,
        "pb": 2.8,
        "profit_yoy": -15.0,
        "roe": 2.5,
    }
    val_hist = {
        "sample_days": 1100,
        "pe_pct_5y": 92.0,
        "pe_cv": 0.45,
        "pb_pct_5y": 65.0,
        "pb_p25": 1.8,
        "pb_p50": 2.5,
        "pb_p75": 3.4,
        "pb_cv": 0.25,
    }
    trends = {
        "series": [
            {"period": "2024-12-31", "label": "2024A", "profit_yoy": -25.0, "roe": 3.0, "ocf_to_np": 1.2},
            {"period": "2025-12-31", "label": "2025A", "profit_yoy": -15.0, "roe": 2.5, "ocf_to_np": 1.1},
        ],
        "trend_code": "under_pressure",
        "trend_label": "业绩阶段承压",
        "quality_grade": "C",
        "ocf_to_np": 1.1,
        "roe_avg": 2.75,
        "ocf_exempt": False,
    }
    va = compute_whitebox_valuation(item, val_hist, paradigm, trends)
    assert va["sensitivity_matrix"] is not None
    assert va["sensitivity_matrix"]["multiple_label"] == "PB"
    assert va["reverse_expectation"] is not None
    assert va["reverse_expectation"]["multiple_label"] == "PB"
