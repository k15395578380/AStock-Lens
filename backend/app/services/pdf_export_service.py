"""零新增依赖的本地矢量 PDF 静默编译服务（通道 B）。

优先调用本机已安装的 Chrome / Edge / Chromium / Brave / Arc Headless (`--print-to-pdf`)，
将前端生成的 A4 印刷级 HTML5（含纯矢量 SVG 图表与 @page 分页规则）在 ~1.5s 内静默编译为标准 PDF 字节流；
若本机未安装无头浏览器但安装了 weasyprint，则自动降级至 weasyprint。
"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import logging
import os
import shutil
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

MAC_BROWSER_CANDIDATES: list[str] = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Arc.app/Contents/MacOS/Arc",
]


class PdfRenderUnavailableError(RuntimeError):
    """本机未找到可用于静默渲染 PDF 的浏览器或渲染引擎。"""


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


class _ReportText(HTMLParser):
    """拼接相邻行内标签，保留块级边界，不扫描 CSS、SVG 属性或脚本常量。"""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.hidden = True
        if tag in ("div", "p", "br", "tr", "td", "li", "section"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def render_html_to_pdf_bytes(html_content: str, timeout_sec: int = 30, *, facts: Any = None) -> tuple[bytes, str]:
    """将完整独立 HTML5 文档静默渲染为 A4 矢量 PDF 字节流，返回 (pdf_bytes, engine_name)。"""
    html = str(html_content or "").strip()
    if not html:
        raise ValueError("HTML 内容不能为空")

    parser = _ReportText()
    parser.feed(html)
    parser.close()
    require_numeric_grounding({"pdf": "".join(parser.parts)}, facts)

    browser = find_headless_browser()
    if browser:
        with tempfile.TemporaryDirectory(prefix="astock_pdf_") as tmp_dir:
            tmp = Path(tmp_dir)
            in_html = tmp / "report.html"
            out_pdf = tmp / "report.pdf"
            in_html.write_text(html, encoding="utf-8")

            # 依次兼容新版 --headless=new 与旧版 --headless
            for headless_flag in ("--headless=new", "--headless"):
                cmd = [
                    browser,
                    headless_flag,
                    "--disable-gpu",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--run-all-compositor-stages-before-draw",
                    "--virtual-time-budget=3000",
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
                    log.debug("Headless PDF 尝试(%s)退出码=%s stderr=%s", headless_flag, proc.returncode, proc.stderr.decode("utf-8", "ignore")[:200])
                except subprocess.TimeoutExpired:
                    log.warning("Headless PDF 渲染超时 (%ss)", timeout_sec)
                except Exception as e:
                    log.debug("Headless PDF 执行异常: %s", e)

    # 备选：若环境安装了 weasyprint 则自动使用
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
