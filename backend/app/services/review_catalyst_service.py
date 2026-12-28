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
import time
from datetime import datetime
from typing import Any

from sqlalchemy import asc, select

from ..db import NewsItem, SessionLocal, Setting, delete_setting, get_setting, set_setting
from . import cache, llm
from .news_similarity import TitleIndex, bigrams as _bigrams
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK, audit_anti_ai_slop
from .utils import extract_json_safely

_review_cat_inflight: set[str] = set()
_review_cat_lock = threading.Lock()
_REVIEW_FAIL_COOLDOWN_SEC = 120.0
_review_fail_until: dict[str, float] = {}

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
    if not title or len(title) < 6:
        return True
    if any(p in title for p in RESULT_BROADCAST_PATTERNS):
        return True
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
    titles = TitleIndex()
    cleaned: list[dict[str, Any]] = []
    for r in rows:
        t = _clean_text(r.title)
        c = _clean_text(r.content)
        if _is_noise_item(t, c):
            continue
        fp = re.sub(r"\W+", "", t)[:18]
        if not fp or fp in seen_fp:
            continue
        if titles.is_duplicate_or_add(t):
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


def _is_closed_trading_day(date_str: str) -> bool:
    """判断该日期是否已收盘冻结（历史日期永久冻结；当日 15:10 后冻结）。"""
    now = datetime.now()
    today_s = now.strftime("%Y-%m-%d")
    if date_str < today_s:
        return True
    if date_str == today_s and (now.hour * 100 + now.minute) >= 1510:
        return True
    return False


def _hhmm_to_min(hhmm: str) -> int | None:
    m = re.search(r"(\d{1,2}):(\d{2})", str(hhmm or ""))
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _load_intraday_turning_points(date_str: str) -> list[dict[str, Any]]:
    """读取当日盘中分时拐点（若已记录），用于 [T-15m, T+2m] 时空因果对齐。"""
    raw = get_setting(f"intraday_chart_markers_v2:{date_str}")
    if not isinstance(raw, dict):
        return []
    pts: list[dict[str, Any]] = []
    for key in ("markers", "events", "turning_points"):
        arr = raw.get(key)
        if isinstance(arr, list):
            for it in arr:
                if not isinstance(it, dict):
                    continue
                t_str = str(it.get("time") or it.get("hhmm") or "").strip()
                t_min = _hhmm_to_min(t_str)
                if t_min is not None:
                    pts.append({
                        "time": t_str[:5],
                        "min": t_min,
                        "label": str(it.get("label") or it.get("title") or it.get("kind") or "盘中异动")[:24],
                    })
    return pts[:8]


def _cluster_and_align_news(
    all_clean: list[dict[str, Any]],
    date_str: str,
    max_clusters: int | None = None,
    sector_keywords: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """本地零 Token 同题事件聚类 + 盘中分时拐点时空对齐 + 领涨/领跌板块相关性加权排序。"""
    turning_pts = _load_intraday_turning_points(date_str)
    if not all_clean:
        return [], turning_pts

    sec_kws = [str(k).strip()[:2] for k in (sector_keywords or []) if len(str(k or "").strip()) >= 2]
    clusters: list[dict[str, Any]] = []
    for item in all_clean:
        bg = _bigrams(item["title"])
        matched = None
        for cl in clusters:
            cbg = cl["_bg"]
            if bg and cbg:
                union = len(bg | cbg)
                if union > 0 and (len(bg & cbg) / union) >= 0.35:
                    matched = cl
                    break
        if matched is not None:
            matched["mentions"] += 1
            if item.get("level") == "P1" and matched["rep"].get("level") != "P1":
                matched["rep"] = item
        else:
            clusters.append({"rep": item, "mentions": 1, "_bg": bg})

    scored: list[tuple[float, dict[str, Any]]] = []
    for cl in clusters:
        rep = cl["rep"]
        score = 30.0 if rep.get("level") == "P1" else 15.0
        score += min(cl["mentions"] - 1, 5) * 8.0
        if sec_kws and any(kw in f"{rep.get('title', '')} {rep.get('detail', '')}" for kw in sec_kws):
            score += 18.0
        n_min = _hhmm_to_min(str(rep.get("pub_time") or "")[11:16])
        aligned_tag = ""
        if n_min is not None and turning_pts:
            for tp in turning_pts:
                diff = tp["min"] - n_min  # 新闻早于拐点 0~15 分钟内最强因果
                if 0 <= diff <= 15:
                    score += 22.0
                    aligned_tag = f"对齐{tp['time']}{tp['label']}"
                    break
        enriched = {**rep, "mentions": cl["mentions"], "aligned_tag": aligned_tag}
        scored.append((score, enriched))

    if max_clusters is not None and len(scored) > max_clusters:
        scored.sort(key=lambda x: (-x[0], x[1]["pub_time"]))
        picked = [x[1] for x in scored[:max_clusters]]
    else:
        picked = [x[1] for x in scored]
    picked.sort(key=lambda x: (str(x.get("pub_time") or ""), str(x.get("id") or "")))
    return picked, turning_pts


def _run_catalyst_attribution(
    date_str: str,
    indices: list[dict[str, Any]],
    ind_top: list[dict[str, Any]],
    ind_bottom: list[dict[str, Any]],
    market_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按事件聚类，覆盖开盘前至收盘，时间吻合仅作为关联线索。"""
    from .scenario_tracker_service import record_review_scenarios

    all_clean = _load_clean_session_news(date_str)
    sec_kws = [
        str(x.get("name") or "")
        for x in (*(ind_top or [])[:5], *(ind_bottom or [])[:5])
        if x.get("name")
    ]
    all_clean = [x for x in all_clean if str(x.get("pub_time",""))[11:16] <= "15:00"]
    sampled, turning_pts = _cluster_and_align_news(
        all_clean,
        date_str,
        max_clusters=None,
        sector_keywords=sec_kws,
    )
    by_id = {x["id"]: x for x in sampled}

    idx_summary = "；".join(
        f"{x.get('name')} {x.get('pct', 0):+.2f}%"
        for x in (indices or [])[:6]
        if x.get("pct") is not None
    )
    top_str = "、".join(f"{x.get('name')}({x.get('pct', 0):+.2f}%)" for x in (ind_top or [])[:5])
    bot_str = "、".join(f"{x.get('name')}({x.get('pct', 0):+.2f}%)" for x in (ind_bottom or [])[:5])
    stats_str = json.dumps({k:v for k,v in (market_stats or {}).items() if k!="research"}, ensure_ascii=False, separators=(",", ":"))
    tp_str = "；".join(f"{tp['time']} {tp['label']}" for tp in turning_pts) if turning_pts else "无记录"

    news_lines = []
    for x in sampled:
        extra = []
        if x.get("mentions", 1) > 1:
            extra.append(f"同题{x['mentions']}条")
        if x.get("aligned_tag"):
            extra.append(x["aligned_tag"])
        meta_s = f"[{'|'.join(extra)}]" if extra else ""
        news_lines.append(f"[{x['id']}] {x['pub_time'][11:16]} {meta_s}{x['title']}")

    from .advisor_playbook_service import build_playbook_prompt_block, save_ai_draft_snapshot

    from .tiger_memory import phase_prompt
    playbook_block = phase_prompt(date_str, "review", (market_stats or {}).get("research"))
    system_prompt = (
        "你是该投顾本人的实战派 A 股归因研究员。基于已聚类对齐的当日快讯与收盘客观指标，完成两件事：\n"
        "1. 严格筛选真正解释今日【大盘异动、领涨爆发板块、领跌被砸板块或异动龙头个股】的真实消息催化（0~4条；泛泛宏观凑数新闻一律剔除，无强相关催化则返 []）。每条 `reason_hint` 必须讲清「消息实际影响和对应涨跌，区分时间吻合与背景关联。晚于异动或缺乏时间证据严禁声称直接驱动」；\n"
        "2. 按投顾看盘体系写出极具吸引力的标题 `headline`（前半句重要事实/反差，后半句鲜明观点，14~26字）与收盘定调（`stage_verdict` + `key_variables` + `watch_signals` + `counter_thesis` + `falsify_line`）。\n"
        + playbook_block
        + "规则：允许点名真实领涨/跌停/异动核心个股（严禁编造或荐股喊单）；严禁「若…则…」「明日观察…」「…才算…」「…能否…」；`watch_signals` 1~2条每条25~55字无序号；`falsify_line` 须带具体数字。\n"
        + ANTI_AI_SLOP_PROMPT_BLOCK
        + "严格输出 JSON：\n"
        '{"items":[{"id":123,"tag":"政策刺激|板块催化|海外冲击|个股异动|流动性","sector":"具体异动板块/龙头或大盘","reason_hint":"一句话讲清影响路径和已观察到的反馈，避免推断因果"}],'
        '"fallback_note":"items为空时一句话说明资金轮动/量价驱动",'
        '"headline":"前半句重要事实/反差，后半句鲜明观点（14~26字）",'
        '"stage_verdict":"90~180字收盘定调","key_variables":"35~70字当前应对","watch_signals":["明确应对姿态1","明确应对姿态2"],"counter_thesis":"25~50字反方压力测试","falsify_line":"25~50字带数字证伪线"}'
    )
    user_prompt = (
        f"日期：{date_str}\n"
        f"指数：{idx_summary or '暂无'}\n"
        f"盘中拐点：{tp_str}\n"
        f"量能情绪：{stats_str}\n"
        f"领涨：{top_str or '暂无'}｜领跌：{bot_str or '暂无'}\n"
        f"全时段去重聚类快讯（共 {len(news_lines)} 簇，原 {len(all_clean)} 条）：\n"
        + ("\n".join(news_lines) if news_lines else "（当日暂无快讯记录）")
    )

    parsed, model_tag = llm.chat_json(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        scene="review_catalyst",
        temperature=0.15,
        max_tokens=2200,
        expected_type=dict,
        read_timeout=28.0,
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
            "alignment": orig.get("aligned_tag") or "背景关联",
            "sentiment": orig["sentiment"],
            "title": orig["title"],
            "detail": orig["detail"],
            "reason_hint": str(it.get("reason_hint") or "").strip()[:120],
            "sector": str(it.get("sector") or "大盘")[:30],
            "source": orig["source"],
            "pub_time": orig["pub_time"],
        })
        if len(out) >= 3:
            break

    note = "" if out else (fb_note or NEUTRAL_FALLBACK_NOTE)
    if isinstance(parsed, dict):
        ai_headline = str(parsed.get("headline") or "").strip()[:60]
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
            verdict_chk = audit_anti_ai_slop(f"{ai_headline}\n{ai_verdict}\n{ai_vars}")
            clean_counter = ai_counter if audit_anti_ai_slop(ai_counter)["passed"] else ""
            clean_falsify = ai_falsify if audit_anti_ai_slop(ai_falsify)["passed"] else ""
            sigs_ok = (not ai_sigs) or (len(clean_sigs) > 0)
            if verdict_chk["passed"] and sigs_ok:
                save_ai_draft_snapshot(
                    date_str=date_str,
                    headline=ai_headline,
                    stage_verdict=ai_verdict,
                    key_variables=ai_vars,
                    watch_signals=clean_sigs,
                )
                record_review_scenarios(
                    trade_date=date_str,
                    headline=ai_headline,
                    stage_verdict=ai_verdict,
                    key_variables=ai_vars,
                    watch_signals=clean_sigs,
                    source_mode="ai",
                    top_sector=str(ind_top[0]["name"]) if ind_top else "",
                    counter_thesis=clean_counter,
                    falsify_line=clean_falsify,
                )
            else:
                all_hits = audit_anti_ai_slop("\n".join([ai_headline, ai_verdict, ai_vars, *ai_sigs]))["hits"]
                log.warning("盘后催化 %s AI 情景命中反AI腔规则 %s，已拦截不写入 ai 缓存", date_str, all_hits)
    return {"ok": True, "catalysts": out, "note": note, "model": model_tag}


def _persist_clean_result(date_str: str, res: dict[str, Any]) -> None:
    """仅当结果健康且非报错时写入 30 分钟缓存与 SQLite 持久化记录。"""
    if is_poisoned_catalyst_result(res):
        return
    # Manual intraday previews must not become a frozen closing report.
    if not _is_closed_trading_day(date_str):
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
    """用上下文理解提取当日真正解释盘面涨跌的 0~4 条核心驱动事件，已收盘历史日永久冻结（0 重复 LLM 消耗）。"""
    if not force and not allow_sync_ai and not _is_closed_trading_day(date_str):
        return [], "盘后催化待收盘数据齐备后分析，盘中请查看实时快报。", False
    cache_key = f"review:ai_catalysts:v3:{date_str}"
    if force:
        cache.invalidate(cache_key)
        _review_fail_until.pop(date_str, None)
    else:
        cached_res = cache.get(cache_key)
        if cached_res is not None:
            if is_poisoned_catalyst_result(cached_res):
                cache.invalidate(cache_key)
            else:
                return cached_res.get("catalysts") or [], str(cached_res.get("note") or ""), False

        # 已收盘交易日永久冻结：只要 SQLite 已有健康结果，0ms 返回并回填长缓存，绝不在周末/盘后反复重跑 LLM
        if _is_closed_trading_day(date_str):
            frozen = get_setting(f"review_catalysts_last:{date_str}")
            if frozen is not None:
                if is_poisoned_catalyst_result(frozen):
                    delete_setting(f"review_catalysts_last:{date_str}")
                else:
                    cache.set(cache_key, frozen, ttl=86400)
                    return frozen.get("catalysts") or [], str(frozen.get("note") or ""), False

        # 失败负缓存冷却期内不重复触发网关
        if time.monotonic() < _review_fail_until.get(date_str, 0.0):
            last_valid = get_setting(f"review_catalysts_last:{date_str}")
            if last_valid is not None and not is_poisoned_catalyst_result(last_valid):
                return last_valid.get("catalysts") or [], str(last_valid.get("note") or ""), False
            return [], NEUTRAL_FALLBACK_NOTE, False

        # 当日自动调用配额保护（手动点击 force=True 不受限）
        if not llm.check_scene_daily_quota("review_catalyst", is_manual=False, consume=False):
            last_valid = get_setting(f"review_catalysts_last:{date_str}")
            if last_valid is not None and not is_poisoned_catalyst_result(last_valid):
                return last_valid.get("catalysts") or [], str(last_valid.get("note") or ""), False
            return [], NEUTRAL_FALLBACK_NOTE, False

    def _safe_run_and_persist() -> dict[str, Any] | None:
        try:
            llm.check_scene_daily_quota("review_catalyst", is_manual=force, consume=True)
            res = _run_catalyst_attribution(
                date_str=date_str,
                indices=indices,
                ind_top=ind_top,
                ind_bottom=ind_bottom,
                market_stats=market_stats,
            )
            _persist_clean_result(date_str, res)
            _review_fail_until.pop(date_str, None)
            return res
        except Exception as e:
            _review_fail_until[date_str] = time.monotonic() + _REVIEW_FAIL_COOLDOWN_SEC
            log.warning("AI 盘面因果归因调用失败（已触发 120s 负缓存，禁止写入脏缓存）: %s", e)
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
