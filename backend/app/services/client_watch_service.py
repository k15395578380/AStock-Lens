"""客户看盘终端：自选股与持仓/预警服务端持久化、SSE 秒级增量行情推送、本地零外传依赖度埋点与预警评估。

设计原则：
1. 数据源专一：严格复用现有 `source.spot_quotes()` 腾讯实时行情源，不新增或混拼数据源。
2. 数据零丢失：服务端 `settings`（SQLite WAL）持久化 `client_watchlist_v1`，前端 `localStorage` 保留双写备份；
   首次启动若服务端未初始化而浏览器已有自选，无缝自动迁移入库。
3. 合规边界：价格预警文案严格陈述客观事实（如「价格触及设定高价线 X 元」），不含任何买卖操作建议。
4. 本地隐私埋点：仅在本地 `settings` 按自然日聚合记录打开次数、预警触发数、停留秒数与自选数，零外传。
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from typing import Any, Iterator

from ..db import get_setting, set_setting
from . import cache
from .market_calendar import market_phase_label

log = logging.getLogger(__name__)

WATCHLIST_SETTING_KEY = "client_watchlist_v1"
TELEMETRY_SETTING_KEY = "client_watch_telemetry_v1"
ALERT_FIRED_SETTING_KEY = "client_watch_alerts_fired_v1"

DEFAULT_PRESET_ITEMS: list[dict[str, Any]] = [
    {"code": "300750", "name": "宁德时代"},
    {"code": "688981", "name": "中芯国际"},
    {"code": "688041", "name": "海光信息"},
    {"code": "300308", "name": "中际旭创"},
    {"code": "002475", "name": "立讯精密"},
]

_CODE_RE = re.compile(r"(\d{6})")


def parse_watch_codes(codes: str | list[str] | None, max_count: int = 30) -> list[str]:
    parsed: list[str] = []
    seen: set[str] = set()
    parts: list[str]
    if isinstance(codes, list):
        parts = [str(x or "") for x in codes]
    else:
        parts = re.split(r"[\s,，;；]+", str(codes or ""))
    for part in parts:
        m = _CODE_RE.search(part)
        if m:
            c = m.group(1)
            if c not in seen:
                seen.add(c)
                parsed.append(c)
        if len(parsed) >= max_count:
            break
    return parsed


def _to_pos_num(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        f = float(val)
        if f != f or f < 0:
            return None
        return round(f, 4)
    except Exception:
        return None


def sanitize_watch_items(raw_items: Any, max_count: int = 60) -> list[dict[str, Any]]:
    if not isinstance(raw_items, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        m = _CODE_RE.search(str(raw.get("code") or ""))
        if not m:
            continue
        code = m.group(1)
        if code in seen:
            continue
        seen.add(code)
        item: dict[str, Any] = {
            "code": code,
            "name": str(raw.get("name") or code).strip()[:32] or code,
            "cost": _to_pos_num(raw.get("cost")),
            "shares": _to_pos_num(raw.get("shares")),
            "alertHigh": _to_pos_num(raw.get("alertHigh")),
            "alertLow": _to_pos_num(raw.get("alertLow")),
        }
        out.append(item)
        if len(out) >= max_count:
            break
    return out


def get_persisted_watchlist() -> dict[str, Any]:
    """读取服务端持久化的自选池；返回 initialized 标记以便前端首次将 localStorage 存量平滑迁移入库。"""
    saved = get_setting(WATCHLIST_SETTING_KEY, None)
    if isinstance(saved, dict) and isinstance(saved.get("items"), list):
        items = sanitize_watch_items(saved.get("items"))
        return {
            "ok": True,
            "initialized": True,
            "updated_at": str(saved.get("updated_at") or ""),
            "items": items,
        }
    return {
        "ok": True,
        "initialized": False,
        "updated_at": "",
        "items": list(DEFAULT_PRESET_ITEMS),
    }


def save_persisted_watchlist(raw_items: Any, *, migrate_only: bool = False) -> dict[str, Any]:
    """保存自选池与持仓/预警配置；migrate_only=True 时仅在服务端尚未初始化时写入，防止覆盖已有服务端数据。"""
    if migrate_only:
        cur = get_setting(WATCHLIST_SETTING_KEY, None)
        if isinstance(cur, dict) and isinstance(cur.get("items"), list):
            return {
                "ok": True,
                "initialized": True,
                "migrated": False,
                "updated_at": str(cur.get("updated_at") or ""),
                "items": sanitize_watch_items(cur.get("items")),
            }

    items = sanitize_watch_items(raw_items)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    record = {
        "items": items,
        "updated_at": now_str,
    }
    set_setting(WATCHLIST_SETTING_KEY, record)
    record_watch_telemetry("watchlist_sync", watchlist_count=len(items))
    return {
        "ok": True,
        "initialized": True,
        "migrated": bool(migrate_only),
        "updated_at": now_str,
        "items": items,
    }


def evaluate_price_alerts(
    watchlist: list[dict[str, Any]],
    quotes_by_code: dict[str, dict[str, Any]],
    fired_keys: set[str],
    date_str: str | None = None,
) -> list[dict[str, Any]]:
    """纯函数评估价格预警：同一标的同一方向同一设定值每个自然日仅触发 1 次，文案客观无买卖建议。"""
    day = (date_str or datetime.now().strftime("%Y-%m-%d"))[:10]
    triggered: list[dict[str, Any]] = []
    for w in watchlist:
        code = str(w.get("code") or "").strip()
        if not code:
            continue
        q = quotes_by_code.get(code)
        if not q:
            continue
        price = q.get("price")
        if price is None:
            continue
        try:
            px = float(price)
        except Exception:
            continue
        if px <= 0:
            continue

        name = str(q.get("name") or w.get("name") or code).strip()
        high_line = _to_pos_num(w.get("alertHigh"))
        low_line = _to_pos_num(w.get("alertLow"))

        if high_line is not None and high_line > 0 and px >= high_line:
            dedup_key = f"{day}:{code}:high:{high_line:.4f}"
            if dedup_key not in fired_keys:
                fired_keys.add(dedup_key)
                triggered.append({
                    "key": dedup_key,
                    "code": code,
                    "name": name,
                    "direction": "high",
                    "price": round(px, 3),
                    "threshold": high_line,
                    "pct": q.get("pct"),
                    "message": f"{name}({code}) 现价 {px:.2f} 元，已触及设定高价线 {high_line:.2f} 元",
                })

        if low_line is not None and low_line > 0 and px <= low_line:
            dedup_key = f"{day}:{code}:low:{low_line:.4f}"
            if dedup_key not in fired_keys:
                fired_keys.add(dedup_key)
                triggered.append({
                    "key": dedup_key,
                    "code": code,
                    "name": name,
                    "direction": "low",
                    "price": round(px, 3),
                    "threshold": low_line,
                    "pct": q.get("pct"),
                    "message": f"{name}({code}) 现价 {px:.2f} 元，已触及设定低价线 {low_line:.2f} 元",
                })
    return triggered


def fetch_batch_quotes_Snapshot(codes: str | list[str], *, ttl_open: float = 3.0) -> dict[str, Any]:
    """统一批量实时行情获取（腾讯极速源 + SWR 短缓存防并发穿透）。"""
    from ..datasource.akshare_source import is_etf_code, source

    parsed = parse_watch_codes(codes, max_count=30)
    now_str = datetime.now().strftime("%H:%M:%S")
    if not parsed:
        return {"ok": True, "updated_at": now_str, "is_market_open": False, "items": []}

    is_open = bool(market_phase_label().get("is_market_open"))
    ttl = ttl_open if is_open else 120.0
    cache_key = "client:quotes_v1:" + ",".join(sorted(parsed))

    def _fetch() -> list[dict[str, Any]]:
        df = source.spot_quotes(parsed)
        if df is None or df.empty:
            return []
        by_code: dict[str, dict[str, Any]] = {}
        for _, r in df.iterrows():
            c = str(r.get("code") or "").zfill(6)
            px = float(r["price"]) if r.get("price") is not None else None
            pre = float(r["pre_close"]) if r.get("pre_close") is not None else None
            high = float(r["high"]) if r.get("high") is not None else None
            low = float(r["low"]) if r.get("low") is not None else None
            pct = float(r["pct"]) if r.get("pct") is not None else None
            amt = float(r["amount"]) if r.get("amount") is not None else None
            amp = round((high - low) / pre * 100.0, 2) if (high and low and pre and pre > 0) else None
            amt_yi = round(amt / 1e8, 2) if (amt is not None and amt > 0) else None
            by_code[c] = {
                "code": c,
                "name": str(r.get("name") or c).strip(),
                "price": px,
                "pre_close": pre,
                "pct": pct,
                "high": high,
                "low": low,
                "amount_yi": amt_yi,
                "amplitude_pct": amp,
                "is_etf": is_etf_code(c),
            }
        return [by_code[c] for c in parsed if c in by_code]

    try:
        items = cache.cached_swr(cache_key, ttl=ttl, stale_ttl=60 if is_open else 1800, fn=_fetch) or []
    except Exception:
        items = []

    return {
        "ok": True,
        "updated_at": now_str,
        "is_market_open": is_open,
        "items": items,
    }


def stream_watchlist_quotes_sse(
    codes: str | list[str],
    *,
    interval_open_sec: float = 3.0,
    interval_closed_sec: float = 30.0,
    heartbeat_sec: float = 20.0,
    max_events: int | None = None,
) -> Iterator[bytes]:
    """自选股秒级 SSE 增量推送流：首帧推全量 `snapshot`，后续仅在价格/涨跌幅变化时推送 `delta`，空闲发送心跳。"""
    parsed = parse_watch_codes(codes, max_count=30)
    last_by_code: dict[str, dict[str, Any]] = {}
    emitted = 0
    last_emit_ts = 0.0

    while True:
        snap = fetch_batch_quotes_Snapshot(parsed, ttl_open=max(2.0, interval_open_sec - 0.5))
        items: list[dict[str, Any]] = snap.get("items") or []
        is_open = bool(snap.get("is_market_open"))
        now_mono = time.monotonic()

        if emitted == 0:
            for it in items:
                last_by_code[it["code"]] = it
            payload = json.dumps(snap, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            yield b"event: snapshot\ndata: " + payload + b"\n\n"
            emitted += 1
            last_emit_ts = now_mono
        else:
            changed: list[dict[str, Any]] = []
            for it in items:
                c = it["code"]
                prev = last_by_code.get(c)
                if (
                    prev is None
                    or prev.get("price") != it.get("price")
                    or prev.get("pct") != it.get("pct")
                    or prev.get("amount_yi") != it.get("amount_yi")
                ):
                    changed.append(it)
                    last_by_code[c] = it
            if changed:
                delta_obj = {
                    "ok": True,
                    "updated_at": snap.get("updated_at"),
                    "is_market_open": is_open,
                    "items": changed,
                }
                payload = json.dumps(delta_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                yield b"event: delta\ndata: " + payload + b"\n\n"
                emitted += 1
                last_emit_ts = now_mono
            elif (now_mono - last_emit_ts) >= heartbeat_sec:
                yield b": ping\n\n"
                last_emit_ts = now_mono

        if max_events is not None and emitted >= max_events:
            break

        sleep_s = interval_open_sec if is_open else interval_closed_sec
        time.sleep(max(0.5, float(sleep_s)))


def record_watch_telemetry(
    event_type: str,
    *,
    dwell_sec: int = 0,
    watchlist_count: int | None = None,
    alert_count: int = 1,
    date_str: str | None = None,
) -> dict[str, Any]:
    """本地数据库按自然日聚合记录看盘依赖度指标（保留最近 30 天，零外传）。"""
    day = (date_str or datetime.now().strftime("%Y-%m-%d"))[:10]
    store = get_setting(TELEMETRY_SETTING_KEY, None)
    days_map: dict[str, dict[str, Any]] = {}
    if isinstance(store, dict) and isinstance(store.get("days"), dict):
        days_map = dict(store["days"])

    bucket = dict(
        days_map.get(day)
        or {
            "date": day,
            "open_count": 0,
            "alert_triggered_count": 0,
            "dwell_seconds": 0,
            "watchlist_count": 0,
            "updated_at": "",
        }
    )

    et = str(event_type or "").strip().lower()
    if et == "page_open":
        bucket["open_count"] = int(bucket.get("open_count") or 0) + 1
    elif et == "alert_triggered":
        bucket["alert_triggered_count"] = int(bucket.get("alert_triggered_count") or 0) + max(1, int(alert_count))
    elif et == "dwell":
        add_s = max(0, min(3600, int(dwell_sec or 0)))
        bucket["dwell_seconds"] = int(bucket.get("dwell_seconds") or 0) + add_s

    if watchlist_count is not None and watchlist_count >= 0:
        bucket["watchlist_count"] = int(watchlist_count)

    bucket["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    days_map[day] = bucket

    # 仅保留最近 30 个自然日，杜绝无限增长
    sorted_keys = sorted(days_map.keys())
    if len(sorted_keys) > 30:
        for old_k in sorted_keys[:-30]:
            days_map.pop(old_k, None)

    set_setting(TELEMETRY_SETTING_KEY, {"days": days_map})
    return {"ok": True, "today": bucket, "recent_days": [days_map[k] for k in sorted(days_map.keys())[-7:]]}


def get_watch_telemetry_summary(days: int = 14) -> dict[str, Any]:
    store = get_setting(TELEMETRY_SETTING_KEY, None)
    days_map: dict[str, dict[str, Any]] = {}
    if isinstance(store, dict) and isinstance(store.get("days"), dict):
        days_map = store["days"]
    keys = sorted(days_map.keys())[-max(1, min(30, int(days))):]
    series = [days_map[k] for k in keys]
    today_s = datetime.now().strftime("%Y-%m-%d")
    return {
        "ok": True,
        "today": days_map.get(today_s) or {
            "date": today_s,
            "open_count": 0,
            "alert_triggered_count": 0,
            "dwell_seconds": 0,
            "watchlist_count": len(get_persisted_watchlist().get("items") or []),
        },
        "series": series,
    }


def get_watchlist_enrichment(codes: str | list[str]) -> dict[str, Any]:
    """零外网 <10ms 批量读取自选池的双轴研判徽章、安全垫预警带与近5日龙虎榜机构/游资标记。"""
    from datetime import timedelta
    from ..market_store import market_store

    parsed = parse_watch_codes(codes, max_count=60)
    if not parsed:
        return {"ok": True, "items": {}}

    canonicals = [f"A:{c}" for c in parsed]
    dual_map = market_store.get_fundamental_ledger_batch(canonicals, dataset="dual_axis_v1", max_age_hours=2160.0)
    f10_map = market_store.get_fundamental_ledger_batch(canonicals, dataset="deep_f10_v2", max_age_hours=2160.0)

    # 近 7 天龙虎榜机构/游资上榜速查（纯本地 SQLite）
    lhb_hits: dict[str, dict[str, Any]] = {}
    try:
        end_d = datetime.now().strftime("%Y-%m-%d")
        start_d = (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d")
        code_set = set(parsed)
        for day_obj in reversed(market_store.get_lhb_range_summaries(start_d, end_d)):
            d_str = str(day_obj.get("date") or "")
            for rec in (day_obj.get("items") or day_obj.get("stocks") or []):
                if not isinstance(rec, dict):
                    continue
                rc = str(rec.get("code") or "").strip().zfill(6)
                if rc in code_set and rc not in lhb_hits:
                    lhb_hits[rc] = {
                        "date": d_str,
                        "net_buy_yi": rec.get("net_buy_yi") or rec.get("inst_net_yi"),
                        "tag": str(rec.get("seat_tag") or rec.get("reason") or "龙虎榜")[:18],
                    }
    except Exception:
        pass

    out: dict[str, Any] = {}
    for c in parsed:
        canon = f"A:{c}"
        dual_rec = dual_map.get(canon) or {}
        f10_rec = f10_map.get(canon) or {}
        dual_axis = dual_rec.get("dual_axis_score")
        suggested = dual_rec.get("suggested_alerts")
        rf_score = dual_rec.get("red_flag_score")
        if rf_score is None and isinstance(f10_rec.get("three_stmt_raw"), dict):
            rf_score = ((f10_rec["three_stmt_raw"].get("red_flags") or {}).get("health_score"))
        unlocks = f10_rec.get("unlocks") or {}
        has_unlock = bool(dual_rec.get("has_upcoming_6m_unlock") or unlocks.get("has_upcoming_6m"))
        next_unlock = str(dual_rec.get("next_unlock_date") or unlocks.get("next_date") or "")
        if dual_axis or rf_score is not None or has_unlock or c in lhb_hits:
            out[c] = {
                "code": c,
                "dual_axis_score": dual_axis,
                "suggested_alerts": suggested,
                "red_flag_score": rf_score,
                "has_upcoming_6m_unlock": has_unlock,
                "next_unlock_date": next_unlock,
                "lhb_recent": lhb_hits.get(c),
            }
    return {"ok": True, "items": out}


def apply_watchlist_alert(
    code: str,
    *,
    name: str = "",
    alert_low: float | None = None,
    alert_high: float | None = None,
) -> dict[str, Any]:
    """一键将投研测算的安全垫观察带写入服务端持久化自选池（若不在自选池中则自动加入）。"""
    parsed = parse_watch_codes(code, max_count=1)
    if not parsed:
        raise ValueError("无效的 6 位证券代码")
    c = parsed[0]
    low_v = _to_pos_num(alert_low)
    high_v = _to_pos_num(alert_high)
    if low_v is None and high_v is None:
        raise ValueError("请至少提供一个有效的价格观察线")

    cur = get_persisted_watchlist()
    items: list[dict[str, Any]] = list(cur.get("items") or [])
    matched = None
    for it in items:
        if str(it.get("code") or "") == c:
            matched = it
            break
    if matched is None:
        matched = {
            "code": c,
            "name": (str(name or "").strip() or c)[:32],
            "cost": None,
            "shares": None,
            "alertHigh": high_v,
            "alertLow": low_v,
        }
        items.insert(0, matched)
    else:
        if name and (not matched.get("name") or matched.get("name") == c):
            matched["name"] = str(name).strip()[:32]
        if low_v is not None:
            matched["alertLow"] = low_v
        if high_v is not None:
            matched["alertHigh"] = high_v

    saved = save_persisted_watchlist(items, migrate_only=False)
    return {
        "ok": True,
        "code": c,
        "alertLow": matched.get("alertLow"),
        "alertHigh": matched.get("alertHigh"),
        "items": saved.get("items") or items,
    }
