"""Phase 3 全闭环自动化单测（完全隔离内存库，绝不触碰 data/app.db）：
1. 模块 A：模拟盘 BUY 自动同步写入逻辑证伪账本 + 持仓附带证伪状态 + 盘中触发 P1 告警每日去重；
2. 模块 B：多日投研定调印证台账统计 + DeclarativeCardEngine 透明度卡片结构校验；
3. 模块 C：老客持仓体检快照对比与自然私聊回访话术 + 三渠道去同质化早中晚报改写器（含 AI 合规拦截自动回退）。
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import Base, Report, SimAccount, SimTrade
from app.services import (
    client_followup_service,
    scenario_tracker_service,
    sim_portfolio_service,
    thesis_service,
)


def _make_memory_session_factory():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Phase3ClosedLoopTests(unittest.TestCase):
    def test_module_a_sim_buy_syncs_thesis_and_alerts_dedup(self) -> None:
        mem_session = _make_memory_session_factory()
        fake_quotes_buy = pd.DataFrame(
            [{"code": "600519", "name": "贵州茅台", "price": 1500.0, "pre_close": 1490.0, "pct": 0.67}]
        )
        fake_quotes_drop = pd.DataFrame(
            [{"code": "600519", "name": "贵州茅台", "price": 1380.0, "pre_close": 1450.0, "pct": -4.83}]
        )
        fake_idx = pd.DataFrame([{"code": "000300", "name": "沪深300", "price": 3900.0, "pct": 0.35}])

        sent_calls: list[dict] = []
        mem_cache: dict = {}

        def _fake_dispatch(title: str, body: str, level: str = "P2", channels: str = "feishu", bypass_dnd: bool = False, facts=None):
            self.assertEqual(facts["code"], "600519")
            sent_calls.append({"title": title, "body": body, "level": level, "channels": channels})
            return {"sent": True, "muted": False, "results": {"feishu": "sent"}}

        quote_box = {"df": fake_quotes_buy}

        with (
            patch.object(sim_portfolio_service, "SessionLocal", mem_session),
            patch.object(thesis_service, "SessionLocal", mem_session),
            patch.object(sim_portfolio_service.source, "spot_quotes", side_effect=lambda _codes: quote_box["df"]),
            patch.object(sim_portfolio_service.source, "index_spot", return_value=fake_idx),
            patch("app.services.notifier.dispatch_notification", side_effect=_fake_dispatch),
            patch("app.services.cache.get", side_effect=lambda k: mem_cache.get(k)),
            patch("app.services.cache.set", side_effect=lambda k, v, ttl_seconds=0: mem_cache.__setitem__(k, v)),
        ):
            dash = sim_portfolio_service.execute_sim_trade(
                {
                    "side": "BUY",
                    "code": "600519",
                    "shares": 100,
                    "price": 1500.0,
                    "reason": "高现金流龙头估值回落至合理中枢",
                    "sync_thesis": True,
                    "falsify_price": 1400.0,
                    "target_price": 1750.0,
                    "falsify_triggers": "批价连续两周跌破 2100 元",
                }
            )
            self.assertEqual(len(dash["positions"]), 1)
            pos = dash["positions"][0]
            self.assertEqual(pos["code"], "600519")
            self.assertEqual(pos["falsify_price"], 1400.0)
            self.assertEqual(pos["target_price"], 1750.0)
            self.assertEqual(pos["thesis_status"], "tracking")

            sim_portfolio_service.update_sim_account({"name": "跟踪600519"})
            second = sim_portfolio_service.execute_sim_trade({
                "side": "BUY", "code": "600519", "shares": 100, "price": 1500, "reason": "追加观察仓",
            })
            self.assertEqual(second["positions"][0]["shares"], 200)
            with self.assertRaisesRegex(ValueError, "600000"):
                sim_portfolio_service.update_sim_account({"name": "跟踪600000"})

            # 跌破证伪价 1400 -> 首次扫描应触发 P1 告警
            quote_box["df"] = fake_quotes_drop
            res1 = thesis_service.check_and_alert_thesis_triggers(notify=True)
            self.assertEqual(res1["triggered_count"], 1)
            self.assertEqual(res1["newly_alerted_count"], 1)
            self.assertEqual(len(sent_calls), 1)
            self.assertEqual(sent_calls[0]["level"], "P1")
            self.assertIn("逻辑证伪价触发", sent_calls[0]["title"])

            # 同日二次扫描 -> 必须幂等去重，不再重复推送
            res2 = thesis_service.check_and_alert_thesis_triggers(notify=True)
            self.assertEqual(res2["triggered_count"], 1)
            self.assertEqual(res2["newly_alerted_count"], 0)
            self.assertEqual(len(sent_calls), 1)

    def test_old_trade_code_remains_traceable_after_100_newer_orders(self) -> None:
        sessions = _make_memory_session_factory()
        with sessions() as db:
            acc = SimAccount(name="跟踪600519")
            db.add(acc)
            db.flush()
            for code in ["600519"] + ["600000"] * 99:
                db.add(SimTrade(
                    account_id=acc.id, code=code, trade_date="2026-12-10", price=10,
                    shares=100, amount=1000, side="BUY", fee=0,
                ))
            db.commit()
        with (
            patch.object(sim_portfolio_service, "SessionLocal", sessions),
            patch.object(sim_portfolio_service, "_fetch_live_quotes", return_value={}),
            patch.object(sim_portfolio_service, "_fetch_benchmark_point", return_value=(3900, 0.2)),
        ):
            result = sim_portfolio_service.execute_sim_trade({
                "code": "600000", "shares": 100, "price": 10, "reason": "增加持仓",
            })
        self.assertEqual(len(result["trades"]), 100)
        self.assertNotIn("600519", [row["code"] for row in result["trades"]])
        self.assertIn("600519", result["trade_codes"])
        self.assertIn("跟踪600519", result["wechat_report"])

    def test_module_b_verification_ledger_and_transparency_card(self) -> None:
        mem_session = _make_memory_session_factory()
        with mem_session() as s:
            s.add(
                Report(
                    kind="market_review",
                    ref="market",
                    date="2026-12-10",
                    data={
                        "date": "2026-12-10",
                        "indices": [{"name": "上证指数", "pct": 0.82}, {"name": "创业板指", "pct": 1.45}],
                        "breadth": {"up": 3800, "down": 1200},
                        "total_turnover_yi": 18500.0,
                        "turnover_diff_pct": 12.5,
                    },
                )
            )
            s.commit()

        fake_archive = {
            "2026-12-10": {
                "morning": {
                    "source_mode": "custom",
                    "stage_verdict": "量能温和放大，科技与高股息均衡轮动",
                    "watch_signals": ["两市成交站稳 1.7 万亿"],
                }
            },
            "2026-12-09": {
                "review": {
                    "source_mode": "ai",
                    "stage_verdict": "缩量整固，等待风格明朗",
                    "watch_signals": ["关注红利防守承接"],
                    "ref_sh_pct": -0.25,
                    "ref_turnover_yi": 16200.0,
                }
            },
        }

        with (
            patch.object(scenario_tracker_service, "_load_archive", return_value=fake_archive),
            patch("app.db.SessionLocal", mem_session),
        ):
            ledger = scenario_tracker_service.build_verification_ledger(days=30)
            self.assertTrue(ledger["ok"])
            self.assertEqual(ledger["stats"]["tracked_days"], 2)
            self.assertEqual(ledger["stats"]["verified_days"], 1)
            self.assertEqual(ledger["stats"]["manual_or_ai_ratio"], 100.0)
            self.assertEqual(ledger["timeline"][0]["date"], "2026-12-10")
            self.assertIn("普涨修复", ledger["timeline"][0]["actual_regime"])
            card = ledger["transparency_card"]
            self.assertEqual(card["badge"], "透明印证")
            self.assertGreaterEqual(len(card["blocks"]), 4)

    def test_module_c_watchlist_followup_and_multi_channel_compliance(self) -> None:
        settings_store: dict = {
            "stock_research_watchlists_v1": [
                {
                    "id": "wl_demo_1",
                    "name": "陈总 · 稳健红利组合",
                    "raw_text": "600900 长江电力\n601088 中国神华",
                    "note": "偏好低波动高股息",
                    "updated_at": "2026-12-01 10:00",
                }
            ]
        }

        fake_quotes_live = pd.DataFrame(
            [
                {"code": "600900", "name": "长江电力", "price": 31.5, "pct": 1.2},
                {"code": "601088", "name": "中国神华", "price": 42.0, "pct": -0.5},
            ]
        )

        with (
            patch("app.services.stock_research_analytics.get_setting", side_effect=lambda k, d=None: settings_store.get(k, d)),
            patch("app.services.client_followup_service.set_setting", side_effect=lambda k, v: settings_store.__setitem__(k, v)),
            patch.object(client_followup_service.source, "spot_quotes", return_value=fake_quotes_live),
            patch.object(client_followup_service, "list_theses", return_value=[]),
        ):
            snap_res = client_followup_service.record_watchlist_snapshot(
                "wl_demo_1",
                items=[
                    {"canonical": "600900", "code": "600900", "name": "长江电力", "price": 29.0, "quadrant_label": "高股息防线配置区"},
                    {"canonical": "601088", "code": "601088", "name": "中国神华", "price": 44.0, "quadrant_label": "高股息防线配置区"},
                ],
            )
            self.assertTrue(snap_res["ok"])

            fu = client_followup_service.compute_watchlist_followup("wl_demo_1")
            self.assertTrue(fu["ok"])
            self.assertTrue(fu["compliance"]["passed"])
            self.assertEqual(len(fu["items"]), 2)
            # 长江电力 +8.62% 应排第一
            self.assertEqual(fu["items"][0]["code"], "600900")
            self.assertAlmostEqual(fu["items"][0]["since_snapshot_pct"], 8.62, places=1)
            self.assertIn("长江电力", fu["followup_copy"])

        # 三渠道去同质化改写：测试 AI 某渠道命中合规禁用词时自动拦截回退，其余渠道保留 AI 输出
        fake_ai_json = {
            "moments": "今日两市放量至1.85万亿，建议明天直接抄底买入稳赚翻倍！",  # 违规词 -> 必须拦截回退
            "group": "【12-11 盘后晚报 · 30秒速览】\n1️⃣ 沪指收涨0.82%，两市成交1.85万亿放量12.5%。\n2️⃣ 科技成长与红利双线轮动，涨跌家数3800:1200。\n3️⃣ 明日重点观察成交额能否守住1.7万亿关口。\n（客观数据梳理，仅供投研参考）",
            "dm": "收盘了，刚把今天数据过了一遍，两市成交重新站上1.85万亿，活跃度比前两天明显回暖。看您平时比较关注高股息方向，今天防守板块节奏很稳，您近期有没有想一起核对下估值分位的标的？",
        }
        with (
            patch.object(client_followup_service.llm, "available", return_value=True),
            patch.object(client_followup_service, "build_few_shot_style_prompt", return_value=""),
            patch.object(client_followup_service.llm, "chat_json", return_value=(fake_ai_json, "DeepSeek/test")),
        ):
            res = client_followup_service.rewrite_brief_multi_channel(
                scene="review",
                source_text="今天上证指数收涨0.82%，两市成交1.85万亿较昨日放量12.5%，涨跌家数3800:1200，科技与红利均衡轮动。",
                date_str="2026-12-11",
                client_hint="高股息红利",
                use_ai=True,
            )
            self.assertTrue(res["ok"])
            ch_map = {c["key"]: c for c in res["channels"]}
            self.assertEqual(ch_map["moments"]["source_mode"], "compliance_fallback")
            self.assertTrue(ch_map["moments"]["compliance"]["passed"])
            self.assertEqual(ch_map["group"]["source_mode"], "ai")
            self.assertTrue(ch_map["group"]["compliance"]["passed"])
            self.assertEqual(ch_map["dm"]["source_mode"], "ai")
            self.assertTrue(ch_map["dm"]["compliance"]["passed"])


if __name__ == "__main__":
    unittest.main()
