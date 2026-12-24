"""投研逻辑假设与硬性证伪追踪闭环（激活 investment_theses 账本）。

功能：
1. CRUD：创建/更新、查询、删除标的研究逻辑假设（核心逻辑、验证路标、证伪条件、观察价/目标价）。
2. 自动触发校验：结合实时行情对比 `falsify_price` 与 `target_price`，标记 `triggered_falsify` / `triggered_target`。
3. 投研闭环挂载：为 `client_writer_service` 或复盘透视提供高优先级的逻辑追踪摘要。
"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import desc, select

from ..datasource.akshare_source import source
from ..db import InvestmentThesis, SessionLocal
from ..market_store import market_store
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)


def _row_to_dict(row: InvestmentThesis, live_price: float | None = None, live_pct: float | None = None) -> dict[str, Any]:
    falsify_p = row.falsify_price
    target_p = row.target_price
    status = "tracking"
    if live_price is not None:
        if falsify_p is not None and live_price <= falsify_p:
            status = "falsify_triggered"
        elif target_p is not None and live_price >= target_p:
            status = "target_reached"
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name or row.code,
        "stance": row.stance or "看多跟踪",
        "core_thesis": row.core_thesis or "",
        "verify_signposts": row.verify_signposts or "",
        "falsify_triggers": row.falsify_triggers or "",
        "falsify_price": safe_round(falsify_p, 2) if falsify_p is not None else None,
        "target_price": safe_round(target_p, 2) if target_p is not None else None,
        "live_price": safe_round(live_price, 2) if live_price is not None else None,
        "live_pct": safe_round(live_pct, 2) if live_pct is not None else None,
        "trigger_status": status,
        "updated_at": row.updated_at.strftime("%Y-%m-%d %H:%M:%S") if row.updated_at else "",
    }


def list_theses(with_quotes: bool = True) -> list[dict[str, Any]]:
    with SessionLocal() as s:
        rows = s.execute(
            select(InvestmentThesis).order_by(desc(InvestmentThesis.updated_at))
        ).scalars().all()
    if not rows:
        return []

    q_map: dict[str, dict[str, Any]] = {}
    if with_quotes:
        try:
            codes = [str(r.code).zfill(6) for r in rows if r.code]
            if codes:
                qdf = source.spot_quotes(codes)
                if qdf is not None and not qdf.empty:
                    for c_str, rec in zip(qdf["code"].astype(str).str.zfill(6), qdf.to_dict("records")):
                        q_map[c_str] = rec
        except Exception as e:
            log.debug("投研逻辑账本行情刷新跳过: %s", e)

    out = []
    for r in rows:
        q = q_map.get(str(r.code).zfill(6)) or {}
        out.append(_row_to_dict(r, live_price=q.get("price"), live_pct=q.get("pct")))
    return clean_json(out)


def upsert_thesis(payload: dict[str, Any]) -> dict[str, Any]:
    raw_code = str(payload.get("code") or "").strip()
    digits = "".join(ch for ch in raw_code if ch.isdigit())
    if len(digits) != 6:
        raise ValueError("请提供合法的 6 位证券代码")
    code = digits

    name = str(payload.get("name") or "").strip()
    if not name:
        name = market_store.get_stock_names([code]).get(code) or code

    def _opt_float(val: Any) -> float | None:
        if val is None or val == "":
            return None
        try:
            return float(val)
        except Exception:
            return None

    with SessionLocal() as s:
        row = s.execute(
            select(InvestmentThesis).where(InvestmentThesis.user_id == 1, InvestmentThesis.code == code)
        ).scalar_one_or_none()
        if row is None:
            row = InvestmentThesis(user_id=1, code=code)
            s.add(row)
        row.name = name
        row.stance = str(payload.get("stance") or row.stance or "看多跟踪").strip()
        row.core_thesis = str(payload.get("core_thesis") or "").strip()
        row.verify_signposts = str(payload.get("verify_signposts") or "").strip()
        row.falsify_triggers = str(payload.get("falsify_triggers") or "").strip()
        row.falsify_price = _opt_float(payload.get("falsify_price"))
        row.target_price = _opt_float(payload.get("target_price"))
        row.updated_at = datetime.now()
        s.commit()
        s.refresh(row)
        return clean_json(_row_to_dict(row))


def delete_thesis(code: str) -> bool:
    digits = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(digits) != 6:
        return False
    with SessionLocal() as s:
        row = s.execute(
            select(InvestmentThesis).where(InvestmentThesis.user_id == 1, InvestmentThesis.code == digits)
        ).scalar_one_or_none()
        if row is None:
            return False
        s.delete(row)
        s.commit()
        return True


def build_theses_prompt_context(limit: int = 6) -> list[dict[str, Any]]:
    """供复盘或对客长文引用的投研假设追踪摘要（仅返回激活中的条目）。"""
    items = list_theses(with_quotes=True)[:limit]
    return [
        {
            "code": it["code"],
            "name": it["name"],
            "stance": it["stance"],
            "core_thesis": it["core_thesis"],
            "verify_signposts": it["verify_signposts"],
            "falsify_triggers": it["falsify_triggers"],
            "trigger_status": it["trigger_status"],
        }
        for it in items
    ]


def get_today_triggered_theses(with_quotes: bool = True) -> list[dict[str, Any]]:
    """返回当前触发『逻辑证伪价』或『目标观察价』的标的列表（证伪预警排前）。"""
    items = list_theses(with_quotes=with_quotes)
    triggered = [
        it for it in items
        if it.get("trigger_status") in ("falsify_triggered", "target_reached")
    ]
    triggered.sort(key=lambda x: (0 if x.get("trigger_status") == "falsify_triggered" else 1, x.get("code") or ""))
    return triggered


def check_and_alert_thesis_triggers(notify: bool = True) -> dict[str, Any]:
    """盘中/定时扫描逻辑证伪账本，对新触发证伪价或目标价的标的执行每日去重 P1 告警。"""
    from . import cache, notifier

    triggered = get_today_triggered_theses(with_quotes=True)
    today_str = datetime.now().strftime("%Y-%m-%d")
    newly_alerted: list[dict[str, Any]] = []

    for it in triggered:
        code = str(it.get("code") or "")
        status = str(it.get("trigger_status") or "")
        dedup_key = f"thesis:alert:{today_str}:{code}:{status}"
        if cache.get(dedup_key):
            continue

        is_falsify = status == "falsify_triggered"
        badge = "⚠️ 逻辑证伪价触发" if is_falsify else "🎯 目标观察价触达"
        threshold_val = it.get("falsify_price") if is_falsify else it.get("target_price")
        title = f"{badge}：{it.get('name')}({code}) 现价 {it.get('live_price')}"
        body_lines = [
            f"- **标的**：{it.get('name')}（`{code}`）· 立场：{it.get('stance')}",
            f"- **实时价**：`{it.get('live_price')}`（当日 `{it.get('live_pct'):+.2f}%`）"
            if it.get("live_pct") is not None
            else f"- **实时价**：`{it.get('live_price')}`",
            f"- **触发线**：{'证伪价 ≤ ' if is_falsify else '目标价 ≥ '}`{threshold_val}`",
        ]
        if it.get("core_thesis"):
            body_lines.append(f"- **核心逻辑**：{it['core_thesis']}")
        if is_falsify and it.get("falsify_triggers"):
            body_lines.append(f"- **预设证伪条件**：{it['falsify_triggers']}")
        elif not is_falsify and it.get("verify_signposts"):
            body_lines.append(f"- **预设验证路标**：{it['verify_signposts']}")
        body_lines.append("- **建议动作**：请按既定投研纪律复核基本面与仓位，避免情绪化漂移。")

        dispatch_res: dict[str, Any] = {"sent": False, "muted": False, "results": {}}
        if notify:
            require_numeric_grounding({"title": title, "body": "\n".join(body_lines)}, it)
            try:
                dispatch_res = notifier.dispatch_notification(
                    title=title,
                    body="\n".join(body_lines),
                    level="P1",
                    channels="auto",
                    facts=it,
                )
            except Exception as e:  # noqa: BLE001
                log.warning("逻辑证伪告警推送异常(%s): %s", code, e)

        cache.set(dedup_key, {"ts": datetime.now().strftime("%H:%M:%S"), "status": status}, ttl_seconds=86400)
        newly_alerted.append({
            "code": code,
            "name": it.get("name"),
            "trigger_status": status,
            "live_price": it.get("live_price"),
            "threshold_price": threshold_val,
            "dispatch": dispatch_res,
        })

    return clean_json({
        "date": today_str,
        "triggered_count": len(triggered),
        "newly_alerted_count": len(newly_alerted),
        "triggered": triggered,
        "newly_alerted": newly_alerted,
    })
