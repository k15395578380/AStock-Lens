"""Periodic Reports V2 完整验收测试集（覆盖 Stage 1~5 全部硬红线）。"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import tempfile
import pandas as pd
from fastapi.testclient import TestClient

from app.db import (
    NewsItem,
    PeriodicFactSnapshot,
    Report,
    SessionLocal,
    SimNavHistory,
    init_db,
    set_setting,
)
from app.main import app
from app.market_store import market_store
from app.services import cache, llm, pdf_export_service, periodic_data_ledger, periodic_report_service


def _seed_sample_market_data() -> None:
    """向隔离的测试 market.db 写入模拟日线、估值、宏观、行业台账数据。"""
    init_db()
    dates = pd.bdate_range("2025-12-26", "2026-01-16")
    # 6 核心指数 + 5 跨资产 ETF
    codes = [sc for _, sc, _ in periodic_data_ledger.CORE_PERIODIC_INDICES] + [sc for _, sc, _, _ in periodic_data_ledger.CROSS_ASSET_ETFS]
    for idx_i, code in enumerate(codes):
        base = 3000.0 + idx_i * 100.0 if code.startswith("IDX_") else 3.0 + idx_i * 0.2
        rows = []
        for d_i, dt in enumerate(dates):
            close = round(base * (1.0 + 0.004 * d_i - (0.015 if d_i == 5 else 0.0)), 4)
            rows.append({
                "date": dt.strftime("%Y-%m-%d"),
                "open": close * 0.998,
                "high": close * 1.005,
                "low": close * 0.992,
                "close": close,
                "amount": 1e9,
                "pct": 0.4,
            })
        market_store.save_daily_bars(code, pd.DataFrame(rows))

    # 沪深300 估值序列
    pe_rows = [{"period": dt.strftime("%Y-%m-%d"), "val1": 12.0 + 0.05 * i} for i, dt in enumerate(dates)]
    market_store.upsert_macro_series("csi300_pe", pe_rows)

    # 宏观序列：含历史(2025-12)和未来(2026-01-15)及滞后指标(exports 停在 2025-06-01)
    market_store.upsert_macro_series("bond_yields", [
        {"period": "2025-12-30", "val1": 1.80, "val2": 4.40, "val3": 1.30},
        {"period": "2026-01-15", "val1": 1.65, "val2": 4.10, "val3": 1.20},
    ])
    market_store.upsert_macro_series("fx_usdcny", [
        {"period": "2025-12-30", "val1": 7.28},
        {"period": "2026-01-15", "val1": 7.12},
    ])
    market_store.upsert_macro_series("pmi", [
        {"period": "2025年11月份", "val1": 50.1},
        {"period": "2025年12月份", "val1": 50.3},
        {"period": "2026年01月份", "val1": 51.2},
    ])
    market_store.upsert_macro_series("exports", [{"period": "2025-06-01", "val1": 5.2, "val2": 5.0}])  # 明显滞后 > 90天

    # 模拟盘净值历史（含 2025-12-30 与 2026-01-15）
    with SessionLocal() as s:
        s.query(SimNavHistory).delete()
        s.add(SimNavHistory(account_id=1, nav_date="2025-12-30", nav=1.05, total_assets=105000, cash=30000, market_value=75000, cum_pct=5.0, position_pct=71.4))
        s.add(SimNavHistory(account_id=1, nav_date="2026-01-15", nav=1.18, total_assets=118000, cash=20000, market_value=98000, cum_pct=18.0, position_pct=83.1))
        s.commit()

    # 上交所宽基 ETF 份额（含 2025-12-26, 2025-12-31, 2026-01-15）
    set_setting("macro_sse_broad_etf_shares_v1", {
        "2025-12-26": 100.0,
        "2025-12-31": 105.0,
        "2026-01-15": 130.0,
    })

    # 快讯（含 2025-12-30、2026-01-14 及近似重复标题）
    with SessionLocal() as s:
        s.query(NewsItem).delete()
        s.add_all([
            NewsItem(uid="n1", source="cls", kind="telegraph", pub_time="2025-12-30 10:00:00", level="P1", title="央行宣布年底加大逆回购投放维护跨年流动性充裕"),
            NewsItem(uid="n2", source="cls", kind="telegraph", pub_time="2025-12-30 10:05:00", level="P1", title="央行宣布年底加大逆回购投放以维护跨年流动性充裕"),
            NewsItem(uid="n3", source="cls", kind="telegraph", pub_time="2026-01-14 09:30:00", level="P1", title="2026年1月重磅未来消息不应泄露至2025年历史期"),
        ])
        s.commit()


def test_stage1_get_zero_network_and_zero_db_writes():
    """红线 1：GET /api/periodic-reports（周/月/年/历史期）严格 0 外网请求、0 业务写库。"""
    _seed_sample_market_data()
    periodic_report_service.invalidate_periodic_cache()

    client = TestClient(app)

    def _forbid(*args, **kwargs):
        raise AssertionError(f"GET 路径禁止触发外网/同步写库调用: args={args} kwargs={kwargs}")

    with (
        patch("app.services.periodic_data_ledger.sync_macro_and_erp_ledger", side_effect=_forbid),
        patch("app.services.periodic_data_ledger._ensure_index_daily_bars", side_effect=_forbid),
        patch("app.services.sim_portfolio_service.get_portfolio_dashboard", side_effect=_forbid),
        patch("app.services.ipo_radar_service.get_ipo_radar_workspace", side_effect=_forbid),
        patch("app.services.unified_calendar_service.get_unified_combat_calendar", side_effect=_forbid),
    ):
        with SessionLocal() as s:
            before_snaps = s.query(PeriodicFactSnapshot).count()
            before_reports = s.query(Report).count()

        for g, ed in [("weekly", "2026-01-16"), ("monthly", "2025-12-31"), ("annual", "2025-12-31")]:
            resp = client.get(f"/api/periodic-reports?granularity={g}&end_date={ed}")
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["ok"] is True
            assert body["granularity"] == g

        with SessionLocal() as s:
            assert s.query(PeriodicFactSnapshot).count() == before_snaps
            assert s.query(Report).count() == before_reports


def test_stage1_historical_as_of_isolation_and_stale_macro():
    """红线 2：历史期查询严格按 <= review_end 截断宏观、ETF、模拟盘、新闻，并识别滞后宏观指标。"""
    _seed_sample_market_data()
    periodic_report_service.invalidate_periodic_cache()

    ws_2025 = periodic_report_service.get_periodic_report_workspace(granularity="annual", end_date="2025-12-31", force=True)
    # 宏观按 2025-12-31 截断，不应看到 2026-01-15 的 1.65% 国债或 51.2 PMI
    assert ws_2025["macro"]["erp"]["cn10y_yield"] == 1.80
    assert ws_2025["macro"]["cycle"]["mfg_pmi"] == 50.3
    # 滞后宏观识别（exports 停在 2025-06-01，距 2025-12-31 > 90 天）
    stale_keys = {x["key"] for x in ws_2025["macro"]["data_quality"]["stale_indicators"]}
    assert "exports" in stale_keys

    # ETF 份额按 2025-12-31 截断：105 - 100 = +5.00 亿份，不应包含 2026-01-15 的 130.0
    assert "+5.00" in ws_2025["etf_note"]
    assert "2026-01-15" not in ws_2025["etf_note"]

    # 模拟盘按 2025-12-31 截断：只看到 +5.00%，不看到 2026-01-15 的 +18.00%
    sim_txt = periodic_report_service._read_sim_nav_summary_readonly("2025-12-31")
    assert "+5.00%" in sim_txt
    assert "18.00%" not in sim_txt

    # 新闻按 2025-12-31 截断 + TitleIndex 去重（n1 与 n2 近似重复应合并为 1 条，n3 未来新闻不可见）
    news_2025 = periodic_report_service._collect_period_key_news(start_date="2025-01-01", end_date="2025-12-31")
    assert len(news_2025) == 1
    assert "未来消息" not in "\n".join(news_2025)


def test_stage2_batch_sql_parity_with_legacy_pre_close_benchmark():
    """红线 3：批量 SQL 单次遍历口径与原 pandas 前一交易日收盘价基准完全一致（误差 < 1e-6）。"""
    _seed_sample_market_data()
    start_d, end_d = "2026-01-05", "2026-01-09"
    pack = periodic_data_ledger.get_index_period_performance(start_d, end_d, allow_network=False)
    assert len(pack["indices"]) == len(periodic_data_ledger.CORE_PERIODIC_INDICES)

    for item in pack["indices"]:
        code = next(sc for sym, sc, _ in periodic_data_ledger.CORE_PERIODIC_INDICES if sym == item["symbol"])
        df = market_store.get_daily_bars(code, start="2025-12-20", end=end_d)
        df["date"] = df["date"].astype(str).str[:10]
        pre = df[df["date"] < start_d]
        in_win = df[(df["date"] >= start_d) & (df["date"] <= end_d)]
        base_close = float(pre["close"].iloc[-1])
        end_close = float(in_win["close"].iloc[-1])
        expected_pct = round((end_close - base_close) / base_close * 100.0, 2)
        assert abs(item["period_pct"] - expected_pct) < 1e-6

        # 最大回撤口径校验
        closes = in_win["close"].astype(float).tolist()
        peak = max(base_close, closes[0])
        min_dd = 0.0
        for c in closes:
            if c > peak:
                peak = c
            dd = (c - peak) / peak * 100.0
            if dd < min_dd:
                min_dd = dd
        assert abs(item["max_drawdown_pct"] - round(min_dd, 2)) < 1e-6


def test_stage2_industry_five_tier_coverage_grading():
    """阶段 2：验证行业覆盖率 5 级分级（>=90% / 70~90% / 30~70% / <30% / 0%）。"""
    _seed_sample_market_data()

    def _put_ind_days(day_list: list[str]) -> None:
        for d in day_list:
            market_store.upsert_industry_daily_facts(d, [
                {"board_name": "半导体", "pct": 2.0, "amount_yi": 500.0, "crowding_pct": 4.5, "net_inflow_yi": 10.0, "l1_name": "电子"},
                {"board_name": "银行", "pct": -0.5, "amount_yi": 200.0, "crowding_pct": 1.8, "net_inflow_yi": -3.0, "l1_name": "金融"},
            ])

    # 0% -> empty, can_rank=False
    r0 = periodic_data_ledger.get_industry_period_ranking("2024-01-01", "2024-01-05", expected_days=5, allow_network=False)
    assert r0["coverage_tier"] == "empty" and r0["can_rank"] is False

    # 1/5 = 20% (<30%) -> low, hidden_ranking, can_rank=False
    _put_ind_days(["2024-02-05"])
    r_low = periodic_data_ledger.get_industry_period_ranking("2024-02-05", "2024-02-09", expected_days=5, allow_network=False)
    assert r_low["coverage_tier"] == "low" and r_low["display_mode"] == "hidden_ranking" and r_low["can_rank"] is False
    assert r_low["top"] == []

    # 3/5 = 60% (30%~70%) -> medium, sample_only, can_rank=True
    _put_ind_days(["2024-02-06", "2024-02-07"])
    r_med = periodic_data_ledger.get_industry_period_ranking("2024-02-05", "2024-02-09", expected_days=5, allow_network=False)
    assert r_med["coverage_tier"] == "medium" and r_med["display_mode"] == "sample_only" and r_med["can_rank"] is True

    # 4/5 = 80% (70%~90%) -> high, partial_warning
    _put_ind_days(["2024-02-08"])
    r_high = periodic_data_ledger.get_industry_period_ranking("2024-02-05", "2024-02-09", expected_days=5, allow_network=False)
    assert r_high["coverage_tier"] == "high" and r_high["display_mode"] == "partial_warning"

    # 5/5 = 100% (>=90%) -> full, normal
    _put_ind_days(["2024-02-09"])
    r_full = periodic_data_ledger.get_industry_period_ranking("2024-02-05", "2024-02-09", expected_days=5, allow_network=False)
    assert r_full["coverage_tier"] == "full" and r_full["display_mode"] == "normal"


def test_stage3_versioned_snapshot_custom_protection_and_early_etag_304():
    """红线 4 & 5：版本化快照幂等/升级、手工定稿保护、前置轻量 ETag 304 无需重算工作台。"""
    _seed_sample_market_data()
    periodic_report_service.invalidate_periodic_cache()

    # 1. 预计算写入 V1 快照
    res1 = periodic_report_service.precompute_periodic_snapshots(
        granularities=("weekly",),
        now=datetime(2026, 1, 16, 15, 45),
    )
    assert res1["weekly"]["fact_version"] == 1
    assert res1["weekly"]["changed"] is True

    # 再次同数据预计算应幂等，不升版本
    res2 = periodic_report_service.precompute_periodic_snapshots(
        granularities=("weekly",),
        now=datetime(2026, 1, 16, 15, 45),
    )
    assert res2["weekly"]["fact_version"] == 1
    assert res2["weekly"]["changed"] is False

    # 2. 保存手工定稿（custom）
    periodic_report_service.save_periodic_five_lenses({
        "granularity": "weekly",
        "period_key_date": "2026-01-16",
        "executive_summary": "投顾手工精修定稿标题，绝不可被快照重算覆盖",
        "review": {"headline": "手工复盘", "recap": "手工复盘正文"},
        "macro_transmission": {"headline": "手工宏观", "analysis": "手工宏观正文"},
        "outlook": {"headline": "手工展望", "base_case": "手工核心判断"},
        "advice": {"stance_headline": "手工定调", "primary_playbook": "手工打法"},
    })

    # 即使底层数据修订 + 升至 V2 + force=True 读取，手工定稿仍受保护
    market_store.upsert_macro_series("bond_yields", [{"period": "2026-01-16", "val1": 1.60, "val2": 4.05, "val3": 1.18}])
    res3 = periodic_report_service.precompute_periodic_snapshots(
        granularities=("weekly",),
        now=datetime(2026, 1, 16, 15, 45),
    )
    assert res3["weekly"]["fact_version"] == 2
    assert res3["weekly"]["changed"] is True

    ws = periodic_report_service.get_periodic_report_workspace(granularity="weekly", end_date="2026-01-16", force=True)
    assert ws["report"]["source_mode"] == "custom"
    assert "投顾手工精修定稿标题" in ws["report"]["executive_summary"]
    assert ws["fact_snapshot"]["fact_drift"] is True

    # 3. 前置轻量 ETag 304 验证（命中时不得调用 get_periodic_report_workspace）
    client = TestClient(app)
    r_first = client.get("/api/periodic-reports?granularity=weekly&end_date=2026-01-16")
    assert r_first.status_code == 200
    etag = r_first.headers.get("etag")
    assert etag

    with patch("app.services.periodic_report_service.get_periodic_report_workspace", side_effect=AssertionError("304 应前置短路")):
        r_304 = client.get("/api/periodic-reports?granularity=weekly&end_date=2026-01-16", headers={"If-None-Match": etag})
        assert r_304.status_code == 304

    # 部署新工作台校验逻辑后，旧版本的 ETag 必须触发完整响应。
    with patch.object(periodic_report_service, "WORKSPACE_VERSION", "v5"):
        old_etag, _ = periodic_report_service.get_periodic_etag_hint(end_date="2026-01-16")
    assert old_etag
    r_updated = client.get("/api/periodic-reports?granularity=weekly&end_date=2026-01-16",
                           headers={"If-None-Match": old_etag})
    assert r_updated.status_code == 200
    assert r_updated.headers["etag"] == etag
    assert r_updated.json()["report"]["source_mode"] == "custom"


def test_stage3_holiday_week_scheduler_boundary():
    """阶段 3：节假日周（周五休市、周四为最后交易日）定时周报与自然周期边界 100% 统一。"""
    # 假设 2026-01-15（周四）是本周最后交易日，2026-01-16（周五）休市
    def _mock_is_trade_date(d_str: str) -> bool:
        if d_str == "2026-01-16":
            return False
        d = datetime.strptime(d_str, "%Y-%m-%d").date()
        return d.weekday() < 5

    with patch("app.services.periodic_report_service.is_trade_date", side_effect=_mock_is_trade_date):
        assert periodic_report_service._is_last_trade_day_of_week(date(2026, 1, 15)) is True
        assert periodic_report_service._is_last_trade_day_of_week(date(2026, 1, 14)) is False
        bounds = periodic_report_service.resolve_natural_period_bounds("weekly", now=datetime(2026, 1, 15, 15, 50))
        # 周四 15:50 应锁定本周（2026-01-12 ~ 2026-01-16），而非回退到上周
        assert bounds["review_start"] == "2026-01-12"
        assert bounds["is_period_closed"] is True


def test_stage4_and_stage5_compact_ai_cache_and_sse_streaming():
    """阶段 4 & 5：极简事实包、指纹缓存与 SSE 流式输出及后置核验。"""
    _seed_sample_market_data()
    periodic_report_service.invalidate_periodic_cache()

    fake_json = {
        "executive_summary": "上周上证综指小幅走强，深证综指同步企稳，操作上围绕主线低吸。",
        "review": {"headline": "宽基温和修复", "recap": "上周上证综指和深证综指稳步回升。", "anomalies": ["成交温和"]},
        "macro_transmission": {"headline": "利率低位支撑估值", "analysis": "国内国债利率低位，资金偏好稳健。", "transmission_points": ["红利有底线"]},
        "outlook": {"headline": "下周看成交持续性", "base_case": "震荡轮动为主。", "upside_catalyst": "成交放大。", "pressure_scenario": "缩量回调。"},
        "advice": {
            "stance_headline": "围绕主线回踩低吸，不追高",
            "primary_playbook": "下周操作思路很明确：拿稳底仓，分批低吸前排方向。",
            "focus_directions": [{"direction": "科技成长", "why": "资金活跃", "anchor": "成交额"}],
            "trap_to_avoid": "不追高位放量题材。",
            "wrong_if": "成交连续萎缩则降仓。",
        },
    }

    def _fake_stream(*args, **kwargs):
        raw = json.dumps(fake_json, ensure_ascii=False)
        yield "meta", {"model": "mock-stream-v1"}
        for i in range(0, len(raw), 40):
            yield "delta", raw[i : i + 40]
        yield "done", {"model": "mock-stream-v1"}

    with (
        patch.object(llm, "available", return_value=True),
        patch.object(llm, "chat_stream", side_effect=_fake_stream) as m_stream,
    ):
        events = list(periodic_report_service.stream_periodic_ai_report(granularity="weekly", end_date="2026-01-16", force=True))
        joined = "".join(events)
        assert "event: stage" in joined
        assert "event: delta" in joined
        assert "event: result" in joined
        assert m_stream.call_count == 1

        # 再次调用（同事实指纹、force=False）应秒级命中缓存，不再调用 LLM
        events_cached = list(periodic_report_service.stream_periodic_ai_report(granularity="weekly", end_date="2026-01-16", force=False))
        assert m_stream.call_count == 1
        assert '"cached": true' in "".join(events_cached).lower()


def test_stage5_pdf_disk_cache_vip_ttl_and_single_flight(tmp_path: Path):
    """阶段 5：PDF 内容寻址磁盘缓存、VIP 独立作用域与并发单飞去重。"""
    fake_pdf = b"%PDF-1.4\n" + b"0" * 2048
    call_counter = {"n": 0}

    def _slow_render(html: str, timeout_sec: int = 30):
        call_counter["n"] += 1
        time.sleep(0.15)
        return fake_pdf, "mock_chrome"

    with (
        patch.object(pdf_export_service, "_pdf_cache_dir", return_value=tmp_path),
        patch.object(pdf_export_service, "_render_uncached", side_effect=_slow_render),
    ):
        # 并发 4 个相同请求 -> 只应触发 1 次底层渲染（single-flight）
        results: list[tuple[bytes, str]] = []

        def _worker():
            results.append(pdf_export_service.render_html_to_pdf_bytes("<html><body>hello</body></html>", template_ver="classic"))

        threads = [threading.Thread(target=_worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert call_counter["n"] == 1
        assert len(results) == 4
        assert all(b == fake_pdf for b, _ in results)

        # 再次请求应直接命中磁盘缓存
        b2, eng2 = pdf_export_service.render_html_to_pdf_bytes("<html><body>hello</body></html>", template_ver="classic")
        assert b2 == fake_pdf and eng2 == "disk_cache"
        assert call_counter["n"] == 1

        # VIP 专属作用域生成独立的 vip_ 前缀缓存文件
        b_vip, eng_vip = pdf_export_service.render_html_to_pdf_bytes(
            "<html><body>hello</body></html>",
            template_ver="classic",
            client_scope="陈总",
        )
        assert b_vip == fake_pdf and eng_vip == "mock_chrome"
        assert any(p.name.startswith("vip_") for p in tmp_path.glob("*.pdf"))


def run_all() -> None:
    tests = [
        test_stage1_get_zero_network_and_zero_db_writes,
        test_stage1_historical_as_of_isolation_and_stale_macro,
        test_stage2_batch_sql_parity_with_legacy_pre_close_benchmark,
        test_stage2_industry_five_tier_coverage_grading,
        test_stage3_versioned_snapshot_custom_protection_and_early_etag_304,
        test_stage3_holiday_week_scheduler_boundary,
        test_stage4_and_stage5_compact_ai_cache_and_sse_streaming,
    ]
    for fn in tests:
        fn()
        print(f"PASS: {fn.__name__}")
    with tempfile.TemporaryDirectory() as td:
        test_stage5_pdf_disk_cache_vip_ttl_and_single_flight(Path(td))
        print("PASS: test_stage5_pdf_disk_cache_vip_ttl_and_single_flight")
    print(f"ALL {len(tests) + 1} PERIODIC V2 TESTS PASSED")


if __name__ == "__main__":
    run_all()
