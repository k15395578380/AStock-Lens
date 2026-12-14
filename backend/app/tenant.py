"""多租户请求上下文底座（Phase 2 云端付费多用户就绪）。

设计原则：
1. 本地单机默认零开销：`ASTOCK_MULTI_TENANT` 未开启时，所有请求固定为 `tenant_id="default"`、`user_id=1`，
   所有 `settings` 与缓存键保持原样，100% 兼容现有本地 SQLite 数据库。
2. 云端多租户隔离：开启 `ASTOCK_MULTI_TENANT=1` 后，纯 ASGI 中间件（无 BaseHTTPMiddleware 流式缓冲副作用）
   从请求头 `X-Tenant-ID` / `X-User-ID` 绑定 `ContextVar`，`settings`、缓存及后续 PostgreSQL 行级隔离自动生效。
"""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

DEFAULT_TENANT_ID = "default"
DEFAULT_USER_ID = 1

_TENANT_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}$")

_tenant_id_var: ContextVar[str] = ContextVar("astock_tenant_id", default=DEFAULT_TENANT_ID)
_user_id_var: ContextVar[int] = ContextVar("astock_user_id", default=DEFAULT_USER_ID)


def is_multi_tenant_enabled() -> bool:
    return os.environ.get("ASTOCK_MULTI_TENANT", "").strip().lower() in ("1", "true", "yes", "on")


def normalize_tenant_id(raw: str | None) -> str:
    s = str(raw or "").strip()
    if not s or s == DEFAULT_TENANT_ID:
        return DEFAULT_TENANT_ID
    if _TENANT_RE.match(s):
        return s.lower()
    return DEFAULT_TENANT_ID


def normalize_user_id(raw: Any) -> int:
    try:
        v = int(raw)
        return v if v > 0 else DEFAULT_USER_ID
    except Exception:
        return DEFAULT_USER_ID


def get_tenant_id() -> str:
    return _tenant_id_var.get()


def get_user_id() -> int:
    return _user_id_var.get()


def scoped_setting_key(key: str, tenant_id: str | None = None) -> str:
    """对非 default 租户自动附加 `t:<tenant_id>:` 前缀，default 租户保持原键零变更。"""
    tid = normalize_tenant_id(tenant_id) if tenant_id is not None else get_tenant_id()
    if tid == DEFAULT_TENANT_ID:
        return key
    prefix = f"t:{tid}:"
    return key if key.startswith(prefix) else f"{prefix}{key}"


def scoped_cache_key(key: str, tenant_id: str | None = None) -> str:
    """对租户私有缓存键自动附加租户命名空间（公共行情键可不调用本函数以实现跨租户共享）。"""
    return scoped_setting_key(key, tenant_id=tenant_id)


@contextmanager
def tenant_scope(tenant_id: str = DEFAULT_TENANT_ID, user_id: int = DEFAULT_USER_ID) -> Iterator[None]:
    """在后台任务或单元测试中显式切换当前协程/线程的租户上下文。"""
    tok_t = _tenant_id_var.set(normalize_tenant_id(tenant_id))
    tok_u = _user_id_var.set(normalize_user_id(user_id))
    try:
        yield
    finally:
        _tenant_id_var.reset(tok_t)
        _user_id_var.reset(tok_u)


class TenantContextMiddleware:
    """纯 ASGI 零缓冲多租户上下文中间件（兼容 SSE 长连接，本地单机默认直通）。"""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or not is_multi_tenant_enabled():
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in (scope.get("headers") or [])}
        raw_tid = headers.get(b"x-tenant-id", b"").decode("latin-1", "ignore")
        raw_uid = headers.get(b"x-user-id", b"").decode("latin-1", "ignore")
        tok_t = _tenant_id_var.set(normalize_tenant_id(raw_tid))
        tok_u = _user_id_var.set(normalize_user_id(raw_uid))
        try:
            await self.app(scope, receive, send)
        finally:
            _tenant_id_var.reset(tok_t)
            _user_id_var.reset(tok_u)
