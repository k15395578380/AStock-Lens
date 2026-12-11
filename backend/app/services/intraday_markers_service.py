"""大盘指数分时走势异动识别与同花顺行业联动时间轴子模块。

设计原则：
1. 不做“拐点”标注，仅在大盘出现明显的短时**同步拉升**或**同步杀跌**时，在分时曲线上打点（精选 3～5 个）。
2. 联动标的纯粹使用**同花顺一级行业**体现“大盘拉升/杀跌时哪个行业跟了”：
   - 盘中每 ~3 分钟静默采集一次同花顺全行业涨跌幅快照序列；
   - 异动发生时，优先对比异动前后最近两次行业快照的区间涨跌幅差值（Δpct），挑出真正同步跟涨/跟跌的同花顺行业 TOP 2～3；
   - 若当日尚无前后区间快照（如盘后首次打开），则按该时刻最接近的同花顺行业领涨/领跌前列兜底。
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any

import pandas as pd

from ..datasource.akshare_source import source
from ..db import get_setting, set_setting
from . import cache
from .utils import safe_round

log = logging.getLogger(__name__)

THS_IND_SERIES_PREFIX = "intraday_ths_ind_series_v1:"
_LAST_SILENT_SAMPLE = {"ts": 0.0}


def _hhmm_to_min(hhmm: str) -> int | None:
    s = str(hhmm or "").strip()
    parts = s.split(":")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1][:2].isdigit():
        return None
    return int(parts[0]) * 60 + int(parts[1][:2])


def _detect_sync_surge_drop_events(
    base_times: list[str],
    base_pcts: list[float | None],
    intraday_series: list[dict[str, Any]] | None = None,
    min_gap_minutes: int = 20,
    max_points: int = 5,
) -> list[dict[str, Any]]:
    """仅识别大盘同步『急速拉升』与『快速杀跌』（取消拐点）。"""
    valid: list[tuple[int, str, float]] = []
    for i, (t, v) in enumerate(zip(base_times, base_pcts)):
        if v is not None:
            valid.append((i, t, float(v)))
    if len(valid) < 12:
        return []

    vals = [x[2] for x in valid]
    day_amp = max(vals) - min(vals)
    surge_th = max(0.20, round(day_amp * 0.22, 3))

    # 提取其余核心宽基指数序列用于“大盘同步”共振校验
    peer_arrays: list[list[float | None]] = []
    for s in (intraday_series or []):
        if s.get("symbol") == "sh000001":
            continue
        arr = s.get("data") or []
        if len(arr) == len(base_times):
            peer_arrays.append(arr)

    events: list[dict[str, Any]] = []
    win = 6
    for k in range(win, len(valid)):
        idx_now, t_now, v_now = valid[k]
        idx_prev, _, v_prev = valid[k - win]
        delta_sh = v_now - v_prev
        if abs(delta_sh) < surge_th:
            continue

        direction = "up" if delta_sh > 0 else "down"
        # 同向共振校验：若有其他宽基指数序列，至少有 1 个同向波动达到阈值 50%
        sync_bonus = 1.0
        if peer_arrays:
            same_dir_cnt = 0
            for parr in peer_arrays:
                pv_now = parr[idx_now]
                pv_prev = parr[idx_prev]
                if pv_now is not None and pv_prev is not None:
                    d_peer = float(pv_now) - float(pv_prev)
                    if (direction == "up" and d_peer >= surge_th * 0.5) or (
                        direction == "down" and d_peer <= -surge_th * 0.5
                    ):
                        same_dir_cnt += 1
            if same_dir_cnt == 0:
                continue
            sync_bonus = 1.0 + 0.15 * same_dir_cnt

        events.append({
            "idx": idx_now,
            "time": t_now,
            "y_pct": round(v_now, 2),
            "direction": direction,
            "tag": "同步拉升" if direction == "up" else "同步杀跌",
            "event_type": "同步拉升" if direction == "up" else "同步杀跌",
            "prominence": abs(delta_sh) * 1.35 * sync_bonus,
        })

    events.sort(key=lambda x: x["idx"])

    spaced: list[dict[str, Any]] = []
    for ev in events:
        em = _hhmm_to_min(ev["time"]) or 0
        if spaced:
            last_m = _hhmm_to_min(spaced[-1]["time"]) or 0
            if (em - last_m) < min_gap_minutes:
                if ev["prominence"] > spaced[-1]["prominence"]:
                    spaced[-1] = ev
                continue
        spaced.append(ev)

    if len(spaced) > max_points:
        top_k = sorted(spaced, key=lambda x: x["prominence"], reverse=True)[:max_points]
        spaced = sorted(top_k, key=lambda x: x["idx"])

    return spaced


def _extract_ths_industry_map(ind_df: pd.DataFrame | None) -> dict[str, float]:
    """从同花顺行业板块表提取 {行业名: 涨跌幅%} 映射。"""
    if ind_df is None or ind_df.empty or "name" not in ind_df.columns or "pct" not in ind_df.columns:
        return {}
    out: dict[str, float] = {}
    for _, r in ind_df.iterrows():
        nm = str(r.get("name") or "").strip()
        pv = safe_round(pd.to_numeric(r.get("pct"), errors="coerce"), 2)
        if nm and pv is not None:
            out[nm] = float(pv)
    return out


def _pick_following_ths_industries(
    ev_time: str,
    direction: str,
    snapshots: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str]:
    """基于前后快照区间增量（Δpct）或最接近时刻快照，选出跟涨/跟跌最明显的同花顺行业 TOP 3。"""
    pm = _hhmm_to_min(ev_time)
    if pm is None or not snapshots:
        return [], "none"

    parsed_snaps: list[tuple[int, dict[str, Any]]] = []
    for s in snapshots:
        sm = _hhmm_to_min(str(s.get("time") or ""))
        inds = s.get("industries")
        if sm is not None and isinstance(inds, dict) and inds:
            parsed_snaps.append((sm, s))
    if not parsed_snaps:
        return [], "none"
    parsed_snaps.sort(key=lambda x: x[0])

    # 尝试找异动前（pm-20 ~ pm-2）与异动时/后（pm-1 ~ pm+10）的快照计算 Δpct
    before_cands = [(sm, s) for sm, s in parsed_snaps if (pm - 25) <= sm <= (pm - 2)]
    after_cands = [(sm, s) for sm, s in parsed_snaps if (pm - 1) <= sm <= (pm + 10)]
    if before_cands and after_cands:
        before_snap = max(before_cands, key=lambda x: x[0])[1]
        after_snap = min(after_cands, key=lambda x: abs(x[0] - pm))[1]
        b_map: dict[str, float] = before_snap["industries"]
        a_map: dict[str, float] = after_snap["industries"]
        deltas: list[dict[str, Any]] = []
        for nm, a_val in a_map.items():
            if nm not in b_map:
                continue
            diff = round(float(a_val) - float(b_map[nm]), 2)
            if (direction == "up" and diff > 0) or (direction == "down" and diff < 0):
                deltas.append({"name": nm, "delta_pct": diff, "pct": round(float(a_val), 2)})
        if deltas:
            deltas.sort(key=lambda x: x["delta_pct"], reverse=(direction == "up"))
            return deltas[:3], "delta"

    # 兜底：取最接近异动时刻的同花顺行业快照，按累计涨跌幅排序
    nearest_snap = min(parsed_snaps, key=lambda x: abs(x[0] - pm))[1]
    ind_map: dict[str, float] = nearest_snap["industries"]
    rows = [{"name": nm, "delta_pct": None, "pct": round(float(val), 2)} for nm, val in ind_map.items()]
    rows.sort(key=lambda x: x["pct"], reverse=(direction == "up"))
    return rows[:3], "snapshot"


_RING_BUFFERS: dict[str, list[dict[str, Any]]] = {}
_LAST_DB_FLUSH: dict[str, float] = {}
_MAX_SNAPSHOTS = 48
_DB_FLUSH_INTERVAL_SEC = 900.0


def _prune_old_ind_series_settings(keep_days: int = 3) -> None:
    """清理超过 3 天的历史行业分时序列，防止 settings 表膨胀。"""
    try:
        from sqlalchemy import select
        from ..db import SessionLocal, Setting

        with SessionLocal() as s:
            rows = s.execute(
                select(Setting.key).where(Setting.key.like(f"{THS_IND_SERIES_PREFIX}%"))
            ).scalars().all()
            keys = sorted(str(k) for k in rows)
            if len(keys) > keep_days:
                for old_k in keys[:-keep_days]:
                    row = s.get(Setting, old_k)
                    if row is not None:
                        s.delete(row)
                s.commit()
    except Exception:
        pass


def collect_and_get_intraday_markers(
    curve_date: str,
    latest_hhmm: str,
    base_times: list[str],
    base_pcts: list[float | None],
    ind_df: pd.DataFrame | None,
    anomalies: list[dict[str, Any]],
    is_market_open: bool,
    con_df: pd.DataFrame | None = None,
    intraday_series: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """采集同花顺行业分时序列（内存 Ring Buffer + 15 分钟节流落盘），仅在大盘同步拉升/杀跌时用同花顺行业进行标注。"""
    storage_key = f"{THS_IND_SERIES_PREFIX}{curve_date}"
    stored = _RING_BUFFERS.get(curve_date)
    if stored is None:
        raw = get_setting(storage_key, []) or []
        stored = list(raw) if isinstance(raw, list) else []
        if len(_RING_BUFFERS) >= 3:
            for old_d in sorted(_RING_BUFFERS.keys())[:-2]:
                _RING_BUFFERS.pop(old_d, None)
        _RING_BUFFERS[curve_date] = stored

    snap_time = latest_hhmm if (_hhmm_to_min(latest_hhmm) or 0) >= 9 * 60 + 30 else "15:00"
    snap_min = _hhmm_to_min(snap_time) or 900

    ind_map = _extract_ths_industry_map(ind_df)
    if ind_map and (is_market_open or not stored):
        dup = any(abs((_hhmm_to_min(str(s.get("time") or "")) or 0) - snap_min) < 5 for s in stored)
        if not dup:
            stored.append({"time": snap_time, "industries": ind_map})
            stored.sort(key=lambda x: str(x.get("time") or ""))
            if len(stored) > _MAX_SNAPSHOTS:
                stored = stored[-_MAX_SNAPSHOTS:]
            _RING_BUFFERS[curve_date] = stored

            now_ts = time.time()
            last_flush = _LAST_DB_FLUSH.get(curve_date, 0.0)
            if (not is_market_open) or (now_ts - last_flush >= _DB_FLUSH_INTERVAL_SEC) or len(stored) <= 2:
                set_setting(storage_key, stored)
                _LAST_DB_FLUSH[curve_date] = now_ts
                _prune_old_ind_series_settings(keep_days=3)

    events = _detect_sync_surge_drop_events(
        base_times=base_times,
        base_pcts=base_pcts,
        intraday_series=intraday_series,
        min_gap_minutes=20,
        max_points=5,
    )
    n_times = max(1, len(base_times))

    chart_markers: list[dict[str, Any]] = []
    for ev in events:
        followed, mode = _pick_following_ths_industries(ev["time"], ev["direction"], stored)
        prefix = "急拉" if ev["direction"] == "up" else "杀跌"
        ind_names = [x["name"] for x in followed[:2]]
        if len(ind_names) >= 2:
            short_label = f"{prefix}·{ind_names[0]}/{ind_names[1]}"
        elif len(ind_names) == 1:
            short_label = f"{prefix}·{ind_names[0]}"
        else:
            short_label = f"{ev['tag']} {ev['y_pct']:+.2f}%"

        if len(short_label) > 16 and ind_names:
            short_label = f"{prefix}·{ind_names[0]}"[:16]

        detail_parts = [f"上证 {ev['y_pct']:+.2f}%"]
        if followed:
            if mode == "delta":
                sec_desc = "、".join(
                    f"{x['name']}(时段{x['delta_pct']:+.2f}% / 累计{x['pct']:+.2f}%)"
                    for x in followed
                )
                act = "同花顺行业跟涨" if ev["direction"] == "up" else "同花顺行业跟跌"
            else:
                sec_desc = "、".join(f"{x['name']}({x['pct']:+.2f}%)" for x in followed)
                act = "同花顺行业领涨" if ev["direction"] == "up" else "同花顺行业领跌"
            detail_parts.append(f"{act}：{sec_desc}")

        ratio_x = ev["idx"] / n_times
        align_edge = "right" if ratio_x >= 0.85 else ("left" if ratio_x <= 0.12 else "center")

        chart_markers.append({
            "time": ev["time"],
            "y_pct": ev["y_pct"],
            "direction": ev["direction"],
            "tag": ev["tag"],
            "event_type": ev["event_type"],
            "short_label": short_label[:16],
            "industry_name": ind_names[0] if ind_names else "",
            "followed_industries": followed,
            "value_text": f"{ev['y_pct']:+.2f}%",
            "align_edge": align_edge,
            "detail": " ｜ ".join(detail_parts),
        })

    timeline = list(reversed([
        {
            "time": mk["time"],
            "direction": mk["direction"],
            "tag": mk["tag"],
            "detail": mk["detail"],
        }
        for mk in chart_markers
    ]))

    return {
        "markers": chart_markers,
        "timeline": timeline,
    }


def sample_intraday_markers_silent() -> None:
    """供后台调度器在盘中每 ~3 分钟静默采样一次同花顺全行业涨跌幅快照。"""
    now_ts = time.time()
    if now_ts - _LAST_SILENT_SAMPLE["ts"] < 180:
        return
    _LAST_SILENT_SAMPLE["ts"] = now_ts
    try:
        now = datetime.now()
        curve_date = now.strftime("%Y-%m-%d")
        snap_time = now.strftime("%H:%M")
        ind_df = cache.cached("cockpit:ind_boards", ttl=60, fn=source.industry_boards)
        collect_and_get_intraday_markers(
            curve_date=curve_date,
            latest_hhmm=snap_time,
            base_times=[],
            base_pcts=[],
            ind_df=ind_df,
            anomalies=[],
            is_market_open=True,
        )
    except Exception as e:
        log.debug("后台分时同花顺行业采样跳过: %s", e)
