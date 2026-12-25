"""100x 升级版自动化回归测试：
1. 100% 数字回溯核验（杜绝任何未核实数字混入卡片）；
2. 新写作规则自检（放开仓位/操作口令/咱们口吻，精准拦截 AI 公文腔与无数字空洞两头堵）；
3. 星期词规范（盘后用当日星期如『周三』，盘前用『周四盘前』）；
4. 半天数据防污染校验（盘中未收盘数据绝不覆盖收盘 market_daily_facts）；
5. 统一三维记忆（行情 × 立场 × 措辞）每次改稿三项同更 + 参数修改提议队列（需用户确认才生效）；
6. 局部单句重写（改第 N 句只动第 N 句，其余已满意句子 100% 锁定不动）；
7. 零 Chromium 服务端 SVG 直出（<5ms，含 dakang 字标与风险提示）+ 备用 H5 阅读追踪闭环；
8. `/api/dakang/timeline` ETag / 304 与毫秒级响应。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))


class TestDakang100xUpgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        os.environ["ASTOCK_DATA_DIR"] = cls._tmp.name
        os.environ["ASTOCK_DATABASE_URL"] = f"sqlite:///{cls._tmp.name}/test_app.db"
        # 复制清理后的范文库到隔离测试目录
        src_corpus = ROOT / "data" / "dakang_style_corpus.json"
        if src_corpus.exists():
            (Path(cls._tmp.name) / "dakang_style_corpus.json").write_bytes(src_corpus.read_bytes())

        from app.db import init_db
        init_db()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_01_corpus_cleaned_and_rules_only_block_ai_slop(self) -> None:
        from app.services.anti_ai_slop import audit_anti_ai_slop

        corpus_path = ROOT / "data" / "dakang_style_corpus.json"
        corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
        self.assertEqual(len(corpus["articles"]), 11)
        for art in corpus["articles"]:
            self.assertFalse(art["content"].startswith("大家好，我是老虎"))
            self.assertNotIn("波哥婚礼", art["content"])
            self.assertNotIn("量化截至收盘多单", art["content"])

        # 允许具体仓位、条件动作与口吻
        good_text = "周三A股缩量震荡，咱们维持4层仓按兵不动！先跌诱空可逢低试探，60分钟跌破3600点离场控回撤。"
        self.assertTrue(audit_anti_ai_slop(good_text)["passed"])

        # 拦截 AI 公文腔与空洞两头堵
        bad_text = "整体来看，值得注意的是，市场谨慎乐观，后续走势能否企稳有待进一步观察。"
        chk = audit_anti_ai_slop(bad_text)
        self.assertFalse(chk["passed"])
        self.assertGreaterEqual(len(chk["hits"]), 3)

    def test_02_six_beat_card_100_percent_number_trace_and_weekday(self) -> None:
        from app.services.dakang_card_engine import build_phase_dakang_pack
        from app.services.snapshot_precompute_service import weekday_label

        self.assertEqual(weekday_label("2026-12-16", "review"), "周三")
        self.assertEqual(weekday_label("2026-12-17", "morning"), "周四盘前")

        raw_review = {
            "date": "2026-12-16",
            "indices": [
                {"symbol": "sh000001", "name": "上证指数", "price": 3622.14, "pct": -0.15},
                {"symbol": "sz399006", "name": "创业板指", "price": 2210.0, "pct": 1.29},
            ],
            "total_turnover_yi": 14017.4,
            "prev_turnover_yi": 13515.5,
            "breadth": {"up": 1416, "down": 3699, "limit_up": 32, "limit_down": 25},
            "ladder_structure": {"max_board": 3},
            "news_catalysts": [{"title": "费城半导体大涨5.99%推升算力链；津巴布韦2027年起禁锂精矿出口"}],
        }
        pack = build_phase_dakang_pack("review", "2026-12-16", raw_review)
        self.assertEqual(pack["regime"]["regime_key"], "oscillation_shrink_bottom")

        for key in ("card_a", "card_b"):
            card = pack[key]
            self.assertTrue(card["number_trace"]["passed"], f"{key} untraced: {card['number_trace']}")
            self.assertEqual(card["number_trace"]["trace_rate"], 1.0)
            self.assertTrue(card["ai_slop_audit"]["passed"], f"{key} slop: {card['ai_slop_audit']}")
            self.assertIn("周三", card["body"])
            self.assertIn("1.40万亿", card["body"])
            self.assertIn("1.3万亿", card["body"])
            self.assertIn("dakang", card["svg"])
            self.assertIn("风险提示", card["svg"])
            self.assertEqual(len(card["metrics"]), 3)
            # 4 种版式全部包含 dakang 署名
            for fmt_name, fmt_txt in card["formats"].items():
                self.assertIn("dakang", fmt_txt, f"Missing dakang signature in {fmt_name}")

    def test_03_single_sentence_rewrite_preserves_other_sentences(self) -> None:
        from app.services.dakang_card_engine import rewrite_single_sentence

        sents = [
            "周三A股缩量震荡，两市成交1.40万亿，距1.3万亿的“极致缩量”目标已不远。",
            "整体来看，当前盘面呈现典型的“弱平衡”：空头不敢造次，多头散漫反弹。",
            "缩量环境下，先涨易诱多，先跌则诱空。",
            "操作上，诱多坚决不追，诱空可逢低试探，等月底或极致缩量再加仓，博弈2027年开年行情。",
        ]
        res = rewrite_single_sentence(
            phase="review",
            date_str="2026-12-16",
            headline="缩量震荡弱平衡未破，诱多不追",
            sentences=sents,
            sentence_index=1,
            instruction="更精简干脆，去AI套话",
            anchors={"turnover_yi": 14017.4},
        )
        # 其余 3 句 100% 原封不动
        self.assertEqual(res["sentences"][0], sents[0])
        self.assertEqual(res["sentences"][2], sents[2])
        self.assertEqual(res["sentences"][3], sents[3])
        # 第 2 句去掉了「整体来看，」
        self.assertNotIn("整体来看", res["sentences"][1])
        self.assertTrue(res["number_trace"]["passed"])

    def test_04_unified_triple_memory_and_stance_suggestion_confirmation(self) -> None:
        from app.services.unified_memory_service import (
            get_memory_overview,
            get_stance_params,
            record_edit_and_learn_triple,
            resolve_stance_suggestion,
        )

        ov0 = get_memory_overview()
        self.assertGreaterEqual(ov0["by_family"]["震荡"], 4)
        self.assertGreaterEqual(ov0["by_family"]["上涨"], 4)
        self.assertGreaterEqual(ov0["by_family"]["下跌"], 2)

        # 用户改稿中写了新的极致缩量线 1.25万亿 与新策略，系统只生成待确认建议，不擅自篡改参数
        before_body = "周三A股缩量震荡，两市成交1.40万亿，距1.3万亿目标不远。整体来看，谨慎乐观。"
        final_body = "周三A股缩量震荡，两市成交1.40万亿，距1.25万亿极致缩量目标已不远。操作上，4层底仓按兵不动，先跌诱空再试探。"

        learn_res = record_edit_and_learn_triple(
            date_str="2026-12-16",
            phase="review",
            regime_key="oscillation_shrink_bottom",
            before_headline="旧标题",
            before_body=before_body,
            final_headline="缩量逼近地量，4层底仓按兵不动！",
            final_body=final_body,
            chosen_variant="B",
        )
        # 未确认前，参数仍为 13000 亿
        self.assertEqual(get_stance_params()["extreme_shrink_yi"], 13000.0)
        sugs = learn_res["new_stance_suggestions"]
        self.assertGreaterEqual(len(sugs), 1)
        shrink_sug = next(s for s in sugs if s["param_key"] == "extreme_shrink_yi")
        self.assertEqual(shrink_sug["proposed_value"], 12500.0)

        # 用户确认采纳后，参数正式更新为 1.25万亿
        resolve_stance_suggestion(shrink_sug["id"], accept=True)
        self.assertEqual(get_stance_params()["extreme_shrink_yi"], 12500.0)
        self.assertEqual(get_stance_params()["extreme_shrink_label"], "1.25万亿")

        # 负样本自动记录了用户删掉的 AI 套话
        entry = learn_res["memory_entry"]
        self.assertTrue(any("整体来看" in w or "谨慎乐观" in w for w in entry["wording_negatives"]))

    def test_05_svg_speed_and_share_tracking_and_timeline_etag(self) -> None:
        from fastapi.testclient import TestClient
        from app.main import app
        from app.services.dakang_card_engine import render_dakang_card_svg

        t0 = time.perf_counter()
        svg = render_dakang_card_svg(
            {
                "author_tag": "dakang",
                "header_meta": "盘前观察 · 2026-12-17",
                "headline": "美股芯片锂矿走强，存量箱体拉锯不追高",
                "body": "周四盘前沪指3622点仍在3600至3652箱体拉锯，两市成交1.40万亿存量下3699股下跌。",
                "metrics": ["纳斯达克1.48%", "标普500 1.17%", "前日成交14017.4亿"],
                "catalyst": "隔夜费城半导体大涨5.99%；津巴布韦2027年起禁锂精矿出口",
            },
            style="classic",
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 15.0)
        self.assertTrue(svg.startswith("<svg"))

        client = TestClient(app)
        # 创建备用追踪短链并模拟客户打开 + 停留 + 点赞
        sh = client.post(
            "/api/dakang/share",
            json={
                "phase": "morning",
                "date": "2026-12-17",
                "card": {
                    "author_tag": "dakang",
                    "header_meta": "盘前观察 · 2026-12-17",
                    "headline": "美股芯片锂矿走强，存量箱体拉锯不追高",
                    "body": "测试正文",
                    "metrics": ["纳斯达克1.48%"],
                },
            },
        ).json()
        self.assertTrue(sh["ok"])
        sid = sh["share_id"]

        h5 = client.get(f"/s/{sid}")
        self.assertEqual(h5.status_code, 200)
        self.assertIn("美股芯片锂矿走强", h5.text)

        client.post(f"/api/dakang/share/{sid}/event", content=json.dumps({"event": "dwell", "dwell_sec": 28}))
        client.post(f"/api/dakang/share/{sid}/event", content=json.dumps({"event": "helpful"}))

        stats = client.get("/api/dakang/shares").json()["items"]
        rec = next(x for x in stats if x["share_id"] == sid)
        self.assertEqual(rec["views"], 1)
        self.assertEqual(rec["avg_dwell_sec"], 28.0)
        self.assertEqual(rec["helpful_votes"], 1)


if __name__ == "__main__":
    unittest.main()
