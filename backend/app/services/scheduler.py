"""内嵌定时调度与准实时轮询服务（APScheduler）：
- 盘前（08:25）：推送盘前对客速递草稿（如已启用）
- 盘中（每 2 分钟）：准实时电报轮询 + 盘中分时异动静默采样
- 盘后（15:35）：自动执行盘后复盘数据同步与归档（含睡眠唤醒补跑）
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import desc, func, select

from ..datasource.akshare_source import source
from ..db import NewsItem, Report, SessionLocal, TaskLog
from ..market_store import market_store
from . import cache, llm
from .intraday_markers_service import sample_intraday_markers_silent
from .market_calendar import is_trade_date, latest_trade_date
from .morning_brief_service import get_morning_brief_config, send_morning_brief_email
from .news_service import poll_telegraph_news
from .review_service import build_market_review_data, generate_review_ai_report

log = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None
_sync_lock = threading.Lock()
_poll_lock = threading.Lock()
_last_catchup_attempt = {"ts": 0.0}


def _check_and_catchup_missed_sync(now: datetime) -> None:
    if _sync_lock.locked():
        return
    if time.time() - _last_catchup_attempt["ts"] < 900:
        return
    closed_td = latest_trade_date(now=now, require_closed=True)
    with SessionLocal() as s:
        row = s.execute(
            select(Report).where(Report.kind == "market_review", Report.ref == "daily", Report.date == closed_td)
        ).scalar_one_or_none()
        has_valid_review = bool(row and row.data and row.data.get("indices"))

    if not has_valid_review:
        _last_catchup_attempt["ts"] = time.time()
        log.info("检测到收盘交易日 %s 复盘尚未生成，启动自动补跑...", closed_td)
        threading.Thread(target=sync_after_market_job, kwargs={"manual": True}, daemon=True).start()


def _log_start(task_name: str) -> int:
    with SessionLocal() as s:
        rec = TaskLog(task=task_name, started_at=datetime.now(), status="running", message="正在执行...")
        s.add(rec)
        s.commit()
        return rec.id


def _log_finish(log_id: int, status: str, message: str) -> None:
    with SessionLocal() as s:
        rec = s.get(TaskLog, log_id)
        if rec:
            rec.finished_at = datetime.now()
            rec.status = status
            rec.message = message[:1000]
            s.commit()


def _log_instant(task_name: str, status: str, message: str) -> None:
    now = datetime.now()
    with SessionLocal() as s:
        s.add(TaskLog(task=task_name, started_at=now, finished_at=now, status=status, message=message[:1000]))
        s.commit()


def poll_realtime_stream_job() -> None:
    """每 2 分钟执行：准实时快讯轮询 + 盘中分时异动静默采样。"""
    if not _poll_lock.acquire(blocking=False):
        return
    try:
        now = datetime.now()
        hm = now.hour * 100 + now.minute
        if 30 <= hm <= 720:
            return

        notes: list[str] = []
        try:
            tel_res = poll_telegraph_news()
            if tel_res.get("inserted", 0) > 0:
                notes.append(f"新增电报 {tel_res['inserted']} 条")
        except Exception as e:
            log.warning("准实时电报轮询异常: %s", e)

        today_str = now.strftime("%Y-%m-%d")
        in_trading_hours = is_trade_date(today_str) and ((925 <= hm <= 1135) or (1300 <= hm <= 1505))
        if in_trading_hours:
            sample_intraday_markers_silent()

        if notes:
            _log_instant("准实时轮询(2m)", "success", " | ".join(notes))

        _check_and_catchup_missed_sync(now)
        if is_trade_date(today_str) and 810 <= hm <= 925:
            try:
                from .morning_news_curator import get_curated_morning_news_with_status
                get_curated_morning_news_with_status(limit=30, force=False, allow_sync_ai=False)
            except Exception as e:
                log.debug("盘前新闻预热跳过: %s", e)
        if is_trade_date(today_str) and 825 <= hm <= 925:
            mb_cfg = get_morning_brief_config()
            if mb_cfg.get("auto_email_enabled") and mb_cfg.get("last_sent_date") != today_str:
                threading.Thread(target=morning_brief_push_job, daemon=True).start()
    finally:
        _poll_lock.release()


def morning_brief_push_job() -> None:
    try:
        res = send_morning_brief_email(manual=False)
        if res.get("ok"):
            _log_instant("盘前速递自动邮件(08:25)", "success", f"已发送 {res.get('date')} 盘前对客晨报草稿至邮箱")
    except Exception as e:
        log.warning("盘前速递自动邮件任务异常: %s", e)


def sync_after_market_job(manual: bool = False) -> dict[str, Any]:
    """精简版盘后同步流水线：盘后复盘快照 -> 最新快讯同步 -> 过期缓存清理。"""
    if not _sync_lock.acquire(blocking=False):
        return {"status": "running", "message": "已有同步任务正在运行中，请稍候查看日志"}

    task_title = "手动全量同步" if manual else "盘后定时同步(15:35)"
    log_id = _log_start(task_title)
    try:
        today_str = datetime.now().strftime("%Y-%m-%d")
        if not manual and not is_trade_date(today_str):
            msg = f"{today_str} 为非交易日，定时任务自动跳过"
            _log_finish(log_id, "skipped", msg)
            return {"status": "skipped", "message": msg}

        ref_date = latest_trade_date()
        steps_done: list[str] = []

        review = build_market_review_data(ref_date, force=True)
        steps_done.append(f"盘后复盘({ref_date}, 情绪{review['sentiment']['temperature']}℃)")

        try:
            tel_r = poll_telegraph_news()
            steps_done.append(f"快讯+{tel_r.get('inserted', 0)}")
        except Exception as e:
            log.warning("盘后快讯同步异常: %s", e)

        cfg = llm.get_llm_config(masked=False)
        if cfg.get("auto_review_ai") and llm.available("market_review"):
            try:
                rep = generate_review_ai_report(ref_date, force=False)
                steps_done.append(f"AI复盘({rep.get('model')})")
            except Exception as e:
                steps_done.append(f"AI复盘跳过({e})")

        cleaned = cache.cleanup(max_age_days=7)
        if cleaned:
            steps_done.append(f"清理过期缓存({cleaned}个)")

        summary = " | ".join(steps_done)
        _log_finish(log_id, "success", summary)
        return {"status": "success", "message": summary, "benchmark_date": ref_date}
    except Exception as e:  # noqa: BLE001
        err_msg = f"{type(e).__name__}: {e}"
        _log_finish(log_id, "failed", err_msg)
        return {"status": "failed", "message": err_msg}
    finally:
        _sync_lock.release()


def trigger_background_sync(manual: bool = True) -> dict[str, str]:
    if _sync_lock.locked():
        return {"status": "running", "message": "同步任务已在后台运行中"}
    t = threading.Thread(target=sync_after_market_job, kwargs={"manual": manual}, daemon=True)
    t.start()
    return {"status": "started", "message": "已在后台启动盘后复盘与快讯同步"}


def _initial_warmup_worker() -> None:
    try:
        _check_and_catchup_missed_sync(datetime.now())
        with SessionLocal() as s:
            news_n = int(s.execute(select(func.count(NewsItem.id))).scalar() or 0)
        if news_n == 0:
            poll_telegraph_news()
    except Exception as e:
        log.debug("启动预热跳过: %s", e)


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return
    _scheduler = BackgroundScheduler(
        timezone="Asia/Shanghai",
        job_defaults={"coalesce": True, "misfire_grace_time": 28800},
    )
    _scheduler.add_job(
        sync_after_market_job,
        trigger="cron",
        day_of_week="mon-fri",
        hour=15,
        minute=35,
        id="daily_post_market_sync",
        replace_existing=True,
    )
    _scheduler.add_job(
        poll_realtime_stream_job,
        trigger="interval",
        minutes=2,
        id="quasi_realtime_stream_2m",
        replace_existing=True,
    )
    _scheduler.add_job(
        morning_brief_push_job,
        trigger="cron",
        day_of_week="mon-fri",
        hour=8,
        minute=25,
        id="morning_client_brief_0825",
        replace_existing=True,
    )
    _scheduler.start()
    threading.Thread(target=_initial_warmup_worker, daemon=True).start()
    log.info("APScheduler 精简调度器已启动（盘前08:25 + 2分钟快讯轮询 + 盘后15:35同步）")


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)


def get_scheduler_status(limit: int = 25) -> dict[str, Any]:
    jobs = []
    if _scheduler and _scheduler.running:
        for j in _scheduler.get_jobs():
            jobs.append({
                "id": j.id,
                "next_run_time": j.next_run_time.strftime("%Y-%m-%d %H:%M:%S") if j.next_run_time else "",
            })
    with SessionLocal() as s:
        rows = s.execute(select(TaskLog).order_by(desc(TaskLog.id)).limit(limit)).scalars().all()
        logs = [
            {
                "id": r.id,
                "task": r.task,
                "started_at": r.started_at.strftime("%Y-%m-%d %H:%M:%S") if r.started_at else "",
                "finished_at": r.finished_at.strftime("%Y-%m-%d %H:%M:%S") if r.finished_at else "",
                "status": r.status,
                "message": r.message or "",
            }
            for r in rows
        ]
    return {
        "scheduler_running": bool(_scheduler and _scheduler.running),
        "sync_in_progress": _sync_lock.locked(),
        "jobs": jobs,
        "logs": logs,
    }
