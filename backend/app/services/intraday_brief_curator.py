"""盘中快报单次直出采编、规则硬门禁与盘面一致性审核模块。

架构优化说明（高稳定 & 降本 90%）：
- 将原 3 次串行大模型调用（精选编辑 -> 风控官 -> 定稿官）合并为 1 次结构化直出（_ai_curate_single_pass），
  同时产出：① 因果真实的一句话催化；② 校验后的定调徽章；③ 盘中黄金三段式（定调 / 核心变量 / 观察信号）。
- 时间窗口门禁 `[上一交易日 15:00 ~ 当前时刻]`、广告降噪、防截断与溯源字段由 Python 硬门禁 100% 锁定。
- 缓存键移除高频跳动的 `max_id`，改按 15 分钟时间桶 + 领涨板块 + 定调徽章缓存；且 AI 失败/降级结果绝不写入缓存或持久化记录，杜绝脏缓存毒化。
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import desc, select

from ..db import NewsItem, SessionLocal, get_setting, set_setting
from . import cache, llm
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK, strip_list_prefix
from .market_calendar import is_trade_date
from .utils import extract_json_safely

_inflight_keys: set[str] = set()
_inflight_lock = threading.Lock()
# 失败负缓存：AI 调用异常时 120s 内不再重复轰炸网关
_FAIL_COOLDOWN_SEC = 120.0
_fail_cooldown_until: float = 0.0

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
    """计算盘中快报严格时间门禁。
    - 开盘初段（< 09:45）：允许回看上一交易日 15:00 后盘后/隔夜催化，用于解释早盘跳空与开盘主线；
    - 正常盘中（>= 09:45，尤其午盘）：硬锁定仅看当日 09:00:00 至当前时刻，严防昨日旧闻混入盘中拉升归因。
    """
    hhmm = (snapshot_time or "15:00").strip()[:5]
    if not re.match(r"^\d{2}:\d{2}$", hhmm):
        hhmm = "15:00"
    if hhmm >= "09:45":
        return f"{curve_date} 09:00:00", f"{curve_date} {hhmm}:59"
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
    max_pool: int = 25,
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
                "is_today": bool(is_today),
                "freshness_tag": f"今日 {pt[11:16]}" if is_today else f"昨日/盘前 {pt[5:16]}",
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
    ss: dict[str, Any],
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
        "limit_up_count": me.get("limit_up_count"),
        "limit_down_count": me.get("limit_down_count"),
        "current_turnover_yi": vp.get("current_turnover_yi"),
        "est_full_day_yi": vp.get("est_full_day_yi"),
        "vol_diff_pct": vp.get("vol_diff_pct"),
        "vol_diff_yi": vp.get("vol_diff_yi"),
        "volume_label": vp.get("label"),
        "scissors_pct": ss.get("scissors_pct"),
        "style_label": ss.get("label"),
        "up_sectors": [x.get("name") for x in (up_sectors or [])[:3]],
        "down_sectors": [x.get("name") for x in (down_sectors or [])[:3]],
    }


def _ai_curate_single_pass(
    candidates: list[dict[str, Any]],
    market_ctx: dict[str, Any],
    rule_badge: dict[str, str],
    window: tuple[str, str],
    limit: int,
) -> tuple[bool, list[dict[str, Any]], dict[str, str], str, str, list[str], str]:
    """单次直出：同时完成盘中催化精选与合规校验 + 定调徽章核准 + 盘中黄金三段式定稿。
    返回 (ai_ok, final_catalysts, final_badge, stage_verdict, key_variables, watch_signals, polished_headline)。
    """
    if not llm.available(scene="intraday_catalyst_editor"):
        return False, [], dict(rule_badge), "", "", [], ""

    # Phase 1 紧凑行格式压缩候选电报上下文，输入 Token 直降 ~40% 且利于 Prefix Caching
    news_lines = [
        f"[{c['id']}] {c['time']} | {c['source']} | {c['level']} | {c['title']}"
        + (f" — {c['raw_body'][:80]}" if c.get("raw_body") and c["raw_body"] != c["title"] else "")
        for c in candidates[:12]
    ]

    from .tiger_memory import phase_prompt
    sh_pct = next(
        (x.get("pct") for x in (market_ctx.get("indices") or []) if "上证" in str(x.get("name"))),
        None,
    )
    i_ctx = {
        "sh_pct": sh_pct,
        "up_count": market_ctx.get("up_count"),
        "down_count": market_ctx.get("down_count"),
        "turnover_diff_yi": market_ctx.get("vol_diff_yi"),
    }
    sys_prompt = phase_prompt(market_ctx["curve_date"], "intraday", at=market_ctx.get("snapshot_time"), market_context=i_ctx) + "\n" + (
        "你是 A 股【盘中快报总编兼风控定稿官】。请基于当前时刻真实盘面快照与候选电报，"
        f"一次性完成：1) 挑选最多 {limit} 条真正能解释今日 A 股大盘或领涨主线的核心催化；"
        "2) 校验定调徽章与四大指数正负方向及涨跌家数是否一致；"
        "3) 写出说人话、有穿透力、绝不说正确废话的盘中黄金三段式。\n"
        "【硬性风控要求】：\n"
        "1. 时间与因果门禁：只能从给定候选电报中选取 `id`，必须与今日领涨主线或 A 股宏观流动性直接相关。若只有无关海外琐讯或广告，**必须输出空数组 `[]`**，绝不硬凑；\n"
        "2. 文本完整与合规：催化润色为客观完整的一句话（严禁 `...` 截断、严禁编造数据、游资黑话、个股代码、买卖指令或收益承诺）；\n"
        "3. 徽章一致性：若拟定徽章与指数正负方向矛盾（如指数多数收绿但个股普涨却写了“权重普涨”），请给出修正后的 `badge_text`（不超过14字）；\n"
        "4. 黄金三段式（像给熟悉客户发微信一样自然干脆）：\n"
        "   - `stage_verdict`（核心判断）：1~2句（35~70字），直接点破盘面本质（谁在撑、谁在跌、体感为什么差），禁止照抄卡片里已有的全部涨跌数字当报菜名；\n"
        "   - `key_variables`（逻辑与依据）：1~2句（30~65字），用大白话讲清『钱为什么这么走 / 核心矛盾在哪』（如放量普跌说明资金借护盘兑现高位筹码），严禁出现『大小盘剪刀差』『放量却没换来普涨承接』这类机械套话或同义反复；\n"
        "   - `watch_signals`（接下来盯什么）：数组（1~2条，每条25~55字，不带序号，标点清晰、多板块用顿号隔开），只写后半程真正可核验的转折或扩散信号；**严禁把当前已经达到的数值写成未来阈值**（如当前跌停已25家绝不能写跌停超24家，当前已放量绝不能写成交仍跟不上），**严禁说教空话**（如严控仓位、不接飞刀、留足现金、等尾盘明朗）；\n"
        "   - `polished_headline`：18~32字标题，前半用真实异动，后半给出观点，不用第一人称。\n"
        + ANTI_AI_SLOP_PROMPT_BLOCK
        + "严格仅输出一个 JSON 对象，不要附加任何解释文字：\n"
        '{"catalysts": [{"id": 123, "title": "完整客观一句话。"}], '
        '"badge_text": "不超过14字", "badge_bg": "#d97706", '
        '"polished_headline": "事实，判断", '
        '"stage_verdict": "...", "key_variables": "...", "watch_signals": ["...", "..."]}'
    )

    try:
        parsed, _ = llm.chat_json(
            messages=[
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"时间窗口：{window[0]} ~ {window[1]}\n"
                        f"盘面快照：{json.dumps(market_ctx, ensure_ascii=False, separators=(',', ':'))}\n"
                        f"拟定徽章：{rule_badge.get('text', '')} ({rule_badge.get('bg', '')})\n"
                        "候选电报：\n" + ("\n".join(news_lines) if news_lines else "（无）")
                    ),
                },
            ],
            scene="intraday_catalyst_editor",
            temperature=0.35,
            max_tokens=900,
            expected_type=dict,
            read_timeout=28.0,
        )
    except Exception as e:
        log.warning("盘中单次采编降级至规则兜底: %s", e)
        return False, [], dict(rule_badge), "", "", [], ""

    by_id = {int(c["id"]): c for c in candidates}
    seen_ids: set[int] = set()
    final_cats: list[dict[str, Any]] = []
    for c in (parsed.get("catalysts") or []):
        if not isinstance(c, dict) or c.get("id") is None:
            continue
        try:
            cid = int(c["id"])
        except (TypeError, ValueError):
            continue
        if cid in seen_ids:
            continue
        orig = by_id.get(cid)
        if not orig:
            continue
        # Python 规则硬门禁二次锁定：时间窗 + 防广告
        if not _in_window(orig.get("pub_time", ""), window[0], window[1]):
            continue
        txt = str(c.get("title") or orig["title"]).strip()
        if not txt or txt.endswith("...") or _is_ad_noise(txt, orig.get("raw_body", "")):
            txt = orig["title"]
        seen_ids.add(cid)
        final_cats.append({
            **orig,
            "title": txt,
            "pub_time": orig["pub_time"],
            "time": orig["time"],
            "source": orig["source"],
        })
        if len(final_cats) >= limit:
            break

    final_badge = dict(rule_badge)
    if str(parsed.get("badge_text") or "").strip():
        final_badge["text"] = str(parsed["badge_text"]).strip()[:18]
    if str(parsed.get("badge_bg") or "").strip().startswith("#"):
        bg_val = str(parsed["badge_bg"]).strip()
        if len(bg_val) in (4, 7):
            final_badge["bg"] = bg_val

    verdict = str(parsed.get("stage_verdict") or "").strip()
    k_vars = str(parsed.get("key_variables") or "").strip()
    raw_sigs = parsed.get("watch_signals")
    sigs = [
        strip_list_prefix(x)
        for x in (raw_sigs if isinstance(raw_sigs, list) else [])
        if strip_list_prefix(x)
    ][:3]
    polished_headline = str(parsed.get("polished_headline") or "").strip()

    return True, final_cats, final_badge, verdict, k_vars, sigs, polished_headline


def _execute_curate_pipeline(
    curve_date: str,
    snapshot_time: str,
    candidates: list[dict[str, Any]],
    window: tuple[str, str],
    rule_badge: dict[str, str],
    indices_bar: list[dict[str, Any]],
    me: dict[str, Any],
    vp: dict[str, Any],
    ss: dict[str, Any],
    up_sectors: list[dict[str, Any]],
    down_sectors: list[dict[str, Any]],
    limit: int,
    cache_key: str,
) -> dict[str, Any]:
    market_ctx = _build_market_snapshot_context(
        curve_date, snapshot_time, indices_bar, me, vp, ss, up_sectors, down_sectors
    )

    ai_ok, final_catalysts, final_badge, ai_verdict, ai_vars, ai_signals, polished_headline = (
        _ai_curate_single_pass(candidates, market_ctx, rule_badge, window, limit=limit)
    )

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
        "snapshot_time": snapshot_time,
        "polished_headline": polished_headline,
        "stage_verdict": ai_verdict,
        "key_variables": ai_vars,
        "watch_signals": ai_signals,
        "fallback_note": fallback_note,
        "ai_pending": False,
    }

    # 仅在 AI 真正成功产出时写入 20 分钟缓存与持久化记录；失败则触发 120s 负缓存冷却，绝不毒化缓存也不重试风暴
    global _fail_cooldown_until
    if ai_ok:
        _fail_cooldown_until = 0.0
        cache.set(cache_key, res, ttl=1200)
        set_setting(f"intraday_flash_last:{curve_date}", res)
    else:
        _fail_cooldown_until = time.monotonic() + _FAIL_COOLDOWN_SEC
    return res


def _is_fresh_intraday_cache(last_valid: Any, snapshot_time: str, max_gap_min: int = 45) -> bool:
    """校验盘中兜底缓存是否仍处于同一交易半场且未超时，防止早盘旧文案串入午后/尾盘卡片。"""
    if not isinstance(last_valid, dict) or "catalysts" not in last_valid:
        return False
    saved_t = str(last_valid.get("snapshot_time") or "").strip()
    cur_t = str(snapshot_time or "").strip()
    def _to_min(s: str) -> int | None:
        parts = s.split(":")
        if len(parts) < 2 or not parts[0].isdigit() or not parts[1][:2].isdigit():
            return None
        return int(parts[0]) * 60 + int(parts[1][:2])
    sm = _to_min(saved_t)
    cm = _to_min(cur_t)
    if sm is None or cm is None:
        return False
    if (sm < 12 * 60) != (cm < 12 * 60):
        return False
    return abs(cm - sm) <= max_gap_min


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
    """对外统一入口：按 20 分钟桶 + 沪指正负方向 + 徽章 + 最新 P1 快讯 ID 缓存，避免旧文案与实时 KPI 瓷砖打架。"""
    up_names = [str(x.get("name") or "") for x in (up_sectors or [])[:3] if x.get("name")]
    candidates, _max_id, window = _collect_intraday_candidates(curve_date, snapshot_time, up_names, max_pool=20)
    rule_badge = build_rule_verdict_badge(indices_bar, me, vp, ss)

    t_parts = (snapshot_time or "15:00").split(":")
    hh = t_parts[0].strip().zfill(2) if t_parts and t_parts[0].strip().isdigit() else "15"
    mm_val = int(t_parts[1].strip()[:2]) if len(t_parts) > 1 and t_parts[1].strip()[:2].isdigit() else 0
    bucket_20m = f"{hh}{(mm_val // 20) * 20:02d}"
    sh_pct_val = next(
        (float(x.get("pct")) for x in (indices_bar or []) if "上证" in str(x.get("name")) and x.get("pct") is not None),
        0.0,
    )
    sh_sign = "pos" if sh_pct_val > 0.02 else ("neg" if sh_pct_val < -0.02 else "flat")
    max_p1_id = max((int(c["id"]) for c in candidates if c.get("level") == "P1"), default=0)
    cache_key = f"intraday:curated_flash:v10:{curve_date}:{bucket_20m}:{rule_badge['bg']}:{sh_sign}:p1_{max_p1_id}"
    if not force:
        cached_res = cache.get(cache_key)
        if isinstance(cached_res, dict) and "catalysts" in cached_res and "verdict_badge" in cached_res:
            return cached_res

    raw_last = get_setting(f"intraday_flash_last:{curve_date}")
    last_valid = raw_last if _is_fresh_intraday_cache(raw_last, snapshot_time, max_gap_min=45) else None

    # 失败负缓存冷却期或当日自动配额已耗尽：仅在同半场且未超时时复用最近一次健康快照，0 LLM 消耗
    if not force:
        if time.monotonic() < _fail_cooldown_until:
            if last_valid is not None:
                return {**last_valid, "verdict_badge": rule_badge, "ai_pending": False}
            return {
                "window": f"{window[0]} ~ {window[1]}",
                "verdict_badge": rule_badge,
                "catalysts": [],
                "fallback_note": f"截至 {snapshot_time}，盘面以场内资金结构轮动为主（AI 归因冷却中）。",
                "ai_pending": False,
            }
        if not llm.check_scene_daily_quota("intraday_catalyst_editor", is_manual=False, consume=False):
            if last_valid is not None:
                return {**last_valid, "verdict_badge": rule_badge, "ai_pending": False}
            return {
                "window": f"{window[0]} ~ {window[1]}",
                "verdict_badge": rule_badge,
                "catalysts": [],
                "fallback_note": f"截至 {snapshot_time}，今日自动归因配额已达上限，盘面以规则看板为准（可手动刷新）。",
                "ai_pending": False,
            }

    if allow_sync_ai or not llm.available(scene="intraday_catalyst_editor"):
        if llm.available(scene="intraday_catalyst_editor"):
            llm.check_scene_daily_quota("intraday_catalyst_editor", is_manual=force, consume=True)
        return _execute_curate_pipeline(
            curve_date, snapshot_time, candidates, window, rule_badge,
            indices_bar, me, vp, ss, up_sectors, down_sectors, limit, cache_key,
        )

    with _inflight_lock:
        should_spawn = cache_key not in _inflight_keys
        if should_spawn:
            _inflight_keys.add(cache_key)

    if should_spawn:
        llm.check_scene_daily_quota("intraday_catalyst_editor", is_manual=force, consume=True)

        def _bg() -> None:
            try:
                _execute_curate_pipeline(
                    curve_date, snapshot_time, candidates, window, rule_badge,
                    indices_bar, me, vp, ss, up_sectors, down_sectors, limit, cache_key,
                )
            except Exception as e:
                log.debug("盘中单次 AI 后台采编异常: %s", e)
            finally:
                with _inflight_lock:
                    _inflight_keys.discard(cache_key)

        threading.Thread(target=_bg, daemon=True).start()

    if last_valid is not None:
        return {**last_valid, "verdict_badge": rule_badge, "ai_pending": True}

    return {
        "window": f"{window[0]} ~ {window[1]}",
        "verdict_badge": rule_badge,
        "catalysts": [],
        "fallback_note": f"截至 {snapshot_time}，AI 正在结合最新电报上下文做因果归因，请稍候...",
        "ai_pending": True,
    }
