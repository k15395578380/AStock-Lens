"""Phase 3 模块 C：轻量老客持仓回访引擎 + 三渠道去同质化早中晚报改写器。

核心能力：
1. 老客持仓体检快照与回访对比：
   - 复用 `stock_research_watchlists_v1` 客户档案，记录每次体检的股价/估值快照（最多保留 12 期）；
   - 回访时一键拉取最新实时行情 + 逻辑证伪账本触发状态，算出上次体检至今涨跌幅，并生成合规、自然的微信 1 对 1 回访话术。
2. 三渠道去同质化早中晚报改写器（直击“早中晚报同质化严重”痛点）：
   - 输入任意早报（盘前速递）/ 午报（盘中快报）/ 晚报（盘后复盘）原文，一键拆解为 3 套结构、长度、语气完全不同的合规版本：
     * `moments`（朋友圈极简金句版，45~85字）：1个切入点 + 1组硬数据 + 1句克制观察，绝不发长文；
     * `group`（微信群结构速览版，110~180字）：3条短句结论（量价/主线/观察位），3秒扫完；
     * `dm`（1对1老客破冰私聊版，75~135字）：自然口语切入 + 结合客户关注点 + 轻松收尾，零群发模板感。
   - 自动叠加 `style_memory_service` 个人写作风格 DNA，并对每个渠道独立执行 `compliance_guard.check_advisor_compliance` 硬校验；
     若 AI 未配置/熔断或某渠道触发合规禁用词，自动 0ms 回退到合规确定性模板。
"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import hashlib
import logging
import re
import time
from datetime import datetime
from typing import Any

from ..datasource.akshare_source import source
from ..db import get_setting, set_setting
from . import cache, llm
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK
from .compliance_guard import check_advisor_compliance
from .stock_research_analytics import WATCHLISTS_SETTING_KEY, list_client_watchlists
from .style_memory_service import build_few_shot_style_prompt
from .thesis_service import list_theses
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

MAX_SNAPSHOTS_PER_WATCHLIST = 12

SCENE_META: dict[str, dict[str, str]] = {
    "morning": {"label": "盘前早报", "style_scene": "盘前速递", "greeting": "早安"},
    "intraday": {"label": "盘中快报", "style_scene": "盘中看盘", "greeting": "午间好"},
    "review": {"label": "盘后晚报", "style_scene": "盘后大盘复盘", "greeting": "收盘了"},
}


# =====================================================================
# 1. 老客持仓体检快照与回访对比引擎
# =====================================================================
def _extract_six_digit_code(raw: str) -> str:
    m = re.search(r"(\d{6})", str(raw or ""))
    return m.group(1) if m else ""


def _parse_raw_watchlist_codes(raw_text: str) -> list[str]:
    found = re.findall(r"(?<!\d)\d{6}(?!\d)", str(raw_text or ""))
    out: list[str] = []
    for c in found:
        if c not in out:
            out.append(c)
    return out[:20]


def record_watchlist_snapshot(watchlist_id: str, items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """为指定客户持仓档案保存一次『体检快照』（价格、PE/PB、估值水位、四象限）。"""
    cur = list_client_watchlists()
    target = next((x for x in cur if str(x.get("id") or "") == str(watchlist_id)), None)
    if target is None:
        raise ValueError(f"未找到客户档案：{watchlist_id}")

    snap_items: list[dict[str, Any]] = []
    if items:
        for it in items[:25]:
            if not isinstance(it, dict):
                continue
            code = _extract_six_digit_code(it.get("code") or it.get("canonical") or "")
            snap_items.append({
                "canonical": str(it.get("canonical") or code),
                "code": code,
                "name": str(it.get("name") or code or it.get("canonical") or "").strip(),
                "price": safe_round(it.get("price"), 3) if it.get("price") is not None else None,
                "pe": safe_round(it.get("pe"), 1) if it.get("pe") is not None else None,
                "pb": safe_round(it.get("pb"), 2) if it.get("pb") is not None else None,
                "percentile": safe_round(it.get("percentile"), 1) if it.get("percentile") is not None else None,
                "quadrant_label": str(
                    (it.get("quadrant") or {}).get("label")
                    if isinstance(it.get("quadrant"), dict)
                    else (it.get("quadrant_label") or "")
                ),
            })
    else:
        codes = _parse_raw_watchlist_codes(str(target.get("raw_text") or ""))
        if not codes:
            raise ValueError("该档案中未识别到 6 位 A 股代码，请先执行个股体检后再存快照")
        qdf = source.spot_quotes(codes)
        q_map: dict[str, dict[str, Any]] = {}
        if qdf is not None and not qdf.empty:
            for c_str, rec in zip(qdf["code"].astype(str).str.zfill(6), qdf.to_dict("records")):
                q_map[c_str] = rec
        for c in codes:
            q = q_map.get(c) or {}
            snap_items.append({
                "canonical": c,
                "code": c,
                "name": str(q.get("name") or c).strip(),
                "price": safe_round(q.get("price"), 3) if q.get("price") is not None else None,
                "pe": None,
                "pb": None,
                "percentile": None,
                "quadrant_label": "",
            })

    if not snap_items:
        raise ValueError("无可保存的有效标的快照")

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    new_snap = {
        "date": today_str,
        "saved_at": now.strftime("%Y-%m-%d %H:%M"),
        "items": snap_items,
    }
    snaps = [x for x in (target.get("snapshots") or []) if isinstance(x, dict) and x.get("date") != today_str]
    snaps.insert(0, new_snap)
    target["snapshots"] = snaps[:MAX_SNAPSHOTS_PER_WATCHLIST]
    target["last_snapshot_at"] = new_snap["saved_at"]
    set_setting(WATCHLISTS_SETTING_KEY, cur)
    return clean_json({"ok": True, "watchlist": target, "snapshot": new_snap})


def compute_watchlist_followup(watchlist_id: str) -> dict[str, Any]:
    """对比老客档案上次体检快照与今日实时行情 + 逻辑证伪状态，输出回访清单与合规私聊话术。"""
    cur = list_client_watchlists()
    target = next((x for x in cur if str(x.get("id") or "") == str(watchlist_id)), None)
    if target is None:
        raise ValueError(f"未找到客户档案：{watchlist_id}")

    snaps = [x for x in (target.get("snapshots") or []) if isinstance(x, dict)]
    last_snap = snaps[0] if snaps else None
    base_items = list(last_snap.get("items") or []) if last_snap else [
        {"canonical": c, "code": c, "name": c, "price": None}
        for c in _parse_raw_watchlist_codes(str(target.get("raw_text") or ""))
    ]

    codes = [c for c in (_extract_six_digit_code(it.get("code") or it.get("canonical") or "") for it in base_items) if c]
    q_map: dict[str, dict[str, Any]] = {}
    if codes:
        try:
            qdf = source.spot_quotes(codes)
            if qdf is not None and not qdf.empty:
                for c_str, rec in zip(qdf["code"].astype(str).str.zfill(6), qdf.to_dict("records")):
                    q_map[c_str] = rec
        except Exception as e:
            log.debug("老客回访实时行情拉取跳过: %s", e)

    theses_map = {str(t.get("code") or "").zfill(6): t for t in list_theses(with_quotes=False)}

    diffs: list[dict[str, Any]] = []
    for it in base_items:
        code = _extract_six_digit_code(it.get("code") or it.get("canonical") or "")
        q = q_map.get(code) or {}
        old_px = float(it["price"]) if it.get("price") is not None else None
        live_px = float(q["price"]) if q.get("price") is not None else None
        chg_pct = (
            safe_round((live_px - old_px) / old_px * 100.0, 2)
            if (old_px and old_px > 0 and live_px is not None)
            else None
        )
        t_row = theses_map.get(code)
        t_status = "none"
        if t_row:
            t_status = "tracking"
            f_px = t_row.get("falsify_price")
            tgt_px = t_row.get("target_price")
            if live_px is not None:
                if f_px is not None and live_px <= float(f_px):
                    t_status = "falsify_triggered"
                elif tgt_px is not None and live_px >= float(tgt_px):
                    t_status = "target_reached"

        flag = "平稳跟踪"
        if t_status == "falsify_triggered":
            flag = "⚠️ 触发逻辑证伪价"
        elif t_status == "target_reached":
            flag = "🎯 触及目标观察价"
        elif chg_pct is not None and chg_pct >= 5.0:
            flag = "📈 阶段涨幅显著"
        elif chg_pct is not None and chg_pct <= -5.0:
            flag = "📉 阶段回撤显著"

        diffs.append({
            "canonical": str(it.get("canonical") or code),
            "code": code,
            "name": str(q.get("name") or it.get("name") or code).strip(),
            "snapshot_price": safe_round(old_px, 3) if old_px is not None else None,
            "live_price": safe_round(live_px, 3) if live_px is not None else None,
            "day_pct": safe_round(q.get("pct"), 2) if q.get("pct") is not None else None,
            "since_snapshot_pct": chg_pct,
            "quadrant_label": str(it.get("quadrant_label") or ""),
            "thesis_status": t_status,
            "flag": flag,
        })

    diffs.sort(
        key=lambda x: (
            0 if x["thesis_status"] in ("falsify_triggered", "target_reached") else 1,
            -abs(float(x["since_snapshot_pct"] or 0.0)),
        )
    )

    wl_name = str(target.get("name") or "您的关注组合")
    snap_date = str(last_snap.get("date") or "") if last_snap else ""
    notable = [d for d in diffs if d["since_snapshot_pct"] is not None][:3]
    if notable and snap_date:
        highlights = "、".join(
            f"{d['name']}({d['since_snapshot_pct']:+.1f}%)" for d in notable
        )
        followup_copy = (
            f"您好，刚帮您顺手看了下之前一起梳理的「{wl_name}」："
            f"自 {snap_date} 体检以来，变动较明显的是 {highlights}。"
            f"最近市场结构轮动偏快，您手里这几只目前的节奏还顺手吗？需要的话我把最新的估值与财报数据更新发您参考。"
        )
    elif diffs:
        names = "、".join(d["name"] for d in diffs[:3])
        followup_copy = (
            f"您好，刚顺手看了下您关注的「{wl_name}」（{names}等）最新盘面走势。"
            f"近期板块分化比较明显，您对这几只的后续跟踪节奏有没有新想法？有需要我帮您拉一下最新估值分位和基本面变化。"
        )
    else:
        followup_copy = f"您好，最近市场节奏变化较快，您之前关注的「{wl_name}」需不需要我帮您做一次最新基本面与估值体检？"

    require_numeric_grounding(followup_copy, diffs)
    comp = check_advisor_compliance(followup_copy)
    return clean_json({
        "ok": True,
        "watchlist_id": watchlist_id,
        "watchlist_name": wl_name,
        "note": str(target.get("note") or ""),
        "snapshot_date": snap_date or None,
        "snapshot_count": len(snaps),
        "items": diffs,
        "followup_copy": followup_copy,
        "compliance": comp,
    })


# =====================================================================
# 2. 三渠道去同质化早中晚报改写器（朋友圈 / 微信群 / 1对1私聊）
# =====================================================================
def _extract_clean_sentences(source_text: str) -> list[str]:
    """从原始早中晚报中提取干净的核心短句（去 Markdown 符号与空行）。"""
    cleaned = re.sub(r"[#*`>]+", "", str(source_text or ""))
    lines = [ln.strip(" •·-—\t") for ln in cleaned.splitlines() if len(ln.strip()) >= 8]
    sents: list[str] = []
    for ln in lines:
        for seg in re.split(r"[。！？\n]+", ln):
            s = seg.strip(" •·-—：:")
            if len(s) >= 8 and not s.startswith(("风险提示", "免责声明", "仅供", "（模拟盘")):
                sents.append(s)
    return sents


def _sanitize_deterministic_copy(text: str) -> str:
    """对确定性模板输出做二次兜底清理，确保绝不触发合规禁用词。"""
    replacements = {
        "买入": "关注",
        "卖出": "留意节奏",
        "加仓": "提高关注",
        "减仓": "适度谨慎",
        "抄底": "左侧观察",
        "逃顶": "高位留意",
        "目标价": "参考锚",
        "止损位": "观察线",
        "止盈位": "兑现参考",
        "暴涨": "显著走强",
        "暴跌预警": "波动加大提示",
        "崩盘": "深度回调",
        "稳赚": "相对稳健",
        "翻倍": "大幅上涨",
    }
    out = text
    for k, v in replacements.items():
        out = out.replace(k, v)
    return out


def _build_deterministic_channels(
    scene: str,
    source_text: str,
    date_str: str,
    client_hint: str,
) -> dict[str, str]:
    meta = SCENE_META.get(scene, SCENE_META["review"])
    sents = _extract_clean_sentences(source_text)
    s1 = sents[0][:56] if len(sents) > 0 else "今日市场延续结构性轮动，量价节奏仍是核心观察锚"
    s2 = sents[1][:64] if len(sents) > 1 else "活跃方向与权重板块交替表现，资金偏好保持均衡"
    s3 = sents[2][:60] if len(sents) > 2 else "后续重点盯紧两市量能变化及主线持续性"

    short_date = date_str[5:] if len(date_str) >= 10 else (date_str or datetime.now().strftime("%m-%d"))

    moments = _sanitize_deterministic_copy(
        f"{short_date} 盘面笔记：{s1}。节奏上不追情绪，多看量能和主线承接。"
    )
    group = _sanitize_deterministic_copy(
        f"【{short_date} {meta['label']} · 30秒速览】\n"
        f"1️⃣ 核心盘面：{s1}。\n"
        f"2️⃣ 结构脉络：{s2}。\n"
        f"3️⃣ 观察重点：{s3}。\n"
        f"（客观数据梳理，仅供投研参考）"
    )
    hint_tail = f"看您平时比较关注{client_hint}，" if client_hint else ""
    dm = _sanitize_deterministic_copy(
        f"{meta['greeting']}，刚把今天的{meta['label']}核心数据过了一遍，最直观的一点是：{s1}。"
        f"{hint_tail}这波结构变化对您目前关注的方向节奏有一定参考，您这边近期有想一起核对的板块或个股吗？"
    )
    return {"moments": moments, "group": group, "dm": dm}


MULTI_CHANNEL_CACHE_KEY = "multi_channel_rewrite_cache_v1"


def _compress_source_for_rewrite(raw: str, max_chars: int = 1350) -> str:
    """清洗分隔线、免责声明尾巴与多余空行，压缩输入 Token 以显著降低 AI 首字延迟。"""
    lines: list[str] = []
    for ln in str(raw or "").splitlines():
        s = ln.strip()
        if not s or set(s) <= {"━", "-", "—", "=", "_"}:
            continue
        if s.startswith(("💡", "免责声明", "风险提示", "只做客观数据复盘", "（只做客观")):
            continue
        lines.append(s)
    return "\n".join(lines)[:max_chars]


def _multi_channel_cache_fingerprint(scene_key: str, dt: str, raw: str, hint: str, use_ai: bool) -> str:
    digest_src = f"{scene_key}|{dt}|{int(bool(use_ai))}|{hint}|{raw.strip()}"
    return hashlib.sha256(digest_src.encode("utf-8")).hexdigest()[:20]


def _load_multi_channel_cache(fp: str) -> dict[str, Any] | None:
    mem_hit = cache.get(f"mc_rewrite:{fp}")
    if isinstance(mem_hit, dict) and mem_hit.get("channels"):
        return mem_hit
    store = get_setting(MULTI_CHANNEL_CACHE_KEY, {}) or {}
    if isinstance(store, dict):
        db_hit = store.get(fp)
        if isinstance(db_hit, dict) and db_hit.get("channels"):
            cache.set(f"mc_rewrite:{fp}", db_hit, ttl=1800)
            return db_hit
    return None


def _save_multi_channel_cache(fp: str, result_obj: dict[str, Any]) -> None:
    cache.set(f"mc_rewrite:{fp}", result_obj, ttl=1800)
    store = get_setting(MULTI_CHANNEL_CACHE_KEY, {}) or {}
    if not isinstance(store, dict):
        store = {}
    store[fp] = {**result_obj, "_ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    if len(store) > 24:
        keys_sorted = sorted(store.keys(), key=lambda k: str((store.get(k) or {}).get("_ts") or ""), reverse=True)
        store = {k: store[k] for k in keys_sorted[:24]}
    set_setting(MULTI_CHANNEL_CACHE_KEY, store)


def rewrite_brief_multi_channel(
    *,
    scene: str = "review",
    source_text: str = "",
    date_str: str = "",
    client_hint: str = "",
    use_ai: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    """将早/中/晚报一键拆解改写为 3 套完全不同结构与语气的去同质化对客文案（带二级缓存与输入压缩）。"""
    t0 = time.perf_counter()
    raw = str(source_text or "").strip()
    if len(raw) < 15:
        raise ValueError("待改写的早中晚报内容过短（至少需 15 字），请先生成或粘贴正文")

    scene_key = scene if scene in SCENE_META else "review"
    meta = SCENE_META[scene_key]
    dt = str(date_str or datetime.now().strftime("%Y-%m-%d")).strip()
    hint = str(client_hint or "").strip()[:60]
    fp = _multi_channel_cache_fingerprint(scene_key, dt, raw, hint, use_ai)

    if not force:
        cached_obj = _load_multi_channel_cache(fp)
        if cached_obj:
            require_numeric_grounding([c["text"] for c in cached_obj["channels"]], {"source_text": raw})
            return clean_json({
                **cached_obj,
                "cached": True,
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            })

    fallback_map = _build_deterministic_channels(scene_key, raw, dt, hint)
    final_map = dict(fallback_map)
    model_used = "deterministic_template"
    source_modes = {"moments": "template", "group": "template", "dm": "template"}
    ai_succeeded = False

    llm_scene = "morning_brief" if scene_key == "morning" else "market_review"
    if use_ai and llm.available(scene=llm_scene):
        style_block = build_few_shot_style_prompt(meta["style_scene"], max_examples=1)
        hint_line = f"老客画像/关注点提示：{hint}\n" if hint else ""
        compact_raw = _compress_source_for_rewrite(raw, max_chars=1350)
        sys_prompt = (
            "你是资深持牌证券投顾内容主编，负责将早/中/晚报一键拆解为 3 套结构、字数、语气完全不同的渠道文案，严格输出 JSON：\n"
            "{\n"
            '  "moments": "朋友圈极简金句版（45~85字）：1个反常识/干练切入 + 1组硬数据 + 1句克制观察；绝不写长段、不带标题框",\n'
            '  "group": "微信群结构速览版（110~170字）：首行带【日期 时段速览】，正文严格用 3 条极短分点（盘面/主线/观察位），末尾加（客观数据梳理，仅供投研参考），3秒扫完",\n'
            '  "dm": "1对1老客破冰私聊版（70~125字）：像熟人发微信一样自然口语开场，只提 1 个今天最值得聊的细节，零群发感，最后一句轻松提问收尾"\n'
            "}\n"
            "⚠️ 绝对合规红线：\n"
            "1. 严禁任何荐股/买卖指令（买入/卖出/加仓/减仓/抄底/逃顶/目标价/止损位等）；\n"
            "2. 严禁收益承诺或极端情绪词（必涨/稳赚/翻倍/崩盘/暴跌预警等）；\n"
            "3. 所有指数、涨跌幅、成交额、板块名称必须 100% 来自输入原文，严禁编造数字。"
            + ANTI_AI_SLOP_PROMPT_BLOCK
            + style_block
        )
        user_prompt = (
            f"日期：{dt}｜时段：{meta['label']}\n"
            f"{hint_line}"
            f"【原始正文】\n{compact_raw}\n\n"
            "直接输出 JSON 对象（仅含 moments、group、dm 三个字符串字段）。"
        )
        try:
            parsed, m_tag = llm.chat_json(
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                scene=llm_scene,
                temperature=0.3,
                max_tokens=760,
                expected_type=dict,
            )
            if isinstance(parsed, dict):
                model_used = m_tag
                for ch_key in ("moments", "group", "dm"):
                    cand = str(parsed.get(ch_key) or "").strip()
                    if len(cand) >= 20:
                        chk = check_advisor_compliance(cand)
                        if chk["passed"]:
                            final_map[ch_key] = cand
                            source_modes[ch_key] = "ai"
                            ai_succeeded = True
                        else:
                            log.warning("三渠道改写[%s]命中合规词(%s)，自动回退模板", ch_key, chk["hits"])
                            source_modes[ch_key] = "compliance_fallback"
        except Exception as e:  # noqa: BLE001
            log.warning("三渠道去同质化 AI 改写回退至确定性模板: %s", e)

    channel_specs = [
        {
            "key": "moments",
            "title": "朋友圈 · 极简金句版",
            "badge": "45~85字 · 强辨识度",
            "tip": "不刷屏、不发长文，立住专业克制的个人IP人设",
            "text": final_map["moments"],
            "chars": len(final_map["moments"]),
            "source_mode": source_modes["moments"],
            "compliance": check_advisor_compliance(final_map["moments"]),
        },
        {
            "key": "group",
            "title": "微信群 · 结构速览版",
            "badge": "3秒扫完 · 高密度",
            "tip": "适合客户大群快速同步核心量价与观察锚，拒绝大段堆砌",
            "text": final_map["group"],
            "chars": len(final_map["group"]),
            "source_mode": source_modes["group"],
            "compliance": check_advisor_compliance(final_map["group"]),
        },
        {
            "key": "dm",
            "title": "1对1老客 · 破冰私聊版",
            "badge": "零群发感 · 促回复",
            "tip": "自然口语切入+开放式互动，显著提升高净值老客回复率",
            "text": final_map["dm"],
            "chars": len(final_map["dm"]),
            "source_mode": source_modes["dm"],
            "compliance": check_advisor_compliance(final_map["dm"]),
        },
    ]

    require_numeric_grounding(final_map, {"source_text": raw})
    out_payload = {
        "ok": True,
        "scene": scene_key,
        "scene_label": meta["label"],
        "date": dt,
        "model": model_used,
        "channels": channel_specs,
        "cached": False,
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
    }
    # 仅在极速模板模式或 AI 成功时写入缓存，避免 AI 失败降级结果污染缓存
    if (not use_ai) or ai_succeeded:
        _save_multi_channel_cache(fp, out_payload)
    return clean_json(out_payload)
