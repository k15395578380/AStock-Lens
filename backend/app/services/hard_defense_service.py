"""次日硬防线与应对路标白盒计算引擎（0 LLM 延迟，100% 基于本地 market.db 日线与量能台账）。

核心能力：
1. 指数硬防线（上证 / 创业板 / 沪深300）：计算 MA5、MA20、10日箱体下沿、10日箱体上沿、ATR14 波动带宽、次日多空分界与防守底线；
2. 量能硬防线（两市成交额）：基于近 20 个交易日 `market_daily_facts` 计算 5日均量、P25 缩量警戒线、P75 放量进攻线；
3. 情绪硬防线：基于情绪温度、炸板率、昨日涨停溢价给出冰点/过热/分化量化锚点；
4. 结构化 `Trigger -> Action` 应对路标数组 + 供 `scenario_tracker_service` 次日自动数字验真的 `numeric_anchors`。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

import numpy as np

from ..market_store import market_store
from .utils import clean_json, safe_round

log = logging.getLogger(__name__)

INDEX_DEFENSE_TARGETS = (
    ("IDX_SH000001", "sh000001", "上证综指"),
    ("IDX_SZ399006", "sz399006", "创业板指"),
    ("IDX_SH000300", "sh000300", "沪深300"),
)


def _compute_index_defense(store_code: str, symbol: str, name: str, as_of_date: str) -> dict[str, Any] | None:
    try:
        dt = datetime.strptime(as_of_date[:10], "%Y-%m-%d")
        start = (dt - timedelta(days=90)).strftime("%Y-%m-%d")
        df = market_store.get_daily_bars(store_code, start=start, end=as_of_date[:10])
    except Exception:
        return None
    if df is None or df.empty or len(df) < 5:
        return None

    closes = df["close"].astype(float).to_numpy()
    highs = df["high"].astype(float).to_numpy() if "high" in df.columns else closes
    lows = df["low"].astype(float).to_numpy() if "low" in df.columns else closes

    last_close = float(closes[-1])
    ma5 = float(np.mean(closes[-5:]))
    ma10 = float(np.mean(closes[-min(10, len(closes)):]))
    ma20 = float(np.mean(closes[-min(20, len(closes)):]))
    box_low_10d = float(np.min(lows[-min(10, len(lows)):]))
    box_high_10d = float(np.max(highs[-min(10, len(highs)):]))

    # ATR14（真实波幅均值）
    if len(closes) >= 2:
        prev_c = closes[:-1]
        tr = np.maximum(
            highs[1:] - lows[1:],
            np.maximum(np.abs(highs[1:] - prev_c), np.abs(lows[1:] - prev_c)),
        )
        atr14 = float(np.mean(tr[-min(14, len(tr)):]))
    else:
        atr14 = last_close * 0.01

    # 客观硬防线：取 MA5 / MA20 / 10日箱体下沿 中低于当前收盘价最近的强支撑，若全在上方则取 close - 0.8*ATR14
    below_cands = [v for v in (ma5, ma20, box_low_10d) if v < last_close * 0.998]
    if below_cands:
        defense_line = max(below_cands)
    else:
        defense_line = last_close - 0.8 * atr14

    # 压力位：取 MA5 / MA20 / 10日箱体上沿 中高于收盘价最近的阻力
    above_cands = [v for v in (ma5, ma20, box_high_10d) if v > last_close * 1.002]
    if above_cands:
        resistance_line = min(above_cands)
    else:
        resistance_line = last_close + 0.8 * atr14

    dist_defense_pct = (last_close - defense_line) / last_close * 100.0 if last_close > 0 else 0.0
    above_ma5 = last_close >= ma5
    above_ma20 = last_close >= ma20

    if above_ma5 and above_ma20:
        trend_tag = "多头均线之上"
    elif (not above_ma5) and above_ma20:
        trend_tag = "回踩中期均线"
    elif above_ma5 and (not above_ma20):
        trend_tag = "弱反弹受压MA20"
    else:
        trend_tag = "空头均线之下"

    return {
        "symbol": symbol,
        "name": name,
        "close": safe_round(last_close, 2),
        "ma5": safe_round(ma5, 2),
        "ma10": safe_round(ma10, 2),
        "ma20": safe_round(ma20, 2),
        "box_low_10d": safe_round(box_low_10d, 2),
        "box_high_10d": safe_round(box_high_10d, 2),
        "atr14": safe_round(atr14, 2),
        "defense_line": safe_round(defense_line, 2),
        "resistance_line": safe_round(resistance_line, 2),
        "dist_defense_pct": safe_round(dist_defense_pct, 2),
        "trend_tag": trend_tag,
    }


def _compute_volume_defense(as_of_date: str, today_turnover_yi: float | None = None) -> dict[str, Any]:
    try:
        dt = datetime.strptime(as_of_date[:10], "%Y-%m-%d")
        start = (dt - timedelta(days=45)).strftime("%Y-%m-%d")
        facts = market_store.get_market_daily_facts(start, as_of_date[:10])
    except Exception:
        facts = []

    vols = [float(f["total_turnover_yi"]) for f in facts if f.get("total_turnover_yi") and float(f["total_turnover_yi"]) > 0]
    if today_turnover_yi and today_turnover_yi > 0:
        if not vols or abs(vols[-1] - today_turnover_yi) > 5.0:
            vols.append(float(today_turnover_yi))

    if not vols:
        base = float(today_turnover_yi or 12000.0)
        return {
            "available": False,
            "today_yi": safe_round(today_turnover_yi, 1),
            "avg_5d_yi": safe_round(base, 1),
            "p25_defense_yi": safe_round(base * 0.85, 0),
            "p75_attack_yi": safe_round(base * 1.12, 0),
            "sample_days": 0,
        }

    recent20 = vols[-20:]
    avg_5d = float(np.mean(vols[-min(5, len(vols)):]))
    p25 = float(np.percentile(recent20, 25)) if len(recent20) >= 4 else avg_5d * 0.86
    p75 = float(np.percentile(recent20, 75)) if len(recent20) >= 4 else avg_5d * 1.12
    cur_v = float(today_turnover_yi) if (today_turnover_yi and today_turnover_yi > 0) else vols[-1]

    return {
        "available": True,
        "today_yi": safe_round(cur_v, 1),
        "avg_5d_yi": safe_round(avg_5d, 1),
        "p25_defense_yi": safe_round(min(p25, avg_5d * 0.9), 0),
        "p75_attack_yi": safe_round(max(p75, avg_5d * 1.08), 0),
        "sample_days": len(recent20),
    }


def compute_next_day_hard_defenses(
    date_str: str,
    today_turnover_yi: float | None = None,
    sentiment_temp: int | None = None,
    broken_rate: float | None = None,
    prev_lu_avg_pct: float | None = None,
    top_sector: str = "",
) -> dict[str, Any]:
    """生成次日硬防线 + 结构化 Trigger -> Action 应对路标 + 次日验真数字锚点。"""
    index_lines: list[dict[str, Any]] = []
    for store_code, sym, nm in INDEX_DEFENSE_TARGETS:
        res = _compute_index_defense(store_code, sym, nm, date_str)
        if res:
            index_lines.append(res)

    vol_def = _compute_volume_defense(date_str, today_turnover_yi=today_turnover_yi)
    sh_def = next((x for x in index_lines if x["symbol"] == "sh000001"), None)
    cy_def = next((x for x in index_lines if x["symbol"] == "sz399006"), None)

    try:
        temp_v = int(float(sentiment_temp)) if sentiment_temp not in (None, "") else 50
    except (TypeError, ValueError):
        temp_v = 50
    vol_atk = vol_def.get("p75_attack_yi") or 13500
    vol_def_yi = vol_def.get("p25_defense_yi") or 10000
    avg_5d = vol_def.get("avg_5d_yi") or 12000

    # 结构化 Trigger -> Action 应对路标（无骑墙“若…则…”废话，直接给量化阈值与对应仓位纪律）
    signposts: list[dict[str, Any]] = []
    if sh_def:
        signposts.append({
            "axis": "指数硬防线",
            "trigger": f"上证守住 {sh_def['defense_line']} 点（距收盘 {sh_def['dist_defense_pct']}%）且不有效跌破",
            "action": f"维持正常轮动节奏，围绕 {top_sector or '领涨主线'} 回踩低吸；有效跌破 {sh_def['defense_line']} 点即停止左侧补仓、先控回撤。",
            "level": "warning" if sh_def["trend_tag"] in ("空头均线之下", "弱反弹受压MA20") else "info",
        })
    signposts.append({
        "axis": "量能硬防线",
        "trigger": f"全天预期成交额 ≥ {vol_atk:.0f} 亿（进攻线） vs ＜ {vol_def_yi:.0f} 亿（缩量警戒线，5日均量 {avg_5d:.0f} 亿）",
        "action": f"放量过 {vol_atk:.0f} 亿可顺势加码主线前排；缩量跌破 {vol_def_yi:.0f} 亿严禁追高接力，仅做高抛降波。",
        "level": "info",
    })
    if temp_v >= 78 or (broken_rate is not None and broken_rate >= 35.0):
        signposts.append({
            "axis": "情绪分歧防线",
            "trigger": f"当前情绪温度 {temp_v}℃" + (f"、炸板率 {broken_rate:.1f}%" if broken_rate is not None else ""),
            "action": "高位接力进入分歧兑现区，早盘冲高先兑现连板/高标利润，等午后承接企稳再看低位补涨。",
            "level": "danger",
        })
    elif temp_v <= 32:
        signposts.append({
            "axis": "情绪冰点防线",
            "trigger": f"当前情绪温度 {temp_v}℃（低温冰点区）",
            "action": "恐慌释放后不盲目割肉，紧盯早盘前30分钟红盘家数与跌停数是否同步收敛，出现首板抗跌龙头再轻仓试错。",
            "level": "warning",
        })
    else:
        lu_txt = f"、昨日涨停溢价 {prev_lu_avg_pct:+.2f}%" if prev_lu_avg_pct is not None else ""
        signposts.append({
            "axis": "情绪与接力防线",
            "trigger": f"情绪温度 {temp_v}℃{lu_txt}",
            "action": "情绪处于可控区间，核心看早盘领涨板块是否放量换手承接，避免无量脉冲追高。",
            "level": "info",
        })

    numeric_anchors = {
        "sh_defense_line": sh_def["defense_line"] if sh_def else None,
        "sh_resistance_line": sh_def["resistance_line"] if sh_def else None,
        "cy_defense_line": cy_def["defense_line"] if cy_def else None,
        "vol_attack_yi": vol_atk,
        "vol_defense_yi": vol_def_yi,
        "avg_5d_yi": avg_5d,
        "sentiment_temp": temp_v,
        "top_sector": top_sector,
    }

    return clean_json({
        "date": date_str,
        "indices": index_lines,
        "volume": vol_def,
        "signposts": signposts,
        "numeric_anchors": numeric_anchors,
    })
