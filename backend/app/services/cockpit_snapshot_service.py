"""盘中看盘驾驶舱（Cockpit）后台快照物化直出、降级容灾与轻量 AI 简评状态服务。

核心设计：
1. 内存快照直出：默认参数请求直接从内存深拷贝/组装返回，端到端 P99 < 50ms，不触发 10+ 外部行情爬取。
2. 磁盘原子持久化与冷启动：每次有效刷新原子写入 `data/cache/cockpit_latest_snapshot.json`；
   服务重启时毫秒级预热内存，若已过期则标记 `disk_cold_start` + `stale=True` 并异步热刷新。
3. 交易时段智能调度：仅在交易日盘中活跃窗口（09:15~11:33、12:58~15:05）每 20s 单飞刷新；
   午休/盘后/周末/节假日停止高频轮询，仅在缺少最新交易日收盘快照时补刷 1 次。
4. 上游异常优雅降级：上游挂了或返回空行情时绝不覆盖已有有效快照，而是保留最近有效快照并标记
   `stale=True`、`snapshot_source="degraded_fallback"`。
5. 轻量 `GET /api/intraday/cockpit/ai-brief`：仅基于当前快照更新 `instant_brief` 与 `ai_pending`，不重拉行情。
"""
from __future__ import annotations

import copy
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
_refresh_lock = threading.Lock()
_stop_event = threading.Event()
_bg_thread: threading.Thread | None = None

# key: (symbol, round(threshold_pct, 3)) -> entry dict
_memory_snapshots: dict[tuple[str, float], dict[str, Any]] = {}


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
    """智能时段调度决策：返回 (是否应触发刷新, 原因说明)。

    - 交易日盘中活跃窗口（09:15~11:33、12:58~15:05）：距上次刷新 >= interval_sec 则刷新；
    - 午间休市 / 盘后 / 周末 / 法定节假日：停止高频轮询，仅当尚无最新基准交易日快照或
      盘后（>=15:05）快照生成时间早于 15:01 时补刷定格 1 次，之后进入休眠。
    """
    now = now or datetime.now()
    if is_active_trading_window(now):
        elapsed = now.timestamp() - last_refresh_ts if last_refresh_ts > 0 else interval_sec + 1.0
        if elapsed >= interval_sec or not last_as_of:
            return True, "intraday_active_window"
        return False, "intraday_within_interval"

    # 非盘中活跃窗口（午休 / 盘前 / 盘后 / 周末 / 节假日）
    bench_td = latest_trade_date(now=now)
    if not last_as_of or not last_curve_date:
        return True, "missing_snapshot"
    if last_curve_date < bench_td:
        return True, "stale_trade_date"

    today_str = now.strftime("%Y-%m-%d")
    hm = now.hour * 100 + now.minute
    if is_trade_date(today_str) and hm >= 1505 and last_curve_date == today_str:
        # 盘后检查是否已有收盘后（>=15:01）定格快照
        try:
            as_of_dt = datetime.strptime(last_as_of[:19], "%Y-%m-%d %H:%M:%S")
            if as_of_dt.strftime("%Y-%m-%d") == today_str and (as_of_dt.hour * 100 + as_of_dt.minute) < 1501:
                return True, "post_close_finalize"
        except Exception:
            pass

    return False, "market_idle_cached"


def _is_valid_cockpit_payload(payload: Any) -> bool:
    """校验快照核心行情是否有效，防止上游异常返回空壳覆盖有效快照。"""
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
    """临时文件 + os.replace 原子落盘，兼容多 worker 安全读取。"""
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

    with _refresh_lock:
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
                return _attach_meta(
                    existing["data"],
                    as_of=str(existing.get("as_of") or ""),
                    stale=True,
                    stale_reason=reason,
                    snapshot_source="degraded_fallback",
                )
            raise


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

    # 内存与磁盘均无快照（首次冷启动）：同步构建一次
    return refresh_cockpit_snapshot(
        symbol=symbol,
        threshold_pct=threshold_pct,
        force_upstream=False,
        disk_path=disk_path,
    )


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

    return {
        "ai_pending": ai_pending,
        "instant_brief": instant_brief,
        "as_of": str(entry.get("as_of") or ""),
    }


def _rebuild_instant_brief_for_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """基于快照数据无外网调用重新组装完整 instant_brief（含最新 wechat_flash_text 与 afternoon_watchpoints）。"""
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
    """用户手动定格盘中快照后，毫秒级同步到内存快照并原子落盘。"""
    default_key = _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)
    default_entry_to_write: dict[str, Any] | None = None
    with _state_lock:
        for key, entry in _memory_snapshots.items():
            data = entry.get("data")
            if isinstance(data, dict):
                cd = curve_date or str(data.get("curve_date") or "")
                if cd:
                    data["saved_snapshots"] = list_intraday_snapshots(cd)
                if key == default_key:
                    default_entry_to_write = copy.deepcopy(entry)
    if default_entry_to_write is not None:
        _atomic_write_disk(default_entry_to_write, path=disk_path)


def sync_ai_brief_to_memory(ai_res: dict[str, Any], disk_path: Path | None = None) -> None:
    """用户手动生成 AI 盘中简评后，重建完整 instant_brief（含 wechat_flash_text/afternoon_watchpoints）并原子落盘。"""
    if not isinstance(ai_res, dict):
        return
    default_key = _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)
    default_entry_to_write: dict[str, Any] | None = None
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
                if key == default_key:
                    default_entry_to_write = copy.deepcopy(entry)
    if default_entry_to_write is not None:
        _atomic_write_disk(default_entry_to_write, path=disk_path)


def sync_scenarios_to_memory(curve_date: str, saved: dict[str, Any], disk_path: Path | None = None) -> None:
    """用户手动编辑盘中定调/观察信号后，重建完整 instant_brief（含 wechat_flash_text/afternoon_watchpoints）并原子落盘。"""
    if not isinstance(saved, dict):
        return
    default_key = _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)
    default_entry_to_write: dict[str, Any] | None = None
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
                if key == default_key:
                    default_entry_to_write = copy.deepcopy(entry)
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


def _bg_refresh_loop() -> None:
    while not _stop_event.is_set():
        try:
            key = _cache_key(DEFAULT_SYMBOL, DEFAULT_THRESHOLD)
            with _state_lock:
                entry = _memory_snapshots.get(key)
            need, _ = should_refresh_now(
                now=datetime.now(),
                last_as_of=entry.get("as_of") if entry else None,
                last_curve_date=entry.get("curve_date") if entry else None,
                last_refresh_ts=float(entry.get("refreshed_ts") or 0.0) if entry else 0.0,
            )
            if need:
                _safe_bg_refresh()
        except Exception as e:  # noqa: BLE001
            log.debug("cockpit 后台调度循环异常: %s", e)
        _stop_event.wait(IDLE_POLL_SLEEP_SEC)


def start_cockpit_refresher() -> None:
    """FastAPI lifespan 启动时：预热磁盘快照并启动守护刷新线程。"""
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

    if _bg_thread is None or not _bg_thread.is_alive():
        _bg_thread = threading.Thread(target=_bg_refresh_loop, name="cockpit-snapshot-refresher", daemon=True)
        _bg_thread.start()


def stop_cockpit_refresher() -> None:
    """FastAPI lifespan 关闭时优雅停止后台刷新线程。"""
    _stop_event.set()
    if _bg_thread is not None and _bg_thread.is_alive():
        _bg_thread.join(timeout=2.0)


def reset_memory_snapshots_for_test() -> None:
    """仅供自动化测试重置内存快照状态。"""
    with _state_lock:
        _memory_snapshots.clear()
