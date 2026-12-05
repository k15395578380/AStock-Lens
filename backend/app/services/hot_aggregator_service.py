"""多平台热股交集聚合引擎（保留多平台结构 · 状态透明 · 东财长缓存防限流）。

并发采集多平台实时榜单：
1. 同花顺热榜（dq.10jqka.com.cn）—— 读取本地数据库配置 ths_hot_cookie
2. 东财人气榜（stock_hot_rank_em）—— 延长缓存至 10 分钟，触发限流时自动回退最近快照并标注原因
3. 东财飙升榜（stock_hot_up_em）—— 延长缓存至 10 分钟，触发限流时自动回退最近快照并标注原因
4. 雪球热议榜（stock_hot_tweet_xq）—— 未配置 Cookie 报错时明确标注「需Cookie」
5. 百度股市通热搜（stock_hot_search_baidu）—— 接口返回结构异常时明确标注「接口异常」

按「上榜平台数量（交集共振） + 平均排名分」计算全市场热股 TOP 10。
"""
from __future__ import annotations

import concurrent.futures
import logging
import re
import time
from datetime import datetime
from typing import Any

import akshare as ak
import httpx

from ..datasource.akshare_source import source
from ..db import get_setting, set_setting
from . import cache
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

HOT_SNAPSHOT_KEY = "multi_platform_hot_snapshots_v1"
EM_HOT_CACHE_TTL = 600  # 东财热榜缓存 10 分钟，避免高频触发 Push2RateLimitError
EM_FORCE_MIN_INTERVAL = 180  # 手动强制刷新时，东财热榜至少间隔 3 分钟才重新请求
_LAST_EM_FETCH_TS = {"em_rank": 0.0, "em_up": 0.0}

THS_HOT_URL = "https://dq.10jqka.com.cn/fuyao/hot_list_data/out/hot_list/v1/stock"
THS_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)


class CookieRequiredError(RuntimeError):
    pass


def _norm_code(raw: Any) -> str:
    m = re.search(r"(\d{6})", str(raw or ""))
    return m.group(1) if m else ""


def _fetch_ths_hot() -> list[dict[str, Any]]:
    cookie = str(get_setting("ths_hot_cookie", "") or "").strip()
    if not cookie:
        raise CookieRequiredError("同花顺热榜 Cookie 未配置")
    headers = {
        "User-Agent": THS_UA,
        "Accept": "application/json,text/plain,*/*",
        "Referer": "https://eq.10jqka.com.cn/",
        "Cookie": cookie,
    }
    params = {"stock_type": "a", "type": "hour", "list_type": "normal"}
    with httpx.Client(timeout=8.0) as client:
        resp = client.get(THS_HOT_URL, params=params, headers=headers)
        if resp.status_code in (401, 403):
            raise CookieRequiredError(f"同花顺热榜 Cookie 已失效（HTTP {resp.status_code}）")
        resp.raise_for_status()
        payload = resp.json()

    data_node = payload.get("data") or {}
    stock_list = data_node.get("stock_list") or []
    if not isinstance(stock_list, list) or not stock_list:
        msg = str(payload.get("status_msg") or payload.get("msg") or "")
        if "cookie" in msg.lower() or "login" in msg.lower() or payload.get("status_code") in (-1, 401, 403):
            raise CookieRequiredError(f"同花顺热榜鉴权失败：{msg or 'Cookie 可能已过期'}")
        return []

    out: list[dict[str, Any]] = []
    for idx, it in enumerate(stock_list[:25], start=1):
        code = _norm_code(it.get("code"))
        if not code:
            continue
        rank_val = it.get("order") or idx
        try:
            rank_int = int(rank_val)
        except Exception:
            rank_int = idx
        out.append({
            "rank": rank_int,
            "code": code,
            "name": str(it.get("name") or code).strip(),
            "price": None,
            "pct": safe_round(it.get("rise_and_fall"), 2),
        })
    return out


def _fetch_em_hot_rank() -> list[dict[str, Any]]:
    df = ak.stock_hot_rank_em()
    out: list[dict[str, Any]] = []
    if df is None or df.empty:
        return out
    for idx, (_, r) in enumerate(df.head(25).iterrows(), start=1):
        code = _norm_code(r.get("代码"))
        if not code:
            continue
        out.append({
            "rank": int(r.get("当前排名") or idx),
            "code": code,
            "name": str(r.get("股票名称") or "").strip(),
            "price": safe_round(r.get("最新价"), 2),
            "pct": safe_round(r.get("涨跌幅"), 2),
        })
    return out


def _fetch_em_hot_up() -> list[dict[str, Any]]:
    df = ak.stock_hot_up_em()
    out: list[dict[str, Any]] = []
    if df is None or df.empty:
        return out
    c_code = next((c for c in df.columns if "代码" in str(c)), None)
    c_name = next((c for c in df.columns if "名称" in str(c)), None)
    c_px = next((c for c in df.columns if "最新" in str(c)), None)
    c_pct = next((c for c in df.columns if "涨跌" in str(c)), None)
    for idx, (_, r) in enumerate(df.head(25).iterrows(), start=1):
        code = _norm_code(r.get(c_code)) if c_code else ""
        if not code:
            continue
        out.append({
            "rank": idx,
            "code": code,
            "name": str(r.get(c_name) or "").strip() if c_name else code,
            "price": safe_round(r.get(c_px), 2) if c_px else None,
            "pct": safe_round(r.get(c_pct), 2) if c_pct else None,
        })
    return out


def _fetch_xq_hot_tweet() -> list[dict[str, Any]]:
    cookie = str(get_setting("xq_hot_cookie", "") or "").strip()
    if not cookie:
        raise CookieRequiredError("雪球热议 Cookie 未配置")
    url = "https://xueqiu.com/service/v5/stock/screener/screen"
    params = {
        "category": "CN",
        "size": "25",
        "order": "desc",
        "order_by": "tweet",
        "only_count": "0",
        "page": "1",
    }
    headers = {
        "User-Agent": THS_UA,
        "Accept": "application/json,text/plain,*/*",
        "Referer": "https://xueqiu.com/hq",
        "Cookie": cookie,
    }
    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        resp = client.get(url, params=params, headers=headers)
        if resp.status_code in (401, 403):
            raise CookieRequiredError(f"雪球热议 Cookie 已失效（HTTP {resp.status_code}）")
        resp.raise_for_status()
        payload = resp.json()

    lst = ((payload.get("data") or {}).get("list")) or []
    if not isinstance(lst, list) or not lst:
        msg = str(payload.get("error_description") or "")
        if msg or payload.get("error_code"):
            raise CookieRequiredError(f"雪球接口鉴权或风控受限：{msg or payload.get('error_code')}")
        return []

    out: list[dict[str, Any]] = []
    for idx, it in enumerate(lst[:25], start=1):
        code = _norm_code(it.get("symbol"))
        if not code:
            continue
        out.append({
            "rank": idx,
            "code": code,
            "name": str(it.get("name") or code).strip(),
            "price": safe_round(it.get("current"), 2),
            "pct": safe_round(it.get("percent"), 2),
        })
    return out


def _fetch_baidu_hot() -> list[dict[str, Any]]:
    from .market_calendar import latest_trade_date

    url = "https://finance.pae.baidu.com/selfselect/listsugrecomm"
    day_str = latest_trade_date().replace("-", "")
    headers = {
        "User-Agent": THS_UA,
        "Referer": "https://gushitong.baidu.com/",
        "Accept": "application/json, text/plain, */*",
    }
    body_list: list[dict[str, Any]] = []
    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        for tm in ("今日", "1小时"):
            params = {
                "bizType": "wisexmlnew",
                "dsp": "iphone",
                "product": "search",
                "style": "tablelist",
                "market": "ab",
                "type": tm,
                "day": day_str,
                "hour": str(datetime.now().hour),
                "pn": "0",
                "rn": "20",
                "finClientType": "pc",
            }
            resp = client.get(url, params=params, headers=headers)
            resp.raise_for_status()
            data_json = resp.json()
            res_node = data_json.get("Result") or {}
            list_node = res_node.get("list") if isinstance(res_node, dict) else None
            if isinstance(list_node, dict) and isinstance(list_node.get("body"), list) and list_node["body"]:
                body_list = list_node["body"]
                break

    out: list[dict[str, Any]] = []
    for idx, it in enumerate(body_list[:25], start=1):
        raw_name = str(it.get("name") or "").strip()
        code = _norm_code(it.get("code") or raw_name)
        if not code:
            continue
        clean_name = re.sub(r"[/\(（]?\d{6}[\)）]?", "", raw_name).strip() or code
        out.append({
            "rank": idx,
            "code": code,
            "name": clean_name,
            "price": safe_round(it.get("price"), 2),
            "pct": safe_round(str(it.get("pxChangeRate") or "").replace("%", ""), 2),
        })
    return out


def _fetch_sina_hot() -> list[dict[str, Any]]:
    """新浪财经 A 股活跃换手热度榜（Market_Center.getHQNodeData）。"""
    url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
    params = {"page": "1", "num": "25", "sort": "turnoverratio", "asc": "0", "node": "hs_a"}
    headers = {"User-Agent": THS_UA, "Referer": "https://vip.stock.finance.sina.com.cn/"}
    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        resp = client.get(url, params=params, headers=headers)
        resp.raise_for_status()
        rows = resp.json()
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, it in enumerate(rows[:25], start=1):
        code = _norm_code(it.get("code") or it.get("symbol"))
        if not code:
            continue
        out.append({
            "rank": idx,
            "code": code,
            "name": str(it.get("name") or code).strip(),
            "price": safe_round(it.get("trade"), 2),
            "pct": safe_round(it.get("changepercent"), 2),
        })
    return out


def _classify_error_reason(key: str, exc: Exception) -> tuple[str, str]:
    """根据异常类型生成明确的前端状态标签与原因说明。"""
    err_name = type(exc).__name__
    err_msg = str(exc)
    if isinstance(exc, CookieRequiredError):
        return "需Cookie", err_msg
    if key.startswith("em_"):
        if "RateLimit" in err_name or "RateLimit" in err_msg or "RemoteDisconnected" in err_msg or "ProxyError" in err_msg:
            return "限流冷却", "触发东财高频限流（Push2RateLimit），已保护性暂停请求"
        return "暂不可用", f"东财接口异常：{err_name}"
    if key == "xq_tweet":
        has_ck = bool(str(get_setting("xq_hot_cookie", "") or "").strip())
        if not has_ck:
            return "需Cookie", "雪球接口需登录 Cookie（当前未配置）"
        return "接口异常", f"雪球热议请求失败（{err_name}: {err_msg[:60]}）"
    if key == "baidu_hot":
        return "接口异常", f"百度股市通热搜返回异常（{err_name}: {err_msg[:60]}）"
    if key == "sina_hot":
        return "接口异常", f"新浪财经活跃榜请求失败（{err_name}）"
    return "暂不可用", f"{err_name}: {err_msg[:80]}"


_PLATFORM_FETCHERS: list[tuple[str, str, Any]] = [
    ("ths_hot", "同花顺热榜", _fetch_ths_hot),
    ("em_rank", "东财人气", _fetch_em_hot_rank),
    ("em_up", "东财飙升", _fetch_em_hot_up),
    ("xq_tweet", "雪球热议", _fetch_xq_hot_tweet),
    ("baidu_hot", "百度热搜", _fetch_baidu_hot),
    ("sina_hot", "新浪活跃", _fetch_sina_hot),
]


def _fetch_platform_with_guard(key: str, fn: Any, stored: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    """东财源遵循最小刷新间隔并走长缓存，避免高频触发 Push2RateLimitError。"""
    if key.startswith("em_"):
        now_ts = time.time()
        cached_node = cache.get(f"hot_src:{key}")
        if cached_node is not None and (now_ts - _LAST_EM_FETCH_TS.get(key, 0.0)) < EM_FORCE_MIN_INTERVAL:
            return cached_node, "东财10分钟缓存保护中"
        try:
            items = fn() or []
            if items:
                _LAST_EM_FETCH_TS[key] = now_ts
                cache.set(f"hot_src:{key}", items, EM_HOT_CACHE_TTL)
            return items, None
        except Exception as e:
            return [], _classify_error_reason(key, e)[1]
    items = fn() or []
    return items, None


def get_hot_aggregation(limit: int = 10, force: bool = False) -> dict[str, Any]:
    """获取跨平台热股交集 TOP N，并保留各源鲜度状态、异常原因与最近成功快照降级。"""
    if force:
        cache.set("cockpit:hot_agg_v1", None, -1)

    def _compute() -> dict[str, Any]:
        stored = get_setting(HOT_SNAPSHOT_KEY, {}) or {}
        if not isinstance(stored, dict):
            stored = {}

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        platform_results: dict[str, dict[str, Any]] = {}
        changed = False

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futs = {
                key: (label, pool.submit(_fetch_platform_with_guard, key, fn, stored))
                for key, label, fn in _PLATFORM_FETCHERS
            }
            for key, (label, fut) in futs.items():
                items: list[dict[str, Any]] = []
                freshness = "实时"
                status_reason = ""
                captured_at = now_str
                try:
                    items, guard_note = fut.result(timeout=8)
                    if guard_note and items:
                        freshness = "缓存(10m)"
                        status_reason = guard_note
                    elif guard_note and not items:
                        status_reason = guard_note
                except Exception as e:
                    freshness, status_reason = _classify_error_reason(key, e)
                    log.debug("热股源 [%s] 采集异常: %s", label, e)

                if items:
                    stored[key] = {"captured_at": now_str, "items": items}
                    changed = True
                elif isinstance(stored.get(key), dict) and stored[key].get("items"):
                    items = stored[key]["items"]
                    captured_at = str(stored[key].get("captured_at") or "--")
                    freshness = "最近快照"
                    if not status_reason:
                        status_reason = f"当前源不可用，展示 {captured_at[11:16] or captured_at} 快照"
                else:
                    if freshness == "实时":
                        freshness = "暂不可用"
                    if not status_reason:
                        status_reason = "暂无可用数据"

                platform_results[key] = {
                    "key": key,
                    "label": label,
                    "freshness": freshness,
                    "status_reason": status_reason,
                    "captured_at": captured_at,
                    "count": len(items),
                    "items": items,
                }

        if changed:
            set_setting(HOT_SNAPSHOT_KEY, stored)

        # 计算跨平台交集得分
        agg: dict[str, dict[str, Any]] = {}
        for key, label, _ in _PLATFORM_FETCHERS:
            p_node = platform_results.get(key) or {}
            for item in (p_node.get("items") or [])[:20]:
                code = item["code"]
                entry = agg.setdefault(code, {
                    "code": code,
                    "name": item.get("name") or code,
                    "price": item.get("price"),
                    "pct": item.get("pct"),
                    "platforms": [],
                    "score": 0.0,
                })
                if entry["name"] == code and item.get("name"):
                    entry["name"] = item["name"]
                if entry["price"] is None and item.get("price") is not None:
                    entry["price"] = item["price"]
                if entry["pct"] is None and item.get("pct") is not None:
                    entry["pct"] = item.get("pct")
                rk = int(item.get("rank") or 20)
                entry["platforms"].append({"key": key, "label": label, "rank": rk})
                entry["score"] += max(1.0, 26.0 - rk)

        ranked = sorted(
            agg.values(),
            key=lambda x: (len(x["platforms"]), x["score"]),
            reverse=True,
        )[:limit]

        # 用腾讯批量行情统一补齐 top10 及各平台子榜缺失的最新实时价格与涨跌幅
        need_codes: list[str] = [x["code"] for x in ranked]
        for v in platform_results.values():
            for it in (v.get("items") or [])[:10]:
                if it.get("pct") is None or it.get("price") is None:
                    need_codes.append(it["code"])
        need_codes = list(dict.fromkeys(need_codes))

        if need_codes:
            try:
                qdf = source.spot_quotes(need_codes)
                if qdf is not None and not qdf.empty:
                    qmap = {str(r["code"]).zfill(6): r for _, r in qdf.iterrows()}
                    for x in ranked:
                        qr = qmap.get(x["code"])
                        if qr is not None:
                            if qr.get("name"):
                                x["name"] = str(qr["name"])
                            x["price"] = safe_round(qr.get("price"), 2)
                            x["pct"] = safe_round(qr.get("pct"), 2)
                    for v in platform_results.values():
                        for it in (v.get("items") or [])[:10]:
                            qr = qmap.get(it["code"])
                            if qr is not None:
                                if it.get("price") is None and qr.get("price") is not None:
                                    it["price"] = safe_round(qr.get("price"), 2)
                                if it.get("pct") is None and qr.get("pct") is not None:
                                    it["pct"] = safe_round(qr.get("pct"), 2)
            except Exception:
                pass

        for idx, x in enumerate(ranked, start=1):
            x["agg_rank"] = idx
            x["platform_count"] = len(x["platforms"])
            x["score"] = round(x["score"], 1)

        live_cnt = sum(1 for v in platform_results.values() if v["freshness"] in ("实时", "缓存(10m)"))
        return clean_json({
            "updated_at": now_str,
            "live_platforms": live_cnt,
            "total_platforms": len(_PLATFORM_FETCHERS),
            "platforms": [
                {
                    "key": v["key"],
                    "label": v["label"],
                    "freshness": v["freshness"],
                    "status_reason": v["status_reason"],
                    "captured_at": v["captured_at"],
                    "count": v["count"],
                    "items": (v.get("items") or [])[:10],
                }
                for v in platform_results.values()
            ],
            "top10": ranked,
        })

    if not force:
        cached_val = cache.get("cockpit:hot_agg_v1")
        if isinstance(cached_val, dict) and (cached_val.get("live_platforms") or 0) > 0:
            return cached_val

    res = _compute()
    if (res.get("live_platforms") or 0) > 0:
        cache.set("cockpit:hot_agg_v1", res, ttl=EM_HOT_CACHE_TTL)
    return res
