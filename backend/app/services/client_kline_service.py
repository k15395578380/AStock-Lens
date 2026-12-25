"""客户看盘端高速多周期K线（日K/周K/月K）+ MA5/10/20/60 + 短线/长线/微观三维白盒诊断服务。

纯客观行情计算，零 AI 成本，支持指数与个股/ETF，复用腾讯前复权 K 线通道。
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any

import pandas as pd

from ..datasource.akshare_source import market_prefix, parse_cn_num, tracked_call
from . import cache
from .http_pool import get_http_client
from .market_calendar import market_phase_label
from .utils import safe_round

log = logging.getLogger(__name__)

VALID_PERIODS = ("day", "week", "month")


def _normalize_tx_symbol(symbol: str, is_index: bool = False) -> tuple[str, str]:
    raw = str(symbol or "").strip().lower()
    if raw.startswith(("sh", "sz", "bj")):
        return raw, raw[2:].zfill(6)
    pure = re.sub(r"[^0-9]", "", raw).zfill(6)
    if is_index:
        if pure.startswith(("399", "980")):
            return f"sz{pure}", pure
        return f"sh{pure}", pure
    return f"{market_prefix(pure)}{pure}", pure


def _pull_tx_kline_period_df(
    sym: str,
    period: str,
    start_year: int,
    end_year: int,
    count: int,
    adj: str,
) -> pd.DataFrame:
    p = period if period in VALID_PERIODS else "day"
    url = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
    params = {
        "_var": f"kline_{p}",
        "param": f"{sym},{p},{start_year}-01-01,{end_year}-12-31,{count},{adj}",
    }
    resp = get_http_client().get(url, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=8.0)
    resp.raise_for_status()
    txt = resp.text
    eq_pos = txt.find("={")
    payload = json.loads(txt[eq_pos + 1:] if eq_pos >= 0 else txt)
    node = (payload.get("data") or {}).get(sym) or {}
    arr = node.get(f"qfq{p}") or node.get(p) or node.get(f"hfq{p}") or []
    records: list[dict[str, Any]] = []
    for item in arr:
        if not isinstance(item, list) or len(item) < 3:
            continue
        dt_s = str(item[0])[:10]
        op = parse_cn_num(item[1]) if len(item) > 1 else None
        cl = parse_cn_num(item[2])
        hi = parse_cn_num(item[3]) if len(item) > 3 else cl
        lo = parse_cn_num(item[4]) if len(item) > 4 else cl
        vol = parse_cn_num(item[5]) if len(item) > 5 else None
        if dt_s and cl and cl > 0:
            records.append({
                "date": dt_s,
                "open": float(op) if op else float(cl),
                "close": float(cl),
                "high": float(hi) if hi else float(cl),
                "low": float(lo) if lo else float(cl),
                "volume": float(vol) if vol is not None else None,
            })
    return pd.DataFrame(records)


def compute_kline_technicals(df: pd.DataFrame, days: int = 90, period: str = "day") -> dict[str, Any]:
    """根据标准 OHLCV DataFrame 计算 MA5/10/20/60、支撑压力位、量比与短线/长线/微观三维诊断。"""
    p = period if period in VALID_PERIODS else "day"
    if df is None or df.empty:
        return {"bars": [], "summary": None}

    work = df.copy()
    for col in ("open", "close", "high", "low", "volume"):
        if col in work.columns:
            work[col] = pd.to_numeric(work[col], errors="coerce")
    work = work.dropna(subset=["close"])
    work = work[work["close"] > 0].sort_values("date").reset_index(drop=True)
    if work.empty:
        return {"bars": [], "summary": None}

    work["prev_close"] = work["close"].shift(1)
    work["pct"] = ((work["close"] - work["prev_close"]) / work["prev_close"] * 100.0).where(work["prev_close"] > 0)
    work["amp"] = ((work["high"] - work["low"]) / work["prev_close"] * 100.0).where(work["prev_close"] > 0)
    work["ma5"] = work["close"].rolling(5, min_periods=1).mean()
    work["ma10"] = work["close"].rolling(10, min_periods=1).mean()
    work["ma20"] = work["close"].rolling(20, min_periods=1).mean()
    work["ma60"] = work["close"].rolling(60, min_periods=1).mean()

    sliced = work.tail(max(20, min(days, 240))).reset_index(drop=True)
    bars: list[dict[str, Any]] = []
    for _, r in sliced.iterrows():
        bars.append({
            "date": str(r["date"])[:10],
            "open": safe_round(r["open"], 2),
            "close": safe_round(r["close"], 2),
            "high": safe_round(r["high"], 2),
            "low": safe_round(r["low"], 2),
            "volume": safe_round(r["volume"], 0) if pd.notna(r.get("volume")) else 0,
            "pct": safe_round(r["pct"], 2) if pd.notna(r.get("pct")) else None,
            "ma5": safe_round(r["ma5"], 2),
            "ma10": safe_round(r["ma10"], 2),
            "ma20": safe_round(r["ma20"], 2),
            "ma60": safe_round(r["ma60"], 2),
        })

    last = sliced.iloc[-1]
    c = float(last["close"])
    ma5 = float(last["ma5"])
    ma10 = float(last["ma10"])
    ma20 = float(last["ma20"])
    ma60 = float(last["ma60"])
    last_pct = safe_round(last["pct"], 2) if pd.notna(last.get("pct")) else None

    tail20 = sliced.tail(20)
    high_20d = float(tail20["high"].max()) if pd.notna(tail20["high"].max()) else c
    low_20d = float(tail20["low"].min()) if pd.notna(tail20["low"].min()) else c
    span20 = high_20d - low_20d
    pos_20d_pct = safe_round((c - low_20d) / span20 * 100.0, 1) if span20 > 1e-6 else 50.0

    tail60 = sliced.tail(60)
    high_60d = float(tail60["high"].max()) if pd.notna(tail60["high"].max()) else c
    low_60d = float(tail60["low"].min()) if pd.notna(tail60["low"].min()) else c
    span60 = high_60d - low_60d
    pos_60d_pct = safe_round((c - low_60d) / span60 * 100.0, 1) if span60 > 1e-6 else 50.0

    chg_20_pct = (
        safe_round((c - float(tail20.iloc[0]["close"])) / float(tail20.iloc[0]["close"]) * 100.0, 1)
        if len(tail20) >= 2 and float(tail20.iloc[0]["close"]) > 0
        else None
    )
    chg_60_pct = (
        safe_round((c - float(tail60.iloc[0]["close"])) / float(tail60.iloc[0]["close"]) * 100.0, 1)
        if len(tail60) >= 2 and float(tail60.iloc[0]["close"]) > 0
        else None
    )

    vol_ratio_5d: float | None = None
    if "volume" in sliced.columns and len(sliced) >= 6:
        cur_v = sliced.iloc[-1]["volume"]
        prev5_v = sliced.iloc[-6:-1]["volume"].mean()
        if pd.notna(cur_v) and pd.notna(prev5_v) and float(prev5_v) > 0:
            vol_ratio_5d = safe_round(float(cur_v) / float(prev5_v), 2)

    amp_5d_avg = (
        safe_round(float(sliced.tail(5)["amp"].dropna().mean()), 2)
        if not sliced.tail(5)["amp"].dropna().empty
        else None
    )

    # 微观关键支撑/压力位
    support_px = safe_round(max(low_20d, min(ma20, c * 0.97)), 2) if c >= ma20 else safe_round(low_20d, 2)
    resistance_px = safe_round(high_20d, 2) if c <= high_20d * 0.995 else safe_round(high_60d, 2)

    unit_lbl = "日" if p == "day" else ("周" if p == "week" else "月")

    # 短线/当前周期趋势判断
    if c >= ma5 >= ma10 >= ma20:
        trend_tag = "多头排列"
        trend_color = "#D91E2A"
        plain_verdict = f"均线呈标准多头排列（现价站稳MA5/10/20上方），近20{unit_lbl}处于{pos_20d_pct:.0f}%高位区，趋势偏强，回踩均线承接更佳。"
    elif c >= ma20 and c >= ma5:
        trend_tag = "均线上方偏强"
        trend_color = "#1D4ED8"
        plain_verdict = f"现价稳在20{unit_lbl}生命线（{ma20:.2f}）与5{unit_lbl}线上方，处于近20{unit_lbl}{pos_20d_pct:.0f}%分位，节奏偏多，留意放量持续性。"
    elif c <= ma5 <= ma10 <= ma20:
        trend_tag = "空头承压"
        trend_color = "#008A5E"
        plain_verdict = f"均线空头压制（现价低于MA5/10/20），处于近20{unit_lbl}{pos_20d_pct:.0f}%低位区，暂以防守观望为主，待重新站上5{unit_lbl}线。"
    elif c < ma20:
        trend_tag = "生命线下方"
        trend_color = "#008A5E"
        plain_verdict = f"现价位于20{unit_lbl}均线（{ma20:.2f}）下方，短期偏弱震荡，向上反抽先看20{unit_lbl}线压力。"
    else:
        trend_tag = "箱体震荡"
        trend_color = "#475569"
        plain_verdict = f"均线交织、处于近20{unit_lbl}区间{pos_20d_pct:.0f}%位置，方向尚未明朗，以区间高抛低吸思路观察。"

    if vol_ratio_5d is not None:
        if vol_ratio_5d >= 1.5:
            plain_verdict += f" 最新量能较5{unit_lbl}均量放大{vol_ratio_5d:.1f}倍，资金博弈明显升温。"
        elif vol_ratio_5d <= 0.65:
            plain_verdict += f" 最新量能缩至5{unit_lbl}均量的{vol_ratio_5d:.2f}倍，盘面惜售观望。"

    # 长线/中长期结构判断（基于 MA60 与 60 期区间位置）
    if c >= ma60 and ma20 >= ma60:
        lt_tag = "中长线多头"
        lt_color = "#D91E2A"
        lt_verdict = f"站稳60{unit_lbl}季线（{ma60:.2f}）上方，近60{unit_lbl}区间分位{pos_60d_pct:.0f}%" + (
            f"（累计{chg_60_pct:+.1f}%）" if chg_60_pct is not None else ""
        ) + "，大周期上升结构完好。"
    elif c >= ma60:
        lt_tag = "中长线筑底修复"
        lt_color = "#1D4ED8"
        lt_verdict = f"价格已重回60{unit_lbl}线（{ma60:.2f}）上方，正从左侧磨底转向右侧修复，观察20{unit_lbl}线能否上穿确认。"
    elif pos_60d_pct <= 25:
        lt_tag = "长线低位蓄势"
        lt_color = "#008A5E"
        lt_verdict = f"位于60{unit_lbl}线（{ma60:.2f}）下方且处于近60{unit_lbl}低位区间（{pos_60d_pct:.0f}%分位），赔率改善但仍缺右侧趋势信号。"
    else:
        lt_tag = "中长线承压整理"
        lt_color = "#475569"
        lt_verdict = f"暂受60{unit_lbl}线（{ma60:.2f}）压制，中线仍处消化筹码阶段，重点结合基本面估值判断是否左侧分批观察。"

    return {
        "bars": bars,
        "summary": {
            "period": p,
            "last_close": safe_round(c, 2),
            "last_pct": last_pct,
            "ma5": safe_round(ma5, 2),
            "ma10": safe_round(ma10, 2),
            "ma20": safe_round(ma20, 2),
            "ma60": safe_round(ma60, 2),
            "high_20d": safe_round(high_20d, 2),
            "low_20d": safe_round(low_20d, 2),
            "high_60d": safe_round(high_60d, 2),
            "low_60d": safe_round(low_60d, 2),
            "pos_20d_pct": pos_20d_pct,
            "pos_60d_pct": pos_60d_pct,
            "chg_20_pct": chg_20_pct,
            "chg_60_pct": chg_60_pct,
            "vol_ratio_5d": vol_ratio_5d,
            "amp_5d_avg": amp_5d_avg,
            "support_px": support_px,
            "resistance_px": resistance_px,
            "trend_tag": trend_tag,
            "trend_color": trend_color,
            "plain_verdict": plain_verdict,
            "long_term": {
                "tag": lt_tag,
                "color": lt_color,
                "verdict": lt_verdict,
            },
        },
    }


def _build_kline_overlays(
    pure_code: str,
    is_index: bool,
    summary: dict[str, Any] | None,
) -> dict[str, Any]:
    """零外网开销构建 K 线投研叠加层：硬防线支撑/压力 + 基本面安全垫水平线 + 龙虎榜/解禁事件标记。"""
    price_lines: list[dict[str, Any]] = []
    event_markers: list[dict[str, Any]] = []
    if summary:
        sup = summary.get("support_px")
        res = summary.get("resistance_px")
        if sup:
            price_lines.append({"label": f"支撑 {sup}", "value": float(sup), "color": "#059669", "kind": "support"})
        if res:
            price_lines.append({"label": f"压力 {res}", "value": float(res), "color": "#DC2626", "kind": "resistance"})

    if not is_index and pure_code:
        try:
            from ..market_store import market_store

            ledger = market_store.get_fundamental_ledger(f"A:{pure_code}", "deep_f10_v2", max_age_hours=2160.0)
            if isinstance(ledger, dict):
                unlocks = ledger.get("unlocks") or {}
                if unlocks.get("has_upcoming_6m") and unlocks.get("next_date"):
                    event_markers.append({
                        "date": str(unlocks["next_date"])[:10],
                        "label": f"限售解禁({unlocks.get('next_ratio_pct') or '--'}%)",
                        "kind": "unlock",
                        "color": "#D97706",
                    })
                sugg = ledger.get("suggested_alerts") or {}
                if sugg.get("alert_low"):
                    price_lines.append({
                        "label": f"安全垫 {sugg['alert_low']}",
                        "value": float(sugg["alert_low"]),
                        "color": "#1D4ED8",
                        "kind": "valuation_floor",
                    })

            from datetime import timedelta as _td

            today_s = datetime.now().strftime("%Y-%m-%d")
            start_s = (datetime.now() - _td(days=45)).strftime("%Y-%m-%d")
            for row in market_store.get_lhb_range_summaries(start_s, today_s):
                d_str = str(row.get("date") or "")[:10]
                for bucket in ("top_net_buy", "top_net_sell", "jg_top_buy"):
                    hit = next((x for x in (row.get(bucket) or []) if str(x.get("code") or "").zfill(6) == pure_code), None)
                    if hit:
                        net_v = hit.get("net_yi")
                        event_markers.append({
                            "date": d_str,
                            "label": f"龙虎榜({net_v:+.2f}亿)" if net_v is not None else "龙虎榜",
                            "kind": "lhb",
                            "color": "#DC2626" if (net_v or 0) >= 0 else "#16A34A",
                        })
                        break
        except Exception as exc:  # noqa: BLE001
            log.debug("构建K线投研叠加层跳过(%s): %s", pure_code, exc)

    return {"price_lines": price_lines[:4], "event_markers": event_markers[:6]}


def get_client_kline(
    symbol: str,
    is_index: bool = False,
    days: int = 90,
    period: str = "day",
) -> dict[str, Any]:
    """获取个股/ETF/指数的多周期 K 线（日K/周K/月K）+ 本地优先零延迟回填 + 投研叠加层。"""
    p = period if period in VALID_PERIODS else "day"
    sym, pure_code = _normalize_tx_symbol(symbol, is_index=is_index)
    adj = "" if is_index else "qfq"
    phase = market_phase_label()
    is_open = bool(phase.get("is_market_open"))
    bench_date = str(phase.get("benchmark_date") or "")[:10]
    ttl = 60 if (is_open and p == "day") else 1800
    cache_key = f"client:kline_v3:{sym}:{p}:{days}:{adj}"

    def _build() -> dict[str, Any]:
        from ..market_store import market_store

        df = pd.DataFrame()
        local_hit = False
        if p == "day" and not is_index and not is_open:
            try:
                loc_df = market_store.get_daily_bars(pure_code, start="2020-01-01")
                if (
                    loc_df is not None
                    and len(loc_df) >= max(days, 60)
                    and (not bench_date or str(loc_df.iloc[-1]["date"]) >= bench_date)
                ):
                    df = loc_df
                    local_hit = True
            except Exception:
                pass

        if df.empty:
            end_year = datetime.now().year
            year_span = 2 if p == "day" else (5 if p == "week" else 10)
            start_year = end_year - year_span
            pull_count = max(days + 60, 160) if p == "day" else max(days + 60, 140)
            try:
                df = tracked_call(
                    f"看盘{p}K线(腾讯)",
                    lambda: _pull_tx_kline_period_df(sym, p, start_year, end_year, pull_count, adj),
                    retries=1,
                )
                if p == "day" and not is_index and df is not None and not df.empty:
                    try:
                        market_store.save_daily_bars(pure_code, df)
                    except Exception:
                        pass
            except Exception as exc:  # noqa: BLE001
                log.warning("拉取看盘%sK线 %s 失败: %s", p, sym, exc)
                if p == "day" and not is_index:
                    try:
                        df = market_store.get_daily_bars(pure_code, start="2020-01-01")
                        local_hit = not df.empty
                    except Exception:
                        df = pd.DataFrame()

        computed = compute_kline_technicals(df, days=days, period=p)
        overlays = _build_kline_overlays(pure_code, is_index=is_index, summary=computed["summary"])
        return {
            "ok": True,
            "symbol": sym,
            "code": pure_code,
            "period": p,
            "is_index": is_index,
            "local_hit": local_hit,
            "updated_at": datetime.now().strftime("%H:%M:%S"),
            "bars": computed["bars"],
            "summary": computed["summary"],
            "overlays": overlays,
        }

    stale_ttl = 1800 if p == "day" else 21600
    return cache.cached_swr(cache_key, ttl=ttl, stale_ttl=stale_ttl, fn=_build)
