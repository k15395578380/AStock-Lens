"""盘中快报三岗独立采编、时间门禁与盘面一致性审核模块（上下文完全隔离）。

三岗独立架构（各自只接收当前岗位所需输入，绝不共享前序对话历史）：
1. 盘中归因精选编辑（_ai_curate_catalysts）：从严格时间门禁 `[上一交易日 15:00 ~ 当前时刻]` 内的一手电报中，
   筛选真正与今日大盘或领涨主线相关的催化线索；无匹配时诚实留空，严禁硬凑无关外盘消息。
2. 独立风控审核官（_ai_risk_inspector）：只查硬伤，不刻意挑刺。核验：① pub_time <= snapshot_time；
   ② 与领涨主线/A股大盘存在真实关联；③ 定调徽章与四大指数正负方向不矛盾；④ 文案完整无 `...` 截断或广告。
3. 独立定稿官（_ai_final_approver）：统一输出完整不截断的一句话催化（严格保留原始 source 与 pub_time 溯源），
   无有效催化时输出诚实兜底说明，并敲定最终定调徽章。
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import desc, select

from ..db import NewsItem, SessionLocal, get_setting, set_setting
from . import cache, llm
from .market_calendar import is_trade_date

_inflight_keys: set[str] = set()
_inflight_lock = threading.Lock()

log = logging.getLogger(__name__)

FORBIDDEN_INTRADAY_AD_PATTERNS = (
    r"【财联社早知道】",
    r"【风口研报",
    r"【盘中宝】",
    r"【九点特供】",
    r"【狙击龙虎榜】",
    r"【电报解读】",
    r"【财联社VIP",
    r"【公告全知道】",
    r"这家公司",
    r"年度策略会",
    r"策略会",
)


def _clean_prefix(text: str) -> str:
    txt = (text or "").strip()
    txt = re.sub(r"^【[^】]{2,80}】\s*", "", txt)
    txt = re.sub(
        r"^(?:财联社|证券时报|上证报|中证报|央视新闻|新华社)?\s*\d{0,2}月?\d{0,2}日?电[，,:：]?\s*",
        "",
        txt,
    )
    return txt.strip()


def _prev_trade_date(ref_date_str: str) -> str:
    dt = datetime.strptime(ref_date_str, "%Y-%m-%d")
    for offset in range(1, 15):
        cand = (dt - timedelta(days=offset)).strftime("%Y-%m-%d")
        if is_trade_date(cand):
            return cand
    return (dt - timedelta(days=1)).strftime("%Y-%m-%d")


def compute_intraday_window(curve_date: str, snapshot_time: str) -> tuple[str, str]:
    """计算盘中快报严格时间门禁：[上一交易日 15:00:00 ~ {curve_date} {snapshot_time}:59]。"""
    hhmm = (snapshot_time or "15:00").strip()[:5]
    if not re.match(r"^\d{2}:\d{2}$", hhmm):
        hhmm = "15:00"
    prev_td = _prev_trade_date(curve_date)
    return f"{prev_td} 15:00:00", f"{curve_date} {hhmm}:59"


def _in_window(pub_time: str, start_dt: str, end_dt: str) -> bool:
    pt = (pub_time or "").strip()
    if len(pt) < 16:
        return False
    if len(pt) == 16:
        pt += ":00"
    return start_dt <= pt <= end_dt


def _is_ad_noise(title: str, body: str) -> bool:
    txt = f"{title} {body}".strip()
    if not txt or len(txt) < 10:
        return True
    return any(re.search(pat, txt) for pat in FORBIDDEN_INTRADAY_AD_PATTERNS)


def _build_complete_sentence(raw_title: str, raw_body: str, max_len: int = 120) -> str:
    """生成完整、无 `...` 截断的简洁中文表述。"""
    title = _clean_prefix(raw_title)
    body = _clean_prefix(raw_body)
    src_txt = body if (not title or title.endswith("...") or len(body) > len(title) + 10) else title
    if not src_txt:
        src_txt = title or body

    sents = [s.strip() for s in re.split(r"[。\n]", src_txt) if s.strip()]
    if not sents:
        return src_txt.rstrip(".")

    out = sents[0]
    if len(out) < 32 and len(sents) > 1 and len(out) + len(sents[1]) + 1 <= max_len:
        out = f"{out}，{sents[1]}"
    if len(out) > max_len:
        parts = [p.strip() for p in re.split(r"[；，,]", out) if p.strip()]
        acc = ""
        for p in parts:
            cand = f"{acc}，{p}" if acc else p
            if len(cand) > max_len and acc:
                break
            acc = cand
        out = acc or out[:max_len]
    if not out.endswith(("。", "！", "？")):
        out += "。"
    return out


def build_rule_verdict_badge(
    indices_bar: list[dict[str, Any]],
    me: dict[str, Any],
    vp: dict[str, Any],
    ss: dict[str, Any],
) -> dict[str, str]:
    """结合四大指数真实正负方向 + 涨跌家数 + 量能，生成不自相矛盾的定调徽章。"""
    up_ratio = float(me.get("up_ratio_pct") or 50.0)
    vol_diff = vp.get("vol_diff_pct")
    scissors = float(ss.get("scissors_pct") or 0.0)

    idx_pcts = [float(x.get("pct")) for x in (indices_bar or [])[:4] if x.get("pct") is not None]
    neg_count = sum(1 for p in idx_pcts if p < 0)
    pos_count = sum(1 for p in idx_pcts if p > 0)

    vol_word = (
        "放量"
        if (vol_diff is not None and vol_diff >= 6)
        else "缩量"
        if (vol_diff is not None and vol_diff <= -6)
        else "平量"
    )

    if up_ratio >= 60:
        if len(idx_pcts) >= 3 and neg_count >= 3:
            return {"text": f"{vol_word}分化 · 指数微绿个股普涨", "bg": "#d97706"}
        style_word = "科技领跑" if scissors >= 0.5 else "权重普涨"
        return {"text": f"{vol_word}普涨 · {style_word}", "bg": "#dc2626"}

    if up_ratio <= 40:
        if len(idx_pcts) >= 3 and pos_count >= 3:
            return {"text": f"{vol_word}分化 · 权重护盘个股承压", "bg": "#d97706"}
        style_word = "红利护盘" if scissors <= -0.5 else "承压分化"
        return {"text": f"{vol_word}调整 · {style_word}", "bg": "#15803d"}

    style_word = "成长占优" if scissors >= 0.5 else "红利占优" if scissors <= -0.5 else "结构轮动"
    return {"text": f"{vol_word}震荡 · {style_word}", "bg": "#d97706"}


def _collect_intraday_candidates(
    curve_date: str,
    snapshot_time: str,
    up_sector_names: list[str],
    max_pool: int = 30,
) -> tuple[list[dict[str, Any]], int, tuple[str, str]]:
    """严格按 `[上一交易日 15:00:00 ~ {curve_date} {snapshot_time}:59]` 收集候选电报。"""
    start_dt, end_dt = compute_intraday_window(curve_date, snapshot_time)
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    max_id = 0

    try:
        with SessionLocal() as s:
            rows = (
                s.execute(
                    select(NewsItem)
                    .where(
                        NewsItem.pub_time >= start_dt,
                        NewsItem.pub_time <= end_dt,
                        NewsItem.level.in_(("P1", "P2")),
                    )
                    .order_by(desc(NewsItem.pub_time), desc(NewsItem.id))
                    .limit(120)
                )
                .scalars()
                .all()
            )
    except Exception as e:
        log.warning("查询盘中候选新闻失败: %s", e)
        rows = []

    kws = [str(nm)[:2] for nm in (up_sector_names or []) if len(str(nm)) >= 2]
    scored: list[tuple[int, str, int, dict[str, Any]]] = []

    for r in rows:
        max_id = max(max_id, int(r.id or 0))
        pt = str(r.pub_time or "").strip()
        if not _in_window(pt, start_dt, end_dt):
            continue

        raw_t = (r.title or "").strip()
        raw_b = (r.content or "").strip()
        if _is_ad_noise(raw_t, raw_b):
            continue

        clean_sent = _build_complete_sentence(raw_t, raw_b)
        key = clean_sent[:18]
        if not key or key in seen:
            continue
        seen.add(key)

        full_txt = f"{raw_t} {raw_b}"
        sector_hit = 1 if (kws and any(k in full_txt for k in kws)) else 0
        is_today = 1 if pt.startswith(curve_date) else 0
        is_p1 = 1 if (r.level or "") == "P1" else 0
        score = sector_hit * 100 + is_today * 30 + is_p1 * 20

        scored.append((
            score,
            pt,
            int(r.id),
            {
                "id": int(r.id),
                "pub_time": pt,
                "time": pt[5:16],
                "level": r.level or "P2",
                "sentiment": r.sentiment or "中性",
                "source": (r.source or "财联社电报").strip(),
                "title": clean_sent,
                "raw_body": _clean_prefix(raw_b or raw_t)[:260],
                "sector_hit": bool(sector_hit),
            },
        ))

    scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    candidates = [x[3] for x in scored[:max_pool]]
    return candidates, max_id, (start_dt, end_dt)


def _build_market_snapshot_context(
    curve_date: str,
    snapshot_time: str,
    indices_bar: list[dict[str, Any]],
    me: dict[str, Any],
    vp: dict[str, Any],
    up_sectors: list[dict[str, Any]],
    down_sectors: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "curve_date": curve_date,
        "snapshot_time": snapshot_time,
        "indices": [
            {"name": x.get("name"), "pct": x.get("pct")}
            for x in (indices_bar or [])[:4]
        ],
        "up_count": me.get("up_count"),
        "down_count": me.get("down_count"),
        "up_ratio_pct": me.get("up_ratio_pct"),
        "volume_label": vp.get("label"),
        "up_sectors": [x.get("name") for x in (up_sectors or [])[:3]],
        "down_sectors": [x.get("name") for x in (down_sectors or [])[:3]],
    }


# ==================== 岗位 1：盘中归因精选编辑（独立上下文） ====================
def _ai_curate_catalysts(
    candidates: list[dict[str, Any]],
    market_ctx: dict[str, Any],
    limit: int,
) -> list[dict[str, Any]] | None:
    if not llm.available():
        return None
    if not candidates:
        return []

    pack = [
        {
            "id": c["id"],
            "pub_time": c["pub_time"],
            "source": c["source"],
            "level": c["level"],
            "title": c["title"],
            "body": c["raw_body"],
        }
        for c in candidates[:25]
    ]

    sys_prompt = (
        "你是 A 股【盘中归因精选编辑】。请根据当前盘面（指数与领涨主线）以及严格在时间窗口内的候选电报，"
        f"挑选出最多 {limit} 条真正能解释今日 A 股盘面或领涨主线的核心催化线索。\n"
        "【硬性要求】：\n"
        "1. 因果必须真实：只选与今日领涨板块（如化学、软件、贵金属等）或 A 股整体宏观流动性直接相关的消息；\n"
        "2. 严禁硬凑：若候选列表里只有无关的海外琐碎快讯（例如某个小国电价、与当前领涨板块无关的海外个股异动），**必须直接输出空数组 `[]`**，绝不能硬塞；\n"
        "3. 表达完整：不要出现 `...` 截断，每条写一句完整客观事实。\n"
        "严格输出 JSON 数组，每项格式：{\"id\": 123, \"summary\": \"完整一句话事实（不带前缀和省略号）\", \"reason\": \"与哪个板块或大盘有关\"}"
    )

    try:
        raw_text, _ = llm.chat(
            messages=[
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"当前盘面快照：\n{json.dumps(market_ctx, ensure_ascii=False)}\n\n"
                        f"时间窗口内候选电报：\n```json\n{json.dumps(pack, ensure_ascii=False, indent=2)}\n```"
                    ),
                },
            ],
            scene="intraday_catalyst_editor",
            temperature=0.1,
        )
        cleaned = raw_text.strip()
        if "```" in cleaned:
            cleaned = (
                cleaned.split("```json")[-1].split("```")[0].strip()
                if "```json" in cleaned
                else cleaned.split("```")[1].strip()
            )
        parsed = json.loads(cleaned)
        if not isinstance(parsed, list):
            return None
    except Exception as e:
        log.warning("盘中精选编辑降级至规则匹配: %s", e)
        return None

    by_id = {c["id"]: c for c in candidates}
    out: list[dict[str, Any]] = []
    for it in parsed:
        if not isinstance(it, dict) or it.get("id") is None:
            continue
        base = by_id.get(int(it["id"]))
        if not base:
            continue
        out.append({
            **base,
            "title": str(it.get("summary") or base["title"]).strip(),
            "match_reason": str(it.get("reason") or "").strip(),
        })
    return out[:limit]


# ==================== 岗位 2：独立风控审核官（不刻意挑刺，独立上下文） ====================
def _ai_risk_inspector(
    items: list[dict[str, Any]],
    market_ctx: dict[str, Any],
    proposed_badge: dict[str, str],
    window: tuple[str, str],
) -> dict[str, Any] | None:
    if not llm.available():
        return None

    sys_prompt = (
        "你是独立的 A 股盘中快报【风控审核官】。你看不到前序编辑的对话，只对提交的催化列表与定调徽章做 4 项硬伤核验（不刻意挑刺）：\n"
        f"1. 时间门禁：每条新闻 `pub_time` 必须严格落在 `{window[0]} ~ {window[1]}` 内，超期一律否决；\n"
        "2. 关联度核验：催化是否确实与 A 股大盘或领涨板块有关？明显风马牛不相及的外盘琐事一律否决；\n"
        "3. 定调徽章一致性：核对 `proposed_badge` 与 `indices`（四大指数涨跌幅）及 `up_ratio_pct` 是否矛盾；"
        "例如指数多数收绿而个股普涨时，不能叫“权重普涨”，应建议改为“缩量分化 · 指数微绿个股普涨”；\n"
        "4. 文本完整性：检查是否存在 `...` 截断或付费推广词。\n"
        "严格输出 JSON 对象：\n"
        "{\"approved_ids\": [123], \"rejected\": [{\"id\": 456, \"reason\": \"...\"}], "
        "\"badge_ok\": true/false, \"fixed_badge_text\": \"若badge_ok为false则填修正文案\", \"fixed_badge_bg\": \"#d97706\"}"
    )

    review_pack = [
        {
            "id": it["id"],
            "pub_time": it["pub_time"],
            "source": it["source"],
            "title": it["title"],
            "match_reason": it.get("match_reason", ""),
        }
        for it in items
    ]

    try:
        raw_text, _ = llm.chat(
            messages=[
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"盘面快照：\n{json.dumps(market_ctx, ensure_ascii=False)}\n"
                        f"拟定调徽章：{json.dumps(proposed_badge, ensure_ascii=False)}\n"
                        f"待核验催化：\n```json\n{json.dumps(review_pack, ensure_ascii=False, indent=2)}\n```"
                    ),
                },
            ],
            scene="intraday_catalyst_risk_officer",
            temperature=0.0,
        )
        cleaned = raw_text.strip()
        if "```" in cleaned:
            cleaned = (
                cleaned.split("```json")[-1].split("```")[0].strip()
                if "```json" in cleaned
                else cleaned.split("```")[1].strip()
            )
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception as e:
        log.warning("盘中风控官降级至规则门禁: %s", e)
        return None


# ==================== 岗位 3：独立定稿官（独立上下文） ====================
def _ai_final_approver(
    approved_items: list[dict[str, Any]],
    market_ctx: dict[str, Any],
    checked_badge: dict[str, str],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    if not llm.available():
        return approved_items, checked_badge
    if not approved_items:
        return [], checked_badge

    pack = [
        {
            "id": it["id"],
            "pub_time": it["pub_time"],
            "source": it["source"],
            "title": it["title"],
        }
        for it in approved_items
    ]

    sys_prompt = (
        "你是独立的【盘中快报定稿官】。你看不到前两岗内部讨论，只负责把已通过风控的催化润色为通顺、客观、完整不截断的一句话短讯。\n"
        "【硬性要求】：\n"
        "1. 严禁修改或丢失任何一条的 `id`、`pub_time`、`source`；\n"
        "2. 严禁编造数据或出现 `...` 截断，每条控制在一句话（22~68字）且以句号结尾；\n"
        "3. 可微调 `badge_text` 使其与盘面完全自洽（不超过14字）。\n"
        "严格输出 JSON 对象：{\"catalysts\": [{\"id\": 123, \"title\": \"完整一句话。\"}], \"badge_text\": \"...\"}"
    )

    try:
        raw_text, _ = llm.chat(
            messages=[
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"盘面摘要：{json.dumps(market_ctx, ensure_ascii=False)}\n"
                        f"风控核准徽章：{json.dumps(checked_badge, ensure_ascii=False)}\n"
                        f"已放行催化：\n```json\n{json.dumps(pack, ensure_ascii=False, indent=2)}\n```"
                    ),
                },
            ],
            scene="intraday_catalyst_final_approver",
            temperature=0.1,
        )
        cleaned = raw_text.strip()
        if "```" in cleaned:
            cleaned = (
                cleaned.split("```json")[-1].split("```")[0].strip()
                if "```json" in cleaned
                else cleaned.split("```")[1].strip()
            )
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            return approved_items, checked_badge
    except Exception as e:
        log.warning("盘中定稿官降级至风控原稿: %s", e)
        return approved_items, checked_badge

    by_id = {int(it["id"]): it for it in approved_items}
    final_cats: list[dict[str, Any]] = []
    for c in (parsed.get("catalysts") or []):
        if not isinstance(c, dict) or c.get("id") is None:
            continue
        orig = by_id.get(int(c["id"]))
        if not orig:
            continue
        txt = str(c.get("title") or orig["title"]).strip()
        if txt.endswith("..."):
            txt = orig["title"]
        final_cats.append({
            **orig,
            "title": txt,
            # 强制保留原始时间与来源
            "pub_time": orig["pub_time"],
            "time": orig["time"],
            "source": orig["source"],
        })

    final_badge = dict(checked_badge)
    if str(parsed.get("badge_text") or "").strip():
        final_badge["text"] = str(parsed["badge_text"]).strip()[:18]
    return (final_cats or approved_items), final_badge


def _execute_curate_pipeline(
    curve_date: str,
    snapshot_time: str,
    candidates: list[dict[str, Any]],
    window: tuple[str, str],
    rule_badge: dict[str, str],
    indices_bar: list[dict[str, Any]],
    me: dict[str, Any],
    vp: dict[str, Any],
    up_sectors: list[dict[str, Any]],
    down_sectors: list[dict[str, Any]],
    limit: int,
    cache_key: str,
) -> dict[str, Any]:
    market_ctx = _build_market_snapshot_context(curve_date, snapshot_time, indices_bar, me, vp, up_sectors, down_sectors)

    # 岗位 1：精选编辑（纯上下文语义理解，不退回关键词）
    curated = _ai_curate_catalysts(candidates, market_ctx, limit=limit)
    if curated is None:
        curated = []

    # 规则硬门禁兜底：二次校验 pub_time <= end_dt 且无省略号
    rule_checked: list[dict[str, Any]] = []
    for it in curated:
        if not _in_window(it.get("pub_time", ""), window[0], window[1]):
            continue
        if _is_ad_noise(it.get("title", ""), it.get("raw_body", "")):
            continue
        rule_checked.append(it)

    # 岗位 2：独立风控审核官
    inspector_res = _ai_risk_inspector(rule_checked, market_ctx, rule_badge, window)
    checked_badge = dict(rule_badge)
    approved_items = list(rule_checked)
    if inspector_res:
        if inspector_res.get("badge_ok") is False and str(inspector_res.get("fixed_badge_text") or "").strip():
            checked_badge["text"] = str(inspector_res["fixed_badge_text"]).strip()[:18]
            if str(inspector_res.get("fixed_badge_bg") or "").startswith("#"):
                checked_badge["bg"] = str(inspector_res["fixed_badge_bg"]).strip()
        approved_ids = inspector_res.get("approved_ids")
        if isinstance(approved_ids, list):
            id_set = {int(x) for x in approved_ids if x is not None}
            approved_items = [x for x in rule_checked if int(x["id"]) in id_set]

    # 岗位 3：独立定稿官
    final_catalysts, final_badge = _ai_final_approver(approved_items[:limit], market_ctx, checked_badge)

    fallback_note = (
        f"截至 {snapshot_time}，领涨主线暂未见单一公开重磅消息突发，盘面以场内资金结构轮动为主。"
        if not final_catalysts
        else ""
    )

    res = {
        "window": f"{window[0]} ~ {window[1]}",
        "verdict_badge": final_badge,
        "catalysts": [
            {
                "id": c["id"],
                "time": c["time"],
                "pub_time": c["pub_time"],
                "level": c["level"],
                "sentiment": c["sentiment"],
                "source": c["source"],
                "title": c["title"],
            }
            for c in final_catalysts[:limit]
        ],
        "fallback_note": fallback_note,
        "ai_pending": False,
    }
    cache.set(cache_key, res, ttl=900)
    set_setting(f"intraday_flash_last:{curve_date}", res)
    return res


def curate_intraday_flash_brief(
    curve_date: str,
    snapshot_time: str,
    indices_bar: list[dict[str, Any]],
    me: dict[str, Any],
    vp: dict[str, Any],
    ss: dict[str, Any],
    up_sectors: list[dict[str, Any]],
    down_sectors: list[dict[str, Any]],
    limit: int = 2,
    force: bool = False,
    allow_sync_ai: bool = True,
) -> dict[str, Any]:
    """对外统一入口：优先命中缓存；非强制模式下后台异步跑三岗上下文 AI，绝不阻塞首屏且绝不退回关键词匹配。"""
    up_names = [str(x.get("name") or "") for x in (up_sectors or [])[:3] if x.get("name")]
    candidates, max_id, window = _collect_intraday_candidates(curve_date, snapshot_time, up_names, max_pool=30)
    rule_badge = build_rule_verdict_badge(indices_bar, me, vp, ss)

    hh, mm = (snapshot_time or "15:00").split(":")[:2]
    bucket_15m = f"{hh}{int(mm) // 15 * 15:02d}"
    sec_key = "_".join(up_names)
    cache_key = f"intraday:curated_flash:v1:{curve_date}:{bucket_15m}:{max_id}:{sec_key}:{rule_badge['text']}"
    if not force:
        cached_res = cache.get(cache_key)
        if isinstance(cached_res, dict) and "catalysts" in cached_res and "verdict_badge" in cached_res:
            return cached_res

    if allow_sync_ai or not llm.available():
        return _execute_curate_pipeline(
            curve_date, snapshot_time, candidates, window, rule_badge,
            indices_bar, me, vp, up_sectors, down_sectors, limit, cache_key,
        )

    with _inflight_lock:
        should_spawn = cache_key not in _inflight_keys
        if should_spawn:
            _inflight_keys.add(cache_key)

    if should_spawn:
        def _bg() -> None:
            try:
                _execute_curate_pipeline(
                    curve_date, snapshot_time, candidates, window, rule_badge,
                    indices_bar, me, vp, up_sectors, down_sectors, limit, cache_key,
                )
            except Exception as e:
                log.debug("盘中三岗 AI 后台采编异常: %s", e)
            finally:
                with _inflight_lock:
                    _inflight_keys.discard(cache_key)

        threading.Thread(target=_bg, daemon=True).start()

    last_valid = get_setting(f"intraday_flash_last:{curve_date}")
    if isinstance(last_valid, dict) and "catalysts" in last_valid:
        return {**last_valid, "verdict_badge": rule_badge, "ai_pending": True}

    return {
        "window": f"{window[0]} ~ {window[1]}",
        "verdict_badge": rule_badge,
        "catalysts": [],
        "fallback_note": f"截至 {snapshot_time}，AI 正在结合最新电报上下文做因果归因，请稍候...",
        "ai_pending": True,
    }
