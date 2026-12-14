"""零新增依赖的本地矢量 PDF 静默编译服务（通道 B，V2 内容寻址磁盘缓存 + 并发去重 + VIP 短 TTL）。

优先调用本机已安装的 Chrome / Edge / Chromium / Brave / Arc Headless (`--print-to-pdf`)，
将前端生成的 A4 印刷级 HTML5（含纯矢量 SVG 图表与 @page 分页规则）静默编译为标准 PDF 字节流；
若本机未安装无头浏览器但安装了 weasyprint，则自动降级至 weasyprint。

V2 升级要点：
1. 内容寻址磁盘缓存：key = sha256(html + renderer_ver + template_ver + client_scope)，命中 <10ms。
2. 原子写盘（tmp -> os.replace）+ 同 key 并发去重（in-flight single-flight）。
3. VIP 专属定制报告（含 client_scope）默认短 TTL（30 分钟），普通报告 7 天 + LRU 上限 80 份。
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from ..config import CACHE_DIR_DEFAULT

log = logging.getLogger(__name__)

PDF_RENDERER_VERSION = "v2"
PDF_CACHE_TTL_STANDARD_SEC = 7 * 86400
PDF_CACHE_TTL_VIP_SEC = 1800
PDF_CACHE_MAX_FILES = 80

_inflight_lock = threading.Lock()
_inflight_events: dict[str, threading.Event] = {}

MAC_BROWSER_CANDIDATES: list[str] = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Arc.app/Contents/MacOS/Arc",
]


class PdfRenderUnavailableError(RuntimeError):
    """本机未找到可用于静默渲染 PDF 的浏览器或渲染引擎。"""


def _pdf_cache_dir() -> Path:
    d = Path(CACHE_DIR_DEFAULT) / "pdf_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _compute_pdf_cache_key(
    html: str,
    template_ver: str = "default",
    client_scope: str = "",
) -> str:
    h = hashlib.sha256()
    h.update(PDF_RENDERER_VERSION.encode("utf-8"))
    h.update(b"\x00")
    h.update(str(template_ver or "default").encode("utf-8"))
    h.update(b"\x00")
    h.update(str(client_scope or "").strip().encode("utf-8"))
    h.update(b"\x00")
    h.update(html.encode("utf-8"))
    return h.hexdigest()[:32]


def _read_cached_pdf(cache_path: Path, ttl_sec: int) -> bytes | None:
    try:
        if not cache_path.exists() or not cache_path.is_file():
            return None
        st = cache_path.stat()
        if st.st_size <= 512:
            return None
        if (time.time() - st.st_mtime) > ttl_sec:
            try:
                cache_path.unlink(missing_ok=True)
            except OSError:
                pass
            return None
        # 更新访问时间戳以维护 LRU
        try:
            os.utime(cache_path, None)
        except OSError:
            pass
        return cache_path.read_bytes()
    except OSError:
        return None


def _write_cached_pdf_atomic(cache_path: Path, pdf_bytes: bytes) -> None:
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp_path.write_bytes(pdf_bytes)
        os.replace(tmp_path, cache_path)
    except OSError as e:
        log.debug("写入 PDF 磁盘缓存跳过: %s", e)


def prune_pdf_cache(max_files: int = PDF_CACHE_MAX_FILES) -> int:
    """按修改时间清理过期或超出上限的 PDF 缓存文件。"""
    cache_dir = _pdf_cache_dir()
    files = [p for p in cache_dir.glob("*.pdf") if p.is_file()]
    now = time.time()
    removed = 0
    kept: list[tuple[float, Path]] = []
    for p in files:
        try:
            st = p.stat()
            is_vip = p.name.startswith("vip_")
            ttl = PDF_CACHE_TTL_VIP_SEC if is_vip else PDF_CACHE_TTL_STANDARD_SEC
            if (now - st.st_mtime) > ttl:
                p.unlink(missing_ok=True)
                removed += 1
            else:
                kept.append((st.st_mtime, p))
        except OSError:
            continue
    if len(kept) > max_files:
        kept.sort(key=lambda x: x[0])
        for _, p in kept[: len(kept) - max_files]:
            try:
                p.unlink(missing_ok=True)
                removed += 1
            except OSError:
                pass
    return removed


def find_headless_browser() -> str | None:
    """探测本机可用的 Chromium 系浏览器路径（支持环境变量覆盖）。"""
    env_bin = os.environ.get("ASTOCK_CHROME_PATH", "").strip()
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    for path in MAC_BROWSER_CANDIDATES:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _render_uncached(html: str, timeout_sec: int = 30) -> tuple[bytes, str]:
    browser = find_headless_browser()
    if browser:
        if os.environ.get("ASTOCK_DISABLE_CDP_POOL", "").strip() != "1":
            try:
                from .chromium_cdp_pool import cdp_pool

                return cdp_pool.render_pdf(html, browser_path=browser, timeout_sec=timeout_sec)
            except Exception as e:
                log.debug("常驻 Chromium CDP 池渲染降级至 CLI: %s", e)

        with tempfile.TemporaryDirectory(prefix="astock_pdf_") as tmp_dir:
            tmp = Path(tmp_dir)
            in_html = tmp / "report.html"
            out_pdf = tmp / "report.pdf"
            in_html.write_text(html, encoding="utf-8")

            for headless_flag in ("--headless=new", "--headless"):
                cmd = [
                    browser,
                    headless_flag,
                    "--disable-gpu",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--run-all-compositor-stages-before-draw",
                    "--virtual-time-budget=1200",
                    "--no-pdf-header-footer",
                    f"--print-to-pdf={out_pdf}",
                    in_html.as_uri(),
                ]
                try:
                    proc = subprocess.run(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=timeout_sec,
                        check=False,
                    )
                    if out_pdf.exists() and out_pdf.stat().st_size > 1024:
                        return out_pdf.read_bytes(), f"chrome_headless({Path(browser).name})"
                    log.debug(
                        "Headless PDF 尝试(%s)退出码=%s stderr=%s",
                        headless_flag,
                        proc.returncode,
                        proc.stderr.decode("utf-8", "ignore")[:200],
                    )
                except subprocess.TimeoutExpired:
                    log.warning("Headless PDF 渲染超时 (%ss)", timeout_sec)
                except Exception as e:
                    log.debug("Headless PDF 执行异常: %s", e)

    try:
        import weasyprint  # type: ignore

        pdf_bytes = weasyprint.HTML(string=html).write_pdf()
        if pdf_bytes and len(pdf_bytes) > 512:
            return pdf_bytes, "weasyprint"
    except ImportError:
        pass
    except Exception as e:
        log.debug("WeasyPrint 渲染失败: %s", e)

    raise PdfRenderUnavailableError(
        "未检测到本机 Chrome/Edge/Chromium 或 WeasyPrint，将自动切换至浏览器原生矢量 PDF 导出（通道A）"
    )


def render_html_to_pdf_bytes(
    html_content: str,
    timeout_sec: int = 30,
    *,
    template_ver: str = "default",
    client_scope: str = "",
    use_cache: bool = True,
) -> tuple[bytes, str]:
    """将完整独立 HTML5 文档静默渲染为 A4 矢量 PDF 字节流，返回 (pdf_bytes, engine_name)。"""
    html = str(html_content or "").strip()
    if not html:
        raise ValueError("HTML 内容不能为空")

    is_vip = bool(str(client_scope or "").strip())
    ttl_sec = PDF_CACHE_TTL_VIP_SEC if is_vip else PDF_CACHE_TTL_STANDARD_SEC
    key = _compute_pdf_cache_key(html, template_ver=template_ver, client_scope=client_scope)
    prefix = "vip_" if is_vip else "std_"
    cache_path = _pdf_cache_dir() / f"{prefix}{key}.pdf"

    if use_cache:
        cached = _read_cached_pdf(cache_path, ttl_sec=ttl_sec)
        if cached is not None:
            return cached, "disk_cache"

    # 同 key 并发去重（Single-Flight）
    leader = False
    with _inflight_lock:
        ev = _inflight_events.get(key)
        if ev is None:
            ev = threading.Event()
            _inflight_events[key] = ev
            leader = True

    if not leader:
        ev.wait(timeout=max(5, timeout_sec))
        if use_cache:
            cached = _read_cached_pdf(cache_path, ttl_sec=ttl_sec)
            if cached is not None:
                return cached, "disk_cache"
        # 若 leader 失败，降级独立渲染
        return _render_uncached(html, timeout_sec=timeout_sec)

    try:
        pdf_bytes, engine = _render_uncached(html, timeout_sec=timeout_sec)
        if use_cache:
            _write_cached_pdf_atomic(cache_path, pdf_bytes)
            prune_pdf_cache()
        return pdf_bytes, engine
    finally:
        with _inflight_lock:
            done_ev = _inflight_events.pop(key, None)
            if done_ev is not None:
                done_ev.set()
