"""多平台热股交集聚合引擎（保留多平台结构 · 状态透明 · 东财直连榜单免 push2 限流）。

并发采集多平台实时榜单：
1. 同花顺热榜（dq.10jqka.com.cn）—— 读取本地数据库配置 ths_hot_cookie
2. 东财人气榜（emappdata.eastmoney.com/stockrank/getAllCurrentList）—— 直连东财官方榜单接口拿纯正排名，剥离 push2 行情限流点
3. 东财飙升榜（emappdata.eastmoney.com/stockrank/getAllHisRcList）—— 直连东财官方榜单接口拿纯正排名，剥离 push2 行情限流点
4. 雪球热议榜（xueqiu.com）—— 未配置 Cookie 报错时明确标注「需Cookie」
5. 百度股市通热搜（finance.pae.baidu.com）—— 接口返回结构异常时明确标注「接口异常」
6. 新浪财经活跃榜（vip.stock.finance.sina.com.cn）

按「上榜平台数量（交集共振） + 平均排名分」计算全市场热股 TOP 10，并由腾讯批量实时行情统一补齐现价与涨跌幅。
"""
from __future__ import annotations

import concurrent.futures
import logging
import re
import time
from datetime import datetime
from typing import Any

from .http_pool import get_http_client

from ..datasource.akshare_source import source, tracked_call
from ..db import get_setting, set_setting
from ..market_store import market_store
from . import cache
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

HOT_SNAPSHOT_KEY = "multi_platform_hot_snapshots_v1"
EM_HOT_CACHE_TTL = 600  # 东财热榜默认缓存 10 分钟
EM_FORCE_MIN_INTERVAL = 60  # 手动强制刷新时，东财热榜至少间隔 1 分钟才重拉
_LAST_EM_FETCH_TS = {"em_rank": 0.0, "em_up": 0.0}
XQ_HOT_CACHE_TTL = 300  # 雪球热议默认缓存 5 分钟，降低 Token 触发风控概率
XQ_FORCE_MIN_INTERVAL = 60  # 手动强制刷新时，雪球热议至少间隔 1 分钟才重拉
_LAST_XQ_FETCH_TS = {"xq_tweet": 0.0}
XQ_HOT_API_URL = "https://stock.xueqiu.com/v5/stock/hot_stock/list.json"

EM_APPDATA_BASE = "https://emappdata.eastmoney.com/stockrank"
EM_APPDATA_GLOBAL_ID = "786e4c21-70dc-435a-93bb-38"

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
    resp = get_http_client().get(THS_HOT_URL, params=params, headers=headers, timeout=8.0)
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


def _fetch_emappdata_list(endpoint: str, rank_field: str, track_label: str) -> list[dict[str, Any]]:
    """直连东财股吧人气榜单官方接口（emappdata.eastmoney.com），彻底避开 push2 行情网关限流。"""
    def _do_post() -> list[dict[str, Any]]:
        url = f"{EM_APPDATA_BASE}/{endpoint}"
        payload = {
            "appId": "appId01",
            "globalId": EM_APPDATA_GLOBAL_ID,
            "marketType": "",
            "pageNo": 1,
            "pageSize": 25,
        }
        headers = {
            "User-Agent": THS_UA,
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://guba.eastmoney.com/rank/",
            "Origin": "https://guba.eastmoney.com",
        }
        resp = get_http_client().post(url, json=payload, headers=headers, timeout=8.0)
        resp.raise_for_status()
        data_json = resp.json()
        rows = data_json.get("data")
        return rows if isinstance(rows, list) else []

    raw_rows = tracked_call(track_label, _do_post, push2=False, retries=1) or []
    if not raw_rows:
        return []

    codes: list[str] = []
    parsed: list[tuple[int, str]] = []
    for idx, r in enumerate(raw_rows[:25], start=1):
        code = _norm_code(r.get("sc"))
        if not code:
            continue
        raw_rk = r.get(rank_field)
        try:
            rk_int = int(raw_rk) if raw_rk is not None else idx
        except Exception:
            rk_int = idx
        codes.append(code)
        parsed.append((rk_int, code))

    name_map: dict[str, str] = {}
    try:
        name_map = market_store.get_stock_names(codes)
    except Exception:
        name_map = {}

    return [
        {
            "rank": rk_int,
            "code": code,
            "name": name_map.get(code) or code,
            "price": None,
            "pct": None,
        }
        for rk_int, code in parsed
    ]


def _fetch_em_hot_rank() -> list[dict[str, Any]]:
    return _fetch_emappdata_list("getAllCurrentList", "rk", "热股人气榜(东财)")


def _fetch_em_hot_up() -> list[dict[str, Any]]:
    return _fetch_emappdata_list("getAllHisRcList", "hrcrk", "热股飙升榜(东财)")


def _extract_xq_token_cookie(raw_cookie: str) -> str:
    """从完整 Cookie 中提取干净的 xq_a_token，规避过期附属 Cookie 污染。"""
    m = re.search(r"(?:^|;\s*)(xq_a_token=[^;]+)", raw_cookie or "")
    return m.group(1).strip() if m else ""


def _fetch_xq_hot_tweet() -> list[dict[str, Any]]:
    """直连雪球行情 API 子域热股榜，绕开主站阿里云 WAF 安全验证页，并支持精简令牌自愈重试与非 JSON 风控识别。"""
    cookie = str(get_setting("xq_hot_cookie", "") or "").strip()
    if not cookie:
        raise CookieRequiredError("雪球热议 Cookie 未配置")

    params = {"size": "25", "_type": "12", "type": "12"}
    client = get_http_client(follow_redirects=True)

    def _request_once(ck: str):
        headers = {
            "User-Agent": THS_UA,
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://xueqiu.com/hq",
            "Cookie": ck,
        }
        return client.get(XQ_HOT_API_URL, params=params, headers=headers, timeout=8.0)

    resp = _request_once(cookie)
    if resp.status_code in (400, 401, 403):
        clean_tok = _extract_xq_token_cookie(cookie)
        if clean_tok and clean_tok != cookie:
            resp = _request_once(clean_tok)

    if resp.status_code in (400, 401, 403):
        err_desc = ""
        try:
            err_desc = str((resp.json() or {}).get("error_description") or "")
        except Exception:
            pass
        raise CookieRequiredError(f"雪球热议 Cookie 已失效（HTTP {resp.status_code}{('：' + err_desc) if err_desc else ''}）")

    resp.raise_for_status()
    ctype = str(resp.headers.get("content-type") or "").lower()
    body_head = (resp.text or "").lstrip()[:120].lower()
    if "text/html" in ctype or body_head.startswith("<!doctype html") or body_head.startswith("<html"):
        raise CookieRequiredError("雪球接口触发安全验证，请更新雪球 Cookie（xq_a_token）")

    try:
        payload = resp.json()
    except ValueError as exc:
        raise CookieRequiredError(f"雪球返回非 JSON 响应（可能 Cookie 失效或风控）：{exc}") from exc

    data_node = payload.get("data") or {}
    lst = data_node.get("items") or data_node.get("list") or []
    if not isinstance(lst, list) or not lst:
        msg = str(payload.get("error_description") or "")
        if msg or payload.get("error_code"):
            raise CookieRequiredError(f"雪球接口鉴权或风控受限：{msg or payload.get('error_code')}")
        return []

    out: list[dict[str, Any]] = []
    for idx, it in enumerate(lst[:25], start=1):
        code = _norm_code(it.get("symbol") or it.get("code"))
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
    client = get_http_client(follow_redirects=True)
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
        resp = client.get(url, params=params, headers=headers, timeout=8.0)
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
    resp = get_http_client(follow_redirects=True).get(url, params=params, headers=headers, timeout=8.0)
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
        if any(k in err_name or k in err_msg for k in ("RateLimit", "限流", "冷却", "RemoteDisconnected", "ProxyError")):
            return "限流冷却", "触发东财高频限流，已保护性暂停请求"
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


def _fetch_platform_with_guard(
    key: str,
    fn: Any,
    stored: dict[str, Any],
    force: bool = False,
) -> tuple[list[dict[str, Any]], str | None]:
    """东财源常规命中 10 分钟缓存、手动强刷遵循最小间隔，其余各源纳入统一健康度追踪。"""
    label_map = {
        "ths_hot": "热股榜(同花顺)",
        "xq_tweet": "热议榜(雪球)",
        "baidu_hot": "股市热搜(百度)",
        "sina_hot": "活跃换手榜(新浪)",
    }
    if key.startswith("em_"):
        now_ts = time.time()
        cached_node = cache.get(f"hot_src:{key}")
        if cached_node is not None:
            if not force:
                return cached_node, "东财10分钟缓存保护中"
            if (now_ts - _LAST_EM_FETCH_TS.get(key, 0.0)) < EM_FORCE_MIN_INTERVAL:
                return cached_node, "东财1分钟防刷保护中"
        try:
            items = fn() or []
            if items:
                _LAST_EM_FETCH_TS[key] = now_ts
                cache.set(f"hot_src:{key}", items, EM_HOT_CACHE_TTL)
            return items, None
        except Exception as e:
            return [], _classify_error_reason(key, e)[1]
    if key == "xq_tweet":
        now_ts = time.time()
        cached_node = cache.get("hot_src:xq_tweet")
        if cached_node is not None:
            if not force:
                return cached_node, "雪球5分钟缓存保护中"
            if (now_ts - _LAST_XQ_FETCH_TS.get(key, 0.0)) < XQ_FORCE_MIN_INTERVAL:
                return cached_node, "雪球1分钟防刷保护中"
        items = tracked_call(label_map[key], fn, retries=0) or []
        if items:
            _LAST_XQ_FETCH_TS[key] = now_ts
            cache.set("hot_src:xq_tweet", items, XQ_HOT_CACHE_TTL)
        return items, None
    t_name = label_map.get(key)
    if t_name:
        items = tracked_call(t_name, fn, retries=0) or []
    else:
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
        fresh_keys: set[str] = set()

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            futs = {
                key: (label, pool.submit(_fetch_platform_with_guard, key, fn, stored, force))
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
                        freshness = "缓存(5m)" if key == "xq_tweet" else "缓存(10m)"
                        status_reason = guard_note
                    elif guard_note and not items:
                        status_reason = guard_note
                except Exception as e:
                    freshness, status_reason = _classify_error_reason(key, e)
                    log.debug("热股源 [%s] 采集异常: %s", label, e)

                if items:
                    fresh_keys.add(key)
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

        # 用腾讯批量行情统一补齐 top10 及各平台子榜（含东财直连榜单）的最新实时简称、价格与涨跌幅
        need_codes: list[str] = [x["code"] for x in ranked]
        for v in platform_results.values():
            for it in (v.get("items") or [])[:25]:
                if it.get("pct") is None or it.get("price") is None or it.get("name") == it.get("code"):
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
                    for k, v in platform_results.items():
                        for it in (v.get("items") or [])[:25]:
                            qr = qmap.get(it["code"])
                            if qr is not None:
                                if (not it.get("name") or it.get("name") == it["code"]) and qr.get("name"):
                                    it["name"] = str(qr["name"])
                                if it.get("price") is None and qr.get("price") is not None:
                                    it["price"] = safe_round(qr.get("price"), 2)
                                if it.get("pct") is None and qr.get("pct") is not None:
                                    it["pct"] = safe_round(qr.get("pct"), 2)
                        if k.startswith("em_") and k in fresh_keys and v.get("freshness") == "实时" and v.get("items"):
                            cache.set(f"hot_src:{k}", v["items"], EM_HOT_CACHE_TTL)
            except Exception:
                pass

        if fresh_keys:
            for k in fresh_keys:
                v = platform_results[k]
                stored[k] = {"captured_at": now_str, "items": v["items"]}
            set_setting(HOT_SNAPSHOT_KEY, stored)

        for idx, x in enumerate(ranked, start=1):
            x["agg_rank"] = idx
            x["platform_count"] = len(x["platforms"])
            x["score"] = round(x["score"], 1)

        live_cnt = sum(1 for v in platform_results.values() if v["freshness"] == "实时" or str(v["freshness"]).startswith("缓存"))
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
