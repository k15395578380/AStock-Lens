"""AStock Lens FastAPI 主入口（精简重构版）：
- 三大核心工作台：盘前速递（对客）、盘中看盘驾驶舱、盘后复盘与辅助写作（含宽基 ETF 与多源催化下一级）
- 系统设置与调度监控
"""
from __future__ import annotations

import hashlib
import json
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import select

from .config import FRONTEND_DIST
from .services import research_metrics
from .services import research_base_service
from .datasource.akshare_source import health as source_health
from .db import Report, SessionLocal, get_setting, init_db, set_setting
from .market_store import market_store
from .services import cache, llm, notifier
from .services.cockpit_snapshot_service import (
    get_cockpit_ai_brief_state,
    get_cockpit_snapshot,
    get_cockpit_snapshot_bytes,
    start_cockpit_refresher,
    stop_cockpit_refresher,
    subscribe_cockpit_stream,
    sync_ai_brief_to_memory,
    sync_saved_snapshots_to_memory,
    sync_scenarios_to_memory,
)
from .services.etf_flow_service import get_etf_flow_overview
from .services.intraday_cockpit_service import get_intraday_cockpit
from .services.intraday_mini_chart_service import get_mini_intraday_curve
from .services.intraday_snapshot_service import (
    generate_intraday_ai_brief,
    save_intraday_scenarios_override,
    save_intraday_snapshot,
)
from .services.market_calendar import market_phase_label
from .services.morning_brief_service import (
    add_custom_morning_news,
    clear_custom_morning_news,
    distill_long_memo_to_morning_news,
    generate_morning_brief_ai,
    get_morning_brief_workspace,
    polish_morning_viewpoint,
    save_morning_brief_config,
    send_morning_brief_email,
)
from .services.morning_news_search_service import search_and_polish_morning_news
from .services.news_service import (
    generate_daily_news_brief,
    generate_news_item_ai_digest,
    poll_telegraph_news,
    query_news_feed,
)
from .services.client_writer_service import generate_client_write_draft, stream_client_write_draft
from .services.review_catalyst_service import (
    purge_poisoned_catalyst_records,
    refresh_market_catalysts_sync,
)
from .services.review_service import (
    build_market_review_data,
    generate_review_ai_report,
    get_review_card_config,
    get_review_industry_stocks,
    invalidate_review_cache,
    list_review_history,
    polish_or_generate_review_scenarios,
    save_review_card_config,
    stream_review_ai_report,
)
from .services.scenario_tracker_service import record_morning_scenarios, record_review_scenarios
from .services.sector_lens_data import (
    get_basket_groups,
    get_sector_lens_config,
    list_ths_industries_catalog,
    reset_basket_groups,
    save_basket_groups,
    save_sector_lens_config,
)
from .services.sector_lens_service import (
    compare_sector_baskets,
    generate_sector_lens_ai_insight,
    get_single_industry_lens,
    save_sector_lens_custom_insight,
)
from .services.style_memory_service import (
    add_style_sample,
    delete_style_sample,
    get_style_dna,
    list_style_samples,
)
from .services.weekly_review_service import get_weekly_review_and_calendar
from .services.scheduler import (
    get_scheduler_status,
    start_scheduler,
    stop_scheduler,
    trigger_background_sync,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    purge_poisoned_catalyst_records()
    start_scheduler()
    start_cockpit_refresher()
    yield
    stop_cockpit_refresher()
    stop_scheduler()
    from .services.chromium_cdp_pool import cdp_pool
    from .services.http_pool import aclose_all_clients, close_all_clients
    cdp_pool.shutdown()
    await aclose_all_clients()
    close_all_clients()
    market_store.close()


app = FastAPI(
    title="AStock Lens - 投研与对客内容工作台",
    version="5.0.0",
    lifespan=lifespan,
)

from .access_control import (
    ADVISOR_COOKIE_NAME,
    AccessControlMiddleware,
    access_summary,
    get_request_role,
    is_cloud_mode,
    verify_advisor_token,
)
from .tenant import TenantContextMiddleware

app.add_middleware(AccessControlMiddleware)
app.add_middleware(TenantContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)


class _ImmutableStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        return response


class AIRequestPayload(BaseModel):
    date: str | None = None
    provider: str | None = None
    force: bool = True


class ProviderTestPayload(BaseModel):
    provider: str


class NotifyTestPayload(BaseModel):
    channel: str


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    role = get_request_role()
    res: dict[str, Any] = {
        "ok": True,
        "version": "5.0.0",
        "market": market_phase_label(),
        "access": access_summary(role),
    }
    if role == "advisor":
        ncfg = notifier.get_notify_config(masked=True)
        res["ai_configured"] = llm.available()
        res["notify_configured"] = bool(ncfg["feishu"].get("enabled") or ncfg["email"].get("enabled"))
        res["in_dnd"] = notifier.is_in_dnd()
    else:
        res["ai_configured"] = False
        res["notify_configured"] = False
        res["in_dnd"] = False
    return res


@app.get("/api/access/me")
def api_access_me() -> dict[str, Any]:
    return {"ok": True, **access_summary()}


@app.post("/api/access/advisor-login")
def api_advisor_login(payload: dict[str, Any], response: Response) -> dict[str, Any]:
    token = str((payload or {}).get("token") or "").strip()
    if not is_cloud_mode():
        return {"ok": True, **access_summary("advisor")}
    if not verify_advisor_token(token):
        raise HTTPException(status_code=401, detail="主理人口令不正确")
    response.set_cookie(
        key=ADVISOR_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=7 * 24 * 3600,
        path="/",
    )
    return {"ok": True, **access_summary("advisor")}


@app.post("/api/access/advisor-logout")
def api_advisor_logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(key=ADVISOR_COOKIE_NAME, path="/")
    next_role = "client" if is_cloud_mode() else "advisor"
    return {"ok": True, **access_summary(next_role)}


@app.get("/api/client/quotes")
def api_client_batch_quotes(
    codes: str = Query(..., description="逗号分隔的 6 位 A 股/ETF 代码，最多 30 只"),
) -> dict[str, Any]:
    """客户看盘大厅高速批量实时行情接口（腾讯极速源 + 短缓存防并发穿透）。"""
    from .services.client_watch_service import fetch_batch_quotes_Snapshot

    return fetch_batch_quotes_Snapshot(codes, ttl_open=5.0)


@app.get("/api/client/quotes/stream")
def api_client_quotes_stream(
    codes: str = Query(..., description="逗号分隔的 6 位 A 股/ETF 代码，最多 30 只"),
    interval_sec: float = Query(default=3.0, ge=1.5, le=15.0, description="盘中推送间隔秒数"),
):
    """客户看盘自选股秒级 SSE 增量行情推送（首帧 snapshot 全量，后续仅推变动 delta，失败前端自动回退轮询）。"""
    from .services.client_watch_service import stream_watchlist_quotes_sse

    gen = stream_watchlist_quotes_sse(codes=codes, interval_open_sec=interval_sec)
    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.get("/api/client/watchlist")
def api_get_client_watchlist() -> dict[str, Any]:
    """读取服务端持久化的看盘自选股、持仓成本与价格预警配置。"""
    from .services.client_watch_service import get_persisted_watchlist

    return get_persisted_watchlist()


@app.post("/api/client/watchlist")
def api_save_client_watchlist(payload: dict[str, Any]) -> dict[str, Any]:
    """保存或首次迁移看盘自选股、持仓成本与价格预警配置至服务端 SQLite。"""
    from .services.client_watch_service import save_persisted_watchlist

    body = payload if isinstance(payload, dict) else {}
    return save_persisted_watchlist(
        body.get("items") or [],
        migrate_only=bool(body.get("migrate_only", False)),
    )


@app.get("/api/client/watchlist/enrichment")
def api_client_watchlist_enrichment(
    codes: str = Query(default="", description="逗号分隔的 6 位 A 股代码，留空则读取当前自选池"),
) -> dict[str, Any]:
    """零外网批量读取自选池的双轴研判徽章、安全垫预警带与近5日龙虎榜记录。"""
    from .services.client_watch_service import get_persisted_watchlist, get_watchlist_enrichment

    target_codes = codes.strip()
    if not target_codes:
        wl = get_persisted_watchlist().get("items") or []
        target_codes = ",".join(str(x.get("code") or "") for x in wl if x.get("code"))
    return get_watchlist_enrichment(target_codes)


@app.post("/api/client/watchlist/apply-alert")
def api_client_watchlist_apply_alert(payload: dict[str, Any]) -> dict[str, Any]:
    """一键将投研测算的安全垫观察带写入自选股预警。"""
    from .services.client_watch_service import apply_watchlist_alert

    body = payload if isinstance(payload, dict) else {}
    try:
        return apply_watchlist_alert(
            code=str(body.get("code") or ""),
            name=str(body.get("name") or ""),
            alert_low=body.get("alert_low", body.get("alertLow")),
            alert_high=body.get("alert_high", body.get("alertHigh")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/client/telemetry")
def api_get_client_telemetry(days: int = Query(default=14, ge=1, le=30)) -> dict[str, Any]:
    """读取本地看盘依赖度统计（每日打开次数、预警触发次数、停留时长、自选数量，零外传）。"""
    from .services.client_watch_service import get_watch_telemetry_summary

    return get_watch_telemetry_summary(days=days)


@app.post("/api/client/feedback")
def api_post_client_feedback(payload: dict[str, Any]) -> dict[str, Any]:
    """客户体验建议收集：写入服务端 settings（按日去重、上限 500 条 FIFO），主理人端可查。"""
    from .services.client_feedback_service import record_client_feedback

    body = payload if isinstance(payload, dict) else {}
    text = str(body.get("text") or "").strip()
    if not text or len(text) > 500:
        raise HTTPException(status_code=400, detail="反馈内容为空或超过 500 字")
    return record_client_feedback(text, page=str(body.get("page") or "")[:64])


@app.get("/api/advisor/feedback")
def api_get_advisor_feedback() -> dict[str, Any]:
    """主理人端读取客户体验建议列表（云模式下对客户看盘端 403）。"""
    from .services.client_feedback_service import list_client_feedback

    return list_client_feedback()


@app.post("/api/client/telemetry")
def api_post_client_telemetry(payload: dict[str, Any]) -> dict[str, Any]:
    """上报本地看盘依赖度埋点事件（page_open / alert_triggered / dwell）。"""
    from .services.client_watch_service import record_watch_telemetry

    body = payload if isinstance(payload, dict) else {}
    return record_watch_telemetry(
        str(body.get("event") or ""),
        dwell_sec=int(body.get("dwell_sec") or 0),
        watchlist_count=body.get("watchlist_count") if isinstance(body.get("watchlist_count"), int) else None,
        alert_count=int(body.get("alert_count") or 1),
    )


@app.get("/api/client/tape-radar")
def api_client_tape_radar(
    date: str | None = Query(default=None, description="交易日 YYYY-MM-DD"),
    force: bool = Query(default=False, description="强制刷新盘口情绪周期与异动雷达"),
) -> dict[str, Any]:
    """开盘啦/同花顺/东财级看盘情绪周期、连板梯队、主力净流入与盘口异动雷达（对客只读）。"""
    from .services.tape_radar_service import get_tape_sentiment_radar
    try:
        return get_tape_sentiment_radar(date_str=date, force=force)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"加载看盘情绪雷达失败：{exc}") from exc


@app.get("/api/client/smart-money")
def api_client_smart_money(
    date: str | None = Query(default=None, description="交易日 YYYY-MM-DD"),
) -> dict[str, Any]:
    """四路聪明钱（国家队宽基ETF + 龙虎榜机构/游资 + 两融杠杆 + 宏观ERP与行业主线）本地共振视图（零外网）。"""
    from .services.tape_radar_service import build_smart_money_resonance
    try:
        return build_smart_money_resonance(date_str=date)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"加载聪明钱共振雷达失败：{exc}") from exc


@app.get("/api/client/continuity-brief")
def api_client_continuity_brief(
    date: str | None = Query(default=None, description="交易日 YYYY-MM-DD"),
    force: bool = Query(default=False, description="强制刷新"),
) -> dict[str, Any]:
    """对客人话三句话速览 + 近 5 日观点连续性追踪轴（对客只读、零 AI 成本）。"""
    from .services.client_continuity_service import get_client_continuity_brief
    try:
        return get_client_continuity_brief(date_str=date, force=force)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"加载对客观点连续性简报失败：{exc}") from exc


@app.get("/api/client/kline")
def api_client_kline(
    symbol: str = Query(..., description="6位代码或带交易所前缀代码"),
    is_index: bool = Query(default=False, description="是否为指数"),
    period: Literal["day", "week", "month"] = Query(default="day", description="K线周期: day / week / month"),
    days: int = Query(default=90, ge=20, le=240, description="返回K线根数"),
) -> dict[str, Any]:
    """客户看盘终端高速多周期K线（日K/周K/月K）+ MA5/10/20/60 + 短长微三维白盒诊断（零 AI 成本）。"""
    from .services.client_kline_service import get_client_kline
    try:
        return get_client_kline(symbol=symbol, is_index=is_index, days=days, period=period)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"加载多周期K线失败：{exc}") from exc


@app.get("/api/client/panorama")
def api_client_panorama(
    force: bool = Query(default=False, description="强制刷新宏观、外盘、宽基ETF与同花顺产业全景"),
) -> dict[str, Any]:
    """宏观罗盘 × 全球外盘 × 宽基ETF长线资金 × 同花顺一/二级产业全景（对客只读、零 AI 成本）。"""
    from .services.client_panorama_service import get_client_panorama
    try:
        return get_client_panorama(force=force)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"加载全维度全景指挥台失败：{exc}") from exc


@app.get("/api/client/screener")
def api_client_screener(
    preset: str = Query(default="", description="预设策略: main_up / limit_surge / pullback / high_turnover / turnover_top"),
    keyword: str = Query(default="", description="代码或股票简称模糊过滤"),
    board: str = Query(default="all", description="板块过滤: all / main / cyb / kcb / bse"),
    min_pct: float | None = Query(default=None, description="最小涨跌幅(%)"),
    max_pct: float | None = Query(default=None, description="最大涨跌幅(%)"),
    min_amount_yi: float | None = Query(default=None, ge=0, description="最小成交额(亿元)"),
    min_turnover: float | None = Query(default=None, ge=0, description="最小换手率(%)"),
    min_amp: float | None = Query(default=None, ge=0, description="最小振幅(%)"),
    exclude_st: bool = Query(default=True, description="是否排除 ST/退市股"),
    sort_by: str = Query(default="amount_yi", description="排序字段: amount_yi / pct / turnover / amplitude_pct / vol_ratio"),
    limit: int = Query(default=30, ge=1, le=80),
) -> dict[str, Any]:
    """客户看盘端实时异动选股筛选接口（零 AI 消耗、全只读、多源容错）。"""
    from .services.client_screener_service import screen_a_share_stocks

    return screen_a_share_stocks(
        preset=preset,
        keyword=keyword,
        board=board,
        min_pct=min_pct,
        max_pct=max_pct,
        min_amount_yi=min_amount_yi,
        min_turnover=min_turnover,
        min_amp=min_amp,
        exclude_st=exclude_st,
        sort_by=sort_by,
        limit=limit,
    )


@app.post("/api/compliance/check-headline")
def api_check_compliance_headline(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.compliance_guard import check_advisor_compliance

    text = str((payload or {}).get("text") or "")
    return check_advisor_compliance(text)


# ---------- 盘前速递（对客） ----------
@app.get("/api/morning-brief")
def api_get_morning_brief(force: bool = Query(default=False)) -> dict[str, Any]:
    try:
        return get_morning_brief_workspace(force=force)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"盘前对客工作台加载失败：{e}") from e


@app.put("/api/morning-brief/config")
def api_save_morning_brief_config(payload: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "config": save_morning_brief_config(payload)}


@app.post("/api/morning-brief/generate")
def api_generate_morning_brief(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return generate_morning_brief_ai(payload)
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 盘前对客话术生成失败：{e}") from e


@app.post("/api/morning-brief/polish-viewpoint")
def api_polish_morning_viewpoint(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return polish_morning_viewpoint(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 观点润色失败：{e}") from e


@app.post("/api/morning-brief/send-email")
def api_send_morning_brief_email(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    custom_text = (payload or {}).get("custom_text")
    res = send_morning_brief_email(manual=True, custom_text=custom_text)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=f"邮件发送未成功：{res.get('dispatch')}")
    return res


@app.post("/api/morning-brief/custom-news")
def api_add_custom_morning_news(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        items = add_custom_morning_news(payload)
        return {"ok": True, "items": items}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.delete("/api/morning-brief/custom-news")
def api_clear_custom_morning_news() -> dict[str, Any]:
    return {"ok": True, "items": clear_custom_morning_news()}


@app.post("/api/morning-brief/distill-memo")
def api_distill_morning_memo(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return distill_long_memo_to_morning_news(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"长文/纪要 AI 脱水失败：{e}") from e


@app.put("/api/morning-brief/scenarios")
def api_save_morning_scenarios(payload: dict[str, Any]) -> dict[str, Any]:
    today_str = str(payload.get("date") or datetime.now().strftime("%Y-%m-%d"))
    record_morning_scenarios(
        trade_date=today_str,
        stage_verdict=str(payload.get("stage_verdict") or payload.get("interpretation") or ""),
        key_variables=str(payload.get("key_variables") or ""),
        watch_signals=payload.get("watch_signals"),
        source_mode="custom",
    )
    from .services.advisor_playbook_service import learn_from_user_edit
    learn_from_user_edit(today_str, "", payload.get("stage_verdict"), payload.get("key_variables"), payload.get("watch_signals"), phase="morning")
    return {"ok": True}


@app.post("/api/morning-brief/search-news")
def api_search_morning_news(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        kw = str(payload.get("keyword") or "").strip()
        add_to_card = bool(payload.get("add_to_card", True))
        return search_and_polish_morning_news(keyword=kw, add_to_card=add_to_card)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"实时联网搜新闻失败：{e}") from e


# ---------- 盘中看盘驾驶舱 ----------
@app.get("/api/intraday/cockpit")
def api_get_intraday_cockpit(
    request: Request,
    symbol: str = Query(default="sh000001"),
    threshold_pct: float = Query(default=0.25, ge=0.1, le=1.5),
    force: bool = Query(default=False),
) -> Response:
    try:
        accept_gz = "gzip" in (request.headers.get("accept-encoding") or "").lower()
        payload_bytes, is_gz = get_cockpit_snapshot_bytes(
            symbol=symbol,
            threshold_pct=threshold_pct,
            force=force,
            accept_gzip=accept_gz,
        )
        headers = {"Content-Encoding": "gzip", "Vary": "Accept-Encoding"} if is_gz else {}
        return Response(content=payload_bytes, media_type="application/json; charset=utf-8", headers=headers)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"加载盘中看盘驾驶舱失败：{e}") from e


@app.get("/api/intraday/stream")
def api_stream_intraday_cockpit(
    symbol: str = Query(default="sh000001"),
    threshold_pct: float = Query(default=0.25, ge=0.1, le=1.5),
    patch: bool = Query(default=False, description="是否启用增量 Diff 推送（首帧全量，后续仅推变更字段）"),
):
    gen = subscribe_cockpit_stream(symbol=symbol, threshold_pct=threshold_pct, supports_patch=patch)
    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.get("/api/intraday/cockpit/ai-brief")
def api_get_intraday_ai_brief_state(
    symbol: str = Query(default="sh000001"),
    threshold_pct: float = Query(default=0.25, ge=0.1, le=1.5),
) -> dict[str, Any]:
    try:
        return get_cockpit_ai_brief_state(symbol=symbol, threshold_pct=threshold_pct)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"获取盘中 AI 简评状态失败：{e}") from e


@app.post("/api/intraday/cockpit/snapshot")
def api_save_intraday_snapshot() -> dict[str, Any]:
    try:
        data = get_cockpit_snapshot(force=False)
        res = save_intraday_snapshot(data)
        sync_saved_snapshots_to_memory(str(data.get("curve_date") or ""))
        return res
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"保存盘中快照失败：{e}") from e


@app.post("/api/intraday/cockpit/ai-brief")
def api_generate_intraday_ai_brief(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        data = get_cockpit_snapshot(force=False)
        focus = str((payload or {}).get("custom_focus") or "").strip()
        res = generate_intraday_ai_brief(data, custom_focus=focus)
        sync_ai_brief_to_memory(res)
        return res
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"生成盘中 AI 简评失败：{e}") from e


@app.put("/api/intraday/cockpit/scenarios")
def api_save_intraday_scenarios(payload: dict[str, Any]) -> dict[str, Any]:
    curve_date = str(payload.get("date") or datetime.now().strftime("%Y-%m-%d"))
    saved = save_intraday_scenarios_override(curve_date, payload)
    sync_scenarios_to_memory(curve_date, saved)
    from .services.advisor_playbook_service import learn_from_user_edit
    learn_from_user_edit(curve_date, "", saved.get("stage_verdict"), saved.get("key_variables"), saved.get("watch_signals"), phase="intraday")
    return {"ok": True, "scenarios": saved}


@app.get("/api/intraday/mini-curve")
def api_get_mini_intraday_curve(
    symbol: str = Query(..., description="指数或个股代码"),
    is_index: bool = Query(default=False, description="是否为指数"),
) -> dict[str, Any]:
    return get_mini_intraday_curve(symbol=symbol, is_index=is_index)


# ---------- 盘后复盘与辅助写作 ----------
@app.get("/api/review/industry-stocks")
def api_get_review_industry_stocks(
    name: str = Query(..., description="行业板块名称"),
    limit: int = Query(default=30, ge=5, le=60),
) -> dict[str, Any]:
    return get_review_industry_stocks(industry_name=name, limit=limit)


@app.get("/api/review")
def api_get_review(
    request: Request,
    date: str | None = Query(default=None, description="交易日 YYYY-MM-DD"),
    force: bool = Query(default=False, description="是否强制重新拉取计算"),
) -> Response:
    try:
        from .services.tiger_card import present
        data = present(build_market_review_data(target_date=date, force=force))
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        etag = '"' + hashlib.blake2b(raw, digest_size=12).hexdigest() + '"'
        if not force and request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-cache"})
        return Response(
            content=raw,
            media_type="application/json; charset=utf-8",
            headers={"ETag": etag, "Cache-Control": "no-cache"},
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"生成复盘数据失败：{e}") from e


@app.get("/api/review/history")
def api_get_review_history() -> dict[str, Any]:
    return list_review_history()


@app.get("/api/review/weekly")
def api_get_weekly_review(force: bool = Query(default=False)) -> dict[str, Any]:
    try:
        return get_weekly_review_and_calendar(force=force)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"加载周度复盘与下周日历失败：{e}") from e


# ---------- 周期战略研报（周报 / 月报 / 年报 + 客户五维穿透框架） ----------
@app.get("/api/periodic-reports")
def api_get_periodic_report(
    request: Request,
    granularity: str = Query(default="weekly", description="weekly / monthly / annual"),
    end_date: str | None = Query(default=None, description="截止日期 YYYY-MM-DD"),
    edition: Literal["internal", "public", "brief"] | None = None,
    as_of: str | None = None,
    force: bool = Query(default=False, description="是否绕过读缓存重算本地事实（仍不触发外网）"),
) -> Response:
    from .services.periodic_report_service import (
        get_periodic_etag_hint,
        get_periodic_report_workspace,
    )

    if as_of or edition in ("public", "brief"):
        from .services import jianwei
        from .services.periodic_report_service import resolve_natural_period_bounds
        if granularity not in jianwei.TITLES:
            raise HTTPException(status_code=422, detail="无效周期")
        from .services.market_calendar import local_only
        with local_only():
            cutoff = as_of or resolve_natural_period_bounds(granularity, end_date)["review_end"]
        try:
            result = jianwei.historical(granularity, cutoff, edition or "internal")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return Response(content=json.dumps(result, ensure_ascii=False), media_type="application/json",
                        headers={"Cache-Control": "private, no-store"})

    try:
        hint_etag = ""
        if not force:
            hint_etag, _ = get_periodic_etag_hint(granularity=granularity, end_date=end_date)
            if hint_etag and request.headers.get("if-none-match") == hint_etag:
                return Response(status_code=304, headers={"ETag": hint_etag, "Cache-Control": "no-cache"})

        data = get_periodic_report_workspace(granularity=granularity, end_date=end_date, force=force)
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        etag = hint_etag or ('"' + hashlib.blake2b(raw, digest_size=12).hexdigest() + '"')
        if not force and request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-cache"})
        return Response(
            content=raw,
            media_type="application/json; charset=utf-8",
            headers={"ETag": etag, "Cache-Control": "no-cache"},
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"加载周期战略研报工作台失败：{e}") from e


@app.post("/api/periodic-reports/refresh")
def api_refresh_periodic_report(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.periodic_report_service import trigger_periodic_refresh

    p = payload or {}
    return trigger_periodic_refresh(
        granularity=str(p.get("granularity") or "weekly"),
        end_date=p.get("end_date"),
        backfill_years=int(p.get("backfill_years") or 3),
        force=bool(p.get("force", True)),
    )


@app.get("/api/periodic-reports/refresh-status")
def api_periodic_refresh_status() -> dict[str, Any]:
    from .services.periodic_report_service import get_periodic_refresh_status

    return get_periodic_refresh_status()


@app.post("/api/periodic-reports/propose-brief")
def api_propose_periodic_brief(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.periodic_report_service import propose_periodic_research_brief

    p = payload or {}
    try:
        return propose_periodic_research_brief(
            granularity=str(p.get("granularity") or "weekly"),
            end_date=p.get("end_date"),
            custom_focus=str(p.get("custom_focus") or ""),
            advisor_thesis=str(p.get("advisor_thesis") or ""),
        )
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 拟定研究大纲与假说失败：{e}") from e


@app.post("/api/periodic-reports/ai")
def api_generate_periodic_ai_report(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.periodic_report_service import generate_periodic_ai_report

    p = payload or {}
    try:
        return generate_periodic_ai_report(
            granularity=str(p.get("granularity") or "weekly"),
            end_date=p.get("end_date"),
            custom_focus=str(p.get("custom_focus") or ""),
            advisor_thesis=str(p.get("advisor_thesis") or ""),
            force=bool(p.get("force", False)),
            confirmed_brief=p.get("confirmed_brief") if isinstance(p.get("confirmed_brief"), dict) else None,
        )
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 深度周期研报生成失败：{e}") from e


@app.post("/api/periodic-reports/ai/stream")
def api_stream_periodic_ai_report(payload: dict[str, Any] | None = None):
    from .services.periodic_report_service import stream_periodic_ai_report

    p = payload or {}
    try:
        gen = stream_periodic_ai_report(
            granularity=str(p.get("granularity") or "weekly"),
            end_date=p.get("end_date"),
            custom_focus=str(p.get("custom_focus") or ""),
            advisor_thesis=str(p.get("advisor_thesis") or ""),
            force=bool(p.get("force", False)),
            confirmed_brief=p.get("confirmed_brief") if isinstance(p.get("confirmed_brief"), dict) else None,
        )
        return StreamingResponse(
            gen,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 周期研报流式启动失败：{e}") from e


@app.get("/api/periodic-reports/materials")
def api_get_periodic_materials(
    granularity: str = Query(default="weekly"),
    period_key: str = Query(default="latest"),
) -> dict[str, Any]:
    from .services.periodic_materials_service import get_period_materials

    return {"ok": True, "materials": get_period_materials(granularity, period_key)}


@app.put("/api/periodic-reports/materials/thesis")
def api_save_periodic_thesis(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.periodic_materials_service import save_advisor_thesis
    from .services.periodic_report_service import invalidate_periodic_cache

    p = payload or {}
    state = save_advisor_thesis(
        granularity=str(p.get("granularity") or "weekly"),
        period_key=str(p.get("period_key") or "latest"),
        advisor_thesis=str(p.get("advisor_thesis") or ""),
    )
    invalidate_periodic_cache()
    return {"ok": True, "materials": state}


@app.post("/api/periodic-reports/materials")
def api_add_periodic_material(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.periodic_materials_service import add_period_material
    from .services.periodic_report_service import invalidate_periodic_cache

    p = payload or {}
    try:
        res = add_period_material(
            granularity=str(p.get("granularity") or "weekly"),
            period_key=str(p.get("period_key") or "latest"),
            title=str(p.get("title") or ""),
            content=str(p.get("content") or ""),
            source_type=str(p.get("source_type") or "note"),
            filename=str(p.get("filename") or ""),
            file_base64=str(p.get("file_base64") or ""),
            auto_distill=bool(p.get("auto_distill", True)),
        )
        invalidate_periodic_cache()
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"外部研报素材解析失败：{e}") from e


@app.delete("/api/periodic-reports/materials/{item_id}")
def api_delete_periodic_material(
    item_id: str,
    granularity: str = Query(default="weekly"),
    period_key: str = Query(default="latest"),
) -> dict[str, Any]:
    from .services.periodic_materials_service import delete_period_material
    from .services.periodic_report_service import invalidate_periodic_cache

    res = delete_period_material(granularity=granularity, period_key=period_key, item_id=item_id)
    invalidate_periodic_cache()
    return res


@app.put("/api/periodic-reports/five-lenses")
def api_save_periodic_five_lenses(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.periodic_report_service import save_periodic_five_lenses

    try:
        return save_periodic_five_lenses(payload or {})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"保存五维研报修订失败：{e}") from e


@app.post("/api/periodic-reports/rewrite-section")
def api_rewrite_periodic_section(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.periodic_report_service import rewrite_periodic_section

    try:
        return rewrite_periodic_section(payload or {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"局部重写失败：{e}") from e


@app.put("/api/periodic-reports/config")
def api_save_periodic_config(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.periodic_report_service import save_periodic_config

    return {"ok": True, "config": save_periodic_config(payload or {})}


@app.post("/api/periodic-reports/sync-macro")
def api_sync_periodic_macro(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.periodic_data_ledger import compute_macro_regime_snapshot, sync_macro_and_erp_ledger
    from .services.periodic_report_service import invalidate_periodic_cache

    force = bool((payload or {}).get("force", True))
    try:
        sync_res = sync_macro_and_erp_ledger(force=force)
        snap = compute_macro_regime_snapshot()
        invalidate_periodic_cache()
        return {"ok": True, "sync": sync_res, "macro": snap}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"同步宏观与 ERP 台账失败：{e}") from e


@app.post("/api/periodic-reports/pdf")
def api_export_periodic_pdf(payload: dict[str, Any]) -> Response:
    from urllib.parse import quote
    from .services.pdf_export_service import PdfRenderUnavailableError, render_html_to_pdf_bytes

    p = payload or {}
    html = str(p.get("html") or "")
    filename = str(p.get("filename") or "周期战略研报.pdf").strip()
    template_ver = str(p.get("template_ver") or "default").strip()
    client_scope = str(p.get("client_scope") or "").strip()
    if not filename.endswith(".pdf"):
        filename += ".pdf"
    try:
        pdf_bytes, engine = render_html_to_pdf_bytes(
            html,
            template_ver=template_ver,
            client_scope=client_scope,
        )
        encoded_name = quote(filename)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename=\"report.pdf\"; filename*=UTF-8''{encoded_name}",
                "X-Pdf-Engine": engine,
            },
        )
    except PdfRenderUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"PDF 静默编译失败：{e}") from e


@app.get("/api/review/config")
def api_get_review_config() -> dict[str, Any]:
    return {"ok": True, "config": get_review_card_config()}


@app.put("/api/review/config")
def api_save_review_config(payload: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "config": save_review_card_config(payload)}


@app.put("/api/review/scenarios")
def api_save_review_scenarios(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.advisor_playbook_service import learn_from_user_edit

    date_str = str(payload.get("date") or datetime.now().strftime("%Y-%m-%d")).strip()
    headline = str(payload.get("headline") or "").strip()
    stage_verdict = str(payload.get("stage_verdict") or payload.get("interpretation") or "")
    key_variables = str(payload.get("key_variables") or "")
    watch_signals = payload.get("watch_signals")
    record_review_scenarios(
        trade_date=date_str,
        headline=headline,
        stage_verdict=stage_verdict,
        key_variables=key_variables,
        watch_signals=watch_signals,
        source_mode="custom",
    )
    learned = None
    try:
        sigs_list = (
            [str(x).strip() for x in watch_signals if str(x or "").strip()]
            if isinstance(watch_signals, list)
            else []
        )
        learned = learn_from_user_edit(
            date_str=date_str,
            final_headline=headline,
            final_verdict=stage_verdict,
            final_vars=key_variables,
            final_sigs=sigs_list,
        )
    except Exception:
        pass
    invalidate_review_cache(date_str)
    return {"ok": True, "learned": bool(learned)}


@app.get("/api/dakang")
def dakang_read(day: str, phase: str, at: str = ""):
    from .services.dakang import edition, approved
    try:
        return dict(**edition(day, phase, at), prior=approved(day, phase, at))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/dakang/timeline")
def api_get_dakang_timeline(
    request: Request,
    date: str | None = Query(default=None, description="交易日 YYYY-MM-DD"),
    force: bool = Query(default=False, description="强制重新预生成当日全时段成品"),
) -> Response:
    from .services.snapshot_precompute_service import get_daily_story_timeline
    try:
        _, etag, raw_bytes = get_daily_story_timeline(date_str=date, force=force)
        if not force and request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-cache"})
        return Response(
            content=raw_bytes,
            media_type="application/json; charset=utf-8",
            headers={"ETag": etag, "Cache-Control": "no-cache"},
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"加载今日主线失败：{exc}") from exc


@app.post("/api/dakang/timeline/pregenerate")
def api_pregenerate_dakang_slot(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.snapshot_precompute_service import pregenerate_phase_artifact
    phase = str(payload.get("phase") or "review")
    date_str = payload.get("date")
    at_hhmm = str(payload.get("at") or "")
    director_note = str(payload.get("director_note") or "").strip()
    try:
        pack = pregenerate_phase_artifact(
            phase=phase,
            date_str=date_str,
            at_hhmm=at_hhmm,
            force=True,
            director_note=director_note,
        )
        return {"ok": True, "pack": pack}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"时段预生成失败：{exc}") from exc


@app.post("/api/dakang/director-rewrite")
def api_dakang_director_rewrite(payload: dict[str, Any]) -> dict[str, Any]:
    """主理人『导演批注』模式：输入半句核心直觉，复用本地最新事实快照 3 秒重写当前幕 A/B 双稿。"""
    from .services.snapshot_precompute_service import pregenerate_phase_artifact
    phase = str(payload.get("phase") or "review")
    date_str = payload.get("date")
    at_hhmm = str(payload.get("at") or "")
    director_note = str(payload.get("director_note") or "").strip()
    if not director_note:
        raise HTTPException(400, "请输入一句话导演批注")
    try:
        pack = pregenerate_phase_artifact(
            phase=phase,
            date_str=date_str,
            at_hhmm=at_hhmm,
            force=False,
            director_note=director_note,
        )
        return {"ok": True, "pack": pack}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"导演批注重写失败：{exc}") from exc


@app.get("/api/dakang/stance")
def api_get_dakang_stance_and_memory() -> dict[str, Any]:
    from .services.unified_memory_service import get_memory_overview
    return {"ok": True, **get_memory_overview()}


@app.get("/api/dakang/cognition")
def api_dakang_cognition() -> dict[str, Any]:
    from .services.view_cognition_service import get_cognition_overview
    return {"ok": True, **get_cognition_overview()}


@app.get("/api/dakang/weekly-learning")
def api_dakang_weekly_learning() -> dict[str, Any]:
    from .services.view_weekly_report_service import list_weekly_learning_reports
    return {"ok": True, **list_weekly_learning_reports(ensure_latest=True)}


@app.post("/api/dakang/weekly-learning/generate")
def api_dakang_weekly_learning_generate(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.view_weekly_report_service import build_weekly_learning_report
    as_of = str((payload or {}).get("as_of") or "").strip() or None
    rep = build_weekly_learning_report(as_of=as_of, persist=True)
    return {"ok": True, "report": rep}


@app.get("/api/dakang/disagreements")
def api_dakang_disagreements() -> dict[str, Any]:
    from .services.view_debate_service import disagreement_summary
    return {"ok": True, **disagreement_summary()}


@app.put("/api/dakang/cond-tree")
def api_dakang_cond_tree(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.view_cognition_service import save_tree
    try:
        return {"ok": True, "tree": save_tree(payload)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/dakang/evolution")
def api_dakang_evolution(limit: int = 30) -> dict[str, Any]:
    from .services.stance_evolution_service import get_evolution_overview
    return {"ok": True, **get_evolution_overview(limit=max(1, min(limit, 100)))}


@app.put("/api/dakang/stance")
def api_update_dakang_stance(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.unified_memory_service import save_stance_params
    updated = save_stance_params(payload)
    return {"ok": True, "stance_params": updated}


@app.post("/api/dakang/stance/suggestions/{suggestion_id}")
def api_resolve_dakang_stance_suggestion(suggestion_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    from .services.unified_memory_service import resolve_stance_suggestion
    accept = bool((payload or {}).get("accept", True))
    return resolve_stance_suggestion(suggestion_id, accept=accept)


@app.post("/api/dakang/rewrite-sentence")
def api_dakang_rewrite_sentence(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.dakang_card_engine import rewrite_single_sentence
    try:
        return rewrite_single_sentence(
            phase=str(payload.get("phase") or "review"),
            date_str=str(payload.get("date") or ""),
            headline=str(payload.get("headline") or ""),
            sentences=list(payload.get("sentences") or []),
            sentence_index=int(payload.get("sentence_index", 0)),
            instruction=str(payload.get("instruction") or "更干脆利落，去AI套话"),
            anchors=payload.get("anchors") or {},
        )
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/dakang/learn-confirm")
def api_dakang_learn_confirm(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.unified_memory_service import record_edit_and_learn_triple
    from .services.dakang_card_engine import build_four_delivery_formats, render_dakang_card_svg, DEFAULT_RISK_FOOTER
    date_str = str(payload.get("date") or "")
    phase = str(payload.get("phase") or "review")
    regime_key = str(payload.get("regime_key") or "oscillation_shrink_bottom")
    final_hl = str(payload.get("final_headline") or "").strip()
    final_body = str(payload.get("final_body") or "").strip()
    if not date_str or not final_hl or not final_body:
        raise HTTPException(400, "缺少日期、标题或正文")

    res = record_edit_and_learn_triple(
        date_str=date_str,
        phase=phase,
        regime_key=regime_key,
        before_headline=str(payload.get("before_headline") or final_hl),
        before_body=str(payload.get("before_body") or final_body),
        final_headline=final_hl,
        final_body=final_body,
        chosen_variant=str(payload.get("chosen_variant") or ""),
    )
    try:
        from .services.snapshot_precompute_service import save_confirmed_card_to_timeline
        save_confirmed_card_to_timeline(
            date_str=date_str,
            phase=phase,
            headline=final_hl,
            body=final_body,
            at_hhmm=str(payload.get("at") or ""),
        )
    except Exception:
        pass
    author = str(payload.get("author_tag") or "dakang")
    header_meta = str(payload.get("header_meta") or f"盘后观察 · {date_str}")
    metrics = list(payload.get("metrics") or [])
    catalyst = str(payload.get("catalyst") or "")
    style = str(payload.get("style") or "classic")
    card_obj = {
        "author_tag": author,
        "header_meta": header_meta,
        "headline": final_hl,
        "body": final_body,
        "metrics": metrics,
        "catalyst": catalyst,
        "footer": DEFAULT_RISK_FOOTER,
    }
    svg = render_dakang_card_svg(card_obj, style=style)
    formats = build_four_delivery_formats(
        author=author,
        header_meta=header_meta,
        headline=final_hl,
        body=final_body,
        metrics=metrics,
        catalyst=catalyst,
        footer=DEFAULT_RISK_FOOTER,
    )
    return {"ok": True, "svg": svg, "formats": formats, **res}


@app.post("/api/dakang/render-svg")
def api_dakang_render_svg(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.dakang_card_engine import render_dakang_card_svg, build_four_delivery_formats, DEFAULT_RISK_FOOTER
    style = str(payload.get("style") or "classic")
    card_obj = {
        "author_tag": str(payload.get("author_tag") or "dakang"),
        "header_meta": str(payload.get("header_meta") or ""),
        "headline": str(payload.get("headline") or ""),
        "body": str(payload.get("body") or ""),
        "metrics": list(payload.get("metrics") or []),
        "catalyst": str(payload.get("catalyst") or ""),
        "footer": str(payload.get("footer") or DEFAULT_RISK_FOOTER),
    }
    return {
        "ok": True,
        "svg": render_dakang_card_svg(card_obj, style=style),
        "formats": build_four_delivery_formats(
            author=card_obj["author_tag"],
            header_meta=card_obj["header_meta"],
            headline=card_obj["headline"],
            body=card_obj["body"],
            metrics=card_obj["metrics"],
            catalyst=card_obj["catalyst"],
            footer=card_obj["footer"],
        ),
    }


@app.post("/api/dakang/share")
def api_create_dakang_share(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.dakang_card_engine import create_tracked_share_link
    res = create_tracked_share_link(
        phase=str(payload.get("phase") or "review"),
        date_str=str(payload.get("date") or ""),
        card=payload.get("card") or {},
        style=str(payload.get("style") or "classic"),
        channel_tag=str(payload.get("channel_tag") or "微信私聊"),
    )
    return {"ok": True, **res}


@app.get("/api/dakang/shares")
def api_list_dakang_shares() -> dict[str, Any]:
    from .services.dakang_card_engine import list_share_tracking_stats
    return {"ok": True, "items": list_share_tracking_stats()}


@app.post("/api/dakang/share/{share_id}/event")
async def api_record_dakang_share_event(share_id: str, request: Request) -> dict[str, Any]:
    from .services.dakang_card_engine import record_share_event
    try:
        raw = await request.body()
        body = json.loads(raw.decode("utf-8")) if raw else {}
    except Exception:
        body = {}
    ev = str(body.get("event") or "open")
    dwell = int(body.get("dwell_sec") or 0)
    rec = record_share_event(share_id, event_type=ev, dwell_sec=dwell)
    return {"ok": rec is not None}


@app.get("/s/{share_id}")
def serve_dakang_tracked_share_h5(share_id: str) -> Response:
    from .services.dakang_card_engine import render_tracked_share_html
    html_str = render_tracked_share_html(share_id)
    if not html_str:
        raise HTTPException(404, "分享卡片不存在或已过期")
    return Response(content=html_str, media_type="text/html; charset=utf-8")


@app.post("/api/dakang/{action}")
def dakang_write(action: Literal["confirm","edit"], payload: dict[str, Any]):
    from .services.dakang import confirm, edit
    try:
        return (confirm if action == "confirm" else edit)(payload)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/review/playbook")
def api_get_review_playbook() -> dict[str, Any]:
    from .services.tiger_memory import memory_center
    from .services.advisor_playbook_service import get_advisor_playbook, list_learned_memories

    return {
        "ok": True,
        "center": memory_center(),
        "playbook": get_advisor_playbook(),
        "memories": list_learned_memories(),
    }


@app.put("/api/review/playbook")
def api_save_review_playbook(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.advisor_playbook_service import list_learned_memories, save_advisor_playbook

    if "notes" in payload:
        from .services.tiger_memory import save_notes
        save_notes(payload["notes"])
    pb = save_advisor_playbook(payload or {})
    return {
        "ok": True,
        "playbook": pb,
        "memories": list_learned_memories(),
    }


@app.delete("/api/review/playbook/memory/{mem_id}")
def api_delete_review_playbook_memory(mem_id: int) -> dict[str, Any]:
    from .services.advisor_playbook_service import delete_learned_memory

    items = delete_learned_memory(mem_id)
    return {"ok": True, "memories": items}


@app.post("/api/review/scenarios/ai")
def api_generate_review_scenarios_ai(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        res = polish_or_generate_review_scenarios(payload)
        invalidate_review_cache(str((payload or {}).get("date") or "") or None)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 生成盘后定调失败：{e}") from e


@app.post("/api/review/catalysts/refresh")
def api_refresh_review_catalysts(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        date_arg = str((payload or {}).get("date") or "").strip() or None
        rev = build_market_review_data(target_date=date_arg, force=False)
        date_str = str(rev.get("date") or date_arg or datetime.now().strftime("%Y-%m-%d"))
        breadth = rev.get("breadth") or {}
        sentiment = rev.get("sentiment") or {}
        etf_sum = rev.get("etf_flow_summary") or {}
        from .services.tiger_research import research
        market_stats_ctx = {
            "research": research(rev),
            "total_turnover_yi": rev.get("total_turnover_yi"),
            "turnover_diff_yi": rev.get("turnover_diff_yi"),
            "turnover_diff_pct": rev.get("turnover_diff_pct"),
            "up_count": breadth.get("up"),
            "down_count": breadth.get("down"),
            "limit_up": breadth.get("limit_up"),
            "limit_down": breadth.get("limit_down"),
            "broken": breadth.get("broken"),
            "seal_rate_pct": breadth.get("seal_rate_pct"),
            "prev_zt_premium_pct": breadth.get("prev_zt_premium_pct"),
            "sentiment_temp": sentiment.get("temperature"),
            "sentiment_stage": sentiment.get("stage"),
            "etf_latest_diff_yi": etf_sum.get("latest_diff_yi") if etf_sum.get("available") else None,
        }
        res = refresh_market_catalysts_sync(
            date_str=date_str,
            indices=rev.get("indices") or [],
            ind_top=rev.get("industry_top") or [],
            ind_bottom=rev.get("industry_bottom") or [],
            market_stats=market_stats_ctx,
        )
        invalidate_review_cache(date_str)
        return {
            "ok": True,
            "date": date_str,
            "news_catalysts": res.get("catalysts") or [],
            "catalyst_note": str(res.get("note") or ""),
            "model": str(res.get("model") or ""),
        }
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"盘面催化重新归因失败：{e}") from e


@app.post("/api/review/ai")
def api_generate_review_ai(payload: AIRequestPayload) -> dict[str, Any]:
    try:
        res = generate_review_ai_report(
            target_date=payload.date,
            provider=payload.provider,
            force=payload.force,
        )
        invalidate_review_cache(payload.date)
        return res
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 复盘报告生成失败：{e}") from e


@app.post("/api/review/ai/stream")
def api_stream_review_ai(payload: AIRequestPayload):
    try:
        gen = stream_review_ai_report(target_date=payload.date, provider=payload.provider)
        return StreamingResponse(gen, media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 复盘流式启动失败：{e}") from e


@app.post("/api/review/client-write/stream")
def api_stream_client_write(payload: dict[str, Any]):
    try:
        gen = stream_client_write_draft(
            target_date=payload.get("date"),
            scene_type=str(payload.get("scene_type") or "盘后大盘复盘"),
            custom_focus=str(payload.get("custom_focus") or ""),
            provider=payload.get("provider"),
        )
        return StreamingResponse(gen, media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"对客文稿流式启动失败：{e}") from e


# ---------- 个人满意对客范文库（Few-Shot 去 AI 腔） ----------
@app.get("/api/style-samples")
def api_list_style_samples(scene_type: str = Query(default="")) -> dict[str, Any]:
    items = list_style_samples(scene_type=scene_type)
    return {"ok": True, "count": len(items), "items": items}


@app.post("/api/style-samples")
def api_add_style_sample(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        items = add_style_sample(
            scene_type=str(payload.get("scene_type") or "盘后大盘复盘"),
            content=str(payload.get("content") or ""),
            note=str(payload.get("note") or ""),
        )
        return {"ok": True, "count": len(items), "items": items}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.delete("/api/style-samples/{sample_id}")
def api_delete_style_sample(sample_id: int) -> dict[str, Any]:
    items = delete_style_sample(sample_id)
    return {"ok": True, "count": len(items), "items": items}


@app.get("/api/style-dna")
def api_get_style_dna() -> dict[str, Any]:
    return {"ok": True, "dna": get_style_dna(force_refresh=False)}


@app.post("/api/style-dna/refresh")
def api_refresh_style_dna() -> dict[str, Any]:
    return {"ok": True, "dna": get_style_dna(force_refresh=True)}


@app.post("/api/review/client-write")
def api_client_write(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return generate_client_write_draft(
            target_date=payload.get("date"),
            scene_type=str(payload.get("scene_type") or "盘后大盘复盘"),
            custom_focus=str(payload.get("custom_focus") or ""),
            provider=payload.get("provider"),
        )
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"对客文稿生成失败：{e}") from e


# ---------- 下一级：宽基 ETF 资金观察 ----------
@app.get("/api/macro/etf-flow")
def api_get_macro_etf_flow(
    window: str = Query(default="1y", description="3m / 6m / 1y / all"),
    nav_code: str = Query(default="510300", description="右轴单位净值标的 ETF 代码"),
    force: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        return get_etf_flow_overview(window=window, nav_code=nav_code, force=force)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"加载宽基 ETF 份额资金观察失败：{e}") from e


# ---------- ETF 资产热度表与多因子轮动回测 ----------
@app.get("/api/etf-heat")
def api_get_etf_heat(
    lookback_days: int = Query(default=20, ge=10, le=40, description="热度计算与动量周期(天)"),
    window: str = Query(default="1y", description="回测窗口: 1y / 3y"),
    mode: str = Query(default="top2_defense", description="轮动模式: top1 / top2 / top2_defense"),
    fee_bps: float = Query(default=3.0, ge=0.0, le=50.0, description="单边佣金(万分之几，3=万3，0.5=万0.5)"),
    min_fee_yuan: float = Query(default=5.0, ge=0.0, le=50.0, description="单笔最低起收(元，默认5元，优惠0.2元)"),
    capital_wan: float = Query(default=10.0, ge=1.0, le=10000.0, description="模拟本金(万元，用于精确计算最低起收)"),
    rebalance_days: int = Query(default=1, ge=1, le=20, description="调仓检查频率(交易日)"),
    force: bool = Query(default=False, description="强制刷新底层行情缓存"),
) -> dict[str, Any]:
    from .services.etf_heat_service import get_etf_heat_workspace

    try:
        return get_etf_heat_workspace(
            lookback_days=lookback_days,
            window=window,
            mode=mode,
            fee_bps=fee_bps,
            min_fee_yuan=min_fee_yuan,
            capital_wan=capital_wan,
            rebalance_days=rebalance_days,
            force=force,
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"加载 ETF 资产热度表失败：{e}") from e


@app.post("/api/etf-heat/backtest")
def api_post_etf_heat_backtest(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.etf_heat_service import get_etf_heat_workspace

    p = payload or {}
    try:
        return get_etf_heat_workspace(
            lookback_days=int(p.get("lookback_days", 20)),
            window=str(p.get("window") or "1y"),
            mode=str(p.get("mode") or "top2_defense"),
            fee_bps=float(p.get("fee_bps", 3.0)),
            min_fee_yuan=float(p.get("min_fee_yuan", 5.0)),
            capital_wan=float(p.get("capital_wan", 10.0)),
            rebalance_days=int(p.get("rebalance_days", 1)),
            force=bool(p.get("force", False)),
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"执行 ETF 轮动回测失败：{e}") from e


# ---------- 下一级：快讯催化池 ----------
@app.get("/api/news")
def api_get_news(
    kind: str = Query(default="all"),
    level: str = Query(default="all"),
    tag: str = Query(default=""),
    source_name: str = Query(default=""),
    only_watch: bool = Query(default=False),
    q: str = Query(default=""),
    limit: int = Query(default=40, ge=1, le=100),
) -> dict[str, Any]:
    return query_news_feed(
        kind=kind, level=level, tag=tag, source_name=source_name, only_watch=only_watch, q=q, limit=limit
    )


@app.post("/api/news/poll")
def api_poll_news_now() -> dict[str, Any]:
    tel = {"inserted": 0}
    errs = []
    try:
        tel = poll_telegraph_news()
    except Exception as e:  # noqa: BLE001
        errs.append(f"电报:{e}")
    return {
        "ok": True,
        "telegraph_inserted": tel.get("inserted", 0),
        "warnings": errs,
    }


@app.post("/api/news/{item_id}/ai")
def api_news_item_ai(item_id: int) -> dict[str, Any]:
    try:
        return generate_news_item_ai_digest(item_id)
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get("/api/news/brief")
def api_get_news_brief() -> dict[str, Any]:
    today_str = datetime.now().strftime("%Y-%m-%d")
    with SessionLocal() as s:
        saved = s.execute(
            select(Report).where(Report.kind == "news_brief", Report.ref == "daily", Report.date == today_str)
        ).scalar_one_or_none()
        if saved and saved.ai_text:
            return {
                "has_brief": True,
                "date": today_str,
                "content": saved.ai_text,
                "model": saved.ai_model or "",
                "updated_at": saved.updated_at.strftime("%Y-%m-%d %H:%M:%S") if saved.updated_at else "",
            }
    return {"has_brief": False, "date": today_str}


@app.post("/api/news/brief")
def api_generate_news_brief(payload: AIRequestPayload) -> dict[str, Any]:
    try:
        res = generate_daily_news_brief(force=payload.force)
        return {"has_brief": True, **res}
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# ---------- 系统设置与运行监控 ----------
from .services.ai_settings import router as ai_settings_router
app.include_router(ai_settings_router)


@app.get("/api/settings/llm")
def api_get_llm_settings() -> dict[str, Any]:
    return {
        "config": llm.get_llm_config(masked=True),
        "usage": llm.get_usage_summary(),
    }


@app.put("/api/settings/llm")
def api_save_llm_settings(payload: dict[str, Any]) -> dict[str, Any]:
    cfg = llm.save_llm_config(payload)
    return {"ok": True, "config": cfg}


@app.post("/api/settings/llm/test")
def api_test_llm_provider(payload: ProviderTestPayload) -> dict[str, Any]:
    try:
        msg = llm.test_provider(payload.provider)
        return {"ok": True, "message": msg}
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/settings/notify")
def api_get_notify_settings() -> dict[str, Any]:
    return {
        "config": notifier.get_notify_config(masked=True),
        "in_dnd": notifier.is_in_dnd(),
        "logs": notifier.list_notification_logs(limit=40),
    }


@app.put("/api/settings/notify")
def api_save_notify_settings(payload: dict[str, Any]) -> dict[str, Any]:
    cfg = notifier.save_notify_config(payload)
    return {"ok": True, "config": cfg, "in_dnd": notifier.is_in_dnd()}


@app.post("/api/settings/notify/test")
def api_test_notify_channel(payload: NotifyTestPayload) -> dict[str, Any]:
    try:
        msg = notifier.test_channel(payload.channel)
        return {"ok": True, "message": msg}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/settings/cookies")
def api_get_platform_cookies() -> dict[str, Any]:
    ths_c = str(get_setting("ths_hot_cookie", "") or "")
    xq_c = str(get_setting("xq_hot_cookie", "") or "")
    return {
        "ths_hot_configured": bool(ths_c.strip()),
        "ths_hot_preview": (ths_c[:18] + "..." + ths_c[-10:]) if len(ths_c) > 32 else ("已配置" if ths_c else ""),
        "xq_hot_configured": bool(xq_c.strip()),
        "xq_hot_preview": (xq_c[:18] + "..." + xq_c[-10:]) if len(xq_c) > 32 else ("已配置" if xq_c else ""),
    }


@app.put("/api/settings/cookies")
def api_save_platform_cookies(payload: dict[str, Any]) -> dict[str, Any]:
    changed = False
    if "ths_hot_cookie" in payload:
        set_setting("ths_hot_cookie", str(payload.get("ths_hot_cookie") or "").strip())
        changed = True
    if "xq_hot_cookie" in payload:
        set_setting("xq_hot_cookie", str(payload.get("xq_hot_cookie") or "").strip())
        changed = True
    if changed:
        cache.set("cockpit:hot_agg_v1", None, -1)
    return api_get_platform_cookies()


@app.get("/api/system/status")
def api_system_status() -> dict[str, Any]:
    from .services.chromium_cdp_pool import cdp_pool
    from .tenant import is_multi_tenant_enabled

    return {
        "market": market_phase_label(),
        "datasource": source_health.snapshot(),
        "research_metrics": research_metrics.snapshot(),
        "scheduler": get_scheduler_status(),
        "storage": market_store.storage_stats(),
        "cache": cache.stats(),
        "cdp_pool": cdp_pool.status(),
        "multi_tenant": is_multi_tenant_enabled(),
        "ai_usage": llm.get_usage_summary(limit=15),
    }


@app.post("/api/system/sync")
def api_trigger_sync() -> dict[str, Any]:
    return trigger_background_sync(manual=True)


@app.post("/api/system/cache/clear")
def api_clear_cache() -> dict[str, Any]:
    removed = cache.cleanup(max_age_days=0)
    pruned = cache.prune_app_db_bloat(vacuum=True)
    legacy_duckdb = market_store.cleanup_verified_legacy_duckdb()
    invalidate_review_cache()
    llm.invalidate_llm_runtime_caches()
    llm.invalidate_llm_prompt_cache()
    return {
        "ok": True,
        "removed_files": removed,
        "pruned_app_db": pruned,
        "legacy_duckdb_cleaned": legacy_duckdb,
        "cache": cache.stats(),
        "storage": market_store.storage_stats(),
    }


# ---------- 行业与主题透视镜（多篮子 PK + 单行业深潜） ----------
@app.get("/api/sector-lens/catalog")
def api_sector_lens_catalog(request: Request) -> Response:
    data = {
        "config": get_sector_lens_config(),
        "preset_groups": get_basket_groups(),
        "industries": list_ths_industries_catalog(),
    }
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    etag = '"' + hashlib.blake2b(raw, digest_size=12).hexdigest() + '"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-cache"})
    return Response(
        content=raw,
        media_type="application/json; charset=utf-8",
        headers={"ETag": etag, "Cache-Control": "no-cache"},
    )


@app.get("/api/sector-lens/compare")
def api_sector_lens_compare_get(
    group_id: str = Query(default="tech_chains"),
    period: str = Query(default="60d"),
    force: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        return compare_sector_baskets(group_id=group_id, period=period, force=force)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"主题篮子横向对比加载失败：{e}") from e


@app.post("/api/sector-lens/compare")
def api_sector_lens_compare_post(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return compare_sector_baskets(
            group_id=str(payload.get("group_id") or "tech_chains"),
            baskets_override=payload.get("baskets"),
            period=str(payload.get("period") or "60d"),
            force=bool(payload.get("force", False)),
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"自定义篮子对比失败：{e}") from e


@app.get("/api/sector-lens/industry")
def api_sector_lens_industry(
    industry: str = Query(default="食品饮料"),
    period: str = Query(default="60d"),
    force: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        return get_single_industry_lens(industry_name=industry, period=period, force=force)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"单行业深度透视加载失败：{e}") from e


@app.put("/api/sector-lens/config")
def api_save_sector_lens_config(payload: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "config": save_sector_lens_config(payload)}


@app.put("/api/sector-lens/presets")
def api_save_sector_lens_presets(payload: dict[str, Any]) -> dict[str, Any]:
    groups = payload.get("groups") or []
    return {"ok": True, "preset_groups": save_basket_groups(groups)}


@app.post("/api/sector-lens/presets/reset")
def api_reset_sector_lens_presets() -> dict[str, Any]:
    return {"ok": True, "preset_groups": reset_basket_groups()}


@app.get("/api/sector-lens/search-stocks")
def api_sector_lens_search_stocks(q: str = Query(default=""), limit: int = Query(default=15, ge=1, le=50)) -> dict[str, Any]:
    return {"items": market_store.search_stocks(q, limit=limit)}


@app.post("/api/sector-lens/ai-summary")
def api_sector_lens_ai_summary(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return generate_sector_lens_ai_insight(payload)
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 对比提炼失败：{e}") from e


@app.put("/api/sector-lens/scenarios")
def api_save_sector_lens_scenarios(payload: dict[str, Any]) -> dict[str, Any]:
    return save_sector_lens_custom_insight(payload)


# ---------- 跨市场个股基本面与分行业估值透视 ----------
@app.get("/api/stock-research/paradigms")
def api_get_valuation_paradigms() -> dict[str, Any]:
    from .services.valuation_paradigms import get_stock_paradigm_overrides, list_paradigms

    return {
        "ok": True,
        "paradigms": list_paradigms(),
        "overrides": get_stock_paradigm_overrides(),
    }


@app.put("/api/stock-research/paradigms")
def api_save_valuation_paradigms(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.valuation_paradigms import save_paradigms

    items = payload.get("paradigms") or []
    return {"ok": True, "paradigms": save_paradigms(items)}


@app.post("/api/stock-research/paradigms/reset")
def api_reset_valuation_paradigms() -> dict[str, Any]:
    from .services.valuation_paradigms import reset_paradigms

    return {"ok": True, "paradigms": reset_paradigms()}


@app.put("/api/stock-research/override-paradigm")
def api_override_stock_paradigm(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.valuation_paradigms import set_stock_paradigm_override

    canonical = str(payload.get("canonical") or "").strip()
    paradigm_id = payload.get("paradigm_id")
    if not canonical:
        raise HTTPException(status_code=400, detail="缺少 canonical 标的代码")
    return {"ok": True, "overrides": set_stock_paradigm_override(canonical, paradigm_id)}


@app.post("/api/stock-research/analyze")
def api_analyze_client_stocks(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.stock_research_service import analyze_client_stock_list

    try:
        raw_text = str(payload.get("raw_text") or "")
        force = bool(payload.get("force", False))
        overrides = payload.get("overrides") if isinstance(payload.get("overrides"), dict) else None
        return analyze_client_stock_list(raw_text=raw_text, force=force, overrides=overrides)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"跨市场个股基本面分析失败：{e}") from e


@app.post("/api/stock-research/ai-digest")
def api_stock_research_ai_digest(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.stock_research_service import generate_stock_deep_ai_digest

    try:
        items = payload.get("items") or []
        custom_focus = str(payload.get("custom_focus") or "")
        return generate_stock_deep_ai_digest(items=items, custom_focus=custom_focus)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 护城河与对客底稿生成失败：{e}") from e


@app.get("/api/stock-research/assumptions")
def api_get_stock_assumptions() -> dict[str, Any]:
    from .services.stock_research_analytics import get_stock_assumptions

    return {"ok": True, "assumptions": get_stock_assumptions()}


@app.put("/api/stock-research/assumptions")
def api_save_stock_assumption(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.stock_research_analytics import save_stock_assumption

    try:
        canonical = str(payload.get("canonical") or "").strip()
        return {"ok": True, "assumptions": save_stock_assumption(canonical, payload)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.delete("/api/stock-research/assumptions/{canonical}")
def api_delete_stock_assumption(canonical: str) -> dict[str, Any]:
    from .services.stock_research_analytics import delete_stock_assumption

    return {"ok": True, "assumptions": delete_stock_assumption(canonical)}


@app.get("/api/stock-research/watchlists")
def api_list_stock_watchlists() -> dict[str, Any]:
    from .services.stock_research_analytics import list_client_watchlists

    return {"ok": True, "items": list_client_watchlists()}


@app.post("/api/stock-research/watchlists")
def api_save_stock_watchlist(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.stock_research_analytics import save_client_watchlist

    try:
        items = save_client_watchlist(
            name=str(payload.get("name") or ""),
            raw_text=str(payload.get("raw_text") or ""),
            note=str(payload.get("note") or ""),
        )
        return {"ok": True, "items": items}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.delete("/api/stock-research/watchlists/{watchlist_id}")
def api_delete_stock_watchlist(watchlist_id: str) -> dict[str, Any]:
    from .services.stock_research_analytics import delete_client_watchlist

    return {"ok": True, "items": delete_client_watchlist(watchlist_id)}


@app.post("/api/stock-research/watchlists/{watchlist_id}/snapshot")
def api_record_watchlist_snapshot(watchlist_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.client_followup_service import record_watchlist_snapshot

    try:
        items = (payload or {}).get("items")
        return record_watchlist_snapshot(watchlist_id=watchlist_id, items=items)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/stock-research/watchlists/{watchlist_id}/followup")
def api_get_watchlist_followup(watchlist_id: str) -> dict[str, Any]:
    from .services.client_followup_service import compute_watchlist_followup

    try:
        return compute_watchlist_followup(watchlist_id=watchlist_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/client-copy/multi-channel")
def api_rewrite_multi_channel_copy(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.client_followup_service import rewrite_brief_multi_channel

    p = payload or {}
    try:
        return rewrite_brief_multi_channel(
            scene=str(p.get("scene") or "review"),
            source_text=str(p.get("source_text") or ""),
            date_str=str(p.get("date") or ""),
            client_hint=str(p.get("client_hint") or ""),
            use_ai=bool(p.get("use_ai", True)),
            force=bool(p.get("force", False)),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"三渠道去同质化改写失败：{e}") from e


@app.get("/api/review/verification-ledger")
def api_get_review_verification_ledger(days: int = Query(default=30, ge=5, le=60)) -> dict[str, Any]:
    from .services.scenario_tracker_service import build_verification_ledger

    return build_verification_ledger(days=days)


@app.get("/api/ledger/scorecard")
def api_get_ledger_scorecard(days: int = Query(default=30, ge=5, le=90)) -> dict[str, Any]:
    from .services.ledger_scorecard_service import compute_ledger_scorecard

    return compute_ledger_scorecard(days=days)


# ---------- 投研逻辑假设与硬性证伪账本 ----------
@app.get("/api/theses")
def api_list_theses(with_quotes: bool = Query(default=True)) -> dict[str, Any]:
    from .services.thesis_service import list_theses

    items = list_theses(with_quotes=with_quotes)
    return {"ok": True, "count": len(items), "items": items}


@app.get("/api/theses/triggers")
def api_get_triggered_theses(with_quotes: bool = Query(default=True)) -> dict[str, Any]:
    from .services.thesis_service import get_today_triggered_theses

    items = get_today_triggered_theses(with_quotes=with_quotes)
    return {"ok": True, "count": len(items), "items": items}


@app.put("/api/theses")
def api_upsert_thesis(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.thesis_service import upsert_thesis

    try:
        item = upsert_thesis(payload or {})
        return {"ok": True, "item": item}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.delete("/api/theses/{code}")
def api_delete_thesis(code: str) -> dict[str, Any]:
    from .services.thesis_service import delete_thesis

    return {"ok": delete_thesis(code)}


# ---------- A股每周打新监控与对客转化雷达（沪深新股 + 北交所 + 可转债） ----------
@app.get("/api/ipo-radar")
def api_get_ipo_radar(
    week_offset: int | None = Query(default=None, description="0=本周，1=下周，默认周末自动预览下周"),
    force: bool = Query(default=False, description="是否跳过缓存强制刷新实盘数据"),
    bse_budget_wan: float = Query(default=100.0, ge=1.0, le=50000.0, description="北交所打新可用现金测算基数（万元）"),
) -> dict[str, Any]:
    from .services.ipo_radar_service import get_ipo_radar_workspace

    try:
        return get_ipo_radar_workspace(
            week_offset=week_offset,
            force=force,
            bse_budget_wan=bse_budget_wan,
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"加载打新雷达失败：{e}") from e


@app.post("/api/ipo-radar/bse-calculator")
def api_ipo_radar_bse_calculator(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.ipo_radar_service import get_ipo_radar_workspace

    p = payload or {}
    budget_wan = float(p.get("budget_wan") or 100.0)
    ws = get_ipo_radar_workspace(week_offset=p.get("week_offset"), force=False, bse_budget_wan=budget_wan)
    return {
        "ok": True,
        "bse_cash_plan": ws.get("bse_cash_plan") or {},
        "hnw_wechat_draft": (ws.get("tiered_wechat_drafts") or {}).get("hnw", ""),
    }


@app.put("/api/ipo-radar/config")
def api_save_ipo_radar_config(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.ipo_radar_service import save_ipo_radar_config

    return {"ok": True, "config": save_ipo_radar_config(payload or {})}


@app.post("/api/ipo-radar/ai-digest")
def api_ipo_radar_ai_digest(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.ipo_radar_service import generate_ipo_weekly_ai_digest

    try:
        p = payload or {}
        week_offset = p.get("week_offset")
        custom_focus = str(p.get("custom_focus") or "")
        client_tier = str(p.get("client_tier") or "all")
        return generate_ipo_weekly_ai_digest(
            week_offset=week_offset,
            custom_focus=custom_focus,
            client_tier=client_tier,
        )
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 打新白话与微信提醒生成失败：{e}") from e


@app.post("/api/ipo-radar/send-push")
def api_ipo_radar_send_push(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.ipo_radar_service import send_weekly_ipo_push

    p = payload or {}
    week_offset = p.get("week_offset")
    res = send_weekly_ipo_push(manual=True, week_offset=week_offset)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=f"打新周报推送未成功：{res.get('dispatch')}")
    return res


# ---------- 知行合一 · 公开模拟盘 ----------
@app.get("/api/sim-portfolio")
def api_get_sim_portfolio() -> dict[str, Any]:
    from .services.sim_portfolio_service import get_portfolio_dashboard

    try:
        return get_portfolio_dashboard()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"加载模拟盘看板失败：{e}") from e


@app.get("/api/sim-portfolio/quote")
def api_sim_portfolio_quote(code: str = Query(..., description="6位股票或ETF代码")) -> dict[str, Any]:
    from .services.sim_portfolio_service import lookup_security_quote

    try:
        return {"ok": True, "quote": lookup_security_quote(code)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/sim-portfolio/trade")
def api_sim_portfolio_trade(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.sim_portfolio_service import execute_sim_trade

    try:
        return execute_sim_trade(payload or {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"模拟盘下单失败：{e}") from e


@app.put("/api/sim-portfolio/account")
def api_sim_portfolio_update_account(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.sim_portfolio_service import update_sim_account

    return update_sim_account(payload or {})


@app.post("/api/sim-portfolio/reset")
def api_sim_portfolio_reset(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    from .services.sim_portfolio_service import reset_sim_account

    try:
        return reset_sim_account(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# ---------- 统一研究底座 Phase 1 ----------
def _research_error(exc: Exception) -> HTTPException:
    if isinstance(exc, research_base_service.ResearchValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=f"研究底座操作失败：{exc}")


@app.get("/api/research/overview")
def api_research_overview() -> dict[str, Any]:
    return research_base_service.get_overview()


@app.get("/api/research/sources")
def api_research_sources(
    domain: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return {"ok": True, "items": research_base_service.list_sources(domain=domain, status=status, limit=limit)}


@app.post("/api/research/sources")
def api_register_research_source(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "source": research_base_service.register_source(payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/sources/{source_id}")
def api_get_research_source(source_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "source": research_base_service.get_source(source_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.patch("/api/research/sources/{source_id}")
def api_update_research_source(source_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {
            "ok": True,
            "source": research_base_service.update_source_status(
                source_id,
                status=str((payload or {}).get("status") or ""),
                error=str((payload or {}).get("error") or ""),
            ),
        }
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/documents")
def api_research_documents(
    source_id: int | None = Query(default=None, ge=1),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return {"ok": True, "items": research_base_service.list_documents(source_id=source_id, status=status, limit=limit)}


@app.post("/api/research/documents")
def api_save_research_document(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "document": research_base_service.save_document(payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/documents/{document_id}")
def api_get_research_document(document_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "document": research_base_service.get_document(document_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/facts")
def api_research_facts(
    domain: str | None = Query(default=None),
    indicator: str | None = Query(default=None),
    fact_key: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
) -> dict[str, Any]:
    return {
        "ok": True,
        "items": research_base_service.list_facts(
            domain=domain,
            indicator=indicator,
            fact_key=fact_key,
            status=status,
            limit=limit,
        ),
    }


@app.post("/api/research/facts")
def api_record_research_fact(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "fact": research_base_service.record_fact(payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/facts/{fact_id}")
def api_get_research_fact(fact_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "fact": research_base_service.get_fact(fact_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.post("/api/research/metrics")
def api_record_research_metric(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "metric": research_base_service.record_metric(payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/events")
def api_research_events(
    event_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return {"ok": True, "items": research_base_service.list_events(event_type=event_type, status=status, limit=limit)}


@app.post("/api/research/events")
def api_record_research_event(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "event": research_base_service.record_event(payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/events/{event_id}")
def api_get_research_event(event_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "event": research_base_service.get_event(event_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/snapshots")
def api_research_snapshots(
    domain: str | None = Query(default=None),
    sealed: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return {"ok": True, "items": research_base_service.list_snapshots(domain=domain, sealed=sealed, limit=limit)}


@app.post("/api/research/snapshots")
def api_create_research_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "snapshot": research_base_service.create_snapshot(payload or {}, seal=False)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/snapshots/{snapshot_id}")
def api_get_research_snapshot(snapshot_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "snapshot": research_base_service.get_snapshot(snapshot_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.post("/api/research/snapshots/{snapshot_id}/seal")
def api_seal_research_snapshot(snapshot_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "snapshot": research_base_service.seal_snapshot(snapshot_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/tasks")
def api_research_tasks(
    report_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return {"ok": True, "items": research_base_service.list_tasks(report_type=report_type, status=status, limit=limit)}


@app.post("/api/research/tasks")
def api_create_research_task(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "task": research_base_service.create_task(payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/tasks/{task_id}")
def api_get_research_task(task_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "task": research_base_service.get_task(task_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.patch("/api/research/tasks/{task_id}")
def api_update_research_task(task_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "task": research_base_service.update_task(task_id, payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/tasks/{task_id}/claims")
def api_list_research_claims(task_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "items": research_base_service.list_claims(task_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.post("/api/research/tasks/{task_id}/claims")
def api_create_research_claim(task_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "claim": research_base_service.create_claim(task_id, payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.get("/api/research/tasks/{task_id}/reports")
def api_list_research_report_versions(task_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "items": research_base_service.list_report_versions(task_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.post("/api/research/tasks/{task_id}/reports")
def api_create_research_report_version(task_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "report": research_base_service.create_report_version(task_id, payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.post("/api/research/reports/{report_id}/review")
def api_review_research_report(report_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "report": research_base_service.review_report_version(report_id, payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.post("/api/research/reports/{report_id}/publish")
def api_publish_research_report(report_id: int) -> dict[str, Any]:
    try:
        return {"ok": True, "report": research_base_service.publish_report_version(report_id)}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.post("/api/research/evidence")
def api_link_research_evidence(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "evidence": research_base_service.link_evidence(payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.post("/api/research/ai-runs")
def api_start_research_ai_run(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "run": research_base_service.start_ai_run(payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


@app.post("/api/research/ai-runs/{run_id}/finish")
def api_finish_research_ai_run(run_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"ok": True, "run": research_base_service.finish_ai_run(run_id, payload or {})}
    except Exception as exc:  # noqa: BLE001
        raise _research_error(exc) from exc


# ---------- 前端静态产物托管（SPA 路由回退） ----------
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", _ImmutableStaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API 路径不存在")
    target = FRONTEND_DIST / full_path
    if full_path and target.exists() and target.is_file():
        return FileResponse(str(target))
    index_file = FRONTEND_DIST / "index.html"
    if index_file.exists():
        return FileResponse(
            str(index_file),
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )
    return {"message": "AStock Lens 后端已运行，前端尚未编译（请执行 npm run build）。"}
