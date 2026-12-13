"""离线回归：盘中简报 P1 缓存键刷新 + 盘后催化全时段不截断。"""
import unittest
from unittest.mock import patch

from app.services import cache, intraday_brief_curator as brief, review_catalyst_service as catalyst


class CatalystAndBriefCacheTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(cache.invalidate_prefix, "intraday:curated_flash:v7:2026-12-11:")

    def test_intraday_cache_ignores_new_p2_but_refreshes_on_new_p1(self):
        base_cands = [
            {"id": 100, "pub_time": "2026-12-11 10:02:00", "time": "12-11 10:02",
             "level": "P2", "sentiment": "中性", "source": "财联社", "title": "普通行业动态一。"},
        ]
        with_p2 = base_cands + [
            {"id": 101, "pub_time": "2026-12-11 10:05:00", "time": "12-11 10:05",
             "level": "P2", "sentiment": "中性", "source": "财联社", "title": "普通行业动态二。"},
        ]
        with_p1 = with_p2 + [
            {"id": 102, "pub_time": "2026-12-11 10:08:00", "time": "12-11 10:08",
             "level": "P1", "sentiment": "利好", "source": "财联社", "title": "央行宣布重磅流动性政策。"},
        ]
        window = ("2026-12-10 15:00:00", "2026-12-11 10:10:59")
        indices = [{"name": "上证指数", "pct": 0.6}]
        me = {"up_ratio_pct": 62.0}
        vp = {"vol_diff_pct": 8.0}
        ss = {"scissors_pct": 0.2}
        up_sec = [{"name": "半导体"}]
        down_sec = [{"name": "煤炭"}]

        calls = {"n": 0}

        def fake_ai(cands, market_ctx, rule_badge, win, limit):
            calls["n"] += 1
            return True, [cands[-1]], dict(rule_badge), f"定调{calls['n']}", "变量", ["信号"], "标题"

        with (
            patch.object(brief, "_collect_intraday_candidates", side_effect=[
                (base_cands, 100, window),
                (with_p2, 101, window),
                (with_p1, 102, window),
            ]),
            patch.object(brief, "_ai_curate_single_pass", side_effect=fake_ai),
            patch.object(brief, "get_setting", return_value=None),
            patch.object(brief, "set_setting"),
            patch.object(brief.llm, "available", return_value=True),
            patch.object(brief.llm, "check_scene_daily_quota", return_value=True),
        ):
            r1 = brief.curate_intraday_flash_brief("2026-12-11", "10:05", indices, me, vp, ss, up_sec, down_sec, allow_sync_ai=True)
            r2 = brief.curate_intraday_flash_brief("2026-12-11", "10:07", indices, me, vp, ss, up_sec, down_sec, allow_sync_ai=True)
            r3 = brief.curate_intraday_flash_brief("2026-12-11", "10:10", indices, me, vp, ss, up_sec, down_sec, allow_sync_ai=True)

        self.assertEqual(calls["n"], 2)
        self.assertEqual(r1["stage_verdict"], "定调1")
        self.assertEqual(r2["stage_verdict"], "定调1")
        self.assertEqual(r3["stage_verdict"], "定调2")
        self.assertEqual(r3["catalysts"][0]["id"], 102)

    def test_review_catalyst_keeps_full_session_clusters_and_alignment(self):
        # 构造 260 条彼此不重复的全时段快讯（用独立哈希串避免二元组偶发重合），验证不再被硬截断到 18 条
        import hashlib
        items = [
            {
                "id": i + 1,
                "pub_time": f"2026-12-11 {9 + (i // 60):02d}:{i % 60:02d}",
                "hour": f"{9 + (i // 60):02d}",
                "source": "财联社电报",
                "level": "P1" if i == 5 else "P2",
                "sentiment": "中性",
                "title": hashlib.sha256(f"event-{i}".encode()).hexdigest()[:16],
                "detail": "",
            }
            for i in range(260)
        ]
        # 额外加入一条紧邻 10:10 拐点前的快讯
        items.append({
            "id": 999,
            "pub_time": "2026-12-11 10:02",
            "hour": "10",
            "source": "财联社电报",
            "level": "P2",
            "sentiment": "利好",
            "title": "盘中突发专项政策窗口打开",
            "detail": "",
        })
        fake_pts = [{"time": "10:10", "min": 610, "label": "同步拉升"}]
        with patch.object(catalyst, "_load_intraday_turning_points", return_value=fake_pts):
            picked, pts = catalyst._cluster_and_align_news(items, "2026-12-11", max_clusters=500)

        self.assertEqual(len(picked), 261)
        self.assertEqual(len(pts), 1)
        aligned = [x for x in picked if x["id"] == 999]
        self.assertEqual(len(aligned), 1)
        self.assertIn("对齐10:10同步拉升", aligned[0]["aligned_tag"])


if __name__ == "__main__":
    unittest.main()
