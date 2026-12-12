"""盘后大盘催化与因果归因服务（上下文驱动，禁止硬编码关键词白名单锁死）。

核心流程：
1. 读取当日完整交易时段（08:30 ~ 15:05）的全部快讯（不做 180 条倒序截断，避免丢掉上午盘突发事件）；
2. 仅做基础数据清洗：标题去重、剔除纯行情结果播报（如「收评」「三大指数收跌」）、剔除常规个股公告；
3. 按时间分段均衡采样后，将「今日指数/领涨领跌主线 + 全天去重快讯上下文」交给 LLM 理解真实因果传导，
   输出 0~4 条真正解释今日市场涨跌的核心驱动事件；
4. 所有输出严格回溯到原始 DB NewsItem 记录，确保来源、时间、原文 100% 可核实；
5. 严禁将模型调用失败/网关繁忙结果写入 30 分钟缓存或 SQLite 持久化记录，并自动清理历史已被毒化的脏记录。
"""
from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any

from sqlalchemy import asc, select

from ..db import NewsItem, SessionLocal, Setting, delete_setting, get_setting, set_setting
from . import cache, llm
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK, audit_anti_ai_slop
from .utils import extract_json_safely

_review_cat_inflight: set[str] = set()
_review_cat_lock = threading.Lock()

log = logging.getLogger(__name__)

# 客户端卡片中性兜底文案（绝不暴露系统报错/模型配置文案）
NEUTRAL_FALLBACK_NOTE = (
    "今日交易时段（08:30-15:05）公开快讯中未见足以单独解释大盘涨跌的重磅事件，"
    "盘面波动主要受场内资金轮动与量价结构驱动。"
)

# 历史上可能被错误写入缓存/SQLite 的报错特征词
POISON_NOTE_MARKERS = (
    "盘面催化智能归因暂不可用",
    "暂不可用（请检查系统设置",
    "请检查系统设置中的 AI 模型配置",
    "AI 模型配置",
    "upstream_busy",
    "Please retry",
    "返回错误 (",
)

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


def is_poisoned_catalyst_result(res: Any) -> bool:
    """判断一条催化缓存/持久化记录是否被失败结果毒化。"""
    if not isinstance(res, dict) or "catalysts" not in res:
        return True
    if res.get("error") is True or res.get("ok") is False:
        return True
    note = str(res.get("note") or "")
    if any(m in note for m in POISON_NOTE_MARKERS):
        return True
    return False


def purge_poisoned_catalyst_records() -> int:
    """扫描并清理本地 SQLite 与内存/磁盘缓存中已被报错毒化的 review_catalysts_last:* 记录。"""
    removed = 0
    poisoned_dates: list[str] = []
    try:
        with SessionLocal() as s:
            rows = s.execute(
                select(Setting).where(Setting.key.like("review_catalysts_last:%"))
            ).scalars().all()
            for row in rows:
                try:
                    val = json.loads(row.value) if row.value else None
                except Exception:
                    val = None
                if is_poisoned_catalyst_result(val):
                    date_str = row.key.split("review_catalysts_last:", 1)[-1]
                    poisoned_dates.append(date_str)
                    s.delete(row)
                    removed += 1
            if removed > 0:
                s.commit()
    except Exception as e:
        log.warning("清理历史盘面催化脏缓存异常: %s", e)

    for d in poisoned_dates:
        cache.invalidate(f"review:ai_catalysts:v3:{d}")
    if removed > 0:
        log.info("已自动清理 %d 条被报错毒化的盘面催化持久化记录: %s", removed, poisoned_dates)
    return removed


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
    return extract_json_safely(text)


def _run_catalyst_attribution(
    date_str: str,
    indices: list[dict[str, Any]],
    ind_top: list[dict[str, Any]],
    ind_bottom: list[dict[str, Any]],
    market_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """执行一次真实 AI 盘面因果归因。成功返回 {"ok": True, "catalysts": ..., "note": ..., "model": ...}，失败抛异常。"""
    from .scenario_tracker_service import record_review_scenarios

    all_clean = _load_clean_session_news(date_str)
    sampled = _sample_balanced_by_hour(all_clean, max_total=65) if all_clean else []
    by_id = {x["id"]: x for x in sampled}

    idx_summary = "；".join(
        f"{x.get('name')} {x.get('pct', 0):+.2f}%"
        for x in (indices or [])[:6]
        if x.get("pct") is not None
    )
    top_str = "、".join(f"{x.get('name')}({x.get('pct', 0):+.2f}%)" for x in (ind_top or [])[:5])
    bot_str = "、".join(f"{x.get('name')}({x.get('pct', 0):+.2f}%)" for x in (ind_bottom or [])[:5])
    stats_str = json.dumps(market_stats or {}, ensure_ascii=False, separators=(",", ":"))

    news_lines = [
        f"[{x['id']}] {x['pub_time'][11:16]} ({x['source']}) {x['title']}"
        for x in sampled
    ]

    system_prompt = (
        "你是一位实战派买方 A 股归因研究员与投顾主编。请完成两件事：\n"
        "第一：从当日全时段（08:30-15:05）公开快讯中，找出真正解释今日大盘或领涨/领跌主线的【真实驱动原因】（最多4条，无合适消息则返回空数组 [] 并诚实说明）；\n"
        "第二：结合今日收盘指数、两市成交额放缩量、涨跌家数、涨跌停/炸板/昨日涨停溢价与情绪温度，写出**态度鲜明、不说套话、不凑绿黄红三态**的黄金三段式（`stage_verdict` 收盘定调 + `key_variables` 核心变量 + `watch_signals` 次日关键观察信号）。\n"
        "【硬性准则】：\n"
        "1. 严禁编造数据、游资黑话、具体个股代码或喊单词汇；\n"
        "2. **彻底废除涨跌平两头堵的绿/黄/红三态套话**：\n"
        "   - `stage_verdict`（🎯 当前盘面定调）：1~2句（40~85字）鲜明钉死今日收盘后市场所处阶段与总应对基调（如普跌未见恐慌出清/缩量平衡点时直接提示防守控回撤，不急着左侧接飞刀）；\n"
        "   - `key_variables`（⚡ 核心变量与矛盾）：1~2句（35~75字）点出今日量能、情绪溢价或主线分化中的最大矛盾；\n"
        "   - `watch_signals`（👀 次日关键观察与应对路标）：数组（1~3条，每条28~60字，不带序号），只点明次日真正有博弈价值的量能/主线验证锚点与中性仓位纪律（普跌没行情的方向直接不提，严禁机械写观察是否企稳或硬塞红利底仓）；\n"
        "   - `counter_thesis`（🔄 反向压力测试）：1句话（25~55字）站在反方视角挑出今天定调最硬的一个反驳点；\n"
        "   - `falsify_line`（🚨 认错/证伪线）：1句话（25~55字）把反驳点落成带具体数字的次日认错条件（禁用若…则…句式，直接写「明天……即推翻当前定调」）；\n"
        + ANTI_AI_SLOP_PROMPT_BLOCK
        + "3. 严格返回 JSON 对象：\n"
        '{"items":[{"id":123,"tag":"海外冲击|宏观政策|板块催化|流动性","sector":"受影响板块或大盘","reason_hint":"一句话讲清传导逻辑"}],'
        '"fallback_note":"若items为空，用一句话客观说明今日主要受资金轮动/技术结构驱动",'
        '"stage_verdict":"...","key_variables":"...","watch_signals":["...","..."],"counter_thesis":"...","falsify_line":"..."}'
    )
    user_prompt = (
        f"日期：{date_str}\n"
        f"今日指数收盘：{idx_summary or '暂无'}\n"
        f"量能与情绪客观指标：{stats_str}\n"
        f"领涨前五行业：{top_str or '暂无'}\n"
        f"领跌前五行业：{bot_str or '暂无'}\n\n"
        f"以下是当日 08:30-15:05 去重后的候选快讯：\n"
        + ("\n".join(news_lines) if news_lines else "（当日暂无快讯记录）")
    )

    parsed, model_tag = llm.chat_json(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        scene="review_catalyst",
        temperature=0.15,
        max_tokens=4096,
        expected_type=dict,
    )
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

    note = "" if out else (fb_note or NEUTRAL_FALLBACK_NOTE)
    if isinstance(parsed, dict):
        ai_verdict = str(parsed.get("stage_verdict") or "").strip()
        ai_vars = str(parsed.get("key_variables") or "").strip()
        ai_counter = str(parsed.get("counter_thesis") or "").strip()
        ai_falsify = str(parsed.get("falsify_line") or "").strip()
        raw_sigs = parsed.get("watch_signals")
        ai_sigs = [
            re.sub(r"^[\d①②③④•·.\s、]+", "", str(x).strip()).strip()
            for x in (raw_sigs if isinstance(raw_sigs, list) else [])
            if str(x or "").strip()
        ][:3]
        if ai_verdict or ai_sigs:
            clean_sigs = [s for s in ai_sigs if audit_anti_ai_slop(s)["passed"]]
            verdict_chk = audit_anti_ai_slop(f"{ai_verdict}\n{ai_vars}")
            clean_counter = ai_counter if audit_anti_ai_slop(ai_counter)["passed"] else ""
            clean_falsify = ai_falsify if audit_anti_ai_slop(ai_falsify)["passed"] else ""
            sigs_ok = (not ai_sigs) or (len(clean_sigs) > 0)
            if verdict_chk["passed"] and sigs_ok:
                record_review_scenarios(
                    trade_date=date_str,
                    stage_verdict=ai_verdict,
                    key_variables=ai_vars,
                    watch_signals=clean_sigs,
                    source_mode="ai",
                    top_sector=str(ind_top[0]["name"]) if ind_top else "",
                    counter_thesis=clean_counter,
                    falsify_line=clean_falsify,
                )
            else:
                all_hits = audit_anti_ai_slop("\n".join([ai_verdict, ai_vars, *ai_sigs]))["hits"]
                log.warning("盘后催化 %s AI 情景命中反AI腔规则 %s，已拦截不写入 ai 缓存", date_str, all_hits)
    return {"ok": True, "catalysts": out, "note": note, "model": model_tag}


def _persist_clean_result(date_str: str, res: dict[str, Any]) -> None:
    """仅当结果健康且非报错时写入 30 分钟缓存与 SQLite 持久化记录。"""
    if is_poisoned_catalyst_result(res):
        return
    cache_key = f"review:ai_catalysts:v3:{date_str}"
    clean_obj = {
        "ok": True,
        "catalysts": res.get("catalysts") or [],
        "note": str(res.get("note") or ""),
        "model": str(res.get("model") or ""),
    }
    cache.set(cache_key, clean_obj, ttl=1800)
    set_setting(f"review_catalysts_last:{date_str}", clean_obj)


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


def refresh_market_catalysts_sync(
    date_str: str,
    indices: list[dict[str, Any]],
    ind_top: list[dict[str, Any]],
    ind_bottom: list[dict[str, Any]],
    market_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """独立秒刷盘面催化归因：先清脏缓存，再同步调用 LLM（含繁忙重试与备用切换），失败时绝不污染缓存并抛出异常。"""
    cache_key = f"review:ai_catalysts:v3:{date_str}"
    cache.invalidate(cache_key)
    last_val = get_setting(f"review_catalysts_last:{date_str}")
    if is_poisoned_catalyst_result(last_val):
        delete_setting(f"review_catalysts_last:{date_str}")

    res = _run_catalyst_attribution(
        date_str=date_str,
        indices=indices,
        ind_top=ind_top,
        ind_bottom=ind_bottom,
        market_stats=market_stats,
    )
    _persist_clean_result(date_str, res)
    return res


def extract_market_catalysts_async(
    date_str: str,
    indices: list[dict[str, Any]],
    ind_top: list[dict[str, Any]],
    ind_bottom: list[dict[str, Any]],
    force: bool = False,
    allow_sync_ai: bool = False,
    market_stats: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], str, bool]:
    """用上下文理解提取当日真正解释盘面涨跌的 0~4 条核心驱动事件，并同步生成切中当日核心矛盾的黄金三段式。"""
    cache_key = f"review:ai_catalysts:v3:{date_str}"
    if force:
        cache.invalidate(cache_key)
    else:
        cached_res = cache.get(cache_key)
        if cached_res is not None:
            if is_poisoned_catalyst_result(cached_res):
                cache.invalidate(cache_key)
            else:
                return cached_res.get("catalysts") or [], str(cached_res.get("note") or ""), False

    def _safe_run_and_persist() -> dict[str, Any] | None:
        try:
            res = _run_catalyst_attribution(
                date_str=date_str,
                indices=indices,
                ind_top=ind_top,
                ind_bottom=ind_bottom,
                market_stats=market_stats,
            )
            _persist_clean_result(date_str, res)
            return res
        except Exception as e:
            log.warning("AI 盘面因果归因调用失败（已禁止写入缓存）: %s", e)
            return None

    # 无可用 AI 通道时，绝不写入报错缓存，直接返回中性客显文案
    if not llm.available(scene="review_catalyst"):
        last_valid = get_setting(f"review_catalysts_last:{date_str}")
        if last_valid is not None:
            if is_poisoned_catalyst_result(last_valid):
                delete_setting(f"review_catalysts_last:{date_str}")
            else:
                return last_valid.get("catalysts") or [], str(last_valid.get("note") or ""), False
        return [], NEUTRAL_FALLBACK_NOTE, False

    if allow_sync_ai or force:
        res = _safe_run_and_persist()
        if res is not None:
            return res.get("catalysts") or [], str(res.get("note") or ""), False
        # 失败时回退到历史健康记录（若有），否则返回中性文案，绝不写入报错缓存
        last_valid = get_setting(f"review_catalysts_last:{date_str}")
        if last_valid is not None:
            if is_poisoned_catalyst_result(last_valid):
                delete_setting(f"review_catalysts_last:{date_str}")
            else:
                return last_valid.get("catalysts") or [], str(last_valid.get("note") or ""), False
        return [], NEUTRAL_FALLBACK_NOTE, False

    with _review_cat_lock:
        should_spawn = cache_key not in _review_cat_inflight
        if should_spawn:
            _review_cat_inflight.add(cache_key)

    if should_spawn:
        def _bg() -> None:
            try:
                _safe_run_and_persist()
            except Exception as e:
                log.debug("盘后催化后台归因异常: %s", e)
            finally:
                with _review_cat_lock:
                    _review_cat_inflight.discard(cache_key)

        threading.Thread(target=_bg, daemon=True).start()

    last_valid = get_setting(f"review_catalysts_last:{date_str}")
    if last_valid is not None:
        if is_poisoned_catalyst_result(last_valid):
            delete_setting(f"review_catalysts_last:{date_str}")
        else:
            return last_valid.get("catalysts") or [], str(last_valid.get("note") or ""), True

    return [], NEUTRAL_FALLBACK_NOTE, True
