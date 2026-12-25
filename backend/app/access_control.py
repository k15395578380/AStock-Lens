"""云端对客看盘端 / 主理人端 双轨访问控制中间件。

设计原则：
1. 本地单机默认零阻力：`ASTOCK_DEPLOY_MODE` 默认为 `local`（且未配置 `ASTOCK_ADVISOR_TOKEN`）时，
   所有本地请求默认拥有 `advisor`（主理人）权限，100% 兼容原有 Mac 本地工作台与全部单元测试。
2. 云端对客安全隔离：当 `ASTOCK_DEPLOY_MODE=cloud` 或设置了 `ASTOCK_ADVISOR_TOKEN` 时：
   - 未认证访客默认为 `client`（客户看盘端），无需登录即可看盘、查个股估值、用北交打新计算器、看行业透视与模拟盘。
   - 所有主理人专属接口（系统设置/API Key、AI 写作与改稿、留稿确认、客户档案与回访、通知推送、参数写入等）
     对 `client` 角色返回 403，彻底杜绝公网暴露密钥、泄露其他客户档案或被刷 AI Token。
   - 主理人通过 `X-Advisor-Token` 请求头或 `POST /api/access/advisor-login`（写入 HttpOnly Cookie）
     解锁完整对客出稿与系统管理权限。
3. 纯 ASGI 实现，零请求体/响应体缓冲，完整兼容 SSE 流式推送（/api/intraday/stream）。
"""
from __future__ import annotations

import hmac
import json
import os
from contextvars import ContextVar
from http.cookies import SimpleCookie
from typing import Any

ADVISOR_COOKIE_NAME = "astock_advisor_token"
_role_var: ContextVar[str] = ContextVar("astock_access_role", default="advisor")


def get_deploy_mode() -> str:
    raw = os.environ.get("ASTOCK_DEPLOY_MODE", "").strip().lower()
    if raw in ("cloud", "prod", "production"):
        return "cloud"
    if get_advisor_token():
        return "cloud"
    return "local"


def get_advisor_token() -> str:
    return os.environ.get("ASTOCK_ADVISOR_TOKEN", "").strip()


def is_cloud_mode() -> bool:
    return get_deploy_mode() == "cloud"


def verify_advisor_token(candidate: str | None) -> bool:
    expected = get_advisor_token()
    if not expected:
        return not is_cloud_mode()
    if not candidate:
        return False
    return hmac.compare_digest(candidate.strip(), expected)


def get_request_role() -> str:
    return _role_var.get()


def access_summary(role: str | None = None) -> dict[str, Any]:
    cloud = is_cloud_mode()
    cur_role = role or get_request_role()
    return {
        "deploy_mode": "cloud" if cloud else "local",
        "role": cur_role,
        "advisor_auth_required": cloud,
        "can_switch_preview": not cloud or cur_role == "advisor",
    }


def _extract_token_from_headers(headers: dict[bytes, bytes]) -> str:
    direct = headers.get(b"x-advisor-token", b"").decode("latin-1", "ignore").strip()
    if direct:
        return direct
    auth = headers.get(b"authorization", b"").decode("latin-1", "ignore").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    cookie_raw = headers.get(b"cookie", b"").decode("latin-1", "ignore")
    if cookie_raw:
        jar = SimpleCookie()
        try:
            jar.load(cookie_raw)
            morsel = jar.get(ADVISOR_COOKIE_NAME)
            if morsel and morsel.value:
                return morsel.value.strip()
        except Exception:
            pass
    return ""


# 客户看盘端允许的 POST 只读计算/查询与本地自选同步接口（不消耗 AI Token、不泄露系统密钥或客户档案）
_CLIENT_ALLOWED_POST_PATHS = {
    "/api/access/advisor-login",
    "/api/access/advisor-logout",
    "/api/stock-research/analyze",
    "/api/sector-lens/compare",
    "/api/ipo-radar/bse-calculator",
    "/api/etf-heat/backtest",
    "/api/compliance/check-headline",
    "/api/client/watchlist",
    "/api/client/telemetry",
    "/api/client/feedback",
}

# 客户看盘端严格禁止访问的 GET 前缀（系统密钥、运营后台、客户档案、主理人记忆/弹药库）
_CLIENT_BLOCKED_GET_PREFIXES = (
    "/api/settings",
    "/api/system",
    "/api/style-samples",
    "/api/style-dna",
    "/api/review/playbook",
    "/api/review/config",
    "/api/stock-research/watchlists",
    "/api/stock-research/assumptions",
    "/api/dakang/stance",
    "/api/dakang/cognition",
    "/api/dakang/weekly-learning",
    "/api/dakang/disagreements",
    "/api/dakang/evolution",
    "/api/dakang/shares",
    "/api/periodic-reports/materials",
    "/api/periodic-reports/refresh-status",
    "/api/research",
    # 云模式补充封锁（主理人专属内容，此前漏网）
    "/api/dakang",
    "/api/dakang/timeline",
    "/api/dakang/cond-tree",
    "/api/theses",
    "/api/ledger",
    "/api/periodic-reports",
    "/api/review/verification-ledger",
    "/api/advisor/feedback",
)


def is_client_api_allowed(method: str, path: str) -> bool:
    """判断客户看盘端是否允许调用指定 API 路径。"""
    if not path.startswith("/api/"):
        return True

    m = method.upper()
    if m == "OPTIONS":
        return True

    if m == "GET":
        for prefix in _CLIENT_BLOCKED_GET_PREFIXES:
            if path == prefix or path.startswith(prefix + "/"):
                return False
        return True

    if m == "POST":
        if path in _CLIENT_ALLOWED_POST_PATHS:
            return True
        # 允许 H5 分享页匿名回传阅读心跳
        if path.startswith("/api/dakang/share/") and path.endswith("/event"):
            return True
        return False

    # PUT / PATCH / DELETE 对客户看盘端一律禁止
    return False


class AccessControlMiddleware:
    """纯 ASGI 角色解析与云端对客权限保护中间件。"""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        cloud = is_cloud_mode()
        if not cloud:
            tok = _role_var.set("advisor")
            try:
                await self.app(scope, receive, send)
            finally:
                _role_var.reset(tok)
            return

        headers = {k.lower(): v for k, v in (scope.get("headers") or [])}
        token = _extract_token_from_headers(headers)
        role = "advisor" if verify_advisor_token(token) else "client"

        path = str(scope.get("path") or "")
        method = str(scope.get("method") or "GET")

        if role == "client" and not is_client_api_allowed(method, path):
            body = json.dumps(
                {"detail": "当前为客户看盘端，该功能仅主理人登录后可用"},
                ensure_ascii=False,
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [
                        (b"content-type", b"application/json; charset=utf-8"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"cache-control", b"no-store"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        tok = _role_var.set(role)
        try:
            await self.app(scope, receive, send)
        finally:
            _role_var.reset(tok)
