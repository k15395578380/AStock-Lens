"""盘前关键词实时联网搜索 + AI 润色服务（POST /api/morning-brief/search-news）。"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import concurrent.futures
import json
import logging
import re
from datetime import datetime
from typing import Any

from .http_pool import get_http_client
from sqlalchemy import desc, select

from ..db import NewsItem, SessionLocal
from . import llm
from .morning_brief_service import add_custom_morning_news
from .news_sources_adapter import fetch_extra_curated_sources
from .utils import clean_json

log = logging.getLogger(__name__)


def _strip_tags(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", "", str(raw or ""))
    return re.sub(r"\s+", " ", txt).strip()


def _search_eastmoney_news(keyword: str, limit: int = 8) -> list[dict[str, Any]]:
    """通过东方财富财经资讯搜索接口实时检索关键词新闻。"""
    url = "https://search-api-web.eastmoney.com/search/jsonp"
    param_obj = {
        "uid": "",
        "keyword": keyword,
        "type": ["cmsArticleWebOld"],
        "client": "web",
        "clientType": "web",
        "clientVersion": "curr",
        "param": {
            "cmsArticleWebOld": {
                "searchScope": "default",
                "sort": "default",
                "pageIndex": 1,
                "pageSize": limit,
                "preTag": "",
                "postTag": "",
            }
        },
    }
    params = {"cb": "jQuery_cb", "param": json.dumps(param_obj, ensure_ascii=False)}
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        "Referer": "https://so.eastmoney.com/",
    }
    resp = get_http_client(follow_redirects=True).get(url, params=params, headers=headers, timeout=8.0)
    resp.raise_for_status()
    text = resp.text.strip()

    m = re.search(r"^[^(]*\((.*)\)[^)]*$", text, re.S)
    payload = json.loads(m.group(1) if m else text)
    articles = ((payload.get("result") or {}).get("cmsArticleWebOld")) or []
    out: list[dict[str, Any]] = []
    for it in articles[:limit]:
        title = _strip_tags(it.get("title") or "")
        content = _strip_tags(it.get("content") or "") or title
        if not title:
            continue
        out.append({
            "title": title,
            "content": content,
            "source": _strip_tags(it.get("mediaName") or "") or "东方财富资讯",
            "pub_time": str(it.get("date") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))[:19],
            "url": str(it.get("url") or ""),
        })
    return out


def _search_live_feeds_and_db(keyword: str, limit: int = 8) -> list[dict[str, Any]]:
    """检索本地电报库与实时多源快讯（同花顺/央视/宏观日历）中的关键词匹配条目。"""
    kw = keyword.strip()
    if not kw:
        return []
    out: list[dict[str, Any]] = []
    try:
        with SessionLocal() as s:
            rows = (
                s.execute(
                    select(NewsItem)
                    .where((NewsItem.title.contains(kw)) | (NewsItem.content.contains(kw)))
                    .order_by(desc(NewsItem.id))
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            for r in rows:
                out.append({
                    "title": str(r.title or "").strip(),
                    "content": str(r.content or r.title or "").strip(),
                    "source": str(r.source or "财联社电报").strip(),
                    "pub_time": str(r.pub_time or "")[:19],
                    "url": str(r.url or ""),
                })
    except Exception as e:
        log.debug("本地电报检索跳过: %s", e)

    try:
        extras = fetch_extra_curated_sources() or []
        kw_low = kw.lower()
        for ex in extras:
            t = str(ex.get("title") or "")
            c = str(ex.get("content") or "")
            if kw_low in t.lower() or kw_low in c.lower():
                out.append({
                    "title": t.strip(),
                    "content": (c or t).strip(),
                    "source": str(ex.get("source") or "财经快讯").strip(),
                    "pub_time": str(ex.get("pub_time") or "")[:19],
                    "url": str(ex.get("url") or ""),
                })
    except Exception as e:
        log.debug("实时多源快讯检索跳过: %s", e)

    return out[:limit]


def search_and_polish_morning_news(keyword: str, add_to_card: bool = True) -> dict[str, Any]:
    """实时联网搜索关键词新闻，并用 AI 润色后加入对客长卡。"""
    kw = str(keyword or "").strip()
    if not kw:
        raise ValueError("请输入要搜索的关键词")

    web_items: list[dict[str, Any]] = []
    local_items: list[dict[str, Any]] = []
    web_error = ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f_web = pool.submit(_search_eastmoney_news, kw, 8)
        f_loc = pool.submit(_search_live_feeds_and_db, kw, 8)
        try:
            web_items = f_web.result(timeout=10) or []
        except Exception as e:
            web_error = f"{type(e).__name__}: {e}"
            log.warning("实时联网搜索 [%s] 异常: %s", kw, e)
        try:
            local_items = f_loc.result(timeout=8) or []
        except Exception:
            pass

    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for it in web_items + local_items:
        key = re.sub(r"\W+", "", it["title"])[:18]
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(it)

    if not merged:
        return clean_json({
            "ok": False,
            "keyword": kw,
            "results": [],
            "added_item": None,
            "message": f"未检索到与「{kw}」相关的实时新闻" + (f"（联网检索异常：{web_error[:80]}）" if web_error else ""),
        })

    top_pick = merged[0]
    polished = {
        "headline": top_pick["title"][:48],
        "detail": top_pick["content"][:200],
        "sector": "",
        "sentiment": "中性",
        "source": top_pick["source"],
        "pub_time": top_pick["pub_time"],
    }
    model_used = "规则摘要"

    if llm.available():
        sys_prompt = (
            "你是资深私人银行投顾内容编辑，请根据下方检索到的实时新闻线索，提炼出一条适合放入《盘前速递》对客长卡的客观资讯。\n"
            "要求：\n"
            "1. 严禁编造输入线索以外的任何数字、人名或政策；\n"
            "2. 语言客观克制、无游资黑话、不推荐具体股票代码；\n"
            "3. 严格输出 JSON 对象：{\"headline\": \"14~36字清晰中文标题\", \"detail\": \"2~3句完整客观事实与关键数据\", \"sector\": \"涉及行业或宏观方向\", \"sentiment\": \"利好/中性/利空\", \"source\": \"主要出处\"}。"
        )
        try:
            raw_txt, model_used = llm.chat(
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": f"搜索关键词：{kw}\n\n检索到的新闻线索：\n```json\n{json.dumps(merged[:6], ensure_ascii=False, indent=2)}\n```"},
                ],
                scene="morning_news_search_polish",
                temperature=0.15,
            )
            cleaned = raw_txt.strip()
            if "```" in cleaned:
                cleaned = cleaned.split("```json")[-1].split("```")[0].strip() if "```json" in cleaned else cleaned.split("```")[1].strip()
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict) and parsed.get("headline"):
                polished["headline"] = str(parsed["headline"]).strip()
                polished["detail"] = str(parsed.get("detail") or polished["detail"]).strip()
                polished["sector"] = str(parsed.get("sector") or "").strip()
                polished["sentiment"] = str(parsed.get("sentiment") or "中性").strip()
                polished["source"] = str(parsed.get("source") or top_pick["source"]).strip()
        except Exception as e:
            log.warning("关键词新闻 AI 润色降级至首条原始摘要: %s", e)

    require_numeric_grounding(polished, merged)
    added_entry = None
    if add_to_card:
        items_after = add_custom_morning_news({
            "headline": polished["headline"],
            "detail": polished["detail"],
            "source": polished["source"],
            "sector": polished["sector"] or None,
            "sentiment": polished["sentiment"],
            "pub_time": polished["pub_time"],
        })
        added_entry = items_after[0] if items_after else None

    return clean_json({
        "ok": True,
        "keyword": kw,
        "model": model_used,
        "web_count": len(web_items),
        "local_count": len(local_items),
        "results": merged[:6],
        "polished": polished,
        "added_item": added_entry,
    })
