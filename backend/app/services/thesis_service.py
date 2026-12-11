"""投研逻辑假设与硬性证伪追踪闭环（激活 investment_theses 账本）。

功能：
1. CRUD：创建/更新、查询、删除标的研究逻辑假设（核心逻辑、验证路标、证伪条件、观察价/目标价）。
2. 自动触发校验：结合实时行情对比 `falsify_price` 与 `target_price`，标记 `triggered_falsify` / `triggered_target`。
3. 投研闭环挂载：为 `client_writer_service` 或复盘透视提供高优先级的逻辑追踪摘要。
"""
from __future__ import annotations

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
