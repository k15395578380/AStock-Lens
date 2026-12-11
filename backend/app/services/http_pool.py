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
        cli = httpx.Client(**kwargs)  # type: ignore[arg-type]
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
    return httpx.Client(**kwargs)  # type: ignore[arg-type]


def close_all_clients() -> None:
    """进程退出或 FastAPI shutdown 时优雅关闭所有共享连接池。"""
    with _lock:
        for cli in list(_clients.values()):
            try:
                if not cli.is_closed:
                    cli.close()
            except Exception:
                pass
        _clients.clear()


atexit.register(close_all_clients)
