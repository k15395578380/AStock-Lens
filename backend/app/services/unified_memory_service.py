"""dakang 统一三维记忆库（行情 Regime × 立场 Stance × 措辞 Wording）与立场参数层。

解决原有 4 套分散记忆（`tiger_memory` / `style_memory` / `advisor_playbook` / `dakang_editions_v2`）各自为政的问题：
1. **行情分类器（Regime Classifier）**：
   - 自动根据当日事实快照判定一级大类（震荡 / 上涨 / 下跌）与二级细类（缩量磨底、震荡企稳、普涨回暖、政策突发暴涨、放量冲高回落、连跌左侧抄底、冲关回落等），支持用户一键修正。
2. **观点参数层（Stance Parameters）**：
   - 存放用户持续有效的核心立场（如极致缩量线 `1.3万亿`、加仓节点 `月底或极致缩量`、当前策略 `诱多坚决不追，诱空可逢低试探`、中期展望 `博弈2027年开年行情`、仓位建议、离场线、是否展示操作段开关 `show_operation_block`）。
   - AI 只能引用，不得自行篡改；当实时量能/点位触及阈值时自动生成 `triggered_alerts` 提醒你确认是否切换立场。
3. **每次改稿同时更新三项 + 参数修改建议队列**：
   - 每次你点选 A/B 稿或手工改稿保存时：
     ① 记录行情标签（Regime）；
     ② 确定性 Diff 提炼立场变化（新出现的万亿阈值、几层仓、节点词、防守位），生成「待你确认的参数修改建议」（`pending_stance_suggestions`）；
     ③ 提炼措辞正负样本（保留/新增的金句 → `positive_wording`；你亲手删掉的 AI 腔/套话 → `negative_wording`），同一 Regime 下最新确认稿优先作 Few-Shot。
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any

from ..config import DATA_DIR
from ..db import get_setting, set_setting

log = logging.getLogger(__name__)

STANCE_PARAMS_KEY = "dakang_stance_params_v1"
UNIFIED_MEMORY_KEY = "dakang_unified_memory_v1"
PENDING_SUGGESTIONS_KEY = "dakang_stance_suggestions_v1"
AB_CHOICE_LOG_KEY = "dakang_ab_choices_v1"

_MEM_LOCK = Lock()

CORPUS_PATH = DATA_DIR / "dakang_style_corpus.json"

# 行情一级大类与二级细类定义
REGIME_CATALOG: dict[str, dict[str, str]] = {
    "oscillation_shrink_bottom": {"family": "震荡", "label": "缩量横盘磨底", "desc": "成交逼近地量阈值，多空弱平衡，先涨易诱多、先跌则诱空"},
    "oscillation_stabilize": {"family": "震荡", "label": "震荡企稳控盘", "desc": "指数窄幅波动但红盘家数占优或回踩支撑收复"},
    "oscillation_rebound_defense": {"family": "震荡", "label": "缩量反弹设防守线", "desc": "反弹延续但量能未放大，需设明确离场防守线"},
    "rally_broad_warmup": {"family": "上涨", "label": "普涨回暖策略切换", "desc": "超3500家收红或急跌反包，赚钱效应回归"},
    "rally_policy_breakout": {"family": "上涨", "label": "政策突发放量突破", "desc": "重磅利好驱动放量大涨，区分先手持有与踏空应对"},
    "rally_surge_pullback": {"family": "上涨", "label": "放量冲高回落分歧", "desc": "破万亿放量冲高回落，检验次日承接"},
    "drop_multi_day_left": {"family": "下跌", "label": "连跌普跌左侧观察", "desc": "连续调整或超3500家下跌，不盲目追杀割肉，等待恐慌释放或诱空试探"},
    "drop_resistance_shock": {"family": "下跌", "label": "冲关回落与外部冲击", "desc": "关键关口得而复失或受外部利空冲击，防守控回撤"},
}

DEFAULT_STANCE_PARAMS: dict[str, Any] = {
    "extreme_shrink_yi": 13000.0,  # 1.3 万亿极致缩量线
    "extreme_shrink_label": "1.3万亿",
    "add_position_node": "月底或极致缩量",
    "current_strategy": "诱多坚决不追，诱空可逢低试探",
    "mid_term_outlook": "博弈2027年开年行情",
    "position_level": "轻仓防守试探（留足子弹）",
    "defense_line": "箱体下沿3600点",
    "box_range": "3600至3652",
    "active_regime": "oscillation_shrink_bottom",
    "show_operation_block": True,
    "author_tag": "dakang",
    "updated_at": "2026-12-17 11:00:00",
}

# 用户亲手提供的黄金母本（作为「震荡·缩量横盘磨底」最高优先级 dakang 原生样例）
DAKANG_GOLD_SEED = {
    "id": "dakang_gold_20261216",
    "date": "2026-12-16",
    "phase": "review",
    "regime_key": "oscillation_shrink_bottom",
    "regime_family": "震荡",
    "regime_label": "缩量横盘磨底",
    "source": "dakang_confirmed",
    "headline": "缩量震荡弱平衡未破，诱多不追等极致缩量",
    "body": (
        "周三A股缩量震荡，两市成交1.40万亿，距1.3万亿的“极致缩量”目标已不远。"
        "当前盘面呈现典型的“弱平衡”：空头不敢造次，多头散漫反弹。"
        "缩量环境下，先涨易诱多，先跌则诱空。"
        "操作上，诱多坚决不追，诱空可逢低试探，等月底或极致缩量再加仓，博弈2027年开年行情。"
    ),
    "stance": {
        "threshold": "1.3万亿极致缩量",
        "strategy": "诱多坚决不追，诱空可逢低试探",
        "node": "月底或极致缩量再加仓",
        "outlook": "博弈2027年开年行情",
    },
    "wording_positives": ["弱平衡", "空头不敢造次，多头散漫反弹", "先涨易诱多，先跌则诱空", "诱多坚决不追，诱空可逢低试探"],
    "wording_negatives": [],
    "kept_count": 5,
}


def get_stance_params() -> dict[str, Any]:
    saved = get_setting(STANCE_PARAMS_KEY, None)
    out = dict(DEFAULT_STANCE_PARAMS)
    if isinstance(saved, dict):
        for k, v in saved.items():
            if v is not None:
                out[k] = v
    try:
        out["extreme_shrink_yi"] = float(out.get("extreme_shrink_yi") or 13000.0)
    except (TypeError, ValueError):
        out["extreme_shrink_yi"] = 13000.0
    out["extreme_shrink_label"] = f"{out['extreme_shrink_yi'] / 10000.0:g}万亿" if out["extreme_shrink_yi"] >= 10000 else f"{out['extreme_shrink_yi']:.0f}亿"
    return out


def save_stance_params(patch_data: dict[str, Any]) -> dict[str, Any]:
    with _MEM_LOCK:
        cur = get_stance_params()
        allowed_keys = set(DEFAULT_STANCE_PARAMS.keys())
        for k, v in (patch_data or {}).items():
            if k in allowed_keys and v is not None:
                cur[k] = v
        if "extreme_shrink_yi" in patch_data:
            try:
                cur["extreme_shrink_yi"] = float(patch_data["extreme_shrink_yi"])
            except (TypeError, ValueError):
                pass
        cur["extreme_shrink_label"] = (
            f"{cur['extreme_shrink_yi'] / 10000.0:g}万亿"
            if cur["extreme_shrink_yi"] >= 10000
            else f"{cur['extreme_shrink_yi']:.0f}亿"
        )
        cur["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        set_setting(STANCE_PARAMS_KEY, cur)
    from .snapshot_precompute_service import invalidate_timeline_cache
    invalidate_timeline_cache()
    return cur


def classify_market_regime(anchors: dict[str, Any], stance: dict[str, Any] | None = None) -> dict[str, Any]:
    """基于当日客观事实锚点确定性判定行情 Regime（零 LLM 耗时）。"""
    st = stance or get_stance_params()
    sh_pct = float(anchors.get("sh_pct") or 0.0)
    up = int(anchors.get("up_count") or 0)
    down = int(anchors.get("down_count") or 0)
    tv = float(anchors.get("turnover_yi") or 0.0)
    diff_yi = float(anchors.get("diff_prev_yi") or 0.0)
    shrink_line = float(st.get("extreme_shrink_yi") or 13000.0)

    # 1. 强上涨/政策放量突破
    if sh_pct >= 1.5 and tv >= shrink_line * 1.25 and up >= 3500:
        key = "rally_policy_breakout"
    # 2. 普涨回暖
    elif up >= 3400 and sh_pct >= 0.4:
        key = "rally_broad_warmup"
    # 3. 放量冲高回落
    elif diff_yi >= 1200 and abs(sh_pct) < 0.6 and down > up:
        key = "rally_surge_pullback"
    # 4. 明显下跌 / 冲击回落
    elif sh_pct <= -1.0 and down >= 3500:
        key = "drop_resistance_shock"
    # 5. 缩量/存量横盘磨底（成交额距极致缩量线在 +18% 以内，且指数振幅温和）
    elif (0 < tv <= shrink_line * 1.18) and abs(sh_pct) <= 0.85:
        key = "oscillation_shrink_bottom"
    # 6. 普跌/阴跌左侧观察
    elif down >= 3400 and sh_pct < 0:
        key = "drop_multi_day_left"
    # 7. 缩量反弹设防守线
    elif sh_pct > 0.2 and diff_yi <= 0 and up >= down:
        key = "oscillation_rebound_defense"
    else:
        key = "oscillation_stabilize"

    meta = REGIME_CATALOG.get(key, REGIME_CATALOG["oscillation_shrink_bottom"])
    return {
        "regime_key": key,
        "family": meta["family"],
        "label": meta["label"],
        "desc": meta["desc"],
    }


def check_stance_triggers(anchors: dict[str, Any], stance: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """检验当日事实是否已触发用户的立场阈值（如成交额跌破 1.3 万亿极致缩量线、指数破箱体）。"""
    st = stance or get_stance_params()
    alerts: list[dict[str, str]] = []
    tv = anchors.get("turnover_yi")
    shrink_yi = float(st.get("extreme_shrink_yi") or 13000.0)
    if tv and float(tv) <= shrink_yi:
        alerts.append({
            "type": "extreme_shrink_reached",
            "level": "high",
            "message": f"全市场成交 {float(tv)/10000.0:.2f} 万亿已触及你设定的「{st.get('extreme_shrink_label')} 极致缩量」目标线！请确认是否将策略切换至加仓试探。",
        })
    elif tv and (float(tv) - shrink_yi) <= 1200:
        alerts.append({
            "type": "extreme_shrink_near",
            "level": "info",
            "message": f"全市场成交 {float(tv)/10000.0:.2f} 万亿，距「{st.get('extreme_shrink_label')} 极致缩量」线仅差约 {int(round((float(tv)-shrink_yi)/100.0)*100)} 亿。",
        })

    sh_close = anchors.get("sh_close")
    box_str = str(st.get("box_range") or "")
    m = re.search(r"(\d{3,4})\s*[至~-]\s*(\d{3,4})", box_str)
    if sh_close and m:
        low_b, high_b = float(m.group(1)), float(m.group(2))
        if float(sh_close) < low_b:
            alerts.append({
                "type": "box_breakdown",
                "level": "high",
                "message": f"沪指 {sh_close} 点已跌破箱体下沿 {int(low_b)} 点，请核对是否调整防守立场。",
            })
        elif float(sh_close) > high_b:
            alerts.append({
                "type": "box_breakout",
                "level": "high",
                "message": f"沪指 {sh_close} 点已突破箱体上沿 {int(high_b)} 点，请核对是否升级进攻立场。",
            })
    return alerts


def _map_corpus_regime_to_key(raw_regime: str) -> str:
    s = str(raw_regime or "")
    if "缩量横盘" in s or "磨底" in s:
        return "oscillation_shrink_bottom"
    if "防守线" in s or "缩量反弹" in s:
        return "oscillation_rebound_defense"
    if "震荡" in s or "微涨" in s:
        return "oscillation_stabilize"
    if "政策" in s or "暴涨" in s:
        return "rally_policy_breakout"
    if "冲高回落" in s and "放量" in s:
        return "rally_surge_pullback"
    if "普涨" in s or "反包" in s or "大涨" in s:
        return "rally_broad_warmup"
    if "连跌" in s or "左侧" in s:
        return "drop_multi_day_left"
    if "冲关回落" in s or "外部冲击" in s:
        return "drop_resistance_shock"
    return "oscillation_stabilize"


def _seed_initial_unified_memory() -> list[dict[str, Any]]:
    """首次初始化：导入黄金母本 + 清理后的 11 篇范文库（震荡4/上涨4/下跌2/周末1）+ tiger_memory 15 条判断依据。"""
    entries: list[dict[str, Any]] = [dict(DAKANG_GOLD_SEED)]

    if CORPUS_PATH.exists():
        try:
            corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
            # 仓库自带的合成语料只用于校验格式，不能作为真实改稿记忆。
            if corpus.get("synthetic") is True:
                corpus = {}
            for art in corpus.get("articles") or []:
                rk = _map_corpus_regime_to_key(art.get("market_regime", ""))
                cat = REGIME_CATALOG.get(rk, REGIME_CATALOG["oscillation_stabilize"])
                entries.append({
                    "id": art.get("id"),
                    "date": "corpus_seed",
                    "phase": "review",
                    "regime_key": rk,
                    "regime_family": cat["family"],
                    "regime_label": art.get("market_regime") or cat["label"],
                    "source": "style_corpus",
                    "headline": str(art.get("title") or ""),
                    "body": str(art.get("content") or ""),
                    "stance": {
                        "strategy": str(art.get("position_stance") or ""),
                    },
                    "wording_positives": list(art.get("writing_highlights") or [])[:2],
                    "wording_negatives": [],
                    "kept_count": 1,
                })
        except Exception as e:
            log.debug("初始化导入范文库跳过: %s", e)

    try:
        from .tiger_memory import CASES
        tag_map = {
            "缩量": "oscillation_shrink_bottom",
            "横盘": "oscillation_stabilize",
            "修复": "oscillation_rebound_defense",
            "普涨": "rally_broad_warmup",
            "放量": "rally_surge_pullback",
            "冲高": "drop_resistance_shock",
            "普跌": "drop_multi_day_left",
        }
        for idx, (title, tag, rule_note) in enumerate(CASES):
            rk = tag_map.get(tag, "oscillation_stabilize")
            cat = REGIME_CATALOG[rk]
            entries.append({
                "id": f"tiger_case_{idx+1:02d}",
                "date": "case_seed",
                "phase": "review",
                "regime_key": rk,
                "regime_family": cat["family"],
                "regime_label": cat["label"],
                "source": "tiger_case",
                "headline": title,
                "body": rule_note,
                "stance": {"judgment_rule": rule_note},
                "wording_positives": [],
                "wording_negatives": [],
                "kept_count": 1,
            })
    except Exception:
        pass

    return entries


def list_unified_memories(regime_key: str = "", family: str = "") -> list[dict[str, Any]]:
    rows = get_setting(UNIFIED_MEMORY_KEY, None)
    if not isinstance(rows, list) or not rows:
        rows = _seed_initial_unified_memory()
        set_setting(UNIFIED_MEMORY_KEY, rows)
    out = rows
    if regime_key:
        out = [r for r in out if r.get("regime_key") == regime_key]
    elif family:
        out = [r for r in out if r.get("regime_family") == family]
    return out


def select_regime_few_shots(regime_key: str, limit: int = 2) -> dict[str, Any]:
    """按行情 Regime 检索最匹配的 1~2 篇范文/确认稿 + 负面禁用词，优先用户本人确认稿。"""
    all_mems = list_unified_memories()
    cat = REGIME_CATALOG.get(regime_key, REGIME_CATALOG["oscillation_stabilize"])
    exact = [m for m in all_mems if m.get("regime_key") == regime_key]
    same_family = [m for m in all_mems if m.get("regime_family") == cat["family"] and m.get("regime_key") != regime_key]

    def _rank(m: dict[str, Any]) -> tuple[int, int, str]:
        src_prio = 2 if m.get("source") == "dakang_confirmed" else (1 if m.get("source") == "style_corpus" else 0)
        return (src_prio, int(m.get("kept_count") or 0), str(m.get("date") or ""))

    ranked = sorted(exact, key=_rank, reverse=True) + sorted(same_family, key=_rank, reverse=True)
    has_user_confirmed = any(m.get("source") == "dakang_confirmed" and m.get("regime_key") == regime_key for m in exact)
    chosen = [m for m in ranked if m.get("source") in ("dakang_confirmed", "style_corpus")][:limit]
    rules = [m["body"] for m in exact if m.get("source") == "tiger_case"][:2]

    neg_words: list[str] = []
    pos_words: list[str] = []
    for m in all_mems:
        for w in m.get("wording_negatives") or []:
            if w and w not in neg_words:
                neg_words.append(w)
        if m.get("regime_family") == cat["family"]:
            for w in m.get("wording_positives") or []:
                if w and w not in pos_words:
                    pos_words.append(w)

    return {
        "regime_key": regime_key,
        "regime_family": cat["family"],
        "regime_label": cat["label"],
        "needs_user_seed": not has_user_confirmed and len([m for m in exact if m.get("source") == "style_corpus"]) == 0,
        "samples": chosen,
        "judgment_rules": rules,
        "positive_phrases": pos_words[:10],
        "negative_phrases": neg_words[:15],
    }


def _extract_stance_suggestions_from_edit(before_text: str, after_text: str) -> list[dict[str, Any]]:
    """从用户的改稿 Diff 中确定性提炼新的立场参数建议（由你确认后才生效，AI 不自作主张）。"""
    suggestions: list[dict[str, Any]] = []
    if not after_text or before_text.strip() == after_text.strip():
        return suggestions

    # 1. 检测新的缩量/放量目标万亿阈值（不跨逗号匹配实际成交额，如「距1.25万亿极致缩量目标」）
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*万亿[^，,。\n；]{0,10}(?:缩量|地量|目标|防线)", after_text):
        val_yi = round(float(m.group(1)) * 10000.0, 0)
        if m.group(0) not in before_text:
            suggestions.append({
                "id": f"sug_shrink_{int(time.time()*1000)}",
                "param_key": "extreme_shrink_yi",
                "proposed_value": val_yi,
                "reason": f"你在新定稿中写道「{m.group(0)}」，是否更新极致缩量线为 {m.group(1)}万亿？",
            })

    # 2. 检测新的仓位层数或防守策略句
    for m in re.finditer(r"([0-9一二三四五六七八九半满空]+(?:层|成)仓[^\n。；]{0,18}|轻仓[^\n。；]{0,14}|按兵不动[^\n。；]{0,12})", after_text):
        phrase = m.group(1).strip()
        if phrase not in before_text:
            suggestions.append({
                "id": f"sug_pos_{int(time.time()*1000)}",
                "param_key": "position_level",
                "proposed_value": phrase,
                "reason": f"检测到你在定稿中调整了仓位表述「{phrase}」，是否同步为默认仓位立场？",
            })
            break

    # 3. 检测「操作上，...」整句策略更新
    m_op = re.search(r"(?:操作上|落实到操作上|应对上)[，,：:]\s*([^。\n]+)", after_text)
    if m_op:
        op_clause = m_op.group(1).strip()
        if op_clause and op_clause not in before_text:
            suggestions.append({
                "id": f"sug_strat_{int(time.time()*1000)}",
                "param_key": "current_strategy",
                "proposed_value": op_clause[:68],
                "reason": f"检测到新的操作策略句「{op_clause[:45]}」，是否更新到观点参数层供后续时段沿用？",
            })

    # 4. 检测箱体区间（如 3580至3650）
    m_box = re.search(r"(\d{4}\s*[至~-]\s*\d{4})\s*(?:点)?箱体", after_text)
    if m_box and m_box.group(1) not in before_text:
        suggestions.append({
            "id": f"sug_box_{int(time.time()*1000)}",
            "param_key": "box_range",
            "proposed_value": m_box.group(1).strip(),
            "reason": f"检测到新的箱体区间「{m_box.group(1)}」，是否更新箱体参数？",
        })

    return suggestions


def _extract_wording_diff(before_text: str, after_text: str) -> tuple[list[str], list[str]]:
    """对比改前与改后分句，提取用户新增的表达（正样本）与亲手删掉的套话（负样本）。"""
    split_fn = lambda t: [s.strip() for s in re.split(r"[。！？；\n]", str(t or "")) if len(s.strip()) >= 4]
    b_set = set(split_fn(before_text))
    a_list = split_fn(after_text)
    a_set = set(a_list)

    added = [re.sub(r"\d+(?:\.\d+)?%?", "[N]", s) for s in a_list if s not in b_set][:3]
    removed_raw = [s for s in split_fn(before_text) if s not in a_set]

    negatives: list[str] = []
    from .anti_ai_slop import AI_SLOP_PATTERNS
    for s in removed_raw:
        for pat, _ in AI_SLOP_PATTERNS:
            m = re.search(pat, s)
            if m and m.group(0) not in negatives:
                negatives.append(m.group(0))
    return added, negatives[:4]


def record_edit_and_learn_triple(
    *,
    date_str: str,
    phase: str,
    regime_key: str,
    before_headline: str,
    before_body: str,
    final_headline: str,
    final_body: str,
    chosen_variant: str = "",
) -> dict[str, Any]:
    """核心学习闭环：每次你点选 A/B 或改稿确认，同时更新「行情 × 立场 × 措辞」三项！"""
    cat = REGIME_CATALOG.get(regime_key, REGIME_CATALOG["oscillation_stabilize"])
    before_full = f"{before_headline}\n{before_body}".strip()
    final_full = f"{final_headline}\n{final_body}".strip()

    pos_added, neg_removed = _extract_wording_diff(before_full, final_full)
    new_suggestions = _extract_stance_suggestions_from_edit(before_full, final_full)

    entry = {
        "id": f"dk_{date_str}_{phase}_{int(time.time())}",
        "date": date_str,
        "phase": phase,
        "regime_key": regime_key,
        "regime_family": cat["family"],
        "regime_label": cat["label"],
        "source": "dakang_confirmed",
        "chosen_variant": chosen_variant,
        "headline": final_headline.strip(),
        "body": final_body.strip(),
        "before_headline": before_headline.strip(),
        "before_body": before_body.strip(),
        "stance": {
            "active_strategy": get_stance_params().get("current_strategy"),
        },
        "wording_positives": pos_added,
        "wording_negatives": neg_removed,
        "kept_count": 2 if chosen_variant else 1,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    with _MEM_LOCK:
        mems = list_unified_memories()
        # 同日同时段覆盖旧确认稿，保持样本高信噪比
        mems = [m for m in mems if not (m.get("date") == date_str and m.get("phase") == phase and m.get("source") == "dakang_confirmed")]
        mems.insert(0, entry)
        set_setting(UNIFIED_MEMORY_KEY, mems[:120])

        pending = list_pending_stance_suggestions()
        existing_vals = {(p.get("param_key"), str(p.get("proposed_value"))) for p in pending}
        for sug in new_suggestions:
            sig = (sug["param_key"], str(sug["proposed_value"]))
            if sig not in existing_vals:
                sug["date"] = date_str
                sug["phase"] = phase
                sug["status"] = "pending"
                pending.insert(0, sug)
                existing_vals.add(sig)
        set_setting(PENDING_SUGGESTIONS_KEY, pending[:20])

        if chosen_variant in ("A", "B"):
            ab_logs = get_setting(AB_CHOICE_LOG_KEY, []) or []
            ab_logs.insert(0, {
                "date": date_str,
                "phase": phase,
                "regime_key": regime_key,
                "chosen": chosen_variant,
                "edited": before_full != final_full,
                "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            set_setting(AB_CHOICE_LOG_KEY, ab_logs[:100])

    from .view_debate_service import record_stance_edit
    record_stance_edit(date_str, phase, regime_key, len(new_suggestions))

    # 同步桥接原有 style_memory_service，确保旧页面多场景写作也能共享你的最新确认定稿
    try:
        from .style_memory_service import add_style_sample
        scene_map = {"morning": "morning", "intraday": "noon", "review": "post_market"}
        add_style_sample(
            scene_type=scene_map.get(phase, "post_market"),
            content=f"{final_headline}\n{final_body}",
            title=final_headline,
            date_str=date_str,
        )
    except Exception:
        pass

    return {
        "memory_entry": entry,
        "new_stance_suggestions": new_suggestions,
        "pending_suggestions_count": len(list_pending_stance_suggestions()),
    }


def list_pending_stance_suggestions() -> list[dict[str, Any]]:
    rows = get_setting(PENDING_SUGGESTIONS_KEY, []) or []
    return [r for r in rows if isinstance(r, dict) and r.get("status") == "pending"]


def resolve_stance_suggestion(suggestion_id: str, accept: bool) -> dict[str, Any]:
    """你点击『确认采纳』或『忽略』某条立场参数建议。"""
    rows = get_setting(PENDING_SUGGESTIONS_KEY, []) or []
    target = None
    for r in rows:
        if r.get("id") == suggestion_id:
            target = r
            r["status"] = "accepted" if accept else "dismissed"
            break
    set_setting(PENDING_SUGGESTIONS_KEY, rows)
    if target:
        from .view_debate_service import record_suggestion_decision
        record_suggestion_decision(target, accept)
    updated_stance = get_stance_params()
    if accept and target:
        updated_stance = save_stance_params({target["param_key"]: target["proposed_value"]})
    return {
        "ok": True,
        "accepted": accept,
        "stance": updated_stance,
        "pending_suggestions": list_pending_stance_suggestions(),
    }


def get_memory_overview() -> dict[str, Any]:
    """返回统一记忆全景统计（各行情样本数、A/B 偏好统计、待确认立场建议）。"""
    mems = list_unified_memories()
    by_family: dict[str, int] = {"震荡": 0, "上涨": 0, "下跌": 0}
    by_regime: dict[str, int] = {}
    confirmed_cnt = 0
    for m in mems:
        fam = str(m.get("regime_family") or "震荡")
        by_family[fam] = by_family.get(fam, 0) + 1
        rk = str(m.get("regime_key") or "")
        by_regime[rk] = by_regime.get(rk, 0) + 1
        if m.get("source") == "dakang_confirmed":
            confirmed_cnt += 1

    ab_logs = get_setting(AB_CHOICE_LOG_KEY, []) or []
    a_cnt = sum(1 for x in ab_logs if x.get("chosen") == "A")
    b_cnt = sum(1 for x in ab_logs if x.get("chosen") == "B")

    return {
        "total_memories": len(mems),
        "user_confirmed_count": confirmed_cnt,
        "by_family": by_family,
        "by_regime": by_regime,
        "regimes_catalog": REGIME_CATALOG,
        "ab_stats": {"A": a_cnt, "B": b_cnt, "total": len(ab_logs)},
        "stance_params": get_stance_params(),
        "pending_suggestions": list_pending_stance_suggestions(),
        "recent_confirmed": [m for m in mems if m.get("source") == "dakang_confirmed"][:8],
    }
