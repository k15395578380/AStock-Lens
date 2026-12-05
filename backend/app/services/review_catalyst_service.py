"""盘后大盘催化与因果归因服务（上下文驱动，禁止硬编码关键词白名单锁死）。

核心流程：
1. 读取当日完整交易时段（08:30 ~ 15:05）的全部快讯（不做 180 条倒序截断，避免丢掉上午盘突发事件）；
2. 仅做基础数据清洗：标题去重、剔除纯行情结果播报（如「收评」「三大指数收跌」）、剔除常规个股公告；
3. 按时间分段均衡采样后，将「今日指数/领涨领跌主线 + 全天去重快讯上下文」交给 LLM 理解真实因果传导，
   输出 0~4 条真正解释今日市场涨跌的核心驱动事件；
4. 所有输出严格回溯到原始 DB NewsItem 记录，确保来源、时间、原文 100% 可核实。
"""
from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any

from sqlalchemy import asc, select

from ..db import NewsItem, SessionLocal, get_setting, set_setting
from . import cache, llm

_review_cat_inflight: set[str] = set()
_review_cat_lock = threading.Lock()

log = logging.getLogger(__name__)

# 仅剔除“结果播报类行情快讯”与“纯上市公司例行公告”，绝不锁死任何行业/宏观/海外主题关键词
RESULT_BROADCAST_PATTERNS = (
    "收评",
    "午评",
    "早评",
    "三大指数收",
    "三大指数集体",
    "三大指数均",
    "沪指跌",
    "沪指涨",
    "创业板指跌",
    "创业板指涨",
    "创业板指冲高回落",
    "全市场下跌个股",
    "全市场上涨个股",
    "两市成交额",
    "沪深两市成交额",
    "板块逆市上涨",
    "板块领涨",
    "板块领跌",
    "午间收盘",
    "早盘收盘",
    "A股收盘",
    "今日新闻精选",
    "早间新闻精选",
)

CORP_ANNOUNCEMENT_PATTERNS = (
    "利润分配",
    "派现",
    "拟派发",
    "未开展",
    "异动公告",
    "股票交易异常波动",
    "问询函",
    "回复函",
    "拟减持",
    "拟增持",
    "拟回购",
    "股份质押",
    "辞职",
    "聘任",
    "业绩预告",
    "半年度报告",
    "年度报告",
)


def _clean_text(s: Any) -> str:
    txt = str(s or "").strip()
    return re.sub(r"^【[^】]{4,80}】\s*", "", txt).strip()


def _is_noise_item(title: str, content: str) -> bool:
    full = f"{title} {content}"
    if not title or len(title) < 6:
        return True
    if any(p in title for p in RESULT_BROADCAST_PATTERNS):
        return True
    if any(p in full for p in CORP_ANNOUNCEMENT_PATTERNS):
        return True
    # 个股具体代码公告通常不是大盘级催化
    if re.search(r"\b(?:60|00|30|68)\d{4}(?:\.(?:SH|SZ))?\b", full):
        return True
    return False


def _bigrams(txt: str) -> set[str]:
    clean = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", txt)
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i: i + 2] for i in range(len(clean) - 1)}


def _is_duplicate_event(title: str, existing_bigrams: list[set[str]], threshold: float = 0.55) -> bool:
    bg = _bigrams(title)
    if not bg:
        return False
    for prev_bg in existing_bigrams:
        if not prev_bg:
            continue
        inter = len(bg & prev_bg)
        union = len(bg | prev_bg)
        if union > 0 and (inter / union) >= threshold:
            return True
    existing_bigrams.append(bg)
    return False


def _load_clean_session_news(date_str: str) -> list[dict[str, Any]]:
    """拉取当日 08:30 ~ 15:05 全时段快讯并做跨源相似度去重清洗，按小时均衡保留上下文。"""
    start_ts = f"{date_str} 08:30:00"
    end_ts = f"{date_str} 15:05:59"
    with SessionLocal() as s:
        rows = s.execute(
            select(NewsItem)
            .where(NewsItem.kind == "telegraph", NewsItem.pub_time >= start_ts, NewsItem.pub_time <= end_ts)
            .order_by(asc(NewsItem.pub_time), asc(NewsItem.id))
        ).scalars().all()

    seen_fp: set[str] = set()
    seen_bgs: list[set[str]] = []
    cleaned: list[dict[str, Any]] = []
    for r in rows:
        t = _clean_text(r.title)
        c = _clean_text(r.content)
        if _is_noise_item(t, c):
            continue
        fp = re.sub(r"\W+", "", t)[:18]
        if not fp or fp in seen_fp:
            continue
        if _is_duplicate_event(t, seen_bgs, threshold=0.55):
            continue
        seen_fp.add(fp)
        cleaned.append({
            "id": r.id,
            "pub_time": (r.pub_time or "")[:16],
            "hour": (r.pub_time or "")[11:13],
            "source": r.source or "财联社电报",
            "level": r.level or "P2",
            "sentiment": r.sentiment or "中性",
            "title": t[:90],
            "detail": c[:180] if c and c != t else "",
        })
    return cleaned


def _sample_balanced_by_hour(items: list[dict[str, Any]], max_total: int = 110) -> list[dict[str, Any]]:
    """若全天去重快讯超过 max_total，按小时均衡采样（优先保留 P1），确保上午突发绝不被下午淹没。"""
    if len(items) <= max_total:
        return items
    by_hr: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        by_hr.setdefault(it["hour"] or "09", []).append(it)

    hours = sorted(by_hr.keys())
    quota = max(8, max_total // max(1, len(hours)))
    picked: list[dict[str, Any]] = []
    for hr in hours:
        bucket = by_hr[hr]
        p1 = [x for x in bucket if x["level"] == "P1"]
        others = [x for x in bucket if x["level"] != "P1"]
        # P1 优先 + 其余按时间均匀取样
        chosen = p1[:quota]
        rem = quota - len(chosen)
        if rem > 0 and others:
            step = max(1, len(others) // rem)
            chosen.extend(others[::step][:rem])
        picked.extend(chosen)
    picked.sort(key=lambda x: (x["pub_time"], x["id"]))
    return picked[:max_total]


def _extract_json_block(text: str) -> Any:
    raw = (text or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
    if m:
        raw = m.group(1).strip()
    try:
        return json.loads(raw)
    except Exception:
        m2 = re.search(r"(\[[\s\S]*\]|\{[\s\S]*\})", raw)
        if m2:
            try:
                return json.loads(m2.group(1))
            except Exception:
                return None
    return None


def extract_market_catalysts(
    date_str: str,
    indices: list[dict[str, Any]],
    ind_top: list[dict[str, Any]],
    ind_bottom: list[dict[str, Any]],
    force: bool = False,
) -> tuple[list[dict[str, Any]], str]:
    cats, note, _ = extract_market_catalysts_async(
        date_str=date_str,
        indices=indices,
        ind_top=ind_top,
        ind_bottom=ind_bottom,
        force=force,
        allow_sync_ai=True,
    )
    return cats, note


def extract_market_catalysts_async(
    date_str: str,
    indices: list[dict[str, Any]],
    ind_top: list[dict[str, Any]],
    ind_bottom: list[dict[str, Any]],
    force: bool = False,
    allow_sync_ai: bool = False,
) -> tuple[list[dict[str, Any]], str, bool]:
    """用上下文理解提取当日真正解释盘面涨跌的 0~4 条核心驱动事件（支持非阻塞后台异步）。"""
    cache_key = f"review:ai_catalysts:{date_str}"
    if force:
        cache.invalidate(cache_key)
    else:
        cached_res = cache.get(cache_key)
        if isinstance(cached_res, dict) and "catalysts" in cached_res:
            return cached_res.get("catalysts") or [], str(cached_res.get("note") or ""), False

    def _run() -> dict[str, Any]:
        all_clean = _load_clean_session_news(date_str)
        if not all_clean:
            return {
                "catalysts": [],
                "note": "当日交易时段（08:30-15:05）暂无可核实的公开快讯记录，盘面波动以资金轮动与技术结构为主。",
            }

        sampled = _sample_balanced_by_hour(all_clean, max_total=110)
        by_id = {x["id"]: x for x in sampled}

        idx_summary = "；".join(
            f"{x.get('name')} {x.get('pct', 0):+.2f}%"
            for x in (indices or [])[:6]
            if x.get("pct") is not None
        )
        top_str = "、".join(f"{x.get('name')}({x.get('pct', 0):+.2f}%)" for x in (ind_top or [])[:5])
        bot_str = "、".join(f"{x.get('name')}({x.get('pct', 0):+.2f}%)" for x in (ind_bottom or [])[:5])

        news_lines = [
            f"[{x['id']}] {x['pub_time'][11:16]} ({x['source']}) {x['title']}"
            for x in sampled
        ]

        system_prompt = (
            "你是一位资深 A 股盘面归因研究员。你的任务是从当日全时段（08:30-15:05）公开快讯中，"
            "找出真正能够解释今日 A 股大盘或领涨/领跌主线走势的【真实驱动原因】（因果归因，不是事后行情播报）。\n"
            "严格规则：\n"
            "1. 必须具备清晰的因果传导逻辑（含跨市场传导，如海外科技巨头业绩/美股期货大跌→A股科技成长承压；重要宏观政策/数据→大盘或对应板块异动）；\n"
            "2. 严禁选择行情播报/收评，严禁在大跌日强行塞入不相关的偏利好边角新闻；\n"
            "3. 同一事件若有多条快讯，只选最关键或最先触发的那 1 条（最多选 4 条）；若全天确实无公开消息能合理解释今日涨跌，请返回空数组 [] 并给出客观说明；\n"
            "4. 只允许返回严格 JSON 对象，格式为：\n"
            '{"items":[{"id":123,"tag":"海外冲击|宏观政策|板块催化|流动性","sector":"受影响板块或大盘","reason_hint":"一句话讲清事件如何传导影响今日盘面"}],'
            '"fallback_note":"若items为空，用一句话客观说明今日主要受资金轮动/技术结构驱动"}'
        )
        user_prompt = (
            f"日期：{date_str}\n"
            f"今日指数收盘：{idx_summary or '暂无'}\n"
            f"领涨前五行业：{top_str or '暂无'}\n"
            f"领跌前五行业：{bot_str or '暂无'}\n\n"
            f"以下是当日 08:30-15:05 去重后的全部候选快讯（按时间顺序）：\n"
            + "\n".join(news_lines)
        )

        try:
            reply, _ = llm.chat(
                [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                scene="review_catalyst",
                temperature=0.15,
            )
            parsed = _extract_json_block(reply)
            if isinstance(parsed, dict):
                raw_items = parsed.get("items") or []
                fb_note = str(parsed.get("fallback_note") or "").strip()
            elif isinstance(parsed, list):
                raw_items = parsed
                fb_note = ""
            else:
                raw_items = []
                fb_note = ""

            out: list[dict[str, Any]] = []
            seen_ids: set[int] = set()
            for it in raw_items:
                if not isinstance(it, dict):
                    continue
                try:
                    nid = int(it.get("id"))
                except Exception:
                    continue
                orig = by_id.get(nid)
                if not orig or nid in seen_ids:
                    continue
                seen_ids.add(nid)
                out.append({
                    "id": nid,
                    "tag": str(it.get("tag") or "市场驱动")[:10],
                    "sentiment": orig["sentiment"],
                    "title": orig["title"],
                    "detail": orig["detail"],
                    "reason_hint": str(it.get("reason_hint") or "").strip()[:120],
                    "sector": str(it.get("sector") or "大盘")[:30],
                    "source": orig["source"],
                    "pub_time": orig["pub_time"],
                })
                if len(out) >= 4:
                    break

            note = "" if out else (
                fb_note
                or "今日交易时段（08:30-15:05）公开快讯中未见足以单独解释大盘涨跌的重磅事件，盘面波动主要受场内资金轮动与量价结构驱动。"
            )
            return {"catalysts": out, "note": note}
        except Exception as e:
            log.warning("AI 盘面因果归因调用失败: %s", e)
            return {
                "catalysts": [],
                "note": "盘面催化智能归因暂不可用（请检查系统设置中的 AI 模型配置），暂不强行匹配无关快讯。",
            }

    if allow_sync_ai or force or not llm.available():
        res = _run()
        if res.get("catalysts"):
            cache.set(cache_key, res, ttl=1800)
            set_setting(f"review_catalysts_last:{date_str}", res)
        return res.get("catalysts") or [], str(res.get("note") or ""), False

    with _review_cat_lock:
        should_spawn = cache_key not in _review_cat_inflight
        if should_spawn:
            _review_cat_inflight.add(cache_key)

    if should_spawn:
        def _bg() -> None:
            try:
                res = _run()
                if res.get("catalysts"):
                    cache.set(cache_key, res, ttl=1800)
                    set_setting(f"review_catalysts_last:{date_str}", res)
            except Exception as e:
                log.debug("盘后催化后台归因异常: %s", e)
            finally:
                with _review_cat_lock:
                    _review_cat_inflight.discard(cache_key)

        threading.Thread(target=_bg, daemon=True).start()

    last_valid = get_setting(f"review_catalysts_last:{date_str}")
    if isinstance(last_valid, dict) and "catalysts" in last_valid:
        return last_valid.get("catalysts") or [], str(last_valid.get("note") or ""), True

    return [], "AI 正在结合全天电报上下文做盘面因果归因，稍后自动更新...", True
