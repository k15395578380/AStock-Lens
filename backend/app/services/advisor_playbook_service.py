"""个人看盘心法配置与「AI 原稿 vs 人工改稿」自动 Diff 学习闭环服务。

职责：
1. 维护投顾专属结构化看盘心法（三周期权重、先指数→再板块→后个股推导顺序、语言风格与硬禁忌）；
2. 每次 AI 生成盘后标题与定调时静默记录 `ai_draft` 快照；
3. 当投顾手工修改并保存标题/定调时，自动做「AI 原稿 vs 最终定稿」确定性 Diff 分析（0 额外 LLM 消耗）：
   - 提炼被删掉的 AI 骑墙套话、保留的锐利结构、偏好的句长与龙头视角；
   - 沉淀脱敏后的黄金改稿记忆（`advisor_diff_memory_v1`），并同步写入 `style_memory_service` 范文库；
4. 为 `review_ai_service` / `review_catalyst_service` 生成紧凑高信噪比的 System Prompt 注入块，越改越像本人。
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any

from ..db import get_setting, set_setting
from .style_memory_service import add_style_sample

PLAYBOOK_CONFIG_KEY = "advisor_playbook_config_v1"
AI_DRAFT_CACHE_KEY = "advisor_ai_draft_snapshots_v1"
DIFF_MEMORY_KEY = "advisor_diff_memory_v1"

MAX_DRAFT_SNAPSHOTS = 20
MAX_DIFF_MEMORIES = 15

DEFAULT_PLAYBOOK: dict[str, Any] = {
    "short_term_axis": "短期看多空筹码与资金博弈真相（抛压有没有出清、承接是不是真的、是不是量化高频冲高兑现的假热闹），重点回答当下进场容不容易替别人买单",
    "trend_axis": "趋势看指数位置与量价结构（放缩量性质、关键均线/箱体边界、是否进入“跌不动也涨不快”的弱平衡或缩量出清窗口）",
    "long_term_axis": "中长期看宏观政策、流动性与产业真实兑现（订单、业绩、分红填权与现金流），把长期逻辑和短期情绪博弈分开看",
    "deduction_order": "四步说话骨架：① 一句话定当前格局 → ② 用大白话讲透多空/资金博弈因果（为什么跌不动或涨不动） → ③ 给出干脆的节奏态度与避坑提醒（该管住手留现金、守稳健底仓，还是等右侧确认） → ④ 点出眼下最该盯的 1~2 个关键变量或时间节点",
    "headline_style": "前半句交代可核实的客观事实或市场反差，后半句亮出鲜明、说人话的判断（14~26字），不搞自媒体夸张感叹号，不写空洞口号",
    "tone_style": "语音自检原则：写出的每句话，都要像给熟悉的高净值客户直接发微信一样自然、干脆、有主心骨——不用固定寒暄开场，首句直入定调，先点破盘面博弈真相再给态度。自觉规避一切券商宣传单式的端架子书面语、研报黑话堆砌和两头堵骑墙句（靠真人说话语感把关，不靠死记词表）；严守投顾合规红线：只给节奏态度、仓位纪律与观察边界，严禁给出具体个股/板块的买卖指令（如买几层某板块）、不承诺收益、不用“咱们散户”或求赞拉客口吻。",
    "forbidden_phrases": [
        "整体来看",
        "值得注意的是",
        "综上所述",
        "谨慎乐观",
        "多看少动",
        "逢低布局优质标的",
        "一方面…另一方面…",
        "首先…其次…",
        "有待进一步观察",
    ],
    "custom_notes": "",
    "updated_at": "",
}

_HEDGE_SCAN_PATTERNS: list[tuple[str, str]] = [
    (r"若[^，。；\n]{1,24}", "删掉了「若…」假设骑墙句"),
    (r"(?:明日|明天|次日)(?:先看|重点)?观察", "删掉了「明日观察…」推诿句"),
    (r"(?:才算|才能算|才能确认|方可确认)", "删掉了「…才算…」模糊门槛句"),
    (r"(?:能否|是否)(?:站稳|延续|放量|企稳|回流|反包)", "删掉了「能否/是否…」两头堵问句"),
    (r"整体来看|总体来看|值得注意的是|谨慎乐观|多看少动", "删掉了 AI 公文套话"),
]


def _desensitize_numbers(text: str) -> str:
    """脱敏历史日期与具体点位/涨跌幅，仅保留逻辑骨架与表达风格，杜绝旧数据污染。"""
    s = str(text or "").strip()
    s = re.sub(r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?", "[日期]", s)
    s = re.sub(r"[+-]?\d+(?:\.\d+)?%", "[X%]", s)
    s = re.sub(r"\d+(?:,\d{3})*(?:\.\d+)?\s*(?:万亿|亿元|亿|点|家)", "[数值]", s)
    return s


def get_advisor_playbook() -> dict[str, Any]:
    saved = get_setting(PLAYBOOK_CONFIG_KEY, None)
    if not isinstance(saved, dict):
        return dict(DEFAULT_PLAYBOOK)
    out = dict(DEFAULT_PLAYBOOK)
    for k in (
        "short_term_axis",
        "trend_axis",
        "long_term_axis",
        "deduction_order",
        "headline_style",
        "tone_style",
        "custom_notes",
        "updated_at",
    ):
        val = saved.get(k)
        if isinstance(val, str) and (val.strip() or k in ("custom_notes", "updated_at")):
            out[k] = val.strip()
    fp = saved.get("forbidden_phrases")
    if isinstance(fp, list):
        cleaned = [str(x).strip() for x in fp if str(x or "").strip()]
        if cleaned:
            out["forbidden_phrases"] = cleaned[:20]
    return out


def save_advisor_playbook(payload: dict[str, Any]) -> dict[str, Any]:
    cur = get_advisor_playbook()
    for k in (
        "short_term_axis",
        "trend_axis",
        "long_term_axis",
        "deduction_order",
        "headline_style",
        "tone_style",
        "custom_notes",
    ):
        if k in payload and payload[k] is not None:
            cur[k] = str(payload[k]).strip()[:400]
    if "forbidden_phrases" in payload and payload["forbidden_phrases"] is not None:
        raw_fp = payload["forbidden_phrases"]
        if isinstance(raw_fp, str):
            items = [x.strip() for x in re.split(r"[,，、\n]+", raw_fp) if x.strip()]
        elif isinstance(raw_fp, list):
            items = [str(x).strip() for x in raw_fp if str(x or "").strip()]
        else:
            items = []
        if items:
            cur["forbidden_phrases"] = items[:20]
    cur["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_setting(PLAYBOOK_CONFIG_KEY, cur)
    return cur


def save_ai_draft_snapshot(
    date_str: str,
    headline: str = "",
    stage_verdict: str = "",
    key_variables: str = "",
    watch_signals: list[str] | None = None,
    phase: str = "review",
) -> None:
    """AI 生成盘后标题与定调时静默存一份原稿，供用户手工修订后自动 Diff 学习。"""
    d = str(date_str or "").strip()
    if not d or not (headline or stage_verdict):
        return
    snaps = get_setting(AI_DRAFT_CACHE_KEY, {}) or {}
    if not isinstance(snaps, dict):
        snaps = {}
    snaps[d if phase=="review" else d+":"+phase] = {
        "headline": str(headline or "").strip()[:80],
        "stage_verdict": str(stage_verdict or "").strip()[:300],
        "key_variables": str(key_variables or "").strip()[:260],
        "watch_signals": [str(x).strip()[:200] for x in (watch_signals or []) if str(x or "").strip()][:3],
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    keys = sorted(snaps.keys())[-MAX_DRAFT_SNAPSHOTS:]
    set_setting(AI_DRAFT_CACHE_KEY, {k: snaps[k] for k in keys})


def list_learned_memories() -> list[dict[str, Any]]:
    items = get_setting(DIFF_MEMORY_KEY, []) or []
    return items if isinstance(items, list) else []


def delete_learned_memory(mem_id: int) -> list[dict[str, Any]]:
    items = list_learned_memories()
    updated = [x for x in items if int(x.get("id") or 0) != int(mem_id)]
    set_setting(DIFF_MEMORY_KEY, updated)
    return updated


def learn_from_user_edit(
    date_str: str,
    final_headline: str = "",
    final_verdict: str = "",
    final_vars: str = "",
    final_sigs: list[str] | None = None,
    phase: str = "review",
) -> dict[str, Any] | None:
    """当用户手工修改并保存盘后标题或定调时，自动比对 AI 原稿并沉淀偏好记忆 + 风格范文。"""
    d = str(date_str or "").strip()
    h_fin = str(final_headline or "").strip()
    v_fin = str(final_verdict or "").strip()
    vars_fin = str(final_vars or "").strip()
    sigs_fin = [str(x).strip() for x in (final_sigs or []) if str(x or "").strip()][:3]
    if not d or not (h_fin or v_fin):
        return None

    snaps = get_setting(AI_DRAFT_CACHE_KEY, {}) or {}
    ai_draft = snaps.get(d if phase=="review" else d+":"+phase) if isinstance(snaps, dict) else None

    if phase == "intraday" and not ai_draft:
        current = get_setting(f"intraday_flash_last:{d}", {}) or {}
        ai_draft = {k:current[k] for k in ("stage_verdict","key_variables","watch_signals") if k in current}
    if phase != "review" and not ai_draft:
        return None
    ai_h = str((ai_draft or {}).get("headline") or "").strip()
    ai_v = str((ai_draft or {}).get("stage_verdict") or "").strip()
    ai_sigs = (ai_draft or {}).get("watch_signals") or []

    # 若与 AI 原稿完全一致，说明用户未改动，跳过重复学习
    if ai_draft and h_fin == ai_h and v_fin == ai_v and sigs_fin == ai_sigs and vars_fin == ai_draft.get("key_variables", ""):
        return None

    ai_blob = "\n".join([ai_h, ai_v, *ai_sigs])
    fin_blob = "\n".join([h_fin, v_fin, vars_fin, *sigs_fin])

    learned_tags: list[str] = []
    for pat, label in _HEDGE_SCAN_PATTERNS:
        if re.search(pat, ai_blob) and not re.search(pat, fin_blob):
            learned_tags.append(label)

    if ai_v and v_fin:
        if len(v_fin) <= len(ai_v) * 0.78:
            learned_tags.append("偏好更短促犀利的定调表达")
        elif len(v_fin) >= len(ai_v) * 1.25:
            learned_tags.append("偏好更扎实的逻辑展开")
    if h_fin and h_fin != ai_h and any(sep in h_fin for sep in ("，", ",", "：", "！", "却", "反而")):
        learned_tags.append("标题强化了「前半句事实/反差 + 后半句鲜明观点」")
    if not learned_tags:
        learned_tags.append("记录投顾真实盘后定调与语感")

    entry = {
        "id": int(time.time() * 1000),
        "date": d,
        "phase": phase,
        "learned_rules": learned_tags[:4],
        "headline_pattern": _desensitize_numbers(h_fin)[:64] if h_fin else "",
        "verdict_pattern": _desensitize_numbers(v_fin)[:180] if v_fin else "",
        "signals_pattern": [_desensitize_numbers(s)[:110] for s in sigs_fin[:2]],
        "original": ai_draft or {},
        "final_vars": vars_fin,
        "final_signals": sigs_fin,
        "raw_headline": h_fin[:64],
        "raw_verdict": v_fin[:180],
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    existing = list_learned_memories()
    # 同一天多次微调只保留最新一条，避免噪音堆叠
    filtered = [x for x in existing if x.get("date") != d or x.get("phase","review") != phase]
    updated = ([entry] + filtered)[:MAX_DIFF_MEMORIES]
    set_setting(DIFF_MEMORY_KEY, updated)

    # 同步沉淀到 style_samples 范文库（让全站 Few-Shot 风格记忆同步生效）
    combined = "\n".join(x for x in [h_fin, v_fin, vars_fin, *sigs_fin] if x).strip()
    if len(combined) >= 30:
        try:
            add_style_sample(
                scene_type={"morning":"盘前早报","intraday":"盘中快报","review":"盘后大盘复盘"}[phase],
                content=combined,
                note=f"{d} 投顾精修定调自动沉淀",
            )
        except Exception:
            pass

    return entry


def build_playbook_prompt_block(max_memories: int = 3, before: str = "") -> str:
    """构造注入给 LLM 的个人投研大脑与历史改稿学习指令块。"""
    pb = get_advisor_playbook()
    forbidden_str = "、".join(pb.get("forbidden_phrases") or [])

    lines = [
        "\n【最高优先级：投顾本人看盘心法与对客说话原则（必须一以贯之，禁止端架子与机器套话）】",
        f"- 三周期视角：① {pb['short_term_axis']}；② {pb['trend_axis']}；③ {pb['long_term_axis']}。",
        f"- 四步推导骨架：{pb['deduction_order']}。",
        f"- 标题风格：{pb['headline_style']}。",
        f"- 语感与合规边界：{pb['tone_style']}",
        f"- 典型 AI 腔黑名单（仅作举例，同类书面套话一律按“语音自检”自觉规避）：{forbidden_str}；同时严禁写“若…则…”“明日观察…”“…才算…”“…能否…”等两头堵推诿句，必须直接给当下定性和明确节奏态度。",
    ]
    if pb.get("custom_notes"):
        lines.append(f"- 投顾补充心法：{pb['custom_notes']}")

    memories = [m for m in list_learned_memories() if not before or m.get("date","") < before][:max_memories]
    if memories:
        lines.append("\n【近期投顾手工改稿学习记忆（已脱敏旧数字，仅学你的视角、锐度与句式，严禁抄旧数）】")
        for idx, m in enumerate(memories, start=1):
            if not before and m.get("raw_verdict"):
                lines.append("本地改稿预览：" + m.get("raw_headline","") + " " + m["raw_verdict"])
            rules = "；".join(m.get("learned_rules") or [])
            parts = []
            if m.get("headline_pattern"):
                parts.append(f"标题骨架「{m['headline_pattern']}」")
            if m.get("verdict_pattern"):
                parts.append(f"定调骨架「{m['verdict_pattern']}」")
            lines.append(f"  {idx}. [{rules}] " + " | ".join(parts))

    return "\n".join(lines) + "\n"
