"""周期战略研报 · 投研素材投喂与三周期独立骨架配置服务（见微 2.0）。

职责：
1. 定义周报 / 月报 / 年报三套差异化专栏眉标与骨架元数据（彻底告别「谁涨了、谁跌了」等模板化标题）；
2. 管理每个自然周期的「投顾 3 句话核心定调（advisor_thesis）」与外部素材（券商研报 PDF、会议纪要、行业数据摘录）；
3. 本地解析 PDF / TXT / MD 文件，并对长文执行高信噪比摘要压缩（省 token 且提升判断深度）。
"""
from __future__ import annotations

import base64
import hashlib
import io
import logging
import re
import subprocess
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from ..db import get_setting, set_setting
from . import llm
from .fact_guard import verify_numeric_grounding

log = logging.getLogger(__name__)

MATERIALS_SETTING_PREFIX = "periodic_materials_v2:"
MAX_MATERIALS_PER_PERIOD = 8
MAX_DIGEST_CHARS = 1400
MATERIAL_NUMERIC_VERIFICATION_VERSION = 2

# 三周期彻底分家：独立专栏眉标与副标签（一级眉标克制专业，真正放大展示的是动态观点主标题）
PERIODIC_SECTION_SCHEMAS: dict[str, dict[str, dict[str, str]]] = {
    "weekly": {
        "review": {"num": "01", "eyebrow": "本周定价主线", "tag": "复盘与核心矛盾"},
        "macro": {"num": "02", "eyebrow": "资金与结构异动", "tag": "资金流向与风格博弈"},
        "outlook": {"num": "03", "eyebrow": "下周关键催化", "tag": "事件节点与推演边界"},
        "advice": {"num": "04", "eyebrow": "应对策略与观察锚", "tag": "高净值配置应对"},
    },
    "monthly": {
        "review": {"num": "01", "eyebrow": "月度宏观与流动性坐标", "tag": "周期水位与边际变化"},
        "macro": {"num": "02", "eyebrow": "产业景气度与主线切换", "tag": "盈利估值与行业轮动"},
        "outlook": {"num": "03", "eyebrow": "赔率与拥挤度体检", "tag": "胜率赔率与情景推演"},
        "advice": {"num": "04", "eyebrow": "下月配置再平衡", "tag": "仓位结构与修正线"},
    },
    "annual": {
        "review": {"num": "01", "eyebrow": "年度周期审计与复盘", "tag": "长周期回报与归因"},
        "macro": {"num": "02", "eyebrow": "估值锚与大类资产赔率", "tag": "历史分位与跨资产比价"},
        "outlook": {"num": "03", "eyebrow": "来年三大结构性主线", "tag": "长期趋势与情景推演"},
        "advice": {"num": "04", "eyebrow": "四季路线图与风控底线", "tag": "年度蓝图与再平衡锚"},
    },
}


def get_section_labels(granularity: str) -> dict[str, dict[str, str]]:
    g = granularity if granularity in PERIODIC_SECTION_SCHEMAS else "weekly"
    return PERIODIC_SECTION_SCHEMAS[g]


def _setting_key(granularity: str, period_key: str) -> str:
    g = granularity if granularity in PERIODIC_SECTION_SCHEMAS else "weekly"
    pk = str(period_key or "latest").strip()[:16]
    return f"{MATERIALS_SETTING_PREFIX}{g}:{pk}"


def get_period_materials(granularity: str, period_key: str) -> dict[str, Any]:
    """读取当前自然周期的投顾核心定调与外部素材列表。"""
    raw = get_setting(_setting_key(granularity, period_key), {}) or {}
    if not isinstance(raw, dict):
        raw = {}
    items = raw.get("items") if isinstance(raw.get("items"), list) else []
    return {
        "granularity": granularity if granularity in PERIODIC_SECTION_SCHEMAS else "weekly",
        "period_key": str(period_key or ""),
        "advisor_thesis": str(raw.get("advisor_thesis") or ""),
        "items": items,
        "updated_at": str(raw.get("updated_at") or ""),
    }


def _save_period_materials(granularity: str, period_key: str, state: dict[str, Any]) -> dict[str, Any]:
    state["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_setting(_setting_key(granularity, period_key), state)
    return state


def save_advisor_thesis(granularity: str, period_key: str, advisor_thesis: str) -> dict[str, Any]:
    state = get_period_materials(granularity, period_key)
    state["advisor_thesis"] = str(advisor_thesis or "").strip()[:1200]
    return _save_period_materials(granularity, period_key, state)


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """多引擎本地提取 PDF 纯文本（pypdf / PyMuPDF / pdfplumber / macOS 原生 PDFKit 兜底）。"""
    if not pdf_bytes:
        return ""

    # 1. pypdf / PyPDF2
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(io.BytesIO(pdf_bytes))
            parts = [(page.extract_text() or "").strip() for page in reader.pages[:60]]
            text = "\n\n".join(p for p in parts if p)
            if len(text.strip()) >= 40:
                return text
        except Exception:
            pass

    # 2. PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        parts = [doc[i].get_text("text").strip() for i in range(min(len(doc), 60))]
        doc.close()
        text = "\n\n".join(p for p in parts if p)
        if len(text.strip()) >= 40:
            return text
    except Exception:
        pass

    # 3. pdfplumber
    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            parts = [(p.extract_text() or "").strip() for p in pdf.pages[:60]]
        text = "\n\n".join(p for p in parts if p)
        if len(text.strip()) >= 40:
            return text
    except Exception:
        pass

    # 4. macOS 原生 PDFKit（通过系统自带 Swift / Python Quartz 零依赖提取）
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tf.write(pdf_bytes)
            tmp_path = tf.name

        # 优先尝试 pdftotext（如已安装 poppler）
        try:
            res = subprocess.run(
                ["pdftotext", "-l", "60", tmp_path, "-"],
                capture_output=True,
                text=True,
                timeout=12,
                check=False,
            )
            if res.returncode == 0 and len(res.stdout.strip()) >= 40:
                return res.stdout.strip()
        except FileNotFoundError:
            pass

        # macOS 原生 Swift + PDFKit 提取（macOS 12+ 开箱即用）
        swift_code = (
            'import Foundation; import PDFKit; '
            'let u = URL(fileURLWithPath: CommandLine.arguments[1]); '
            'if let d = PDFDocument(url: u) { '
            'let n = min(d.pageCount, 60); '
            'for i in 0..<n { if let s = d.page(at: i)?.string { print(s) } } '
            '}'
        )
        res = subprocess.run(
            ["swift", "-e", swift_code, tmp_path],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if res.returncode == 0 and len(res.stdout.strip()) >= 40:
            return res.stdout.strip()
    except Exception as e:
        log.debug("macOS 原生 PDF 提取跳过: %s", e)
    finally:
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except Exception:
                pass

    return ""


def _clean_extracted_text(raw: str) -> str:
    s = str(raw or "").replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _distill_material_digest(title: str, clean_text: str, granularity: str) -> tuple[str, bool]:
    """对长研报/纪要做高信噪比脱水，保留核心论点、盈利/景气数据和风险提示。"""
    if len(clean_text) <= MAX_DIGEST_CHARS:
        return clean_text, False

    if llm.available(scene=f"periodic_{granularity}_report"):
        try:
            excerpt = clean_text[:12000]
            digest, _ = llm.chat(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "你是买方投研助理。请把输入的券商研报或会议纪要脱水为 450~700 字的高密度投研摘要，"
                            "严格分三段输出：①核心判断与边际变化；②关键硬数据/盈利预测/景气指标（保留具体数字与口径）；"
                            "③主要分歧或风险点。禁止客套话，禁止编造数字或对原文数字舍入。"
                        ),
                    },
                    {"role": "user", "content": f"【素材标题】：{title}\n\n【正文节选】：\n{excerpt}"},
                ],
                scene=f"periodic_{granularity}_report",
                temperature=0.1,
                max_tokens=1000,
                read_timeout=45.0,
                cache_ttl=3600.0,
            )
            candidate = (digest or "").strip()[:MAX_DIGEST_CHARS]
            if len(candidate) >= 60 and verify_numeric_grounding(candidate, excerpt, allow_rounding=False)["passed"]:
                return candidate, True
        except Exception as e:
            log.warning("素材 AI 脱水失败，回退首尾关键段截取: %s", e)

    # 无模型或异常时保留首段结论 + 尾段风险提示
    head = clean_text[:950].rstrip()
    tail = clean_text[-380:].lstrip()
    return f"{head}\n...\n{tail}", False


def add_period_material(
    granularity: str,
    period_key: str,
    title: str = "",
    content: str = "",
    source_type: str = "note",
    filename: str = "",
    file_base64: str = "",
    auto_distill: bool = True,
) -> dict[str, Any]:
    """添加外部研报 PDF 或文本纪要到指定周期的投喂箱。"""
    state = get_period_materials(granularity, period_key)
    items: list[dict[str, Any]] = list(state.get("items") or [])
    if len(items) >= MAX_MATERIALS_PER_PERIOD:
        raise ValueError(f"单期最多挂载 {MAX_MATERIALS_PER_PERIOD} 份外部素材，请先移除旧素材后再添加")

    extracted = str(content or "")
    eff_type = str(source_type or "note").strip() or "note"
    eff_title = str(title or filename or "").strip()

    if file_base64:
        b64 = file_base64.split(",", 1)[1] if "," in file_base64 else file_base64
        try:
            raw_bytes = base64.b64decode(b64)
        except Exception as e:
            raise ValueError(f"文件 Base64 解码失败：{e}") from e
        if len(raw_bytes) > 15 * 1024 * 1024:
            raise ValueError("单个文件不能超过 15MB")

        lower_name = filename.lower()
        if lower_name.endswith(".pdf") or raw_bytes[:4] == b"%PDF":
            eff_type = "pdf"
            extracted = extract_pdf_text(raw_bytes)
            if len(extracted.strip()) < 30:
                raise ValueError(
                    "未能从该 PDF 中提取出有效文字（可能是纯图片扫描件或加密 PDF）。"
                    "建议复制研报核心段落后直接粘贴到纪要框。"
                )
        else:
            eff_type = "text_file"
            try:
                extracted = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                extracted = raw_bytes.decode("gb18030", errors="ignore")

    clean_text = _clean_extracted_text(extracted)
    if len(clean_text) < 20:
        raise ValueError("素材有效内容过短（至少 20 字），请补充后再添加")

    if not eff_title:
        first_line = clean_text.split("\n", 1)[0].strip()
        eff_title = first_line[:36] or f"外部投研素材 {len(items) + 1}"

    digest, ai_distilled = (
        _distill_material_digest(eff_title, clean_text, granularity)
        if auto_distill
        else (clean_text[:MAX_DIGEST_CHARS], False)
    )
    item = {
        "id": uuid.uuid4().hex[:10],
        "title": eff_title[:80],
        "source_type": eff_type,
        "filename": filename[:120],
        "char_count": len(clean_text),
        "digest": digest,
        "ai_distilled": ai_distilled,
        "numeric_verified": ai_distilled,
        "added_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    if ai_distilled:
        item["numeric_verification_version"] = MATERIAL_NUMERIC_VERIFICATION_VERSION
    items.append(item)
    state["items"] = items
    _save_period_materials(granularity, period_key, state)
    return {"ok": True, "item": item, "materials": state}


def delete_period_material(granularity: str, period_key: str, item_id: str) -> dict[str, Any]:
    state = get_period_materials(granularity, period_key)
    items = [x for x in (state.get("items") or []) if str(x.get("id")) != str(item_id)]
    state["items"] = items
    _save_period_materials(granularity, period_key, state)
    return {"ok": True, "materials": state}


def compute_materials_fingerprint(granularity: str, period_key: str) -> str:
    """计算当前周期定调 + 外部素材的轻量指纹（用于 ETag 与 AI 指纹缓存失效）。"""
    st = get_period_materials(granularity, period_key)
    parts = [st.get("advisor_thesis") or ""]
    for it in st.get("items") or []:
        parts.append(f"{it.get('id')}:{it.get('title')}:{len(str(it.get('digest') or ''))}")
    raw = "|".join(parts)
    if not raw.strip("|"):
        return ""
    return hashlib.blake2b(raw.encode("utf-8"), digest_size=8).hexdigest()


def material_numeric_sources(materials: dict[str, Any]) -> list[str]:
    """直接摘录和与原文精确匹配的摘要可作为数字出处。旧版标记允许过舍入。"""
    return [
        str(item.get("digest") or "")
        for item in materials.get("items") or []
        if not item.get("ai_distilled") or (
            item.get("numeric_verified") is True
            and item.get("numeric_verification_version") == MATERIAL_NUMERIC_VERIFICATION_VERSION
        )
    ]


def build_materials_prompt_block(granularity: str, period_key: str, override_thesis: str = "") -> str:
    """拼装喂给 Step 1 深度推理与 Step 2 撰稿的外部定调与研报素材块。"""
    st = get_period_materials(granularity, period_key)
    thesis = str(override_thesis or st.get("advisor_thesis") or "").strip()
    items = st.get("items") or []

    blocks: list[str] = []
    if thesis:
        blocks.append(
            "【投顾主笔核心定调（最高优先级，必须以此为论证主轴，不得另起炉灶或与主笔立场相悖）】：\n"
            + thesis
        )
    if items:
        lines = ["【外部投喂研报与会议纪要摘要（可引用其中的产业逻辑、景气度与盈利预测，引用时标明来源素材名）】："]
        for idx, it in enumerate(items[:MAX_MATERIALS_PER_PERIOD], start=1):
            lines.append(f"素材{idx}《{it.get('title') or '未命名'}》：\n{it.get('digest') or ''}")
        blocks.append("\n\n".join(lines))
    return "\n\n".join(blocks)
