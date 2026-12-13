"""PYTHONPATH=backend .venv/bin/python -m unittest discover -s backend/tests -p test_performance_foundation.py"""
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import duckdb
import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app.market_migration import MARKER, reconcile
from app.services import llm
from app.services.news_similarity import TitleIndex, bigrams


class PerformanceFoundation(unittest.TestCase):
    def test_equivalence(self):
        rng = random.Random(45)
        titles = ["", "!", "一", "一", "a12", "a12b3", "a12b", "A股：上涨！"]
        titles += ["".join(rng.choices("市场新闻0123ABC", k=12)) for _ in range(200)]
        for threshold in (0.50, 0.55):
            index = TitleIndex(threshold)
            previous = []
            for title in titles + titles[::-1]:
                grams = bigrams(title)
                duplicate = any(len(grams & p) / len(grams | p) >= threshold for p in previous)
                self.assertEqual(index.is_duplicate_or_add(title), duplicate)
                if grams and not duplicate:
                    previous.append(grams)

    def test_reconcile_rollback_and_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.duckdb"
            with duckdb.connect(str(path)) as old:
                old.execute("CREATE TABLE stocks(code VARCHAR, name VARCHAR)")
                old.execute("INSERT INTO stocks VALUES ('01','old'),('02','missing')")
                old.execute("CREATE TABLE daily_bars(code VARCHAR, date VARCHAR)")
                old.execute("INSERT INTO daily_bars VALUES ('01','2026-12-11')")
            con = sqlite3.connect(":memory:")
            self.addCleanup(con.close)
            con.executescript("""
                CREATE TABLE _store_meta(key TEXT PRIMARY KEY,value TEXT);
                INSERT INTO _store_meta VALUES('duckdb_migrated_v1','1');
                CREATE TABLE stocks(code TEXT PRIMARY KEY,name TEXT);
                INSERT INTO stocks VALUES ('01','new');
                CREATE TABLE daily_bars(code TEXT,date TEXT,PRIMARY KEY(code,date));
                CREATE TRIGGER reject BEFORE INSERT ON daily_bars BEGIN SELECT RAISE(IGNORE); END;
            """)
            with self.assertRaises(ValueError), con:
                reconcile(con, path)
            self.assertEqual(con.execute("SELECT * FROM stocks").fetchall(), [("01", "new")])
            self.assertIsNone(con.execute("SELECT value FROM _store_meta WHERE key=?", (MARKER,)).fetchone())
            con.execute("DROP TRIGGER reject")
            with con:
                self.assertEqual(reconcile(con, path), {"stocks": 1, "daily_bars": 1})
            self.assertEqual(con.execute("SELECT * FROM stocks ORDER BY code").fetchall(),
                             [("01", "new"), ("02", "missing")])
            self.assertEqual(reconcile(con, path), {})

    def test_usage_upgrade_retry_and_stream(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        sessions = sessionmaker(engine)
        with engine.begin() as conn:
            conn.exec_driver_sql("""CREATE TABLE ai_usage(id INTEGER PRIMARY KEY, ts DATETIME,
                scene TEXT,provider TEXT,model TEXT,prompt_tokens INTEGER,completion_tokens INTEGER,
                cost_cny FLOAT,ok INTEGER,error TEXT)""")
            conn.exec_driver_sql("INSERT INTO ai_usage(id) VALUES (1)")
        with patch.object(db, "engine", engine), patch.object(db, "SessionLocal", sessions):
            db.init_db()
            db.init_db()
        cfg = {"providers": {"deepseek": {"label": "test", "api_key": "mock",
               "model": "test", "base_url": "https://example.invalid"}}, "monthly_budget": 1}
        messages = [{"role": "user", "content": "private"}]
        def respond(request):
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
        with (
            httpx.Client(transport=httpx.MockTransport(respond)) as client,
            patch.object(llm, "SessionLocal", sessions),
            patch.object(llm, "get_llm_config", return_value=cfg),
            patch.object(llm, "get_http_client", return_value=client),
            patch.object(llm, "_compute_retry_wait", return_value=0),
            patch.object(llm, "_invoke_provider_once", side_effect=[
                httpx.ReadTimeout("timeout"), ("ok", 10, 2, "test")]),
        ):
            self.assertEqual(llm.chat(messages, provider="deepseek")[0], "ok")
            self.assertIn('"delta"', "".join(llm.chat_stream(messages, provider="deepseek")))
        with sessions() as session:
            old, normal, stream = session.query(db.AIUsage).order_by(db.AIUsage.id).all()
            self.assertIsNone(old.elapsed_ms)
            self.assertEqual((normal.attempts, stream.attempts), (2, 1))
            self.assertIsNone(normal.first_delta_ms)
            self.assertLessEqual(stream.first_delta_ms, stream.elapsed_ms)
            self.assertNotEqual(normal.input_digest, stream.input_digest)
            self.assertNotIn("private", normal.input_digest)

    def test_poll_records_elapsed_and_releases_lock(self):
        from datetime import datetime
        from app.services import scheduler

        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        db.TaskLog.__table__.create(engine)
        sessions = sessionmaker(engine)
        start = datetime(2026, 12, 11, 10)
        end = datetime(2026, 12, 11, 10, 0, 2)
        with (
            patch.object(scheduler, "SessionLocal", sessions),
            patch.object(scheduler, "datetime") as clock,
            patch.object(scheduler, "is_trade_date", return_value=True),
            patch.object(scheduler, "poll_telegraph_news", side_effect=[{"inserted": 2}, TimeoutError()]),
            patch.object(scheduler, "sample_intraday_markers_silent"),
            patch.object(scheduler, "_check_and_catchup_missed_sync"),
        ):
            clock.now.side_effect = [start, end, start, end]
            scheduler.poll_realtime_stream_job()
            scheduler.poll_realtime_stream_job()
        with sessions() as session:
            rows = session.query(db.TaskLog).order_by(db.TaskLog.id).all()
            self.assertEqual([r.status for r in rows], ["success", "failed"])
            self.assertTrue(all(r.finished_at - r.started_at == end - start for r in rows))
