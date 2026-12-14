"""线程安全的全局同步 httpx.Client 连接池管理（防代理劫持 + 短保活抗僵尸连接）。

设计要点：
- 默认 trust_env=False：避免未配置代理时被 macOS 系统代理（Clash/Surge 等）悄悄劫持国内直连接口（如 DeepSeek），
  彻底根除因系统代理隧道抖动导致的 `503 Service Unavailable` 与 `[Errno 54] Connection reset by peer`。
- 支持按 `(proxy, follow_redirects, trust_env)` 三维隔离连接池，实现「DeepSeek 强制直连 + 海外/中转按需走代理」。
- keepalive_expiry 降至 8.0s，减少复用上游已半关闭 TCP 套接字的概率；并提供 `create_ephemeral_http_client`
  供遇到 `RemoteProtocolError` / `Errno 54` 时用全新套接字零残留重试。
"""
from __future__ import annotations

import atexit
import threading

import httpx

from .research_metrics import ENABLED, MeteredClient

_Client = MeteredClient if ENABLED else httpx.Client

_lock = threading.Lock()
_clients: dict[tuple[str, bool, bool], httpx.Client] = {}

DEFAULT_LIMITS = httpx.Limits(
    max_connections=100,
    max_keepalive_connections=24,
    keepalive_expiry=8.0,
)


def get_http_client(
    *,
    proxy: str | None = None,
    follow_redirects: bool = False,
    trust_env: bool = False,
) -> httpx.Client:
    """获取按 `(proxy, follow_redirects, trust_env)` 复用的线程安全同步 httpx.Client。"""
    proxy_str = str(proxy or "").strip()
    # 若显式指定了自定义 proxy，则不再读取环境变量代理，避免双重代理冲突
    eff_trust_env = False if proxy_str else bool(trust_env)
    key = (proxy_str, bool(follow_redirects), eff_trust_env)
    cli = _clients.get(key)
    if cli is not None and not cli.is_closed:
        return cli
    with _lock:
        cli = _clients.get(key)
        if cli is not None and not cli.is_closed:
            return cli
        kwargs: dict[str, object] = {
            "limits": DEFAULT_LIMITS,
            "timeout": 15.0,
            "follow_redirects": key[1],
            "trust_env": key[2],
        }
        if key[0]:
            kwargs["proxy"] = key[0]
        cli = _Client(**kwargs)  # type: ignore[arg-type]
        _clients[key] = cli
        return cli


def create_ephemeral_http_client(
    *,
    proxy: str | None = None,
    follow_redirects: bool = False,
    trust_env: bool = False,
    timeout: float = 240.0,
) -> httpx.Client:
    """创建一次性短命 httpx.Client（不复用旧 keep-alive 套接字），用于连接重置后的干净重试。"""
    proxy_str = str(proxy or "").strip()
    eff_trust_env = False if proxy_str else bool(trust_env)
    kwargs: dict[str, object] = {
        "limits": httpx.Limits(max_connections=4, max_keepalive_connections=0),
        "timeout": timeout,
        "follow_redirects": bool(follow_redirects),
        "trust_env": eff_trust_env,
    }
    if proxy_str:
        kwargs["proxy"] = proxy_str
    return _Client(**kwargs)  # type: ignore[arg-type]


def close_all_clients() -> None:
    """进程退出或 FastAPI shutdown 时优雅关闭所有共享同步连接池。"""
    with _lock:
        for cli in list(_clients.values()):
            try:
                if not cli.is_closed:
                    cli.close()
            except Exception:
                pass
        _clients.clear()


# ---------- 异步 httpx.AsyncClient 共享连接池（按事件循环 + 代理三维隔离） ----------
_async_lock = threading.Lock()
_async_clients: dict[tuple[int, str, bool, bool], httpx.AsyncClient] = {}


def get_async_http_client(
    *,
    proxy: str | None = None,
    follow_redirects: bool = False,
    trust_env: bool = False,
) -> httpx.AsyncClient:
    """获取绑定当前 asyncio 事件循环的复用型 httpx.AsyncClient。"""
    import asyncio

    loop_id = id(asyncio.get_running_loop())
    proxy_str = str(proxy or "").strip()
    eff_trust_env = False if proxy_str else bool(trust_env)
    key = (loop_id, proxy_str, bool(follow_redirects), eff_trust_env)
    cli = _async_clients.get(key)
    if cli is not None and not cli.is_closed:
        return cli
    with _async_lock:
        cli = _async_clients.get(key)
        if cli is not None and not cli.is_closed:
            return cli
        kwargs: dict[str, object] = {
            "limits": DEFAULT_LIMITS,
            "timeout": 15.0,
            "follow_redirects": key[2],
            "trust_env": key[3],
        }
        if key[1]:
            kwargs["proxy"] = key[1]
        cli = httpx.AsyncClient(**kwargs)  # type: ignore[arg-type]
        _async_clients[key] = cli
        return cli


async def fetch_json_batch(
    urls: list[str],
    *,
    concurrency: int = 8,
    timeout: float = 12.0,
    proxy: str | None = None,
    headers: dict[str, str] | None = None,
) -> list[object]:
    """基于共享 AsyncClient 的有界并发批量 JSON 拉取工具（无线程开销）。"""
    import asyncio

    if not urls:
        return []
    cli = get_async_http_client(proxy=proxy, follow_redirects=True)
    sem = asyncio.Semaphore(max(1, int(concurrency)))

    async def _one(url: str) -> object:
        async with sem:
            resp = await cli.get(url, headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp.json()

    return list(await asyncio.gather(*(_one(u) for u in urls), return_exceptions=True))


async def aclose_all_clients() -> None:
    """FastAPI shutdown 时优雅关闭所有共享异步 httpx.AsyncClient 连接池。"""
    with _async_lock:
        clients = list(_async_clients.values())
        _async_clients.clear()
    for cli in clients:
        try:
            if not cli.is_closed:
                await cli.aclose()
        except Exception:
            pass


atexit.register(close_all_clients)
