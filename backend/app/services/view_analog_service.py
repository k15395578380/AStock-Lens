"""观点演进 2.0 · P3：类比记忆（今天像历史上的哪一天）。仅内部使用。

特征（只用本地可得的指数日线，缺哪个维度就跳过哪个维度）：
  沪指 / 深成指 / 创业板 / 科创50 / 沪深300 当日涨跌、创业板-沪指剪刀差、日内振幅（仅历史）、
  量能相对 20 日均值、前 3 日累计涨跌。
检索：按历史标准差做 z-score，在共有维度上算均方根距离，取最近 3 日（并要求有后续行情）。
输出：相似度、该日次日 / 次 3 日实际走势、你当时的定稿立场。
用法：>= 5 个近邻时，把「近邻次日上涨占比」作为概率预测的一个特征（仅小幅修正，见 view_cognition_service）。
"""
from __future__ import annotations

import logging
import math
import sqlite3
from datetime import datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)

IDX = {"sh": "IDX_SH000001", "sz": "IDX_SZ399001", "cy": "IDX_SZ399006", "kc": "IDX_SH000688", "hs": "IDX_SH000300"}
DIMS = ["sh", "sz", "cy", "kc", "hs", "gap", "turn", "mom3", "amp"]
MIN_HISTORY_DAYS = 30
EXCLUDE_RECENT_DAYS = 3

_CACHE: dict[str, Any] = {"sig": None, "data": None}


def _db_path():
    from ..config import DATA_DIR
    return DATA_DIR / "market.db"


def _load_history() -> dict[str, Any] | None:
    path = _db_path()
    if not path.exists():
        return None
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "select code,date,high,low,close,amount,pct from daily_bars where code in (%s) order by date"
            % ",".join("?" * len(IDX)), list(IDX.values())).fetchall()
        facts = con.execute(
            "select date,sh_pct,sz_pct,cy_pct,kc50_pct,hs300_pct,total_turnover_yi from market_daily_facts order by date"
        ).fetchall()
    except sqlite3.Error as exc:
        log.debug("类比历史读取失败: %s", exc)
        return None
    finally:
        con.close()
    if not rows:
        return None
    sig = (rows[-1][1], len(rows), facts[-1][0] if facts else "")
    if _CACHE["sig"] == sig:
        return _CACHE["data"]

    inv = {v: k for k, v in IDX.items()}
    by_date: dict[str, dict[str, dict[str, float | None]]] = {}
    for code, d, hi, lo, cl, amt, pct in rows:
        by_date.setdefault(d, {})[inv[code]] = {"high": hi, "low": lo, "close": cl, "amount": amt, "pct": pct}
    dates = sorted(d for d, v in by_date.items() if "sh" in v)

    # 上证 pct 序列：指数日线为底，facts 覆盖更新的日期
    pct_sh = {d: by_date[d]["sh"]["pct"] for d in dates}
    fact_map: dict[str, dict[str, float | None]] = {}
    for d, sh, sz, cy, kc, hs, tv in facts:
        fact_map[d] = {"sh": sh, "sz": sz, "cy": cy, "kc": kc, "hs": hs, "tv": tv}
        if sh is not None:
            pct_sh[d] = sh

    # 量能代理 = 沪指 + 深成指成交额（亿），用 facts 重叠日校准到「两市成交额」
    proxy = {d: ((by_date[d].get("sh") or {}).get("amount") or 0) / 1e8 + ((by_date[d].get("sz") or {}).get("amount") or 0) / 1e8
             for d in dates}
    ratios = [fact_map[d]["tv"] / proxy[d] for d in dates if d in fact_map and fact_map[d]["tv"] and proxy.get(d)]
    ratios.sort()
    scale = ratios[len(ratios) // 2] if ratios else 1.0
    proxy = {d: v * scale for d, v in proxy.items()}

    data = {"dates": dates, "by_date": by_date, "pct_sh": pct_sh, "proxy": proxy, "facts": fact_map}
    _CACHE.update(sig=sig, data=data)
    return data


def _trailing_mean(series: dict[str, float], dates: list[str], date_str: str, n: int = 20) -> float | None:
    prior = [series[d] for d in dates if d < date_str and series.get(d)]
    prior = prior[-n:]
    return sum(prior) / len(prior) if len(prior) >= 10 else None


def _mom3(pct_sh: dict[str, float | None], date_str: str) -> float | None:
    prior = [v for d, v in sorted(pct_sh.items()) if d < date_str and v is not None][-3:]
    return sum(prior) if len(prior) == 3 else None


def _hist_vec(h: dict[str, Any], d: str) -> dict[str, float]:
    bd = h["by_date"][d]
    v: dict[str, float] = {}
    for k in ("sh", "sz", "cy", "kc", "hs"):
        p = (bd.get(k) or {}).get("pct")
        if p is not None:
            v[k] = float(p)
    if "sh" in v and "cy" in v:
        v["gap"] = v["cy"] - v["sh"]
    m = _trailing_mean(h["proxy"], h["dates"], d)
    if m and h["proxy"].get(d):
        v["turn"] = h["proxy"][d] / m
    mo = _mom3(h["pct_sh"], d)
    if mo is not None:
        v["mom3"] = mo
    sh = bd.get("sh") or {}
    i = h["dates"].index(d)
    if i > 0 and sh.get("high") and sh.get("low"):
        prev = (h["by_date"][h["dates"][i - 1]].get("sh") or {}).get("close")
        if prev:
            v["amp"] = (sh["high"] - sh["low"]) / prev * 100
    return v


def _today_vec(h: dict[str, Any], date_str: str, anchors: dict[str, Any]) -> dict[str, float]:
    f = h["facts"].get(date_str) or {}
    v: dict[str, float] = {}
    for k in ("sh", "sz", "cy", "kc", "hs"):
        if f.get(k) is not None:
            v[k] = float(f[k])
    if "sh" not in v and anchors.get("sh_pct") is not None:
        v["sh"] = float(anchors["sh_pct"])
    if "cy" not in v and anchors.get("cy_pct") is not None:
        v["cy"] = float(anchors["cy_pct"])
    if "sh" in v and "cy" in v:
        v["gap"] = v["cy"] - v["sh"]
    tv = f.get("tv") or anchors.get("turnover_yi")
    m = _trailing_mean(h["proxy"], h["dates"], date_str)
    if tv and m:
        v["turn"] = float(tv) / m
    mo = _mom3(h["pct_sh"], date_str)
    if mo is not None:
        v["mom3"] = mo
    return v


def _target_date(phase: str, date_str: str, h: dict[str, Any]) -> str | None:
    """早报用的是上一个交易日的收盘特征；盘后用当日。盘中不做类比。"""
    if phase == "review":
        return date_str
    if phase == "morning":
        prior = [d for d in h["facts"] if d < date_str]
        return max(prior) if prior else None
    return None


def find_analogs(phase: str, date_str: str, anchors: dict[str, Any], k: int = 3) -> dict[str, Any]:
    try:
        return _find(phase, date_str, anchors, k)
    except Exception as exc:  # noqa: BLE001
        log.warning("类比检索失败（不影响出稿）: %s", exc)
        return {"status": "error", "analogs": []}


def _find(phase: str, date_str: str, anchors: dict[str, Any], k: int) -> dict[str, Any]:
    h = _load_history()
    if not h:
        return {"status": "no_history", "analogs": []}
    tdate = _target_date(phase, date_str, h)
    if not tdate:
        return {"status": "skip", "analogs": [], "note": "该时段不做类比检索"}
    if len(h["dates"]) < MIN_HISTORY_DAYS:
        return {"status": "insufficient", "analogs": [], "note": f"历史日线 {len(h['dates'])} 日，不足 {MIN_HISTORY_DAYS} 日"}

    today = _today_vec(h, tdate, anchors if phase == "review" else {})
    cutoff = (datetime.fromisoformat(tdate) - timedelta(days=EXCLUDE_RECENT_DAYS)).strftime("%Y-%m-%d")
    dates = h["dates"]
    cands = [d for d in dates if d <= cutoff and d < tdate]
    vecs = {d: _hist_vec(h, d) for d in cands}
    std: dict[str, float] = {}
    for dim in DIMS:
        xs = [v[dim] for v in vecs.values() if dim in v]
        if len(xs) >= 10:
            mu = sum(xs) / len(xs)
            std[dim] = math.sqrt(sum((x - mu) ** 2 for x in xs) / len(xs)) or 1.0
    use_dims = [d for d in std if d in today]
    if len(use_dims) < 3:
        return {"status": "few_dims", "analogs": [], "note": "今日可用特征不足 3 个维度"}

    pct = h["pct_sh"]
    scored = []
    for d, v in vecs.items():
        shared = [x for x in use_dims if x in v]
        if len(shared) < 3:
            continue
        nxt = [dd for dd in dates if dd > d]
        n1 = pct.get(nxt[0]) if nxt else None
        if n1 is None:
            continue
        dist = math.sqrt(sum(((today[x] - v[x]) / std[x]) ** 2 for x in shared) / len(shared))
        n3 = [pct.get(dd) for dd in nxt[:3]]
        scored.append((dist, d, n1, sum(n3) if len(n3) == 3 and None not in n3 else None, shared))
    scored.sort(key=lambda t: t[0])
    top = scored[:k]
    near = scored[:5]

    stance_by_date: dict[str, dict[str, Any]] = {}
    try:
        from .unified_memory_service import list_unified_memories
        for m in list_unified_memories():
            if m.get("source") == "dakang_confirmed":
                stance_by_date.setdefault(m.get("date"), m)
    except Exception:  # noqa: BLE001
        pass

    analogs = []
    for dist, d, n1, n3, shared in top:
        mem = stance_by_date.get(d)
        analogs.append({
            "date": d, "similarity": round(100 / (1 + dist)), "next1_pct": round(n1, 2),
            "next3_pct": None if n3 is None else round(n3, 2), "dims": shared,
            "your_headline": (mem or {}).get("headline"),
            "your_strategy": ((mem or {}).get("stance") or {}).get("active_strategy"),
        })
    up_rate = None
    if len(near) >= 5:
        up_rate = round(sum(1 for t in near if t[2] > 0) / len(near), 2)
    return {
        "status": "ok", "as_of": tdate, "history_days": len(dates), "analogs": analogs,
        "neighbor_up_rate": up_rate, "neighbor_n": len(near), "used_dims": use_dims,
        "headline": (f"今日最像 {analogs[0]['date']}（相似度 {analogs[0]['similarity']}%），"
                     f"当时次日沪指 {analogs[0]['next1_pct']:+.2f}%") if analogs else "",
    }
