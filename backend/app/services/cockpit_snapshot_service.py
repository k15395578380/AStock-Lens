"""盘中看盘驾驶舱（Cockpit）后台快照物化直出、零拷贝预序列化缓存、降级容灾与轻量 AI 简评状态服务。

Phase 1 极致性能设计：
1. 零拷贝预序列化直出：快照写入时一次性序列化为不可变 `json_bytes` + 预压缩 `gzip_bytes`，
   `GET /api/intraday/cockpit` 零 `deepcopy`、零 JSON 编码、零 GZip 压缩直出，P99 < 0.5ms。
2. 磁盘原子持久化与冷启动：每次有效刷新原子写入 `data/cache/cockpit_latest_snapshot.json`；
   服务重启时毫秒级预热内存并预物化字节缓存。
3. 交易时段智能调度：仅在交易日盘中活跃窗口（09:15~11:33、12:58~15:05）每 20s 单飞刷新；
   午休/盘后/周末/节假日停止高频轮询，仅在缺少最新交易日收盘快照时补刷 1 次。
4. 上游异常优雅降级：上游挂了或返回空行情时绝不覆盖已有有效快照，而是保留最近有效快照并标记
   `stale=True`、`snapshot_source="degraded_fallback"`。
"""
from __future__ import annotations

import copy
import gzip
import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import DATA_DIR
from .intraday_cockpit_service import get_intraday_cockpit
from .intraday_snapshot_service import build_intraday_instant_brief, list_intraday_snapshots
from .market_calendar import is_trade_date, latest_trade_date

log = logging.getLogger(__name__)

DEFAULT_SYMBOL = "sh000001"
DEFAULT_THRESHOLD = 0.25
ACTIVE_REFRESH_INTERVAL_SEC = 20.0
IDLE_POLL_SLEEP_SEC = 5.0
SNAPSHOT_DISK_PATH = DATA_DIR / "cache" / "cockpit_latest_snapshot.json"

_state_lock = threading.RLock()
_snapshot_cond = threading.Condition(_state_lock)
_refresh_lock = threading.Lock()
_stop_event = threading.Event()
_bg_thread: threading.Thread | None = None

# key: (symbol, round(threshold_pct, 3)) -> entry dict
_memory_snapshots: dict[tuple[str, float], dict[str, Any]] = {}
# Phase 1 零拷贝预序列化响应缓存：key -> (raw_json_bytes, gzip_json_bytes)
_serialized_snapshots: dict[tuple[str, float], tuple[bytes, bytes]] = {}
# Phase 2 增量 Diff 对比快照字典缓存：key -> payload dict（与 _serialized_snapshots 同版本）
_serialized_payloads: dict[tuple[str, float], dict[str, Any]] = {}
# Phase 2 SSE 推送版本号：每次快照/AI简评/推演更新递增并唤醒全部订阅连接
_snapshot_versions: dict[tuple[str, float], int] = {}
# Phase 3 盘中逻辑证伪触发扫描节流时间戳（最多每 180 秒扫一次）
_last_thesis_check_ts: float = 0.0
THESIS_CHECK_INTERVAL_SEC = 180.0


def _cache_key(symbol: str = DEFAULT_SYMBOL, threshold_pct: float = DEFAULT_THRESHOLD) -> tuple[str, float]:
    return (str(symbol or DEFAULT_SYMBOL).strip(), round(float(threshold_pct), 3))


def is_active_trading_window(now: datetime | None = None) -> bool:
    """判定是否处于交易日盘中活跃刷新窗口（含集合竞价与尾盘缓冲：09:15~11:33、12:58~15:05）。"""
    now = now or datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    if not is_trade_date(today_str):
        return False
    hm = now.hour * 100 + now.minute
    return (915 <= hm <= 1133) or (1258 <= hm <= 1505)


def should_refresh_now(
    now: datetime | None = None,
    last_as_of: str | None = None,
    last_curve_date: str | None = None,
    last_refresh_ts: float = 0.0,
    interval_sec: float = ACTIVE_REFRESH_INTERVAL_SEC,
) -> tuple[bool, str]:
    """智能时段调度决策：返回 (是否应触发刷新, 原因说明)。"""
    now = now or datetime.now()
    if is_active_trading_window(now):
        elapsed = now.timestamp() - last_refresh_ts if last_refresh_ts > 0 else interval_sec + 1.0
        if elapsed >= interval_sec or not last_as_of:
            return True, "intraday_active_window"
        return False, "intraday_within_interval"

    bench_td = latest_trade_date(now=now)
    if not last_as_of or not last_curve_date:
        return True, "missing_snapshot"
    if last_curve_date < bench_td:
        return True, "stale_trade_date"

    today_str = now.strftime("%Y-%m-%d")
    hm = now.hour * 100 + now.minute
    if is_trade_date(today_str) and hm >= 1505 and last_curve_date == today_str:
        try:
            as_of_dt = datetime.strptime(last_as_of[:19], "%Y-%m-%d %H:%M:%S")
            if as_of_dt.strftime("%Y-%m-%d") == today_str and (as_of_dt.hour * 100 + as_of_dt.minute) < 1501:
                return True, "post_close_finalize"
        except Exception:
            pass

    return False, "market_idle_cached"


def _is_valid_cockpit_payload(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    indices_bar = payload.get("indices_bar") or []
    breadth = payload.get("breadth") or {}
    breadth_total = (
        int(breadth.get("up_total") or 0)
        + int(breadth.get("down_total") or 0)
        + int(breadth.get("flat_total") or 0)
    )
    return bool(len(indices_bar) > 0 or breadth_total > 0)


def _atomic_write_disk(entry: dict[str, Any], path: Path | None = None) -> None:
    target = path or SNAPSHOT_DISK_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        raw = json.dumps(entry, ensure_ascii=False, default=str)
        tmp.write_text(raw, encoding="utf-8")
        os.replace(tmp, target)
    except Exception as e:
        log.debug("cockpit 快照落盘跳过: %s", e)
        tmp.unlink(missing_ok=True)


def _load_disk_snapshot(path: Path | None = None) -> dict[str, Any] | None:
    target = path or SNAPSHOT_DISK_PATH
    if not target.exists():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and _is_valid_cockpit_payload(raw.get("data")):
            return raw
    except Exception as e:
        log.debug("cockpit 磁盘快照读取跳过: %s", e)
    return None


def _attach_meta(
    data: dict[str, Any],
    *,
    as_of: str,
    stale: bool,
    stale_reason: str,
    snapshot_source: str,
) -> dict[str, Any]:
    out = copy.deepcopy(data)
    out["as_of"] = as_of
    out["stale"] = bool(stale)
    out["stale_reason"] = str(stale_reason or "")
    out["snapshot_source"] = snapshot_source
    return out


def _materialize_serialized_bytes(
    key: tuple[str, float],
    entry: dict[str, Any],
    snapshot_source: str | None = None,
) -> tuple[bytes, bytes]:
    """一次性预序列化并预压缩为不可变 bytes，读接口零 deepcopy、零 JSON 编码、零 GZip 压缩直出。"""
    data = entry.get("data") or {}
    src = snapshot_source or str(entry.get("snapshot_source") or "memory")
    if src == "live_refresh" and not entry.get("stale"):
        src = "memory"
    payload = {
        **data,
        "as_of": str(entry.get("as_of") or ""),
        "stale": bool(entry.get("stale", False)),
        "stale_reason": str(entry.get("stale_reason") or ""),
        "snapshot_source": src,
    }
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, compresslevel=1)
    with _snapshot_cond:
        _serialized_snapshots[key] = (raw_bytes, gz_bytes)
        _serialized_payloads[key] = payload
        _snapshot_versions[key] = _snapshot_versions.get(key, 0) + 1
        _snapshot_cond.notify_all()
    return raw_bytes, gz_bytes


def refresh_cockpit_snapshot(
    *,
    symbol: str = DEFAULT_SYMBOL,
    threshold_pct: float = DEFAULT_THRESHOLD,
    force_upstream: bool = False,
    disk_path: Path | None = None,
) -> dict[str, Any]:
    """执行一次上游采集刷新（带单飞锁）；失败时保留旧有效快照并标记降级。"""
    key = _cache_key(symbol, threshold_pct)
    is_default = key == _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)

    acquired = _refresh_lock.acquire(timeout=25.0)
    if not acquired:
        log.warning("cockpit 等待 _refresh_lock 超时（>25s），返回最近有效降级快照")
        with _state_lock:
            existing = _memory_snapshots.get(key)
        if existing is None and is_default:
            disk_entry = _load_disk_snapshot(path=disk_path)
            if disk_entry is not None:
                existing = disk_entry
                with _state_lock:
                    _memory_snapshots[key] = existing
        if existing is not None and _is_valid_cockpit_payload(existing.get("data")):
            reason = "后台行情刷新忙碌或超时，当前展示最近有效快照"
            return _attach_meta(
                existing["data"],
                as_of=str(existing.get("as_of") or ""),
                stale=True,
                stale_reason=reason,
                snapshot_source="degraded_fallback",
            )
        raise RuntimeError("行情刷新繁忙或超时，请稍后重试")

    try:
        try:
            fresh = get_intraday_cockpit(
                symbol=symbol,
                threshold_pct=threshold_pct,
                force=force_upstream,
            )
            if not _is_valid_cockpit_payload(fresh):
                raise RuntimeError("上游返回空行情快照（indices_bar 与 breadth 均为空）")

            as_of = str(fresh.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            entry = {
                "data": fresh,
                "as_of": as_of,
                "curve_date": str(fresh.get("curve_date") or ""),
                "refreshed_ts": time.time(),
                "stale": False,
                "stale_reason": "",
                "snapshot_source": "live_refresh",
            }
            with _state_lock:
                _memory_snapshots[key] = entry
            _materialize_serialized_bytes(key, entry, snapshot_source="memory")
            if is_default:
                _atomic_write_disk(entry, path=disk_path)
            return _attach_meta(
                fresh,
                as_of=as_of,
                stale=False,
                stale_reason="",
                snapshot_source="live_refresh",
            )
        except Exception as e:  # noqa: BLE001
            log.warning("cockpit 快照刷新失败，尝试优雅降级: %s", e)
            with _state_lock:
                existing = _memory_snapshots.get(key)
            if existing is None and is_default:
                disk_entry = _load_disk_snapshot(path=disk_path)
                if disk_entry is not None:
                    existing = disk_entry
                    with _state_lock:
                        _memory_snapshots[key] = existing

            if existing is not None and _is_valid_cockpit_payload(existing.get("data")):
                reason = "上游数据源异常，当前展示最近有效快照"
                with _state_lock:
                    existing["stale"] = True
                    existing["stale_reason"] = reason
                    existing["snapshot_source"] = "degraded_fallback"
                _materialize_serialized_bytes(key, existing, snapshot_source="degraded_fallback")
                return _attach_meta(
                    existing["data"],
                    as_of=str(existing.get("as_of") or ""),
                    stale=True,
                    stale_reason=reason,
                    snapshot_source="degraded_fallback",
                )
            raise
    finally:
        _refresh_lock.release()


def get_cockpit_snapshot(
    *,
    symbol: str = DEFAULT_SYMBOL,
    threshold_pct: float = DEFAULT_THRESHOLD,
    force: bool = False,
    disk_path: Path | None = None,
) -> dict[str, Any]:
    """对外主入口：优先毫秒级返回内存/冷启动快照；`force=True` 时触发刷新并在异常时优雅降级。"""
    if force:
        return refresh_cockpit_snapshot(
            symbol=symbol,
            threshold_pct=threshold_pct,
            force_upstream=True,
            disk_path=disk_path,
        )

    key = _cache_key(symbol, threshold_pct)
    is_default = key == _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)

    with _state_lock:
        entry = _memory_snapshots.get(key)

    if entry is None and is_default:
        disk_entry = _load_disk_snapshot(path=disk_path)
        if disk_entry is not None:
            now = datetime.now()
            need_refresh, _ = should_refresh_now(
                now=now,
                last_as_of=disk_entry.get("as_of"),
                last_curve_date=disk_entry.get("curve_date"),
                last_refresh_ts=float(disk_entry.get("refreshed_ts") or 0.0),
            )
            disk_entry["stale"] = bool(need_refresh)
            disk_entry["stale_reason"] = "服务冷启动快照，后台正在同步最新行情" if need_refresh else ""
            disk_entry["snapshot_source"] = "disk_cold_start" if need_refresh else "memory"
            with _state_lock:
                _memory_snapshots[key] = disk_entry
                entry = disk_entry
            _materialize_serialized_bytes(key, disk_entry)
            if need_refresh:
                threading.Thread(
                    target=_safe_bg_refresh,
                    kwargs={"symbol": symbol, "threshold_pct": threshold_pct, "disk_path": disk_path},
                    daemon=True,
                ).start()

    if entry is not None and _is_valid_cockpit_payload(entry.get("data")):
        src = str(entry.get("snapshot_source") or "memory")
        if src == "live_refresh" and not entry.get("stale"):
            src = "memory"
        return _attach_meta(
            entry["data"],
            as_of=str(entry.get("as_of") or ""),
            stale=bool(entry.get("stale", False)),
            stale_reason=str(entry.get("stale_reason") or ""),
            snapshot_source=src,
        )

    return refresh_cockpit_snapshot(
        symbol=symbol,
        threshold_pct=threshold_pct,
        force_upstream=False,
        disk_path=disk_path,
    )


def get_cockpit_snapshot_bytes(
    *,
    symbol: str = DEFAULT_SYMBOL,
    threshold_pct: float = DEFAULT_THRESHOLD,
    force: bool = False,
    accept_gzip: bool = True,
    disk_path: Path | None = None,
) -> tuple[bytes, bool]:
    """零拷贝直出接口：直接返回预序列化 bytes（优先返回预压缩 Gzip bytes），P99 < 0.5ms。"""
    key = _cache_key(symbol, threshold_pct)
    if not force:
        with _state_lock:
            pair = _serialized_snapshots.get(key)
        if pair is not None:
            return (pair[1], True) if accept_gzip else (pair[0], False)

    # 冷启动或 force 刷新路径：回落构建并物化字节缓存
    snap = get_cockpit_snapshot(symbol=symbol, threshold_pct=threshold_pct, force=force, disk_path=disk_path)
    with _state_lock:
        pair = _serialized_snapshots.get(key)
    if pair is not None and not force:
        return (pair[1], True) if accept_gzip else (pair[0], False)

    raw_bytes = json.dumps(snap, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    if accept_gzip:
        return gzip.compress(raw_bytes, compresslevel=1), True
    return raw_bytes, False


def get_cockpit_ai_brief_state(
    *,
    symbol: str = DEFAULT_SYMBOL,
    threshold_pct: float = DEFAULT_THRESHOLD,
    disk_path: Path | None = None,
) -> dict[str, Any]:
    """轻量轮询接口：基于当前最新快照刷新 `instant_brief` 与 `ai_pending`，绝不重新抓取行情。"""
    key = _cache_key(symbol, threshold_pct)
    with _state_lock:
        entry = _memory_snapshots.get(key)
    if entry is None and key == _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD):
        entry = _load_disk_snapshot(path=disk_path)
        if entry is not None:
            with _state_lock:
                _memory_snapshots[key] = entry

    if entry is None or not isinstance(entry.get("data"), dict):
        return {"ai_pending": False, "instant_brief": {}, "as_of": ""}

    snap = entry["data"]
    curve_date = str(snap.get("curve_date") or "")
    chart_times = ((snap.get("intraday_chart") or {}).get("times") or [])
    latest_hhmm = str(chart_times[-1]) if chart_times else str(entry.get("as_of") or "")[11:16]
    drivers = snap.get("index_drivers") or {}

    instant_brief = build_intraday_instant_brief(
        curve_date=curve_date,
        latest_hhmm=latest_hhmm,
        indices_bar=snap.get("indices_bar") or [],
        five_gauges=snap.get("five_gauges") or {},
        breadth=snap.get("breadth") or {},
        sector_lifters=drivers.get("sector_lifters") or [],
        sector_draggers=drivers.get("sector_draggers") or [],
        top_lifters=drivers.get("top_lifters") or [],
        top_draggers=drivers.get("top_draggers") or [],
        allow_sync_ai=False,
    )
    ai_pending = bool(instant_brief.get("ai_pending"))
    with _state_lock:
        snap["instant_brief"] = instant_brief
        snap["ai_pending"] = ai_pending
        if key == _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD) and not ai_pending:
            _atomic_write_disk(entry, path=disk_path)
    _materialize_serialized_bytes(key, entry)

    return {
        "ai_pending": ai_pending,
        "instant_brief": instant_brief,
        "as_of": str(entry.get("as_of") or ""),
    }


def _rebuild_instant_brief_for_entry(entry: dict[str, Any]) -> dict[str, Any]:
    snap = entry["data"]
    curve_date = str(snap.get("curve_date") or "")
    chart_times = ((snap.get("intraday_chart") or {}).get("times") or [])
    latest_hhmm = str(chart_times[-1]) if chart_times else str(entry.get("as_of") or "")[11:16]
    drivers = snap.get("index_drivers") or {}
    return build_intraday_instant_brief(
        curve_date=curve_date,
        latest_hhmm=latest_hhmm,
        indices_bar=snap.get("indices_bar") or [],
        five_gauges=snap.get("five_gauges") or {},
        breadth=snap.get("breadth") or {},
        sector_lifters=drivers.get("sector_lifters") or [],
        sector_draggers=drivers.get("sector_draggers") or [],
        top_lifters=drivers.get("top_lifters") or [],
        top_draggers=drivers.get("top_draggers") or [],
        allow_sync_ai=False,
    )


def sync_saved_snapshots_to_memory(curve_date: str | None = None, disk_path: Path | None = None) -> None:
    default_key = _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)
    default_entry_to_write: dict[str, Any] | None = None
    updated_keys: list[tuple[tuple[str, float], dict[str, Any]]] = []
    with _state_lock:
        for key, entry in _memory_snapshots.items():
            data = entry.get("data")
            if isinstance(data, dict):
                cd = curve_date or str(data.get("curve_date") or "")
                if cd:
                    data["saved_snapshots"] = list_intraday_snapshots(cd)
                updated_keys.append((key, entry))
                if key == default_key:
                    default_entry_to_write = copy.deepcopy(entry)
    for k, ent in updated_keys:
        _materialize_serialized_bytes(k, ent)
    if default_entry_to_write is not None:
        _atomic_write_disk(default_entry_to_write, path=disk_path)


def sync_ai_brief_to_memory(ai_res: dict[str, Any], disk_path: Path | None = None) -> None:
    if not isinstance(ai_res, dict):
        return
    default_key = _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)
    default_entry_to_write: dict[str, Any] | None = None
    updated_keys: list[tuple[tuple[str, float], dict[str, Any]]] = []
    with _state_lock:
        for key, entry in _memory_snapshots.items():
            data = entry.get("data")
            if isinstance(data, dict):
                try:
                    ib = _rebuild_instant_brief_for_entry(entry)
                except Exception:
                    ib = data.get("instant_brief") if isinstance(data.get("instant_brief"), dict) else {}
                for k in ("stage_verdict", "key_variables", "watch_signals", "afternoon_watchpoints", "wechat_flash_text"):
                    if ai_res.get(k):
                        ib[k] = ai_res[k]
                ib["ai_pending"] = False
                data["instant_brief"] = ib
                data["ai_pending"] = False
                updated_keys.append((key, entry))
                if key == default_key:
                    default_entry_to_write = copy.deepcopy(entry)
    for k, ent in updated_keys:
        _materialize_serialized_bytes(k, ent)
    if default_entry_to_write is not None:
        _atomic_write_disk(default_entry_to_write, path=disk_path)


def sync_scenarios_to_memory(curve_date: str, saved: dict[str, Any], disk_path: Path | None = None) -> None:
    if not isinstance(saved, dict):
        return
    default_key = _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)
    default_entry_to_write: dict[str, Any] | None = None
    updated_keys: list[tuple[tuple[str, float], dict[str, Any]]] = []
    with _state_lock:
        for key, entry in _memory_snapshots.items():
            data = entry.get("data")
            if isinstance(data, dict) and str(data.get("curve_date") or "") == curve_date:
                try:
                    ib = _rebuild_instant_brief_for_entry(entry)
                except Exception:
                    ib = data.get("instant_brief") if isinstance(data.get("instant_brief"), dict) else {}
                for k in ("stage_verdict", "key_variables", "watch_signals"):
                    if k in saved and saved[k] is not None:
                        ib[k] = saved[k]
                if "watch_signals" in saved and saved["watch_signals"] is not None:
                    ib["afternoon_watchpoints"] = saved["watch_signals"]
                data["instant_brief"] = ib
                updated_keys.append((key, entry))
                if key == default_key:
                    default_entry_to_write = copy.deepcopy(entry)
    for k, ent in updated_keys:
        _materialize_serialized_bytes(k, ent)
    if default_entry_to_write is not None:
        _atomic_write_disk(default_entry_to_write, path=disk_path)


def _safe_bg_refresh(
    *,
    symbol: str = DEFAULT_SYMBOL,
    threshold_pct: float = DEFAULT_THRESHOLD,
    disk_path: Path | None = None,
) -> None:
    try:
        refresh_cockpit_snapshot(
            symbol=symbol,
            threshold_pct=threshold_pct,
            force_upstream=False,
            disk_path=disk_path,
        )
    except Exception as e:  # noqa: BLE001
        log.debug("cockpit 后台刷新跳过: %s", e)


def _maybe_check_thesis_triggers(now_dt: datetime) -> None:
    global _last_thesis_check_ts
    if not is_active_trading_window(now_dt):
        return
    now_ts = time.monotonic()
    if (now_ts - _last_thesis_check_ts) < THESIS_CHECK_INTERVAL_SEC:
        return
    _last_thesis_check_ts = now_ts
    try:
        from .thesis_service import check_and_alert_thesis_triggers

        check_and_alert_thesis_triggers(notify=True)
    except Exception as e:  # noqa: BLE001
        log.debug("盘中逻辑证伪触发扫描跳过: %s", e)


def _bg_refresh_loop() -> None:
    while not _stop_event.is_set():
        try:
            now_dt = datetime.now()
            key = _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)
            with _state_lock:
                entry = _memory_snapshots.get(key)
            need, _ = should_refresh_now(
                now=now_dt,
                last_as_of=entry.get("as_of") if entry else None,
                last_curve_date=entry.get("curve_date") if entry else None,
                last_refresh_ts=float(entry.get("refreshed_ts") or 0.0) if entry else 0.0,
            )
            if need:
                _safe_bg_refresh()
                _maybe_check_thesis_triggers(now_dt)
        except Exception as e:  # noqa: BLE001
            log.debug("cockpit 后台调度循环异常: %s", e)
        _stop_event.wait(IDLE_POLL_SLEEP_SEC)


def start_cockpit_refresher() -> None:
    global _bg_thread
    _stop_event.clear()
    key = _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)
    disk_entry = _load_disk_snapshot()
    if disk_entry is not None:
        need_refresh, _ = should_refresh_now(
            now=datetime.now(),
            last_as_of=disk_entry.get("as_of"),
            last_curve_date=disk_entry.get("curve_date"),
            last_refresh_ts=float(disk_entry.get("refreshed_ts") or 0.0),
        )
        disk_entry["stale"] = bool(need_refresh)
        disk_entry["stale_reason"] = "服务冷启动快照，后台正在同步最新行情" if need_refresh else ""
        disk_entry["snapshot_source"] = "disk_cold_start" if need_refresh else "memory"
        with _state_lock:
            _memory_snapshots[key] = disk_entry
        _materialize_serialized_bytes(key, disk_entry)

    if _bg_thread is None or not _bg_thread.is_alive():
        _bg_thread = threading.Thread(target=_bg_refresh_loop, name="cockpit-snapshot-refresher", daemon=True)
        _bg_thread.start()


def subscribe_cockpit_stream(
    *,
    symbol: str = DEFAULT_SYMBOL,
    threshold_pct: float = DEFAULT_THRESHOLD,
    heartbeat_sec: float = 25.0,
    max_events: int | None = None,
    supports_patch: bool = False,
):
    """Phase 2 SSE 实时推送流：零重编码直出预序列化快照；supports_patch=True 时首帧全量、后续仅推送顶层变更 Diff。"""
    key = _cache_key(symbol, threshold_pct)
    with _state_lock:
        has_bytes = key in _serialized_snapshots
    if not has_bytes:
        try:
            get_cockpit_snapshot_bytes(symbol=symbol, threshold_pct=threshold_pct, force=False, accept_gzip=False)
        except Exception as e:  # noqa: BLE001
            log.debug("SSE 首帧预热失败: %s", e)

    last_ver = -1
    last_payload: dict[str, Any] | None = None
    emitted = 0
    while not _stop_event.is_set():
        payload_bytes: bytes | None = None
        curr_payload: dict[str, Any] | None = None
        cur_ver = last_ver
        with _snapshot_cond:
            cur_ver = _snapshot_versions.get(key, 0)
            pair = _serialized_snapshots.get(key)
            if pair is not None and cur_ver != last_ver:
                payload_bytes = pair[0]
                curr_payload = _serialized_payloads.get(key)
                last_ver = cur_ver
            else:
                _snapshot_cond.wait(timeout=heartbeat_sec)
                if _stop_event.is_set():
                    break
                cur_ver = _snapshot_versions.get(key, 0)
                pair = _serialized_snapshots.get(key)
                if pair is not None and cur_ver != last_ver:
                    payload_bytes = pair[0]
                    curr_payload = _serialized_payloads.get(key)
                    last_ver = cur_ver

        if payload_bytes is not None:
            event_name = b"snapshot"
            out_bytes = payload_bytes
            if supports_patch and last_payload is not None and curr_payload is not None:
                diff = {
                    k: v
                    for k, v in curr_payload.items()
                    if k not in last_payload or last_payload.get(k) != v
                }
                if diff:
                    patch_bytes = json.dumps(diff, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
                    if len(patch_bytes) < int(len(payload_bytes) * 0.65):
                        event_name = b"patch"
                        out_bytes = patch_bytes
                else:
                    continue
            last_payload = curr_payload
            yield b"event: " + event_name + b"\nid: " + str(cur_ver).encode("ascii") + b"\ndata: " + out_bytes + b"\n\n"
            emitted += 1
            if max_events is not None and emitted >= max_events:
                break
        else:
            yield b": ping\n\n"


def stop_cockpit_refresher() -> None:
    _stop_event.set()
    with _snapshot_cond:
        _snapshot_cond.notify_all()
    if _bg_thread is not None and _bg_thread.is_alive():
        _bg_thread.join(timeout=2.0)


def reset_memory_snapshots_for_test() -> None:
    """仅供自动化测试重置内存快照状态。"""
    with _snapshot_cond:
        _memory_snapshots.clear()
        _serialized_snapshots.clear()
        _serialized_payloads.clear()
        _snapshot_versions.clear()
