"""内嵌定时调度与准实时轮询服务（APScheduler）：
- 盘前（08:25）：推送盘前对客速递草稿（如已启用）
- 盘中（每 2 分钟）：准实时电报轮询 + 盘中分时异动静默采样
- 盘后（15:35）：自动执行盘后复盘数据同步与归档（含睡眠唤醒补跑）
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait as futures_wait
from datetime import datetime
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import desc, func, select

from ..datasource.akshare_source import source
from ..db import NewsItem, Report, SessionLocal, TaskLog
from ..market_store import market_store
from . import cache, llm
from .intraday_markers_service import sample_intraday_markers_silent
from .ipo_radar_service import get_ipo_radar_config, send_weekly_ipo_push
from .market_calendar import is_trade_date, latest_trade_date
from .morning_brief_service import get_morning_brief_config, send_morning_brief_email
from .news_service import flush_p2_alert_digest, poll_telegraph_news
from .review_service import build_market_review_data, generate_review_ai_report

log = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None
_sync_lock = threading.Lock()
_poll_lock = threading.Lock()
_last_catchup_attempt = {"ts": 0.0}
_last_offhours_telegraph_ts = {"ts": 0.0}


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


def _log_instant(task_name: str, status: str, message: str, *, started_at: datetime | None = None) -> None:
    now = datetime.now()
    with SessionLocal() as s:
        s.add(TaskLog(task=task_name, started_at=started_at or now, finished_at=now, status=status, message=message[:1000]))
        s.commit()


def poll_realtime_stream_job() -> None:
    """动态节流准实时轮询：交易时段 2 分钟、非交易时段 10 分钟、夜间休眠。"""
    if not _poll_lock.acquire(blocking=False):
        return
    notes: list[str] = []
    failure = ""
    now = datetime.now()
    try:
        hm = now.hour * 100 + now.minute
        if hm >= 2345 or hm <= 720:
            return

        today_str = now.strftime("%Y-%m-%d")
        is_td = is_trade_date(today_str)
        in_active_window = is_td and (730 <= hm <= 1530)

        now_ts = time.time()
        should_poll_news = in_active_window or (now_ts - _last_offhours_telegraph_ts["ts"] >= 600)
        if should_poll_news:
            if not in_active_window:
                _last_offhours_telegraph_ts["ts"] = now_ts
            try:
                tel_res = poll_telegraph_news()
                if tel_res.get("inserted", 0) > 0:
                    notes.append(f"新增电报 {tel_res['inserted']} 条")
            except Exception as e:
                log.warning("准实时电报轮询异常: %s", e)
                failure = type(e).__name__

        in_trading_hours = is_td and ((925 <= hm <= 1135) or (1300 <= hm <= 1505))
        if in_trading_hours:
            sample_intraday_markers_silent()

        _check_and_catchup_missed_sync(now)
        if is_td and 810 <= hm <= 925:
            try:
                from .morning_news_curator import get_curated_morning_news_with_status
                get_curated_morning_news_with_status(limit=30, force=False, allow_sync_ai=False)
            except Exception as e:
                log.debug("盘前新闻预热跳过: %s", e)
        if is_td and 825 <= hm <= 925:
            mb_cfg = get_morning_brief_config()
            if mb_cfg.get("auto_email_enabled") and mb_cfg.get("last_sent_date") != today_str:
                threading.Thread(target=morning_brief_push_job, daemon=True).start()
    except Exception as exc:
        failure = type(exc).__name__
        raise
    finally:
        try:
            if failure or notes:
                _log_instant("准实时轮询", "failed" if failure else "success",
                             failure or " | ".join(notes), started_at=now)
        except Exception:
            log.warning("准实时轮询计时写入失败", exc_info=True)
        finally:
            _poll_lock.release()


def morning_brief_push_job() -> None:
    try:
        res = send_morning_brief_email(manual=False)
        if res.get("ok"):
            _log_instant("盘前速递自动邮件(08:25)", "success", f"已发送 {res.get('date')} 盘前对客晨报草稿至邮箱")
    except Exception as e:
        log.warning("盘前速递自动邮件任务异常: %s", e)
    try:
        d_res = flush_p2_alert_digest(slot_label="盘前08:25")
        if d_res.get("sent"):
            _log_instant("P2快讯汇总(08:25)", "success", f"已合并推送 {d_res.get('count')} 条重点快讯")
    except Exception as e:
        log.debug("盘前 P2 汇总跳过: %s", e)


def midday_p2_digest_job() -> None:
    try:
        d_res = flush_p2_alert_digest(slot_label="午间11:35")
        if d_res.get("sent"):
            _log_instant("P2快讯汇总(11:35)", "success", f"已合并推送 {d_res.get('count')} 条重点快讯")
    except Exception as e:
        log.debug("午间 P2 汇总跳过: %s", e)


def weekly_ipo_push_job() -> None:
    try:
        cfg = get_ipo_radar_config()
        if not cfg.get("auto_sunday_push", True):
            return
        res = send_weekly_ipo_push(manual=False)
        if res.get("ok") and not res.get("skipped"):
            _log_instant("每周打新雷达自动推送(周日20:00)", "success", f"已推送 {res.get('week_label')} 跨市场打新汇总")
    except Exception as e:
        log.warning("每周打新雷达自动推送异常: %s", e)


def periodic_weekly_auto_job() -> None:
    try:
        from .periodic_report_service import run_scheduled_periodic_report

        res = run_scheduled_periodic_report(granularity="weekly", manual=False)
        if res.get("ok") and not res.get("skipped"):
            pushed = ",".join(res.get("pushed") or []) or "本地草稿"
            _log_instant("每周战略研报自动成稿(周五15:50)", "success", f"已完成 {res.get('period_key_date')} 周报成稿（推送：{pushed}）")
    except Exception as e:
        log.warning("每周战略研报自动成稿异常: %s", e)


def periodic_monthly_auto_job() -> None:
    try:
        from .periodic_report_service import run_scheduled_periodic_report

        res = run_scheduled_periodic_report(granularity="monthly", manual=False)
        if res.get("ok") and not res.get("skipped"):
            pushed = ",".join(res.get("pushed") or []) or "本地草稿"
            _log_instant("月度战略研报自动成稿(月末16:00)", "success", f"已完成 {res.get('period_key_date')} 月报成稿（推送：{pushed}）")
    except Exception as e:
        log.warning("月度战略研报自动成稿异常: %s", e)


def sync_after_market_job(manual: bool = False, aux_timeout_sec: float = 25.0) -> dict[str, Any]:
    """精简版盘后同步流水线：盘后复盘快照 -> 宏观/快讯/模拟盘并发非阻塞 -> 过期缓存清理。"""
    if not _sync_lock.acquire(blocking=False):
        return {"status": "running", "message": "已有同步任务正在运行中，请稍候查看日志"}

    task_title = "手动全量同步" if manual else "盘后定时同步(15:35)"
    log_id = _log_start(task_title)
    t_job0 = time.monotonic()
    try:
        today_str = datetime.now().strftime("%Y-%m-%d")
        if not manual and not is_trade_date(today_str):
            msg = f"{today_str} 为非交易日，定时任务自动跳过"
            _log_finish(log_id, "skipped", msg)
            return {"status": "skipped", "message": msg}

        ref_date = latest_trade_date()
        steps_done: list[str] = []

        def _run_macro():
            from .periodic_data_ledger import sync_macro_and_erp_ledger
            return sync_macro_and_erp_ledger(force=False)

        def _run_sim_nav():
            from .sim_portfolio_service import get_portfolio_dashboard
            return get_portfolio_dashboard(persist_nav=True)

        def _timed(fn, *args, **kwargs):
            t0 = time.monotonic()
            return fn(*args, **kwargs), round(time.monotonic() - t0, 1)

        pool = ThreadPoolExecutor(max_workers=4)
        try:
            fut_review = pool.submit(_timed, build_market_review_data, ref_date, True)
            fut_macro = pool.submit(_timed, _run_macro)
            fut_news = pool.submit(_timed, poll_telegraph_news)
            fut_sim = pool.submit(_timed, _run_sim_nav)

            review, rev_s = fut_review.result()
            steps_done.append(f"盘后复盘({ref_date}, 情绪{review['sentiment']['temperature']}℃, {rev_s:.1f}s)")

            rem = max(0.2, float(aux_timeout_sec) - (time.monotonic() - t_job0))
            done_aux, _ = futures_wait({fut_macro, fut_news, fut_sim}, timeout=rem)

            if fut_macro in done_aux:
                try:
                    m_res, m_s = fut_macro.result()
                    steps_done.append(f"宏观与ERP台账({len(m_res.get('synced') or [])}项更新, {m_s:.1f}s)")
                except Exception as e:
                    log.warning("盘后宏观与ERP台账同步异常: %s", e)
            else:
                fut_macro.cancel()
                steps_done.append(f"宏观与ERP台账(超时跳过>{aux_timeout_sec:g}s)")
                log.warning("盘后宏观与ERP台账同步超时跳过 (>%gs)", aux_timeout_sec)

            if fut_news in done_aux:
                try:
                    tel_r, n_s = fut_news.result()
                    steps_done.append(f"快讯+{tel_r.get('inserted', 0)}({n_s:.1f}s)")
                except Exception as e:
                    log.warning("盘后快讯同步异常: %s", e)
            else:
                fut_news.cancel()
                steps_done.append(f"快讯(超时跳过>{aux_timeout_sec:g}s)")
                log.warning("盘后快讯同步超时跳过 (>%gs)", aux_timeout_sec)

            if fut_sim in done_aux:
                try:
                    sim_res, s_s = fut_sim.result()
                    nav = sim_res.get("account", {}).get("nav")
                    if nav is not None:
                        steps_done.append(f"模拟盘净值({nav:.4f}, {s_s:.1f}s)")
                except Exception as e:
                    log.warning("盘后模拟盘净值快照异常: %s", e)
            else:
                fut_sim.cancel()
                steps_done.append(f"模拟盘净值(超时跳过>{aux_timeout_sec:g}s)")
                log.warning("盘后模拟盘净值快照超时跳过 (>%gs)", aux_timeout_sec)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        cfg = llm.get_llm_config(masked=False)
        if cfg.get("auto_review_ai") and llm.available("market_review"):
            # 将耗时的 AI 复盘生成解耦到后台守护线程，主同步流水线不阻塞等待 LLM
            def _bg_review_ai(d_str: str) -> None:
                try:
                    rep = generate_review_ai_report(d_str, force=False)
                    log.info("后台异步 AI 复盘完成(%s): %s", d_str, rep.get("model"))
                except Exception as exc:
                    log.warning("后台异步 AI 复盘跳过(%s): %s", d_str, exc)

            threading.Thread(target=_bg_review_ai, args=(ref_date,), daemon=True).start()
            steps_done.append("AI复盘(已转后台异步)")

        # 顺带后台预热四维下周作战日历（6h 持久化）+ 事件驱动预计算周报/月报版本化事实快照
        def _bg_cal_and_periodic_preheat() -> None:
            try:
                from .unified_calendar_service import get_unified_combat_calendar
                get_unified_combat_calendar(days_ahead=10, force=False)
            except Exception:
                pass
            try:
                from .periodic_report_service import precompute_periodic_snapshots
                precompute_periodic_snapshots(granularities=("weekly", "monthly"))
            except Exception as exc:
                log.debug("盘后周期事实快照预计算跳过: %s", exc)

        threading.Thread(target=_bg_cal_and_periodic_preheat, daemon=True).start()

        try:
            d_res = flush_p2_alert_digest(slot_label="盘后15:35")
            if d_res.get("sent"):
                steps_done.append(f"P2汇总({d_res.get('count')}条)")
        except Exception as e:
            log.debug("盘后 P2 汇总跳过: %s", e)

        cleaned = cache.cleanup(max_age_days=2, max_files=200)
        pruned = cache.prune_app_db_bloat()
        pruned_total = sum(pruned.values())
        if cleaned or pruned_total:
            steps_done.append(f"清理缓存({cleaned}条)与旧日志/电报({pruned_total}条)")

        steps_done.append(f"总耗时{time.monotonic() - t_job0:.1f}s")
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
        cache.cleanup(max_age_days=2, max_files=200)
        cache.prune_app_db_bloat()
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
    _scheduler.add_job(
        midday_p2_digest_job,
        trigger="cron",
        day_of_week="mon-fri",
        hour=11,
        minute=35,
        id="midday_p2_digest_1135",
        replace_existing=True,
    )
    _scheduler.add_job(
        weekly_ipo_push_job,
        trigger="cron",
        day_of_week="sun",
        hour=20,
        minute=0,
        id="weekly_ipo_sunday_2000",
        replace_existing=True,
    )
    _scheduler.add_job(
        periodic_weekly_auto_job,
        trigger="cron",
        day_of_week="mon-fri",
        hour=15,
        minute=50,
        id="periodic_weekly_fri_1550",
        replace_existing=True,
    )
    _scheduler.add_job(
        periodic_monthly_auto_job,
        trigger="cron",
        day_of_week="mon-fri",
        day="25-31",
        hour=16,
        minute=0,
        id="periodic_monthly_eom_1600",
        replace_existing=True,
    )
    _scheduler.add_job(
        sync_lhb_daily_job,
        trigger="cron",
        day_of_week="mon-fri",
        hour=17,
        minute=15,
        id="lhb_daily_sync_1715",
        replace_existing=True,
    )
    _scheduler.start()
    threading.Thread(target=_initial_warmup_worker, daemon=True).start()
    log.info("APScheduler 调度器已启动（盘前08:25 + 2分钟快讯 + 盘后15:35 + 周五15:50周报 + 月末16:00月报 + 17:15龙虎榜 + 周日20:00打新）")


def sync_lhb_daily_job() -> dict[str, Any]:
    """每个交易日 17:15 自动拉取交易所龙虎榜明细与机构席位统计，按行业上卷并持久化至 market.db。"""
    today_s = datetime.now().strftime("%Y-%m-%d")
    if not is_trade_date(today_s):
        return {"status": "skipped", "message": f"{today_s} 非交易日"}
    log_id = _log_start("龙虎榜定时同步(17:15)")
    try:
        from .lhb_service import get_daily_lhb_summary
        res = get_daily_lhb_summary(today_s, force=True)
        if res.get("available"):
            msg = f"{today_s} 入库 {res.get('stock_count', 0)} 只标的 | 净买 {res.get('total_net_yi', 0):+.2f} 亿 | 机构 {res.get('jg_net_yi', 0):+.2f} 亿"
            _log_finish(log_id, "success", msg)
            return {"status": "success", "message": msg}
        msg = str(res.get("status_note") or "暂未披露")
        _log_finish(log_id, "skipped", msg)
        return {"status": "skipped", "message": msg}
    except Exception as e:  # noqa: BLE001
        err_msg = f"{type(e).__name__}: {e}"
        _log_finish(log_id, "failed", err_msg)
        return {"status": "failed", "message": err_msg}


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
