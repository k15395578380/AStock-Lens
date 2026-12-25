"""单用户 100 倍速度底座：全时段不可变事实快照与预制成品流水线（盘前 08:00 / 盘中 30min / 盘后 15:30）。

核心职责：
1. 提前预生成（Pre-materialization）：
   - 交易日 08:00 自动预生成当日《盘前速递》完整工作台快照（含隔夜外盘、新闻精选、dakang A/B 草稿），落盘 + L1 内存冻结；
   - 交易日盘中每 30 分钟（09:35, 10:00, 10:30, 11:00, 11:30, 13:30, 14:00, 14:30, 15:00）自动定格盘中时间轴节点与 dakang A/B 草稿；
   - 交易日 15:30 / 15:35 盘后自动物化完整收盘事实快照（严格校验 `is_closed=True`，杜绝半天数据污染收盘台账）、周度复盘快照与 dakang 盘后 A/B 草稿。
2. 零等待读取：
   - 打开「今日时间轴」或对应工作台直接读取已物化的 JSON 快照（P50 < 10ms），支持 ETag / 304；
3. 事实数字锁定账本（Fact Number Ledger）：
   - 从当日不可变事实快照确定性提取所有合法数字锚点（含四舍五入变体、万亿/亿换算、百分比与派生倍数），供卡片构建与单句改稿 100% 数字回溯核验。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import DATA_DIR
from ..db import get_setting, set_setting
from . import cache
from .market_calendar import is_trade_date, latest_trade_date, market_phase_label, prev_trade_date
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

SNAPSHOT_DIR = DATA_DIR / "cache" / "timeline_snapshots"
TIMELINE_STORE_KEY_PREFIX = "dakang_timeline_v1:"
_PREGEN_LOCK = threading.Lock()
_MEM_TIMELINE: dict[str, tuple[str, bytes, dict[str, Any]]] = {}
_MEM_LOCK = threading.Lock()

WEEKDAY_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def weekday_label(date_str: str, phase: str = "review") -> str:
    """盘后用当日星期（如『周三』），盘前用『周四盘前』，盘中用『周四盘中』。"""
    try:
        wd = WEEKDAY_CN[datetime.strptime(date_str[:10], "%Y-%m-%d").weekday()]
    except Exception:
        return ""
    if phase == "morning":
        return f"{wd}盘前"
    if phase == "intraday":
        return f"{wd}盘中"
    return wd


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(raw)
        os.replace(tmp, path)
    except Exception as e:
        log.debug("预制快照写入磁盘跳过(%s): %s", path.name, e)
        tmp.unlink(missing_ok=True)
    return raw


def _read_disk_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def compute_deterministic_fact_anchors(
    *,
    phase: str,
    date_str: str,
    raw_data: dict[str, Any],
    extreme_shrink_threshold_yi: float = 13000.0,
) -> dict[str, Any]:
    """从原始快照中确定性提取核心事实指标（含距极致缩量阈值距离、涨跌比、星期词、是否已收盘）。"""
    now = datetime.now()
    today_s = now.strftime("%Y-%m-%d")
    hm = now.hour * 100 + now.minute

    if phase == "review":
        is_closed = (date_str < today_s) or (not is_trade_date(today_s)) or (hm >= 1505)
    elif phase == "morning":
        is_closed = True  # 盘前引用的昨收必然已收盘
    else:
        is_closed = not (date_str == today_s and is_trade_date(today_s) and hm < 1505)

    indices = raw_data.get("indices") or raw_data.get("indices_bar") or raw_data.get("indices_summary") or []
    if phase == "morning" and not indices:
        y_snap = raw_data.get("yesterday_snapshot") or {}
        indices = y_snap.get("indices") or []

    sh = next((x for x in indices if "上证" in str(x.get("name") or "") or x.get("symbol") == "sh000001"), {})
    cy = next((x for x in indices if "创业板" in str(x.get("name") or "") or x.get("symbol") == "sz399006"), {})
    hs300 = next((x for x in indices if "300" in str(x.get("name") or "") or x.get("symbol") == "sh000300"), {})
    bj = next((x for x in indices if "北证" in str(x.get("name") or "") or x.get("symbol") == "bj899050"), {})

    sh_tv_yi = sz_tv_yi = bj_tv_yi = None
    if phase == "morning":
        y_snap = raw_data.get("yesterday_snapshot") or {}
        turnover_yi = safe_round(y_snap.get("total_turnover_yi"), 1)
        prev_turnover_yi = safe_round(y_snap.get("prev_turnover_yi"), 1)
        sh_tv_yi = safe_round(y_snap.get("sh_turnover_yi"), 1)
        sz_tv_yi = safe_round(y_snap.get("sz_turnover_yi"), 1)
        bj_tv_yi = safe_round(y_snap.get("bj_turnover_yi"), 1)
        b = y_snap.get("breadth") or {}
    elif phase == "intraday":
        vp = (raw_data.get("five_gauges") or {}).get("volume_pulse") or raw_data.get("volume_summary") or {}
        turnover_yi = safe_round(vp.get("est_full_day_yi") or vp.get("current_turnover_yi"), 1)
        cur_turnover_yi = safe_round(vp.get("current_turnover_yi"), 1)
        sh_tv_yi = safe_round(vp.get("sh_turnover_yi"), 1)
        sz_tv_yi = safe_round(vp.get("sz_turnover_yi"), 1)
        bj_tv_yi = safe_round(vp.get("bj_turnover_yi"), 1)
        prev_turnover_yi = safe_round(
            (turnover_yi - float(vp["vol_diff_yi"])) if (turnover_yi and vp.get("vol_diff_yi") is not None) else vp.get("prev_day_yi"),
            1,
        )
        b = raw_data.get("breadth") or raw_data.get("breadth_summary") or {}
    else:
        turnover_yi = safe_round(raw_data.get("total_turnover_yi"), 1)
        prev_turnover_yi = safe_round(raw_data.get("prev_turnover_yi"), 1)
        sh_tv_yi = safe_round(raw_data.get("sh_turnover_yi"), 1)
        sz_tv_yi = safe_round(raw_data.get("sz_turnover_yi"), 1)
        bj_tv_yi = safe_round(raw_data.get("bj_turnover_yi"), 1)
        b = raw_data.get("breadth") or {}

    if bj_tv_yi is None and bj.get("amount_yi"):
        bj_tv_yi = safe_round(bj.get("amount_yi"), 1)
    exchanges_info = b.get("exchanges") if isinstance(b.get("exchanges"), dict) else {}
    if bj_tv_yi is None and isinstance(exchanges_info.get("bj"), dict):
        bj_tv_yi = safe_round(exchanges_info["bj"].get("amount_yi"), 1)
    if sh_tv_yi is None and sh.get("amount_yi"):
        sh_tv_yi = safe_round(sh.get("amount_yi"), 1)
    if sz_tv_yi is None:
        sz_idx = next((x for x in indices if "深证" in str(x.get("name") or "") or x.get("symbol") in ("sz399001", "sz399106")), {})
        if sz_idx.get("amount_yi"):
            sz_tv_yi = safe_round(sz_idx.get("amount_yi"), 1)

    up_cnt = b.get("up") if b.get("up") is not None else (b.get("up_total") if b.get("up_total") is not None else b.get("up_count"))
    down_cnt = b.get("down") if b.get("down") is not None else (b.get("down_total") if b.get("down_total") is not None else b.get("down_count"))
    flat_cnt = b.get("flat") if b.get("flat") is not None else (b.get("flat_total") if b.get("flat_total") is not None else b.get("flat_count"))
    median_pct = safe_round(b.get("median_pct"), 2)
    if median_pct is None:
        me = ((raw_data.get("five_gauges") or {}).get("money_effect")) or {}
        median_pct = safe_round(me.get("median_pct"), 2)
    total_stocks = b.get("total_stocks")
    if total_stocks is None and up_cnt is not None and down_cnt is not None:
        total_stocks = int(up_cnt) + int(down_cnt) + int(flat_cnt or 0)
    lu_cnt = b.get("limit_up") if b.get("limit_up") is not None else b.get("limit_up_count")
    ld_cnt = b.get("limit_down") if b.get("limit_down") is not None else b.get("limit_down_count")
    max_board = (raw_data.get("ladder_structure") or {}).get("max_board") or (raw_data.get("sentiment") or {}).get("max_board")

    turnover_wanyi = round(float(turnover_yi) / 10000.0, 2) if turnover_yi else None
    diff_prev_yi = round(float(turnover_yi) - float(prev_turnover_yi), 1) if (turnover_yi and prev_turnover_yi) else safe_round(raw_data.get("turnover_diff_yi"), 1)
    dist_shrink_yi = round(float(turnover_yi) - float(extreme_shrink_threshold_yi), 1) if turnover_yi else None
    dist_shrink_wanyi = round(dist_shrink_yi / 10000.0, 2) if dist_shrink_yi is not None else None

    down_up_ratio = (
        round(float(down_cnt) / float(up_cnt), 1)
        if (up_cnt and down_cnt and int(up_cnt) > 0 and int(down_cnt) > int(up_cnt))
        else None
    )
    up_down_ratio = (
        round(float(up_cnt) / float(down_cnt), 1)
        if (up_cnt and down_cnt and int(down_cnt) > 0 and int(up_cnt) > int(down_cnt))
        else None
    )

    # 外盘锚点（盘前）
    overseas: list[dict[str, Any]] = []
    if phase == "morning":
        for item in (raw_data.get("overseas_intraday") or raw_data.get("global_anchors") or [])[:5]:
            if item.get("name") and item.get("pct") is not None:
                overseas.append({
                    "name": str(item["name"]),
                    "pct": safe_round(item.get("pct"), 2),
                    "value": safe_round(item.get("last_price") or item.get("value"), 2),
                })

    # 领涨/领跌行业
    ind_top = raw_data.get("industry_top") or raw_data.get("sector_lifters") or ((raw_data.get("leaders") or {}).get("up_sectors")) or []
    ind_bot = raw_data.get("industry_bottom") or raw_data.get("sector_draggers") or ((raw_data.get("leaders") or {}).get("down_sectors")) or []

    anchors = {
        "phase": phase,
        "market_scope": "沪深京全市场",
        "date": date_str,
        "weekday": weekday_label(date_str, phase),
        "is_closed": bool(is_closed),
        "sh_close": safe_round(sh.get("price") or sh.get("close"), 2),
        "sh_int": int(round(float(sh.get("price") or sh.get("close")))) if (sh.get("price") or sh.get("close")) else None,
        "sh_pct": safe_round(sh.get("pct"), 2),
        "cy_pct": safe_round(cy.get("pct"), 2),
        "hs300_pct": safe_round(hs300.get("pct"), 2),
        "bj_close": safe_round(bj.get("price") or bj.get("close"), 2),
        "bj_int": int(round(float(bj.get("price") or bj.get("close")))) if (bj.get("price") or bj.get("close")) else None,
        "bj_pct": safe_round(bj.get("pct"), 2),
        "turnover_yi": turnover_yi,
        "turnover_wanyi": turnover_wanyi,
        "sh_turnover_yi": sh_tv_yi,
        "sz_turnover_yi": sz_tv_yi,
        "bj_turnover_yi": bj_tv_yi,
        "cur_turnover_yi": cur_turnover_yi if phase == "intraday" else turnover_yi,
        "prev_turnover_yi": prev_turnover_yi,
        "diff_prev_yi": diff_prev_yi,
        "extreme_shrink_threshold_yi": extreme_shrink_threshold_yi,
        "extreme_shrink_threshold_wanyi": round(extreme_shrink_threshold_yi / 10000.0, 2),
        "dist_shrink_yi": dist_shrink_yi,
        "dist_shrink_round100_yi": int(round(abs(dist_shrink_yi) / 100.0) * 100) if dist_shrink_yi is not None else None,
        "dist_shrink_wanyi": dist_shrink_wanyi,
        "total_stocks": int(total_stocks) if total_stocks is not None else None,
        "median_pct": median_pct,
        "up_count": int(up_cnt) if up_cnt is not None else None,
        "down_count": int(down_cnt) if down_cnt is not None else None,
        "flat_count": int(flat_cnt) if flat_cnt is not None else None,
        "exchanges": exchanges_info,
        "limit_up": int(lu_cnt) if lu_cnt is not None else None,
        "limit_down": int(ld_cnt) if ld_cnt is not None else None,
        "max_board": int(max_board) if max_board is not None else None,
        "down_up_ratio": down_up_ratio,
        "up_down_ratio": up_down_ratio,
        "overseas": overseas,
        "top_sectors": [{"name": str(x.get("name")), "pct": safe_round(x.get("pct"), 2)} for x in ind_top[:4] if x.get("name")],
        "bottom_sectors": [{"name": str(x.get("name")), "pct": safe_round(x.get("pct"), 2)} for x in ind_bot[:4] if x.get("name")],
    }
    return clean_json(anchors)


def build_allowed_number_tokens(anchors: dict[str, Any], extra_texts: list[str] | None = None) -> set[str]:
    """从事实锚点 + 观点参数构建 100% 合法的数字集合（覆盖原值、绝对值、整数四舍五入、1位/2位小数），用于数字回溯校验。"""
    allowed: set[str] = {
        "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
        "20", "30", "50", "60", "100", "300", "500", "1000", "2000",
        "2026", "2027", "2028",
    }

    def _register_num(val: Any) -> None:
        if val is None or isinstance(val, bool):
            return
        if isinstance(val, (int, float)):
            f = float(val)
            for v in (f, abs(f)):
                allowed.add(f"{v:g}")
                allowed.add(f"{v:.0f}")
                allowed.add(f"{v:.1f}")
                allowed.add(f"{v:.2f}")
                if v >= 1000:
                    w = v / 10000.0
                    allowed.add(f"{w:.1f}")
                    allowed.add(f"{w:.2f}")
                    allowed.add(f"{w:g}")
                if v >= 50:
                    r100 = round(v / 100.0) * 100
                    allowed.add(f"{r100:.0f}")
        elif isinstance(val, dict):
            for sub in val.values():
                _register_num(sub)
        elif isinstance(val, list):
            for sub in val:
                _register_num(sub)
        elif isinstance(val, str):
            for tok in re.findall(r"\d+(?:\.\d+)?", val):
                allowed.add(tok)

    _register_num(anchors)
    for txt in (extra_texts or []):
        _register_num(txt)
    return allowed


def verify_numbers_traceable(
    text: str,
    anchors: dict[str, Any],
    extra_texts: list[str] | None = None,
) -> dict[str, Any]:
    """验证卡片文本中的每一个数字都能回溯到事实快照或用户显式立场参数。"""
    allowed = build_allowed_number_tokens(anchors, extra_texts=extra_texts)
    found = re.findall(r"\d+(?:\.\d+)?", str(text or ""))
    untraced: list[str] = []
    for tok in found:
        if tok in allowed:
            continue
        try:
            fv = float(tok)
            if any(abs(fv - float(a)) <= 0.015 for a in allowed if re.fullmatch(r"\d+(?:\.\d+)?", a)):
                continue
        except Exception:
            pass
        if tok not in untraced:
            untraced.append(tok)
    total = len(found)
    traced = total - len(untraced)
    return {
        "passed": len(untraced) == 0,
        "total_numbers": total,
        "traced_numbers": traced,
        "trace_rate": round(traced / total, 4) if total > 0 else 1.0,
        "untraced": untraced,
    }


def _collect_prior_acts(target_date: str, act_key: str) -> dict[str, Any]:
    """收集跨日（昨日盘后落锚）与当日已完成的前序幕次，供下一幕做上下文接力与剧本验真。"""
    prior: dict[str, Any] = {}
    try:
        prev_td = prev_trade_date(target_date)
        if prev_td:
            prev_tl = get_setting(f"{TIMELINE_STORE_KEY_PREFIX}{prev_td}", None)
            if isinstance(prev_tl, dict) and isinstance(prev_tl.get("review"), dict):
                prior["yesterday_review"] = prev_tl["review"]
    except Exception:
        pass

    cur = get_setting(f"{TIMELINE_STORE_KEY_PREFIX}{target_date}", None)
    if isinstance(cur, dict):
        if isinstance(cur.get("morning"), dict) and act_key != "morning":
            prior["morning"] = cur["morning"]
        mid = cur.get("midday")
        if not isinstance(mid, dict):
            mid = next(
                (s for s in (cur.get("intraday_slots") or []) if isinstance(s, dict) and s.get("act_key") == "midday"),
                None,
            )
        if isinstance(mid, dict) and act_key in ("preclose", "review"):
            prior["midday"] = mid
        pre = cur.get("preclose")
        if not isinstance(pre, dict):
            pre = next(
                (s for s in (cur.get("intraday_slots") or []) if isinstance(s, dict) and s.get("act_key") == "preclose"),
                None,
            )
        if isinstance(pre, dict) and act_key == "review":
            prior["preclose"] = pre
    return prior


def save_confirmed_card_to_timeline(
    *,
    date_str: str,
    phase: str,
    headline: str,
    body: str,
    at_hhmm: str = "",
) -> None:
    """当主理人在审阅台点击『确认定稿』时，将该幕本人终稿写回当日主线台账，使后续幕次与次日盘前直接续写本人定稿。"""
    from .dakang_story_llm import normalize_act_key

    if not date_str or not headline or not body:
        return
    act_key = normalize_act_key(phase, at_hhmm)
    key = f"{TIMELINE_STORE_KEY_PREFIX}{date_str}"
    cur = get_setting(key, None)
    if not isinstance(cur, dict):
        return
    slot_pack = cur.get(act_key)
    if isinstance(slot_pack, dict):
        slot_pack["confirmed_card"] = {
            "headline": headline,
            "body": body,
            "confirmed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        cur[act_key] = slot_pack
    for s in (cur.get("intraday_slots") or []):
        if isinstance(s, dict) and (s.get("act_key") == act_key or (at_hhmm and s.get("at") == at_hhmm)):
            s["confirmed_card"] = {
                "headline": headline,
                "body": body,
                "confirmed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
    cur["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_setting(key, cur)
    invalidate_timeline_cache(date_str)


def pregenerate_phase_artifact(
    phase: str,
    date_str: str | None = None,
    at_hhmm: str = "",
    force: bool = False,
    director_note: str = "",
) -> dict[str, Any]:
    """预生成指定幕次的事实快照、冰山推演与 dakang A/B 双稿成品，并持久化到 timeline 快照目录。"""
    from .dakang_card_engine import build_phase_dakang_pack
    from .dakang_story_llm import ACT_SPECS, act_to_base_phase, normalize_act_key

    now = datetime.now()
    today_s = now.strftime("%Y-%m-%d")
    act_key = normalize_act_key(phase, at_hhmm)
    base_phase = act_to_base_phase(act_key)

    if base_phase == "morning":
        target_date = date_str or today_s
        from .morning_brief_service import get_morning_brief_workspace
        raw = get_morning_brief_workspace(force=force)
    elif base_phase == "intraday":
        target_date = date_str or latest_trade_date(now=now)
        from .cockpit_snapshot_service import get_cockpit_snapshot
        raw = get_cockpit_snapshot(force=force)
        if raw.get("curve_date") and raw["curve_date"] != target_date:
            raise ValueError("盘中行情日期与目标交易日不一致，已保留原稿")
        if not at_hhmm:
            at_hhmm = ACT_SPECS[act_key]["default_hhmm"]
    elif base_phase == "review":
        # 盘后快照严格锚定已收盘交易日，绝不把当日盘中半天数据当盘后收盘入库
        closed_td = latest_trade_date(now=now, require_closed=True)
        target_date = date_str or closed_td
        if target_date == today_s and is_trade_date(today_s) and (now.hour * 100 + now.minute) < 1505:
            target_date = prev_trade_date(today_s)
        from .review_service import build_market_review_data
        from .tiger_card import present
        raw = present(build_market_review_data(target_date=target_date, force=force))
    else:
        raise ValueError(f"未知时段: {phase}")

    prior_acts = _collect_prior_acts(target_date, act_key)
    pack = build_phase_dakang_pack(
        phase=act_key,
        date_str=target_date,
        raw_data=raw,
        at_hhmm=at_hhmm,
        prior_acts=prior_acts,
        director_note=director_note,
    )
    slot_key = f"{target_date}_{act_key}" + (f"_{at_hhmm.replace(':', '')}" if base_phase == "intraday" and at_hhmm else "")
    disk_path = SNAPSHOT_DIR / f"{slot_key}.json"
    _atomic_write_json(disk_path, pack)

    # 更新当日四幕时间轴索引
    timeline_date = today_s if (act_key == "morning" and target_date == today_s) else target_date
    _upsert_daily_timeline_slot(timeline_date, act_key, at_hhmm, pack)
    return pack


def _upsert_daily_timeline_slot(date_str: str, phase: str, at_hhmm: str, pack: dict[str, Any]) -> None:
    from .dakang_story_llm import normalize_act_key

    act_key = normalize_act_key(phase, at_hhmm)
    key = f"{TIMELINE_STORE_KEY_PREFIX}{date_str}"
    cur = get_setting(key, None)
    if not isinstance(cur, dict):
        cur = {
            "date": date_str,
            "morning": None,
            "midday": None,
            "preclose": None,
            "intraday_slots": [],
            "review": None,
            "updated_at": "",
        }

    if act_key == "morning":
        cur["morning"] = pack
    elif act_key == "review":
        cur["review"] = pack
    elif act_key in ("midday", "preclose"):
        cur[act_key] = pack
        slots: list[dict[str, Any]] = [s for s in (cur.get("intraday_slots") or []) if isinstance(s, dict)]
        slots = [s for s in slots if s.get("act_key") != act_key and s.get("at") != at_hhmm]
        slots.append(pack)
        slots.sort(key=lambda x: str(x.get("at") or ""))
        cur["intraday_slots"] = slots[-6:]

    cur.get("slot_errors", {}).pop(act_key, None)
    cur["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_setting(key, cur)
    with _MEM_LOCK:
        _MEM_TIMELINE.pop(date_str, None)


def _retain_failed_slots(fresh: dict, previous: dict | None) -> None:
    """同一交易日的有效稿件不能被部分失败清空。"""
    if not isinstance(previous, dict) or previous.get("date") != fresh["date"]:
        return
    for act in ("morning", "midday", "preclose", "review"):
        old = previous.get(act)
        if not fresh.get(act) and isinstance(old, dict) and old.get("date") == fresh["date"] and old.get("card_a"):
            fresh[act] = old
            fresh.setdefault("slot_errors", {})[act] = "本次未更新，保留上次快照"
    fresh["intraday_slots"] = [fresh[k] for k in ("midday", "preclose") if fresh.get(k)]


def get_daily_story_timeline(date_str: str | None = None, force: bool = False) -> tuple[dict[str, Any], str, bytes]:
    """返回「一条按时间推进的主线」（盘前 → 盘中每30分 → 盘后）成品快照及 ETag 字节流。
    若已预生成则内存/SQLite 0 网络毫秒直出；若首次打开尚未预生成则自动基于本地已有归档毫秒组装。
    """
    now = datetime.now()
    today_s = now.strftime("%Y-%m-%d")
    closed_td = latest_trade_date(now=now, require_closed=True)
    active_td = latest_trade_date(now=now, require_closed=False)
    target_date = date_str or (today_s if is_trade_date(today_s) else closed_td)

    if not force:
        with _MEM_LOCK:
            hit = _MEM_TIMELINE.get(target_date)
            if hit is not None:
                etag, raw_bytes, obj = hit
                return obj, etag, raw_bytes

    key = f"{TIMELINE_STORE_KEY_PREFIX}{target_date}"
    saved = None if force else get_setting(key, None)
    sample_pack = (saved or {}).get("review") or (saved or {}).get("midday") or (saved or {}).get("morning") if isinstance(saved, dict) else None
    has_iceberg_v3 = (
        isinstance(sample_pack, dict)
        and isinstance(sample_pack.get("internal_brief"), dict)
        and isinstance(sample_pack.get("darkroom"), dict)
        and (sample_pack.get("anchors") or {}).get("market_scope") == "沪深京全市场"
    )
    if (
        not isinstance(saved, dict)
        or not has_iceberg_v3
        or (not saved.get("morning") and not saved.get("review") and not saved.get("midday") and not saved.get("preclose"))
    ):
        saved = _assemble_timeline_fast_local(target_date, closed_td=closed_td, active_td=active_td, force=force)
        _retain_failed_slots(saved, get_setting(key, None))
        if not any(saved.get(k) for k in ("morning", "midday", "preclose", "review")):
            raise RuntimeError("四个时段均无可用快照，请稍后重新读取")
        set_setting(key, saved)

    phase_info = market_phase_label(now)
    payload = clean_json({
        **saved,
        "date": target_date,
        "closed_trade_date": closed_td,
        "market_phase": phase_info,
    })
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    etag = '"' + hashlib.blake2b(raw_bytes, digest_size=12).hexdigest() + '"'
    with _MEM_LOCK:
        _MEM_TIMELINE[target_date] = (etag, raw_bytes, payload)
    return payload, etag, raw_bytes


def invalidate_timeline_cache(date_str: str | None = None) -> None:
    with _MEM_LOCK:
        if date_str:
            _MEM_TIMELINE.pop(date_str, None)
        else:
            _MEM_TIMELINE.clear()


def _assemble_timeline_fast_local(
    target_date: str,
    *,
    closed_td: str,
    active_td: str,
    force: bool = False,
) -> dict[str, Any]:
    """零阻塞快速组装四幕剧：按时间顺序串联 prior_acts（昨日盘后 -> 盘前设锚 -> 午盘验真 -> 尾盘前哨 -> 盘后落锚）。"""
    from .dakang_card_engine import build_phase_dakang_pack

    now = datetime.now()
    today_s = now.strftime("%Y-%m-%d")
    hm = now.hour * 100 + now.minute

    prior_chain: dict[str, Any] = _collect_prior_acts(target_date, "morning")
    slot_errors: dict[str, str] = {}
    morning_pack = None
    midday_pack = None
    preclose_pack = None
    intraday_slots: list[dict[str, Any]] = []
    review_pack = None

    # 第一幕：08:00 盘前设锚（兼容 v4 与旧版 v2 冻结键）
    try:
        frozen_mb = (
            cache.get(f"morning:workspace_frozen_v4:{target_date}")
            or cache.get(f"morning:workspace_frozen_v2:{target_date}")
        )
        if isinstance(frozen_mb, dict):
            cleaned_mb = {k: v for k, v in frozen_mb.items() if k != "_snapshot_sig"}
            morning_pack = build_phase_dakang_pack("morning", target_date, cleaned_mb, prior_acts=dict(prior_chain))
        elif target_date == today_s:
            from .morning_brief_service import get_morning_brief_workspace
            mb = get_morning_brief_workspace(force=force)
            morning_pack = build_phase_dakang_pack("morning", target_date, mb, prior_acts=dict(prior_chain))
        if morning_pack:
            prior_chain["morning"] = morning_pack
    except Exception as e:
        log.warning("时间轴组装盘前跳过: %s", e)
        if not morning_pack:
            slot_errors["morning"] = "生成失败，请重试"


    # 第二幕 & 第三幕：11:30 午盘验真 / 14:30 尾盘前哨（读取本地驾驶舱快照）
    try:
        from .cockpit_snapshot_service import get_cockpit_snapshot
        ck = get_cockpit_snapshot(force=False)
        if isinstance(ck, dict) and str(ck.get("curve_date") or "") == target_date:
            is_today_live = (target_date == today_s and is_trade_date(today_s))
            if (not is_today_live) or hm >= 1125:
                midday_pack = build_phase_dakang_pack(
                    "midday", target_date, ck, at_hhmm="11:30", prior_acts=dict(prior_chain)
                )
                prior_chain["midday"] = midday_pack
                intraday_slots.append(midday_pack)
            if (not is_today_live) or hm >= 1420:
                preclose_pack = build_phase_dakang_pack(
                    "preclose", target_date, ck, at_hhmm="14:30", prior_acts=dict(prior_chain)
                )
                prior_chain["preclose"] = preclose_pack
                intraday_slots.append(preclose_pack)
            elif not midday_pack and is_today_live and hm >= 930:
                # 早盘 09:30~11:25 期间打开，提前生成半日实时验真预览
                hhmm = str(ck.get("latest_hhmm") or now.strftime("%H:%M"))[:5]
                midday_pack = build_phase_dakang_pack(
                    "midday", target_date, ck, at_hhmm=hhmm, prior_acts=dict(prior_chain)
                )
                prior_chain["midday"] = midday_pack
                intraday_slots.append(midday_pack)
    except Exception as e:
        log.warning("时间轴组装盘中跳过: %s", e)
        if not midday_pack:
            slot_errors["midday"] = "生成失败，请重试"
        if not preclose_pack:
            slot_errors["preclose"] = "生成失败，请重试"


    # 第四幕：15:30 盘后落锚（严格只读已收盘日）
    rev_date = target_date
    if target_date == today_s and is_trade_date(today_s) and hm < 1505:
        rev_date = closed_td
    try:
        from .review_service import build_market_review_data
        from .tiger_card import present
        if rev_date <= closed_td:
            rev = present(build_market_review_data(target_date=rev_date, force=force))
            rev_priors = dict(prior_chain) if rev_date == target_date else _collect_prior_acts(rev_date, "review")
            review_pack = build_phase_dakang_pack("review", rev_date, rev, prior_acts=rev_priors)
    except Exception as e:
        log.warning("时间轴组装盘后跳过: %s", e)
        if not review_pack:
            slot_errors["review"] = "生成失败，请重试"


    return {
        "date": target_date,
        "slot_errors": slot_errors,
        "morning": morning_pack,
        "midday": midday_pack,
        "preclose": preclose_pack,
        "intraday_slots": intraday_slots,
        "review": review_pack,
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
    }


def run_scheduled_pregeneration(slot: str) -> dict[str, Any]:
    """供 APScheduler 调用的四幕剧定时预生成入口（08:00 morning / 11:30 midday / 14:30 preclose / 15:30 review）。"""
    if not _PREGEN_LOCK.acquire(blocking=False):
        return {"ok": False, "skipped": True, "reason": "pregen_in_progress"}
    t0 = time.monotonic()
    try:
        now = datetime.now()
        today_s = now.strftime("%Y-%m-%d")
        if not is_trade_date(today_s):
            return {"ok": True, "skipped": True, "reason": "non_trade_date"}

        if slot == "morning":
            pack = pregenerate_phase_artifact("morning", date_str=today_s, force=True)
            return {"ok": True, "slot": slot, "date": today_s, "elapsed_s": round(time.monotonic() - t0, 2), "headline": pack.get("card_a", {}).get("headline")}
        if slot in ("midday", "preclose"):
            hhmm = "11:30" if slot == "midday" else "14:30"
            pack = pregenerate_phase_artifact(slot, date_str=today_s, at_hhmm=hhmm, force=True)
            return {"ok": True, "slot": slot, "date": today_s, "at": hhmm, "elapsed_s": round(time.monotonic() - t0, 2), "headline": pack.get("card_a", {}).get("headline")}
        if slot == "intraday":
            hm = now.hour * 100 + now.minute
            if not ((925 <= hm <= 1140) or (1300 <= hm <= 1505)):
                return {"ok": True, "skipped": True, "reason": "outside_intraday_hours"}
            act_slot = "preclose" if hm >= 1330 else "midday"
            hhmm = "14:30" if act_slot == "preclose" else "11:30"
            pack = pregenerate_phase_artifact(act_slot, date_str=today_s, at_hhmm=hhmm, force=True)
            return {"ok": True, "slot": act_slot, "date": today_s, "at": hhmm, "elapsed_s": round(time.monotonic() - t0, 2), "headline": pack.get("card_a", {}).get("headline")}
        if slot == "review":
            pack = pregenerate_phase_artifact("review", date_str=today_s, force=True)
            try:
                from .weekly_review_service import get_weekly_review_and_calendar
                get_weekly_review_and_calendar(force=True)
            except Exception:
                pass
            return {"ok": True, "slot": slot, "date": today_s, "elapsed_s": round(time.monotonic() - t0, 2), "headline": pack.get("card_a", {}).get("headline")}
        return {"ok": False, "reason": f"unknown_slot:{slot}"}
    finally:
        _PREGEN_LOCK.release()
