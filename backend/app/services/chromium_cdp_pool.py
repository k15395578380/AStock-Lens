"""常驻无头 Chromium CDP 连接池（Phase 2 PDF/长图导出引擎）。

设计要点：
1. 懒启动：首次未命中磁盘缓存时才拉起单一无头 Chromium 进程（`--remote-debugging-port=0`）。
2. 纯 CDP 协议通信：复用进程，按请求创建/销毁独立 Tab（`Target.createTarget` -> `Target.attachToTarget`
   -> `Page.setDocumentContent` -> `Page.printToPDF` -> `Target.closeTarget`），消除每次 800ms~2s 的浏览器冷启动开销。
3. 内存防漂移与自动回收：单进程达到 `max_jobs`（默认 200 次）或空闲超过 `idle_ttl_sec`（默认 300s）自动优雅重启/回收；
   进程异常退出或连接断开时自动清理，由调用方无缝回退到 CLI `--print-to-pdf`。
"""
from __future__ import annotations

import atexit
import base64
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

DEFAULT_IDLE_TTL_SEC = float(os.environ.get("ASTOCK_CDP_IDLE_SEC", "300"))
DEFAULT_MAX_JOBS = int(os.environ.get("ASTOCK_CDP_MAX_JOBS", "200"))


def _ws_connect(ws_url: str, timeout: float = 15.0):
    from websockets.sync.client import connect  # type: ignore

    return connect(ws_url, open_timeout=timeout, close_timeout=3.0, max_size=64 * 1024 * 1024)


class _CDPSession:
    """轻量同步 CDP 客户端（基于 websockets.sync.client，支持 flatten sessionId）。"""

    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self._seq = 0

    def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        self._seq += 1
        req_id = self._seq
        payload: dict[str, Any] = {"id": req_id, "method": method}
        if params:
            payload["params"] = params
        if session_id:
            payload["sessionId"] = session_id
        self._ws.send(json.dumps(payload, separators=(",", ":")))

        deadline = time.monotonic() + timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"CDP command {method} timed out after {timeout}s")
            raw = self._ws.recv(timeout=rem)
            msg = json.loads(raw)
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} error: {msg['error']}")
                return msg.get("result") or {}


class ChromiumCDPPool:
    """单进程常驻无头 Chromium CDP 渲染池（线程安全、自动回收、故障自愈）。"""

    def __init__(
        self,
        browser_finder: Callable[[], str | None] | None = None,
        *,
        idle_ttl_sec: float = DEFAULT_IDLE_TTL_SEC,
        max_jobs: int = DEFAULT_MAX_JOBS,
    ) -> None:
        self._browser_finder = browser_finder
        self._idle_ttl_sec = max(30.0, float(idle_ttl_sec))
        self._max_jobs = max(10, int(max_jobs))
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._user_data_dir: str | None = None
        self._ws_url: str | None = None
        self._browser_name: str | None = None
        self._jobs_done = 0
        self._last_used_at = 0.0
        self._reaper_timer: threading.Timer | None = None
        atexit.register(self.shutdown)

    def _schedule_reaper(self) -> None:
        if self._reaper_timer is not None:
            self._reaper_timer.cancel()
            self._reaper_timer = None
        if self._proc is None:
            return
        t = threading.Timer(self._idle_ttl_sec + 5.0, self._reap_if_idle)
        t.daemon = True
        t.start()
        self._reaper_timer = t

    def _reap_if_idle(self) -> None:
        with self._lock:
            if self._proc is None:
                return
            if (time.monotonic() - self._last_used_at) >= self._idle_ttl_sec:
                log.info("常驻 Chromium CDP 空闲超过 %.0fs，自动回收进程", self._idle_ttl_sec)
                self._stop_locked()
            else:
                self._schedule_reaper()

    def _stop_locked(self) -> None:
        if self._reaper_timer is not None:
            self._reaper_timer.cancel()
            self._reaper_timer = None
        proc = self._proc
        self._proc = None
        self._ws_url = None
        self._jobs_done = 0
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._user_data_dir:
            shutil.rmtree(self._user_data_dir, ignore_errors=True)
            self._user_data_dir = None

    def shutdown(self) -> None:
        with self._lock:
            self._stop_locked()

    def _ensure_browser_locked(self, browser_path: str, startup_timeout: float = 10.0) -> str:
        # 已有存活进程且未超限，直接复用
        if (
            self._proc is not None
            and self._proc.poll() is None
            and self._ws_url
            and self._jobs_done < self._max_jobs
        ):
            return self._ws_url

        self._stop_locked()
        tmp_dir = tempfile.mkdtemp(prefix="astock_cdp_")
        self._user_data_dir = tmp_dir
        self._browser_name = Path(browser_path).name

        cmd = [
            browser_path,
            "--headless=new",
            "--remote-debugging-port=0",
            f"--user-data-dir={tmp_dir}",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-default-apps",
            "--mute-audio",
            "--no-first-run",
            "about:blank",
        ]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._proc = proc

        active_port_file = Path(tmp_dir) / "DevToolsActivePort"
        deadline = time.monotonic() + startup_timeout
        ws_url: str | None = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            if active_port_file.exists():
                try:
                    lines = [ln.strip() for ln in active_port_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
                    if len(lines) >= 2 and lines[0].isdigit():
                        ws_url = f"ws://127.0.0.1:{lines[0]}{lines[1]}"
                        break
                except OSError:
                    pass
            time.sleep(0.05)

        if not ws_url:
            self._stop_locked()
            raise RuntimeError("常驻 Chromium CDP 启动超时或未生成 DevToolsActivePort")

        self._ws_url = ws_url
        self._jobs_done = 0
        self._last_used_at = time.monotonic()
        self._schedule_reaper()
        log.info("常驻 Chromium CDP 已就绪: %s (pid=%s)", self._browser_name, proc.pid)
        return ws_url

    def render_pdf_via_ws(self, ws_url: str, html: str, timeout_sec: float = 25.0) -> bytes:
        """通过已有 CDP 浏览器 WebSocket 渲染单份 HTML 为 A4 矢量 PDF 字节流。"""
        with _ws_connect(ws_url, timeout=min(10.0, timeout_sec)) as ws:
            cdp = _CDPSession(ws)
            target = cdp.send("Target.createTarget", {"url": "about:blank"}, timeout=timeout_sec)
            target_id = str(target.get("targetId") or "")
            if not target_id:
                raise RuntimeError("CDP Target.createTarget 未返回 targetId")
            try:
                attached = cdp.send(
                    "Target.attachToTarget",
                    {"targetId": target_id, "flatten": True},
                    timeout=timeout_sec,
                )
                session_id = str(attached.get("sessionId") or "")
                if not session_id:
                    raise RuntimeError("CDP Target.attachToTarget 未返回 sessionId")

                cdp.send("Page.enable", session_id=session_id, timeout=timeout_sec)
                tree = cdp.send("Page.getFrameTree", session_id=session_id, timeout=timeout_sec)
                frame_id = str((tree.get("frameTree") or {}).get("frame", {}).get("id") or "")
                if not frame_id:
                    raise RuntimeError("CDP Page.getFrameTree 未返回 frameId")

                cdp.send(
                    "Page.setDocumentContent",
                    {"frameId": frame_id, "html": html},
                    session_id=session_id,
                    timeout=timeout_sec,
                )

                # 等待字体与首帧布局就绪（最多 2s，失败不阻断出图）
                try:
                    cdp.send(
                        "Runtime.evaluate",
                        {
                            "expression": "(async () => { if (document.fonts && document.fonts.ready) { await document.fonts.ready; } return true; })()",
                            "awaitPromise": True,
                            "returnByValue": True,
                        },
                        session_id=session_id,
                        timeout=min(2.5, timeout_sec),
                    )
                except Exception:
                    pass

                pdf_res = cdp.send(
                    "Page.printToPDF",
                    {
                        "printBackground": True,
                        "preferCSSPageSize": True,
                        "displayHeaderFooter": False,
                        "marginTop": 0,
                        "marginBottom": 0,
                        "marginLeft": 0,
                        "marginRight": 0,
                    },
                    session_id=session_id,
                    timeout=timeout_sec,
                )
                b64_data = str(pdf_res.get("data") or "")
                if not b64_data:
                    raise RuntimeError("CDP Page.printToPDF 返回空数据")
                return base64.b64decode(b64_data)
            finally:
                try:
                    cdp.send("Target.closeTarget", {"targetId": target_id}, timeout=5.0)
                except Exception:
                    pass

    def render_pdf(self, html: str, browser_path: str | None = None, timeout_sec: int = 30) -> tuple[bytes, str]:
        """复用常驻 Chromium CDP 渲染 HTML 为 PDF，返回 (pdf_bytes, engine_name)。"""
        bpath = browser_path or (self._browser_finder() if self._browser_finder else None)
        if not bpath:
            raise RuntimeError("未找到可用的 Chromium 浏览器")

        with self._lock:
            ws_url = self._ensure_browser_locked(bpath, startup_timeout=min(10.0, float(timeout_sec)))
            try:
                pdf_bytes = self.render_pdf_via_ws(ws_url, html, timeout_sec=float(timeout_sec))
                if not pdf_bytes or len(pdf_bytes) <= 512:
                    raise RuntimeError("CDP 渲染生成的 PDF 字节过小")
                self._jobs_done += 1
                self._last_used_at = time.monotonic()
                self._schedule_reaper()
                return pdf_bytes, f"chrome_cdp_pool({self._browser_name or Path(bpath).name})"
            except Exception:
                # 若常驻进程异常则清理，允许调用方降级 CLI 或下次自动重启
                self._stop_locked()
                raise

    def render_png_via_ws(
        self,
        ws_url: str,
        html: str,
        *,
        width: int = 1200,
        height: int = 0,
        scale: int = 3,
        timeout_sec: float = 20.0,
    ) -> bytes:
        """通过已有 CDP 浏览器 WebSocket 渲染 HTML 为 3x 高清 PNG 字节流。"""
        with _ws_connect(ws_url, timeout=min(10.0, timeout_sec)) as ws:
            cdp = _CDPSession(ws)
            target = cdp.send("Target.createTarget", {"url": "about:blank"}, timeout=timeout_sec)
            target_id = str(target.get("targetId") or "")
            if not target_id:
                raise RuntimeError("CDP Target.createTarget 未返回 targetId")
            try:
                attached = cdp.send(
                    "Target.attachToTarget",
                    {"targetId": target_id, "flatten": True},
                    timeout=timeout_sec,
                )
                session_id = str(attached.get("sessionId") or "")
                if not session_id:
                    raise RuntimeError("CDP Target.attachToTarget 未返回 sessionId")

                cdp.send("Page.enable", session_id=session_id, timeout=timeout_sec)
                init_h = max(320, int(height) if height and height > 0 else 800)
                cdp.send(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": int(width),
                        "height": init_h,
                        "deviceScaleFactor": max(1, min(4, int(scale))),
                        "mobile": False,
                    },
                    session_id=session_id,
                    timeout=timeout_sec,
                )
                tree = cdp.send("Page.getFrameTree", session_id=session_id, timeout=timeout_sec)
                frame_id = str((tree.get("frameTree") or {}).get("frame", {}).get("id") or "")
                cdp.send(
                    "Page.setDocumentContent",
                    {"frameId": frame_id, "html": html},
                    session_id=session_id,
                    timeout=timeout_sec,
                )
                try:
                    eval_res = cdp.send(
                        "Runtime.evaluate",
                        {
                            "expression": "(async () => { if (document.fonts && document.fonts.ready) { await document.fonts.ready; } const el = document.getElementById('export-root') || document.body; return Math.ceil(el.getBoundingClientRect().height); })()",
                            "awaitPromise": True,
                            "returnByValue": True,
                        },
                        session_id=session_id,
                        timeout=min(3.0, timeout_sec),
                    )
                    measured_h = int(((eval_res.get("result") or {}).get("value")) or 0)
                except Exception:
                    measured_h = 0

                final_h = int(height) if (height and height > 0) else max(300, measured_h or init_h)
                cdp.send(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": int(width),
                        "height": final_h,
                        "deviceScaleFactor": max(1, min(4, int(scale))),
                        "mobile": False,
                    },
                    session_id=session_id,
                    timeout=timeout_sec,
                )
                shot = cdp.send(
                    "Page.captureScreenshot",
                    {
                        "format": "png",
                        "captureBeyondViewport": True,
                        "clip": {
                            "x": 0,
                            "y": 0,
                            "width": int(width),
                            "height": final_h,
                            "scale": 1,
                        },
                    },
                    session_id=session_id,
                    timeout=timeout_sec,
                )
                b64_data = str(shot.get("data") or "")
                if not b64_data:
                    raise RuntimeError("CDP Page.captureScreenshot 返回空数据")
                return base64.b64decode(b64_data)
            finally:
                try:
                    cdp.send("Target.closeTarget", {"targetId": target_id}, timeout=5.0)
                except Exception:
                    pass

    def render_png(
        self,
        html: str,
        *,
        width: int = 1200,
        height: int = 0,
        scale: int = 3,
        browser_path: str | None = None,
        timeout_sec: int = 20,
    ) -> tuple[bytes, str]:
        """复用常驻 Chromium CDP 渲染 HTML 为 3x 高清 PNG，返回 (png_bytes, engine_name)。"""
        bpath = browser_path or (self._browser_finder() if self._browser_finder else None)
        if not bpath:
            from .pdf_export_service import find_headless_browser
            bpath = find_headless_browser()
        if not bpath:
            raise RuntimeError("未找到可用的 Chromium 浏览器")

        with self._lock:
            ws_url = self._ensure_browser_locked(bpath, startup_timeout=min(10.0, float(timeout_sec)))
            try:
                png_bytes = self.render_png_via_ws(
                    ws_url,
                    html,
                    width=width,
                    height=height,
                    scale=scale,
                    timeout_sec=float(timeout_sec),
                )
                if not png_bytes or len(png_bytes) <= 256:
                    raise RuntimeError("CDP 渲染生成的 PNG 字节过小")
                self._jobs_done += 1
                self._last_used_at = time.monotonic()
                self._schedule_reaper()
                return png_bytes, f"chrome_cdp_pool({self._browser_name or Path(bpath).name})"
            except Exception:
                self._stop_locked()
                raise

    def status(self) -> dict[str, Any]:
        with self._lock:
            alive = self._proc is not None and self._proc.poll() is None
            return {
                "running": alive,
                "pid": self._proc.pid if alive and self._proc is not None else None,
                "browser": self._browser_name if alive else None,
                "jobs_done": self._jobs_done if alive else 0,
                "max_jobs": self._max_jobs,
                "idle_ttl_sec": self._idle_ttl_sec,
            }


cdp_pool = ChromiumCDPPool()
