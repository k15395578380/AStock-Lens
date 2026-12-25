"""开盘啦 / 同花顺 / 东方财富 级看盘情绪周期与盘口异动雷达服务。

提供三大实盘看盘核心模块（全白盒规则、零 AI Token、并发拉取 + 优雅降级 + 短缓存）：
1. 开盘啦级情绪周期与连板生态：涨停/跌停/炸板家数、封板率、最高连板高度、连板梯队分布、
   昨日涨停今日溢价率、情绪周期判定（冰点试错/弱修复/主升发酵/分歧加速/退潮防守）与一句话人话定调。
2. 同花顺/东财级主力资金净流入 Top 12。
3. 同花顺级实时盘口异动流（大笔买入 / 火箭发射 / 封涨停板 / 高台跳水）。
"""
from __future__ import annotations

import concurrent.futures
import logging
from datetime import datetime
from typing import Any

import pandas as pd

from ..datasource.akshare_source import source
from ..db import get_setting, set_setting
from . import cache
from .market_calendar import latest_trade_date

log = logging.getLogger("astock.tape_radar")

_CACHE_TTL_SEC = 45
_LAST_VALID_TAPE_KEY = "last_valid:tape_radar_v1"


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    try:
        s = str(val).replace("%", "").replace(",", "").strip()
        if not s or s in ("-", "--", "nan", "None"):
            return default
        return float(s)
    except Exception:
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    f = _safe_float(val)
    return int(round(f)) if f is not None else default


def _pick_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    if df is None or df.empty:
        return None
    cols = list(df.columns)
    for c in candidates:
        if c in cols:
            return c
    for c in candidates:
        for col in cols:
            if c in str(col):
                return col
    return None


def _compute_sentiment_cycle(
    zt_df: pd.DataFrame,
    dt_df: pd.DataFrame,
    zb_df: pd.DataFrame,
    prev_zt_df: pd.DataFrame,
) -> dict[str, Any]:
    zt_cnt = int(len(zt_df)) if zt_df is not None and not zt_df.empty else 0
    dt_cnt = int(len(dt_df)) if dt_df is not None and not dt_df.empty else 0
    zb_cnt = int(len(zb_df)) if zb_df is not None and not zb_df.empty else 0

    denom = zt_cnt + zb_cnt
    seal_rate = round(zt_cnt / denom * 100.0, 1) if denom > 0 else None

    # 连板梯队统计
    max_height = 0
    ladder_buckets: dict[str, list[dict[str, Any]]] = {
        "4板+": [],
        "3板": [],
        "2板": [],
        "首板": [],
    }
    if zt_df is not None and not zt_df.empty:
        c_code = _pick_col(zt_df, ["代码", "股票代码"])
        c_name = _pick_col(zt_df, ["名称", "股票简称"])
        c_lb = _pick_col(zt_df, ["连板数", "连板天", "涨停统计"])
        c_ind = _pick_col(zt_df, ["所属行业", "行业"])
        c_pct = _pick_col(zt_df, ["涨跌幅"])
        c_price = _pick_col(zt_df, ["最新价", "现价"])
        c_amt = _pick_col(zt_df, ["成交额"])
        c_reason = _pick_col(zt_df, ["涨停原因类别", "涨停原因"])

        for _, row in zt_df.iterrows():
            code = str(row.get(c_code, "")).strip().zfill(6) if c_code else ""
            name = str(row.get(c_name, "")).strip() if c_name else ""
            lb_raw = row.get(c_lb) if c_lb else 1
            lb = _safe_int(lb_raw, 1)
            if lb < 1:
                lb = 1
            if lb > max_height:
                max_height = lb
            item = {
                "code": code,
                "name": name,
                "boards": lb,
                "industry": str(row.get(c_ind, "")).strip() if c_ind else "",
                "pct": _safe_float(row.get(c_pct)) if c_pct else None,
                "price": _safe_float(row.get(c_price)) if c_price else None,
                "amount_yi": round((_safe_float(row.get(c_amt)) or 0.0) / 1e8, 2) if c_amt else None,
                "reason": str(row.get(c_reason, "")).strip() if c_reason else "",
            }
            if lb >= 4:
                ladder_buckets["4板+"].append(item)
            elif lb == 3:
                ladder_buckets["3板"].append(item)
            elif lb == 2:
                ladder_buckets["2板"].append(item)
            else:
                ladder_buckets["首板"].append(item)

    for k in ladder_buckets:
        ladder_buckets[k].sort(key=lambda x: (-x["boards"], -(x.get("amount_yi") or 0.0)))

    ladder = [
        {
            "tier": tier,
            "count": len(items),
            "leaders": items[:6],
        }
        for tier, items in ladder_buckets.items()
    ]

    # 昨日涨停今日溢价率、大面率与连板晋级率
    prev_zt_cnt = 0
    prev_zt_avg_pct: float | None = None
    prev_zt_red_rate: float | None = None
    big_noodle_rate_pct: float | None = None
    promotion_rates: dict[str, float | None] = {
        "1_to_2_pct": None,
        "2_to_3_pct": None,
        "3_to_4p_pct": None,
        "overall_pct": None,
    }
    if prev_zt_df is not None and not prev_zt_df.empty:
        c_pct = _pick_col(prev_zt_df, ["涨跌幅"])
        if c_pct:
            vals = [_safe_float(v) for v in prev_zt_df[c_pct].tolist()]
            valid = [v for v in vals if v is not None]
            prev_zt_cnt = len(valid)
            if valid:
                prev_zt_avg_pct = round(sum(valid) / len(valid), 2)
                prev_zt_red_rate = round(sum(1 for v in valid if v > 0) / len(valid) * 100.0, 1)
                big_noodle_rate_pct = round(sum(1 for v in valid if v <= -5.0) / len(valid) * 100.0, 1)
        c_prev_lb = _pick_col(prev_zt_df, ["昨日连板数", "连板数", "连板天"])
        if prev_zt_cnt > 0:
            promoted_all = len(ladder_buckets["2板"]) + len(ladder_buckets["3板"]) + len(ladder_buckets["4板+"])
            promotion_rates["overall_pct"] = round(min(100.0, promoted_all / prev_zt_cnt * 100.0), 1)
        if c_prev_lb:
            p1 = p2 = p3p = 0
            for v in prev_zt_df[c_prev_lb].tolist():
                lb_p = max(1, _safe_int(v, 1))
                if lb_p == 1:
                    p1 += 1
                elif lb_p == 2:
                    p2 += 1
                else:
                    p3p += 1
            if p1 > 0:
                promotion_rates["1_to_2_pct"] = round(min(100.0, len(ladder_buckets["2板"]) / p1 * 100.0), 1)
            if p2 > 0:
                promotion_rates["2_to_3_pct"] = round(min(100.0, len(ladder_buckets["3板"]) / p2 * 100.0), 1)
            if p3p > 0:
                promotion_rates["3_to_4p_pct"] = round(min(100.0, len(ladder_buckets["4板+"]) / p3p * 100.0), 1)

    # 综合情绪温度分（0-100）与周期判定
    score = 50.0
    if zt_cnt >= 90:
        score += 20
    elif zt_cnt >= 60:
        score += 12
    elif zt_cnt >= 40:
        score += 5
    elif zt_cnt <= 25:
        score -= 12

    if dt_cnt >= 25:
        score -= 22
    elif dt_cnt >= 12:
        score -= 12
    elif dt_cnt <= 4:
        score += 5

    if seal_rate is not None:
        if seal_rate >= 78:
            score += 10
        elif seal_rate >= 68:
            score += 4
        elif seal_rate < 55:
            score -= 10

    if prev_zt_avg_pct is not None:
        if prev_zt_avg_pct >= 2.5:
            score += 12
        elif prev_zt_avg_pct >= 0.8:
            score += 5
        elif prev_zt_avg_pct <= -1.2:
            score -= 14

    if max_height >= 6:
        score += 6
    elif max_height <= 2 and zt_cnt > 0:
        score -= 6

    cycle_score = int(max(5, min(98, round(score))))

    if zt_cnt == 0 and dt_cnt == 0 and zb_cnt == 0:
        phase = "盘前待开盘"
        color = "#64748b"
        plain = "涨停生态数据尚未生成或处于非交易时段，开盘后将自动同步连板梯队与封板率。"
    elif cycle_score >= 74:
        phase = "主升发酵"
        color = "#dc2626"
        plain = (
            f"短线赚钱效应强：涨停{zt_cnt}家、封板率{seal_rate or 0:.0f}%、"
            f"最高{max_height}连板，昨涨停平均溢价{prev_zt_avg_pct or 0:+.2f}%，市场容错率高，重点看前排核心承接。"
        )
    elif cycle_score >= 58:
        phase = "震荡修复"
        color = "#d97706"
        plain = (
            f"情绪温和偏暖：涨停{zt_cnt}家、跌停{dt_cnt}家、最高{max_height}连板，"
            f"资金更偏好有辨识度的核心股，适合回踩低吸而非盲目追高。"
        )
    elif cycle_score >= 42:
        phase = "分歧轮动"
        color = "#2563eb"
        plain = (
            f"盘面分歧加大：涨停{zt_cnt}家但炸板{zb_cnt}家（封板率{seal_rate or 0:.0f}%），"
            f"接力性价比一般，控制仓位、等资金重新聚焦主线再动手。"
        )
    elif dt_cnt >= 18 or (prev_zt_avg_pct is not None and prev_zt_avg_pct <= -1.5):
        phase = "退潮防守"
        color = "#16a34a"
        plain = (
            f"短线明显退潮：跌停{dt_cnt}家、昨涨停溢价{prev_zt_avg_pct or 0:+.2f}%，"
            f"亏钱效应扩散，切忌接飞刀，以防守和保住本金为第一原则。"
        )
    else:
        phase = "冰点试错"
        color = "#0d9488"
        plain = (
            f"情绪偏冷接近冰点：涨停仅{zt_cnt}家、最高{max_height}连板，"
            f"追高容易吃面，耐心等放量破局信号或先手试错新题材首板。"
        )

    return {
        "cycle_phase": phase,
        "cycle_score": cycle_score,
        "cycle_color": color,
        "plain_summary": plain,
        "limit_up_count": zt_cnt,
        "limit_down_count": dt_cnt,
        "broken_count": zb_cnt,
        "seal_rate_pct": seal_rate,
        "max_height": max_height,
        "prev_zt_count": prev_zt_cnt,
        "prev_zt_avg_pct": prev_zt_avg_pct,
        "prev_zt_red_rate_pct": prev_zt_red_rate,
        "big_noodle_rate_pct": big_noodle_rate_pct,
        "promotion_rates": promotion_rates,
        "ladder": ladder,
    }


def _parse_main_fund_top(df: pd.DataFrame, limit: int = 12) -> list[dict[str, Any]]:
    if df is None or df.empty:
        return []
    c_code = _pick_col(df, ["code", "代码", "股票代码"])
    c_name = _pick_col(df, ["name", "名称", "股票简称"])
    c_price = _pick_col(df, ["price", "最新价", "现价"])
    c_pct = _pick_col(df, ["pct", "今日涨跌幅", "涨跌幅"])
    c_net = _pick_col(df, ["net", "今日主力净流入-净额", "主力净流入-净额", "主力净流入"])
    c_ratio = _pick_col(df, ["ratio", "今日主力净流入-净占比", "主力净流入-净占比", "净占比"])

    rows: list[dict[str, Any]] = []
    for _, row in df.head(limit).iterrows():
        code = str(row.get(c_code, "")).strip().zfill(6) if c_code else ""
        name = str(row.get(c_name, "")).strip() if c_name else ""
        if not code or not name:
            continue
        net_raw = _safe_float(row.get(c_net)) if c_net else None
        # akshare/eastmoney fund_flow_top 净额单位通常为元，若绝对值 > 1e5 则转亿元
        net_yi = None
        if net_raw is not None:
            net_yi = round(net_raw / 1e8, 2) if abs(net_raw) > 1e5 else round(net_raw, 2)
        rows.append({
            "code": code,
            "name": name,
            "price": _safe_float(row.get(c_price)) if c_price else None,
            "pct": _safe_float(row.get(c_pct)) if c_pct else None,
            "main_net_inflow_yi": net_yi,
            "main_net_ratio_pct": _safe_float(row.get(c_ratio)) if c_ratio else None,
        })

    # 若缺少现价或涨跌幅（例如东财 clist 快照未携带 f2/f3），用腾讯极速批量行情补齐（<0.15s）
    missing_codes = [r["code"] for r in rows if r["price"] is None or r["pct"] is None]
    if missing_codes:
        try:
            qdf = source.spot_quotes(missing_codes)
            if qdf is not None and not qdf.empty:
                qmap = {str(r["code"]).zfill(6): r for _, r in qdf.iterrows()}
                for item in rows:
                    q = qmap.get(item["code"])
                    if q is not None:
                        if item["price"] is None:
                            item["price"] = _safe_float(q.get("price"))
                        if item["pct"] is None:
                            item["pct"] = _safe_float(q.get("pct"))
        except Exception as exc:  # noqa: BLE001
            log.debug("主力净流入现价补齐跳过: %s", exc)
    return rows


def _parse_tape_changes(frames: list[tuple[str, str, pd.DataFrame]], limit: int = 24) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for signal_label, tag_color, df in frames:
        if df is None or df.empty:
            continue
        c_time = _pick_col(df, ["time", "时间"])
        c_code = _pick_col(df, ["code", "代码", "股票代码"])
        c_name = _pick_col(df, ["name", "名称", "股票简称"])
        c_info = _pick_col(df, ["info", "相关信息", "change_type", "板块"])
        work_df = df.sort_values(c_time, ascending=False) if (c_time and len(df) > 1) else df
        for _, row in work_df.head(8).iterrows():
            code = str(row.get(c_code, "")).strip().zfill(6) if c_code else ""
            name = str(row.get(c_name, "")).strip() if c_name else ""
            if not code or not name:
                continue
            items.append({
                "time": str(row.get(c_time, "")).strip() if c_time else "",
                "code": code,
                "name": name,
                "signal": signal_label,
                "color": tag_color,
                "info": str(row.get(c_info, "")).strip() if c_info else "",
            })
    items.sort(key=lambda x: x.get("time") or "", reverse=True)
    return items[:limit]


_TAPE_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=6, thread_name_prefix="tape_radar")


def _derive_sentiment_from_cockpit_snapshot(trade_date: str) -> dict[str, Any] | None:
    """当东财涨跌停股池超时/限流不可用时，零网络开销从本地盘中驾驶舱（腾讯 5500+ 全市场快照）派生真实涨跌停与情绪周期，
    彻底杜绝收盘后因东财接口超时而静默覆盖为『0涨停 · 盘前待开盘』。
    """
    try:
        from .cockpit_snapshot_service import get_cockpit_snapshot

        snap = get_cockpit_snapshot(force=False)
    except Exception:
        return None
    if not isinstance(snap, dict):
        return None
    curve_date = str(snap.get("curve_date") or "").strip()
    if curve_date and curve_date != trade_date:
        return None
    breadth = snap.get("breadth") or {}
    buckets = {str(b.get("label") or ""): int(b.get("count") or 0) for b in (breadth.get("buckets") or []) if isinstance(b, dict)}
    zt_cnt = int(buckets.get("涨停") or (snap.get("money_effect") or {}).get("limit_up_count") or 0)
    dt_cnt = int(buckets.get("跌停") or (snap.get("money_effect") or {}).get("limit_down_count") or 0)
    up_cnt = int(breadth.get("up_total") or 0)
    dn_cnt = int(breadth.get("down_total") or 0)
    if zt_cnt == 0 and dt_cnt == 0 and (up_cnt + dn_cnt) == 0:
        return None

    score = 50.0
    if zt_cnt >= 90:
        score += 20
    elif zt_cnt >= 60:
        score += 12
    elif zt_cnt >= 40:
        score += 5
    elif zt_cnt <= 25:
        score -= 12

    if dt_cnt >= 25:
        score -= 22
    elif dt_cnt >= 12:
        score -= 12
    elif dt_cnt <= 4:
        score += 5

    if (up_cnt + dn_cnt) > 0:
        up_ratio = up_cnt / (up_cnt + dn_cnt)
        score += (up_ratio - 0.5) * 24.0

    cycle_score = int(max(5, min(98, round(score))))
    if cycle_score >= 74:
        phase, color = "主升发酵", "#dc2626"
    elif cycle_score >= 58:
        phase, color = "震荡修复", "#d97706"
    elif cycle_score >= 42:
        phase, color = "分歧轮动", "#2563eb"
    elif dt_cnt >= 18:
        phase, color = "退潮防守", "#16a34a"
    else:
        phase, color = "冰点试错", "#0d9488"

    plain = (
        f"全市场快照派生（东财连板池降级兜底）：涨停{zt_cnt}家、跌停{dt_cnt}家，"
        f"上涨{up_cnt}家 / 下跌{dn_cnt}家，当前处于「{phase}」区间。"
    )
    return {
        "cycle_phase": phase,
        "cycle_score": cycle_score,
        "cycle_color": color,
        "plain_summary": plain,
        "limit_up_count": zt_cnt,
        "limit_down_count": dt_cnt,
        "broken_count": 0,
        "seal_rate_pct": None,
        "max_height": 0,
        "prev_zt_count": 0,
        "prev_zt_avg_pct": None,
        "prev_zt_red_rate_pct": None,
        "big_noodle_rate_pct": None,
        "promotion_rates": {"1_to_2_pct": None, "2_to_3_pct": None, "3_to_4p_pct": None, "overall_pct": None},
        "ladder": [
            {"tier": "4板+", "count": 0, "leaders": []},
            {"tier": "3板", "count": 0, "leaders": []},
            {"tier": "2板", "count": 0, "leaders": []},
            {"tier": "首板", "count": zt_cnt, "leaders": []},
        ],
        "fallback_source": "tencent_cockpit_breadth",
    }


def _has_real_sentiment_data(payload: Any) -> bool:
    if not isinstance(payload, dict) or not payload.get("ok"):
        return False
    sent = payload.get("sentiment") or {}
    return bool(
        (int(sent.get("limit_up_count") or 0) + int(sent.get("limit_down_count") or 0) + int(sent.get("broken_count") or 0)) > 0
        or sent.get("cycle_phase") != "盘前待开盘"
    )


def get_tape_sentiment_radar(date_str: str | None = None, force: bool = False) -> dict[str, Any]:
    """获取开盘啦/同花顺/东财级看盘情绪周期、主力净流入与实时盘口异动雷达（零阻塞 SWR + 复用线程池 + 防空表覆写）。"""
    from .market_calendar import market_phase_label

    phase_info = market_phase_label()
    trade_date = (date_str or latest_trade_date()).strip()
    is_open = bool(phase_info.get("is_market_open"))
    ttl = _CACHE_TTL_SEC if is_open else 3600
    stale_ttl = 600 if is_open else 86400
    cache_key = f"client:tape_radar:v1:{trade_date}"

    if not force and not is_open:
        mem_hit = cache.get(cache_key)
        if _has_real_sentiment_data(mem_hit):
            return mem_hit
        saved = get_setting(f"{_LAST_VALID_TAPE_KEY}:{trade_date}")
        if _has_real_sentiment_data(saved):
            cache.set(cache_key, saved, ttl=ttl)
            return saved

    def _safe_call(fn, *args, **kwargs):
        try:
            res = fn(*args, **kwargs)
            return res if isinstance(res, pd.DataFrame) else pd.DataFrame()
        except Exception as exc:  # noqa: BLE001
            log.debug("tape_radar 子接口降级 (%s): %s", getattr(fn, "__name__", fn), exc)
            return pd.DataFrame()

    def _build() -> dict[str, Any]:
        f_zt = _TAPE_POOL.submit(_safe_call, source.limit_up_pool, trade_date)
        f_dt = _TAPE_POOL.submit(_safe_call, source.limit_down_pool, trade_date)
        f_zb = _TAPE_POOL.submit(_safe_call, source.broken_pool, trade_date)
        f_pzt = _TAPE_POOL.submit(_safe_call, source.prev_limit_up_pool, trade_date)
        f_flow = _TAPE_POOL.submit(_safe_call, source.fund_flow_top, 12)
        if is_open:
            f_buy = _TAPE_POOL.submit(_safe_call, source.market_changes, "大笔买入")
            f_rocket = _TAPE_POOL.submit(_safe_call, source.market_changes, "火箭发射")
            f_seal = _TAPE_POOL.submit(_safe_call, source.market_changes, "封涨停板")
            f_dive = _TAPE_POOL.submit(_safe_call, source.market_changes, "高台跳水")
        else:
            f_buy = f_rocket = f_seal = f_dive = None

        def _wait(fut, timeout_s: float = 6.5) -> pd.DataFrame:
            if fut is None:
                return pd.DataFrame()
            try:
                return fut.result(timeout=timeout_s)
            except Exception:
                return pd.DataFrame()

        zt_df = _wait(f_zt)
        dt_df = _wait(f_dt)
        zb_df = _wait(f_zb)
        prev_zt_df = _wait(f_pzt)
        flow_df = _wait(f_flow)
        buy_df = _wait(f_buy, 4.5)
        rocket_df = _wait(f_rocket, 4.5)
        seal_df = _wait(f_seal, 4.5)
        dive_df = _wait(f_dive, 4.5)

        sentiment = _compute_sentiment_cycle(zt_df, dt_df, zb_df, prev_zt_df)
        if sentiment.get("cycle_phase") == "盘前待开盘":
            prev_saved = get_setting(f"{_LAST_VALID_TAPE_KEY}:{trade_date}")
            if _has_real_sentiment_data(prev_saved):
                sentiment = prev_saved["sentiment"]
            else:
                derived = _derive_sentiment_from_cockpit_snapshot(trade_date)
                if derived is not None:
                    sentiment = derived

        main_fund_top = _parse_main_fund_top(flow_df, limit=12)
        tape_changes = _parse_tape_changes(
            [
                ("封涨停板", "red", seal_df),
                ("火箭发射", "volcano", rocket_df),
                ("大笔买入", "orange", buy_df),
                ("高台跳水", "green", dive_df),
            ],
            limit=24,
        )
        if not tape_changes:
            prev_saved = get_setting(f"{_LAST_VALID_TAPE_KEY}:{trade_date}")
            if isinstance(prev_saved, dict) and prev_saved.get("tape_changes"):
                tape_changes = prev_saved["tape_changes"]

        payload = {
            "ok": True,
            "trade_date": trade_date,
            "updated_at": datetime.now().strftime("%H:%M:%S"),
            "sentiment": sentiment,
            "main_fund_top": main_fund_top,
            "tape_changes": tape_changes,
        }
        if _has_real_sentiment_data(payload):
            try:
                set_setting(f"{_LAST_VALID_TAPE_KEY}:{trade_date}", payload)
            except Exception:
                pass
        return payload

    now_hm = datetime.now().hour * 100 + datetime.now().minute
    is_premarket_before_open = bool(phase_info.get("is_trade_day")) and (now_hm < 925) and (trade_date == str(phase_info.get("today") or ""))

    return cache.cached_swr(
        cache_key,
        ttl=ttl,
        stale_ttl=stale_ttl,
        fn=_build,
        force_refresh=force,
        valid=lambda v: _has_real_sentiment_data(v) or is_premarket_before_open,
    )


def build_smart_money_resonance(date_str: str | None = None) -> dict[str, Any]:
    """零外网 <15ms 聚合四路聪明钱共振视图：
    1. 宏观 ERP 与宽基估值位置（market_daily_facts + macro_series）
    2. 龙虎榜机构/游资净买聚焦（lhb_daily_summary）
    3. 融资余额与成交热度（market_daily_facts + macro_series）
    4. 行业资金主线 Top 5（industry_daily_facts）
    """
    from datetime import timedelta
    from ..market_store import market_store

    ref_date = (date_str or latest_trade_date()).strip()[:10]
    start_30d = (datetime.strptime(ref_date, "%Y-%m-%d") - timedelta(days=35)).strftime("%Y-%m-%d")

    # 1) 最新市场日度事实 + ERP / 两融兜底
    facts = market_store.get_market_daily_facts(start_30d, ref_date)
    latest_fact = facts[-1] if facts else {}
    erp_pct = latest_fact.get("erp_pct")
    hs300_pe = latest_fact.get("hs300_pe")
    cn10y = latest_fact.get("cn10y_yield")
    margin_yi = latest_fact.get("margin_balance_yi")
    turnover_yi = latest_fact.get("total_turnover_yi")

    if erp_pct is None or hs300_pe is None or cn10y is None:
        try:
            bonds, pe_rows = market_store.erp_observations(ref_date)
            if pe_rows and hs300_pe is None:
                hs300_pe = pe_rows[-1].get("val1")
            if bonds and cn10y is None:
                cn10y = bonds[-1].get("val1")
            if hs300_pe and float(hs300_pe) > 0 and cn10y is not None and erp_pct is None:
                erp_pct = round((100.0 / float(hs300_pe)) - float(cn10y), 2)
        except Exception:
            pass
    if margin_yi is None:
        try:
            ms = market_store.get_macro_series("margin_balance", limit=2)
            if ms and ms[-1].get("val1") is not None:
                margin_yi = round(float(ms[-1]["val1"]), 1)
        except Exception:
            pass

    # 2) 龙虎榜近 5 个记录日机构/游资净买聚合
    lhb_rows = market_store.get_lhb_range_summaries(start_30d, ref_date)
    lhb_latest = lhb_rows[-1] if lhb_rows else {}
    lhb_date = str(lhb_latest.get("date") or "")
    inst_net_yi = _safe_float(lhb_latest.get("inst_net_buy_yi") or lhb_latest.get("net_buy_yi"))
    lhb_top_stocks: list[dict[str, Any]] = []
    for rec in (lhb_latest.get("items") or lhb_latest.get("stocks") or [])[:6]:
        if isinstance(rec, dict) and rec.get("code"):
            lhb_top_stocks.append({
                "code": str(rec.get("code")).zfill(6),
                "name": str(rec.get("name") or rec.get("code"))[:16],
                "net_buy_yi": _safe_float(rec.get("net_buy_yi") or rec.get("inst_net_yi")),
                "tag": str(rec.get("seat_tag") or rec.get("reason") or "")[:18],
            })

    # 3) 同花顺行业近 5 日净流入主线 Top 5
    ind_rollup = market_store.query_industry_period_rollup(
        (datetime.strptime(ref_date, "%Y-%m-%d") - timedelta(days=10)).strftime("%Y-%m-%d"),
        ref_date,
    )
    ind_items = [x for x in (ind_rollup.get("items") or []) if x.get("sum_net_inflow_yi") is not None]
    ind_items.sort(key=lambda x: float(x.get("sum_net_inflow_yi") or -1e9), reverse=True)
    top_industries = [
        {
            "name": str(x.get("name") or ""),
            "period_pct": x.get("period_pct"),
            "net_inflow_yi": x.get("sum_net_inflow_yi"),
            "crowding_pct": x.get("avg_crowding_pct"),
        }
        for x in ind_items[:5]
    ]

    # 4) 综合共振信号（白盒评分，0-4 路偏多计数）
    bullish_signals: list[str] = []
    caution_signals: list[str] = []
    if erp_pct is not None:
        if erp_pct >= 5.5:
            bullish_signals.append(f"股债性价比 ERP {erp_pct:.2f}%（高赔率区间）")
        elif erp_pct <= 3.5:
            caution_signals.append(f"ERP {erp_pct:.2f}%（估值性价比收窄）")
    if inst_net_yi is not None:
        if inst_net_yi > 0:
            bullish_signals.append(f"龙虎榜机构净买入 {inst_net_yi:+.2f} 亿")
        elif inst_net_yi < -2.0:
            caution_signals.append(f"龙虎榜机构净卖出 {inst_net_yi:.2f} 亿")
    if top_industries and (top_industries[0].get("net_inflow_yi") or 0) > 0:
        bullish_signals.append(f"主力聚焦「{top_industries[0]['name']}」")
    if turnover_yi is not None and float(turnover_yi) >= 15000:
        bullish_signals.append(f"成交额 {float(turnover_yi)/10000:.2f} 万亿（流动性充裕）")

    if len(bullish_signals) >= 2 and not caution_signals:
        resonance_label = "多路共振偏暖"
        resonance_color = "#dc2626"
    elif caution_signals and not bullish_signals:
        resonance_label = "资金分歧偏谨慎"
        resonance_color = "#16a34a"
    else:
        resonance_label = "结构轮动观察"
        resonance_color = "#2563eb"

    return {
        "ok": True,
        "trade_date": ref_date,
        "resonance_label": resonance_label,
        "resonance_color": resonance_color,
        "bullish_signals": bullish_signals[:4],
        "caution_signals": caution_signals[:3],
        "macro_erp": {
            "hs300_pe": hs300_pe,
            "cn10y_yield": cn10y,
            "erp_pct": erp_pct,
            "margin_balance_yi": margin_yi,
            "total_turnover_yi": turnover_yi,
        },
        "lhb": {
            "date": lhb_date,
            "inst_net_buy_yi": inst_net_yi,
            "top_stocks": lhb_top_stocks,
        },
        "top_industries": top_industries,
    }
