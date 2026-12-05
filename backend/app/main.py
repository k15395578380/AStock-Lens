"""AStock Lens FastAPI 主入口（精简重构版）：
- 三大核心工作台：盘前速递（对客）、盘中看盘驾驶舱、盘后复盘与辅助写作（含宽基 ETF 与多源催化下一级）
- 系统设置与调度监控
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import select

from .config import FRONTEND_DIST
from .datasource.akshare_source import health as source_health
from .db import Report, SessionLocal, get_setting, init_db, set_setting
from .market_store import market_store
from .services import cache, llm, notifier
from .services.etf_flow_service import get_etf_flow_overview
from .services.intraday_cockpit_service import get_intraday_cockpit
from .services.intraday_mini_chart_service import get_mini_intraday_curve
from .services.intraday_snapshot_service import generate_intraday_ai_brief, save_intraday_snapshot
from .services.market_calendar import market_phase_label
from .services.morning_brief_service import (
    add_custom_morning_news,
    clear_custom_morning_news,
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
from .services.client_writer_service import generate_client_write_draft
from .services.review_service import (
    build_market_review_data,
    generate_review_ai_report,
    get_review_industry_stocks,
    list_review_history,
)
from .services.scheduler import (
    get_scheduler_status,
    start_scheduler,
    stop_scheduler,
    trigger_background_sync,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(
    title="AStock Lens - 投研与对客内容工作台",
    version="5.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
    ncfg = notifier.get_notify_config(masked=True)
    return {
        "ok": True,
        "version": "5.0.0",
        "market": market_phase_label(),
        "ai_configured": llm.available(),
        "notify_configured": bool(ncfg["feishu"].get("enabled") or ncfg["email"].get("enabled")),
        "in_dnd": notifier.is_in_dnd(),
    }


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
    symbol: str = Query(default="sh000001"),
    threshold_pct: float = Query(default=0.25, ge=0.1, le=1.5),
    force: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        return get_intraday_cockpit(symbol=symbol, threshold_pct=threshold_pct, force=force)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"加载盘中看盘驾驶舱失败：{e}") from e


@app.post("/api/intraday/cockpit/snapshot")
def api_save_intraday_snapshot() -> dict[str, Any]:
    try:
        data = get_intraday_cockpit(force=False)
        return save_intraday_snapshot(data)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"保存盘中快照失败：{e}") from e


@app.post("/api/intraday/cockpit/ai-brief")
def api_generate_intraday_ai_brief() -> dict[str, Any]:
    try:
        data = get_intraday_cockpit(force=False)
        return generate_intraday_ai_brief(data)
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"生成盘中 AI 简评失败：{e}") from e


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
    date: str | None = Query(default=None, description="交易日 YYYY-MM-DD"),
    force: bool = Query(default=False, description="是否强制重新拉取计算"),
) -> dict[str, Any]:
    try:
        return build_market_review_data(target_date=date, force=force)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"生成复盘数据失败：{e}") from e


@app.get("/api/review/history")
def api_get_review_history() -> dict[str, Any]:
    return list_review_history()


@app.post("/api/review/ai")
def api_generate_review_ai(payload: AIRequestPayload) -> dict[str, Any]:
    try:
        return generate_review_ai_report(
            target_date=payload.date,
            provider=payload.provider,
            force=payload.force,
        )
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"AI 复盘报告生成失败：{e}") from e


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
    return {
        "market": market_phase_label(),
        "datasource": source_health.snapshot(),
        "scheduler": get_scheduler_status(),
        "storage": market_store.storage_stats(),
        "ai_usage": llm.get_usage_summary(limit=15),
    }


@app.post("/api/system/sync")
def api_trigger_sync() -> dict[str, Any]:
    return trigger_background_sync(manual=True)


@app.post("/api/system/cache/clear")
def api_clear_cache() -> dict[str, Any]:
    removed = cache.cleanup(max_age_days=0)
    cache._mem.clear()
    return {
        "ok": True,
        "removed_files": removed,
        "storage": market_store.storage_stats(),
    }


# ---------- 前端静态产物托管（SPA 路由回退） ----------
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API 路径不存在")
    target = FRONTEND_DIST / full_path
    if full_path and target.exists() and target.is_file():
        return FileResponse(str(target))
    index_file = FRONTEND_DIST / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": "AStock Lens 后端已运行，前端尚未编译（请执行 npm run build）。"}
