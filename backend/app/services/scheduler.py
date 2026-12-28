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


def pregen_morning_0800_job() -> None:
    try:
        from .snapshot_precompute_service import run_scheduled_pregeneration
        res = run_scheduled_pregeneration("morning")
        if res.get("ok") and not res.get("skipped"):
            _log_instant("第一幕·盘前设锚预生成(08:00)", "success", f"已预制 {res.get('date')} 盘前设锚单卡（{res.get('elapsed_s')}s）")
    except Exception as e:
        log.warning("盘前08:00预生成异常: %s", e)


def pregen_midday_1130_job() -> None:
    try:
        from .snapshot_precompute_service import run_scheduled_pregeneration
        res = run_scheduled_pregeneration("midday")
        if res.get("ok") and not res.get("skipped"):
            _log_instant("第二幕·午盘验真预生成(11:30)", "success", f"已预制 {res.get('date')} 11:30 午盘验真单卡（{res.get('elapsed_s')}s）")
    except Exception as e:
        log.debug("午盘11:30预生成跳过: %s", e)


def pregen_preclose_1430_job() -> None:
    try:
        from .snapshot_precompute_service import run_scheduled_pregeneration
        res = run_scheduled_pregeneration("preclose")
        if res.get("ok") and not res.get("skipped"):
            _log_instant("第三幕·尾盘前哨预生成(14:30)", "success", f"已预制 {res.get('date')} 14:30 尾盘前哨单卡（{res.get('elapsed_s')}s）")
    except Exception as e:
        log.debug("尾盘14:30预生成跳过: %s", e)


def pregen_intraday_30m_job() -> None:
    """向后兼容别名：按当前时刻自动路由至午盘验真或尾盘前哨。"""
    try:
        from .snapshot_precompute_service import run_scheduled_pregeneration
        res = run_scheduled_pregeneration("intraday")
        if res.get("ok") and not res.get("skipped"):
            _log_instant("盘中关键幕预生成", "success", f"已预制 {res.get('date')} {res.get('at')} 卡片（{res.get('elapsed_s')}s）")
    except Exception as e:
        log.debug("盘中预生成跳过: %s", e)


def pregen_review_1530_job() -> None:
    try:
        from .snapshot_precompute_service import run_scheduled_pregeneration
        res = run_scheduled_pregeneration("review")
        if res.get("ok") and not res.get("skipped"):
            _log_instant("第四幕·盘后落锚预生成(15:30)", "success", f"已预制 {res.get('date')} 盘后落锚单卡与周度快照（{res.get('elapsed_s')}s）")
    except Exception as e:
        log.warning("盘后15:30预生成异常: %s", e)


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
    """精简版盘后同步流水线：盘后复盘快照 -> 快讯并发非阻塞 -> 5年指数日度特征增量同步 -> 过期缓存清理（已冻结低频周期研报与模拟盘后台计算）。"""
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

        def _run_5y_facts():
            from .signal_backtest_service import backfill_5y_market_history
            return backfill_5y_market_history(years=5, force=False)

        def _timed(fn, *args, **kwargs):
            t0 = time.monotonic()
            return fn(*args, **kwargs), round(time.monotonic() - t0, 1)

        pool = ThreadPoolExecutor(max_workers=4)
        try:
            def _close_research() -> dict[str, Any]:
                from .tiger_research import capture_close
                from .market_calendar import source as _cal_src
                try:
                    spot_df = _cal_src.spot_all(closing_tx=True)
                    saved_bars = market_store.save_daily_bars_from_spot_all(spot_df, ref_date)
                    if saved_bars:
                        log.info("盘后全市场日线批量落库完成(%s): %d 只", ref_date, saved_bars)
                    capture_close(spot_df, ref_date)
                    return {"saved_bars": int(saved_bars or 0), "error": ""}
                except Exception as exc:
                    log.warning("腾讯收盘样本未归档，停止计算当日持有收益: %s", exc)
                    return {"saved_bars": 0, "error": f"{type(exc).__name__}: {exc}"}

            fut_close = (
                pool.submit(_timed, _close_research)
                if (datetime.now().strftime("%H:%M") >= "15:00" and ref_date == today_str)
                else None
            )
            fut_review = pool.submit(_timed, build_market_review_data, ref_date, True)
            fut_facts = pool.submit(_timed, _run_5y_facts)
            fut_news = pool.submit(_timed, poll_telegraph_news)

            review, rev_s = fut_review.result()
            steps_done.append(f"盘后复盘({ref_date}, 情绪{review['sentiment']['temperature']}℃, {rev_s:.1f}s)")

            aux_futs = {fut_facts, fut_news}
            if fut_close is not None:
                aux_futs.add(fut_close)
            rem = max(0.2, float(aux_timeout_sec) - (time.monotonic() - t_job0))
            done_aux, _ = futures_wait(aux_futs, timeout=rem)

            if fut_close is not None:
                if fut_close in done_aux:
                    try:
                        c_res, c_s = fut_close.result()
                        if c_res.get("error"):
                            steps_done.append(f"全市场日线(失败:{c_res['error'][:60]})")
                        else:
                            steps_done.append(f"全市场日线({c_res.get('saved_bars', 0)}只, {c_s:.1f}s)")
                    except Exception as e:
                        steps_done.append(f"全市场日线(异常:{type(e).__name__})")
                        log.warning("盘后全市场日线落库异常: %s", e)
                else:
                    fut_close.cancel()
                    steps_done.append(f"全市场日线(超时跳过>{aux_timeout_sec:g}s)")
                    log.warning("盘后全市场日线落库超时跳过 (>%gs)", aux_timeout_sec)

            if fut_facts in done_aux:
                try:
                    f_res, f_s = fut_facts.result()
                    steps_done.append(f"5年胜率底座({f_res.get('total_trading_days', 0)}日, {f_s:.1f}s)")
                except Exception as e:
                    log.warning("盘后5年日度底座增量同步异常: %s", e)
            else:
                fut_facts.cancel()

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

        try:
            d_res = flush_p2_alert_digest(slot_label="盘后15:35")
            if d_res.get("sent"):
                steps_done.append(f"P2汇总({d_res.get('count')}条)")
        except Exception as e:
            log.debug("盘后 P2 汇总跳过: %s", e)

        # 补齐当日 market_daily_facts 缺失的宏观 ERP / 10Y国债 / 融资余额锚（零额外阻塞，仅读本地台账）
        try:
            bonds, erp_obs = market_store.erp_observations(ref_date)
            margin_rows = market_store.get_macro_series("margin_total", limit=2)
            hs300_pe = erp_obs[-1].get("val1") if erp_obs else None
            cn10y = (erp_obs[-1].get("yield_at_close") if erp_obs else None) or (bonds[-1].get("val1") if bonds else None)
            erp_pct = round(100.0 / float(hs300_pe) - float(cn10y), 2) if (hs300_pe and float(hs300_pe) > 0 and cn10y is not None) else None
            margin_yi = margin_rows[-1].get("val1") if margin_rows else None
            existing_facts = market_store.get_market_daily_facts(ref_date, ref_date)
            if existing_facts and any(v is not None for v in (hs300_pe, cn10y, erp_pct, margin_yi)):
                row_f = dict(existing_facts[-1])
                row_f["hs300_pe"] = row_f.get("hs300_pe") or hs300_pe
                row_f["cn10y_yield"] = row_f.get("cn10y_yield") or cn10y
                row_f["erp_pct"] = row_f.get("erp_pct") or erp_pct
                row_f["margin_balance_yi"] = row_f.get("margin_balance_yi") or margin_yi
                market_store.upsert_market_daily_fact(row_f)
                steps_done.append("宏观ERP补齐")
        except Exception as e:
            log.debug("盘后宏观ERP补齐跳过: %s", e)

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


_warm_lock = threading.Lock()
_last_offhours_warm_ts = {"ts": 0.0}


def prewarm_cold_watch_paths_job() -> None:
    """后台静默预热看盘雷达与盘前工作台，仅在盘中交易窗口拉取实时盘口，非交易时段禁止反复锤击东财股池。"""
    if not _warm_lock.acquire(blocking=False):
        return
    try:
        now = datetime.now()
        hm = now.hour * 100 + now.minute
        if hm >= 2345 or hm <= 700:
            return
        today_str = now.strftime("%Y-%m-%d")
        is_td = is_trade_date(today_str)
        in_trading = is_td and ((915 <= hm <= 1135) or (1258 <= hm <= 1505))
        now_ts = time.time()

        if in_trading:
            try:
                from .tape_radar_service import get_tape_sentiment_radar
                get_tape_sentiment_radar(force=False)
            except Exception as e:
                log.debug("看盘情绪雷达后台预热跳过: %s", e)
            return

        # 非交易时段仅在盘前窗口（07:00~09:25）每 10 分钟温热一次盘前工作台，收盘后彻底静默零轮询
        if not (is_td and 700 <= hm <= 925):
            return
        if now_ts - _last_offhours_warm_ts["ts"] < 600:
            return
        _last_offhours_warm_ts["ts"] = now_ts

        try:
            from .morning_brief_service import get_morning_brief_workspace
            get_morning_brief_workspace(force=False)
        except Exception as e:
            log.debug("盘前工作台后台预热跳过: %s", e)
    finally:
        _warm_lock.release()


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
    # 服务启动后立即在后台静默预热高频冷路径接口
    try:
        prewarm_cold_watch_paths_job()
    except Exception as e:
        log.debug("启动冷路径预热跳过: %s", e)


def weekly_learning_report_job() -> None:
    try:
        from .view_weekly_report_service import build_weekly_learning_report
        rep = build_weekly_learning_report(persist=True)
        log.info("周末学习周报已生成: %s (%s)", rep.get("week_id"), rep.get("statement"))
    except Exception as exc:  # noqa: BLE001
        log.warning("周末学习周报生成跳过: %s", exc)


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return
    _scheduler = BackgroundScheduler(
        timezone="Asia/Shanghai",
        job_defaults={"coalesce": True, "misfire_grace_time": 28800},
    )
    # 仅在用户显式启用时注册暗房四幕后台预生成任务，默认停用零收益空转以节省连接与 LLM 额度
    from ..db import get_setting as _get_sched_setting
    if bool(_get_sched_setting("enable_darkroom_pregen", False)):
        _scheduler.add_job(
            pregen_morning_0800_job,
            trigger="cron",
            day_of_week="mon-fri",
            hour=8,
            minute=0,
            id="dakang_pregen_morning_0800",
            replace_existing=True,
        )
        _scheduler.add_job(
            pregen_midday_1130_job,
            trigger="cron",
            day_of_week="mon-fri",
            hour=11,
            minute=30,
            id="dakang_pregen_midday_1130",
            replace_existing=True,
        )
        _scheduler.add_job(
            pregen_preclose_1430_job,
            trigger="cron",
            day_of_week="mon-fri",
            hour=14,
            minute=30,
            id="dakang_pregen_preclose_1430",
            replace_existing=True,
        )
        _scheduler.add_job(
            pregen_review_1530_job,
            trigger="cron",
            day_of_week="mon-fri",
            hour=15,
            minute=30,
            id="dakang_pregen_review_1530",
            replace_existing=True,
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
        prewarm_cold_watch_paths_job,
        trigger="interval",
        seconds=35,
        id="cold_watch_paths_prewarm_35s",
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
        sync_lhb_daily_job,
        trigger="cron",
        day_of_week="mon-fri",
        hour=17,
        minute=15,
        id="lhb_daily_sync_1715",
        replace_existing=True,
    )
    # 注：低频模块后台定时任务（periodic_weekly_fri_1550 / periodic_monthly_eom_1600 / dakang_weekly_learning_sun_1900）已按聚焦架构彻底冻结
    _scheduler.start()
    threading.Thread(target=_initial_warmup_worker, daemon=True).start()
    log.info("APScheduler 调度器已启动（盘前08:25 + 2分钟快讯 + 盘后15:35 + 17:15龙虎榜 + 周日20:00打新；低频周月报/模拟盘任务已冻结）")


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
