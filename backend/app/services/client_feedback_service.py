"""客户体验建议收集：服务端 settings 持久化（零表迁移、零外传）。

设计：
- 单键 `client_feedback_v1` 存 {"items": [{ts, text, page}]}，上限 500 条 FIFO；
- 同一条文 10 分钟内重复提交视为刷屏，直接去重；
- 仅云模式下对客可见提交入口，主理人端通过 /api/advisor/feedback 查看。
"""
from __future__ import annotations

import time
from typing import Any

from ..db import get_setting, set_setting

FEEDBACK_SETTING_KEY = "client_feedback_v1"
_MAX_ITEMS = 500
_DEDUPE_WINDOW_SEC = 600


def record_client_feedback(text: str, page: str = "") -> dict[str, Any]:
    store = get_setting(FEEDBACK_SETTING_KEY, None)
    items: list[dict[str, Any]] = []
    if isinstance(store, dict) and isinstance(store.get("items"), list):
        items = [dict(x) for x in store["items"] if isinstance(x, dict)]

    now = time.time()
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    for it in reversed(items[-10:]):
        prev_ts = str(it.get("ts") or "")[:19]
        if prev_ts and str(it.get("text")) == text:
            try:
                if now - time.mktime(time.strptime(prev_ts, "%Y-%m-%d %H:%M:%S")) < _DEDUPE_WINDOW_SEC:
                    return {"ok": True, "deduped": True, "count": len(items)}
            except Exception:
                pass
            break

    items.append({"ts": ts, "text": text, "page": page[:64]})
    del items[:-_MAX_ITEMS]
    set_setting(FEEDBACK_SETTING_KEY, {"items": items, "updated_at": ts})
    return {"ok": True, "deduped": False, "count": len(items)}


def list_client_feedback() -> dict[str, Any]:
    store = get_setting(FEEDBACK_SETTING_KEY, None)
    items: list[dict[str, Any]] = []
    if isinstance(store, dict) and isinstance(store.get("items"), list):
        items = [
            {"ts": str(x.get("ts") or ""), "text": str(x.get("text") or ""), "page": str(x.get("page") or "")}
            for x in reversed(store["items"])
            if isinstance(x, dict)
        ]
    return {"ok": True, "count": len(items), "updated_at": str((store or {}).get("updated_at") or ""), "items": items}
