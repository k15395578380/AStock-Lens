"""个人满意对客范文库与写作风格 DNA 提取（Few-Shot + 风格指纹，去 AI 腔）：
- 支持用户在「盘前速递」与「盘后多场景写作」中将手动打磨满意的定稿一键存入本地 SQLite；
- 当手动范文库为空（或作为补充）时，自动从本地 `reports` 历史定稿中提取句式长度、段落节奏、
  结构习惯与去 AI 套话特征，形成「个人写作风格 DNA」并缓存于 SQLite `settings`；
- 严令大模型仅学习句式长短、段落结构、衔接词与语气，绝对禁止抄袭旧范文中的历史日期、点位或板块名称。
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any

from sqlalchemy import select

from ..db import Report, SessionLocal, get_setting, set_setting

STYLE_SAMPLES_KEY = "client_style_samples_v1"
STYLE_DNA_KEY = "client_style_dna_v1"
MAX_TOTAL_SAMPLES = 24
MAX_PER_SCENE = 6

_AI_CLICHES = ["整体来看", "值得注意的是", "综上所述", "总而言之", "不难发现", "展望未来"]
_PREFERRED_CONNECTORS = [
    "盘面来看",
    "客观来看",
    "量价层面",
    "资金面上",
    "短期重点",
    "具体来看",
    "结构上",
    "核心在于",
    "换言之",
    "节奏上",
    "观察点在于",
]


def list_style_samples(scene_type: str = "") -> list[dict[str, Any]]:
    items = get_setting(STYLE_SAMPLES_KEY, []) or []
    if not isinstance(items, list):
        return []
    if scene_type:
        return [x for x in items if str(x.get("scene_type") or "") == scene_type]
    return items


def add_style_sample(scene_type: str, content: str, note: str = "") -> list[dict[str, Any]]:
    scene = (scene_type or "盘后大盘复盘").strip()
    txt = (content or "").strip()
    if len(txt) < 30:
        raise ValueError("范文内容过短（至少需 30 字），请微调完整后再存入范文库")

    items = list_style_samples()
    # 去重：若正文前 80 字完全一致则覆盖更新
    prefix = txt[:80]
    filtered = [x for x in items if not (x.get("scene_type") == scene and str(x.get("content") or "")[:80] == prefix)]

    new_entry = {
        "id": int(time.time() * 1000),
        "scene_type": scene,
        "title_preview": txt.splitlines()[0][:44] if txt.splitlines() else txt[:44],
        "content": txt[:2400],
        "note": (note or "").strip()[:80],
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    # 控制同一 scene 数量上限
    same_scene = [x for x in filtered if x.get("scene_type") == scene][: MAX_PER_SCENE - 1]
    other_scenes = [x for x in filtered if x.get("scene_type") != scene]
    updated = ([new_entry] + same_scene + other_scenes)[:MAX_TOTAL_SAMPLES]
    set_setting(STYLE_SAMPLES_KEY, updated)
    return updated


def delete_style_sample(sample_id: int) -> list[dict[str, Any]]:
    items = list_style_samples()
    updated = [x for x in items if int(x.get("id") or 0) != int(sample_id)]
    set_setting(STYLE_SAMPLES_KEY, updated)
    return updated


def _strip_markdown_noise(text: str) -> str:
    txt = re.sub(r"```[\s\S]*?```", "", text or "")
    txt = re.sub(r"^#+\s*", "", txt, flags=re.MULTILINE)
    txt = re.sub(r"\*\*([^*]+)\*\*", r"\1", txt)
    return txt.strip()


def _sanitize_excerpt_numbers(text: str) -> str:
    """将数字/日期脱敏为占位符，仅保留句法骨架与节奏，杜绝历史数值污染。"""
    s = re.sub(r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?", "[日期]", text)
    s = re.sub(r"[+-]?\d+(?:\.\d+)?%", "[X%]", s)
    s = re.sub(r"\d+(?:\.\d+)?(?:亿|万亿|点|家)", "[数值]", s)
    return s


def extract_style_dna_from_reports(limit: int = 20) -> dict[str, Any]:
    """从本地 SQLite `reports` 表的历史报告中提取写作风格 DNA（零 LLM 消耗，纯确定性统计）。"""
    with SessionLocal() as s:
        rows = (
            s.execute(
                select(Report)
                .where(Report.ai_text.is_not(None), Report.ai_text != "")
                .order_by(Report.updated_at.desc(), Report.id.desc())
                .limit(limit)
            )
            .scalars()
            .all()
        )

    valid_rows = [r for r in rows if len((r.ai_text or "").strip()) >= 80]
    if not valid_rows:
        dna = {
            "available": False,
            "sample_count": 0,
            "avg_sentence_len": 0.0,
            "short_sentence_ratio": 0.0,
            "avg_paragraph_len": 0.0,
            "bullet_usage_ratio": 0.0,
            "style_tone": "尚未积累足够历史报告",
            "preferred_connectors": [],
            "cliche_hits": 0,
            "style_excerpts": [],
            "sources": [],
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        set_setting(STYLE_DNA_KEY, dna)
        return dna

    sentence_lens: list[int] = []
    paragraph_lens: list[int] = []
    bullet_reports = 0
    cliche_hits = 0
    connector_counts: dict[str, int] = {}
    excerpts: list[str] = []
    sources: list[dict[str, Any]] = []

    for idx, r in enumerate(valid_rows):
        raw = (r.ai_text or "").strip()
        sources.append(
            {
                "kind": r.kind or "",
                "ref": r.ref or "",
                "date": r.date or "",
                "chars": len(raw),
            }
        )
        cleaned = _strip_markdown_noise(raw)
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        if any(re.match(r"^(?:[-*•·]|\d+[.、]|[①②③④])", ln) for ln in lines):
            bullet_reports += 1

        for ln in lines:
            if len(ln) >= 12:
                paragraph_lens.append(len(ln))

        sents = [seg.strip() for seg in re.split(r"[。！？；\n]+", cleaned) if len(seg.strip()) >= 6]
        for seg in sents:
            sentence_lens.append(len(seg))

        for c in _AI_CLICHES:
            cliche_hits += raw.count(c)
        for conn in _PREFERRED_CONNECTORS:
            cnt = raw.count(conn)
            if cnt > 0:
                connector_counts[conn] = connector_counts.get(conn, 0) + cnt

        if idx < 3:
            mid_lines = [ln for ln in lines if 35 <= len(ln) <= 150]
            pick = mid_lines[0] if mid_lines else (lines[0][:140] if lines else "")
            if pick:
                excerpts.append(_sanitize_excerpt_numbers(pick))

    avg_sent = round(sum(sentence_lens) / max(1, len(sentence_lens)), 1)
    short_ratio = round(
        sum(1 for x in sentence_lens if x <= 26) / max(1, len(sentence_lens)) * 100.0,
        1,
    )
    avg_para = round(sum(paragraph_lens) / max(1, len(paragraph_lens)), 1)
    bullet_ratio = round(bullet_reports / len(valid_rows) * 100.0, 1)

    if avg_sent <= 24 and bullet_ratio >= 50:
        tone = "短句干练 · 结构分点型"
    elif avg_sent <= 28:
        tone = "平实克制 · 节奏紧凑型"
    elif bullet_ratio >= 50:
        tone = "条理分明 · 逻辑清单型"
    else:
        tone = "深度研报 · 段落推演型"

    top_connectors = [
        k for k, _ in sorted(connector_counts.items(), key=lambda kv: kv[1], reverse=True)[:5]
    ]

    dna = {
        "available": True,
        "sample_count": len(valid_rows),
        "avg_sentence_len": avg_sent,
        "short_sentence_ratio": short_ratio,
        "avg_paragraph_len": avg_para,
        "bullet_usage_ratio": bullet_ratio,
        "style_tone": tone,
        "preferred_connectors": top_connectors,
        "cliche_hits": cliche_hits,
        "style_excerpts": excerpts[:3],
        "sources": sources[:10],
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    set_setting(STYLE_DNA_KEY, dna)
    return dna


def get_style_dna(force_refresh: bool = False) -> dict[str, Any]:
    """读取缓存的写作风格 DNA；若尚未生成则自动提取。"""
    cached = get_setting(STYLE_DNA_KEY, None)
    if not force_refresh and isinstance(cached, dict) and cached.get("updated_at"):
        return cached
    return extract_style_dna_from_reports()


def build_few_shot_style_prompt(scene_type: str, max_examples: int = 2) -> str:
    """为指定对客写作场景构造 Few-Shot 个人文风参考指令块（优先手动范文，自动回退/叠加风格 DNA）。"""
    matched = list_style_samples(scene_type)
    if not matched:
        all_items = list_style_samples()
        matched = all_items[:1] if all_items else []
    else:
        matched = matched[:max_examples]

    dna = get_style_dna(force_refresh=False)
    dna_block = ""
    if dna.get("available"):
        conns = "、".join(dna.get("preferred_connectors") or []) or "客观来看、盘面来看、短期关注"
        dna_block = (
            f"\n【个人写作风格 DNA 指纹（基于近 {dna.get('sample_count')} 篇历史定稿提炼）】\n"
            f"- 文风画像：{dna.get('style_tone')}；平均句长约 {dna.get('avg_sentence_len')} 字（短句占比 {dna.get('short_sentence_ratio')}%），"
            f"平均段长约 {dna.get('avg_paragraph_len')} 字，分点排版使用率 {dna.get('bullet_usage_ratio')}%。\n"
            f"- 常用衔接词：{conns}。\n"
            "- 禁用 AI 套话：严禁出现「整体来看」「值得注意的是」「综上所述」「总而言之」「不难发现」等公文腔。\n"
        )
        excerpts = dna.get("style_excerpts") or []
        if not matched and excerpts:
            dna_block += "- 句法骨架参考（数值已脱敏，仅学节奏与断句）：\n" + "\n".join(
                f"  · {ex}" for ex in excerpts[:2]
            ) + "\n"

    if not matched:
        return dna_block

    blocks = []
    for idx, it in enumerate(matched, start=1):
        blocks.append(f"--- 投顾历史满意定稿范例 {idx}（文体：{it.get('scene_type')}）---\n{it.get('content')}")

    return (
        "\n\n【重要：个人专属文风模仿要求（去 AI 套话）】\n"
        "以下是该投顾本人过去打磨满意并实际发送给客户的定稿范文。请仔细体会并模仿他的**行文语气、段落节奏、短句习惯、标点符号及平实克制的表达方式**，避免使用生硬的 AI 公文腔（如『整体来看』『值得注意的是』『综上所述』等）。\n"
        "⚠️ 绝对红线：范例仅作**语言风格与排版节奏**参考，严禁抄袭或混入范例中的任何历史日期、指数点位、成交额或旧板块名称！所有事实数据必须 100% 取自今日输入的数据包：\n"
        + "\n\n".join(blocks)
        + dna_block
    )
