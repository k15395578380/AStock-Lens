"""盘中实时异动选股筛选服务（客户看盘端 + 自托管 MCP 共用引擎）。

设计原则：
- 零第三方配额限制：直接复用 AStock Lens 自有 `source.spot_all()`（腾讯/新浪/东财多源容错）与本地 SQLite WAL `spot_snapshot` 兜底。
- 零 AI Token 消耗、全只读：云端对客模式 (`client`) 天然放行，带短 TTL 缓存防止多客户并发穿透。
- 支持预设策略（放量主升 / 强势冲板 / 回踩低吸 / 高换手活跃 / 全市场成交额 Top）与自定义多维组合筛选。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from ..datasource.akshare_source import is_etf_code, source
from ..market_store import classify_board, market_store
from . import cache
from .market_calendar import market_phase_label

SCREENER_PRESETS: dict[str, dict[str, Any]] = {
    "main_up": {
        "id": "main_up",
        "label": "放量主升",
        "desc": "涨跌幅 3%~7% · 成交额 ≥ 5亿 · 排除 ST",
        "params": {
            "min_pct": 3.0,
            "max_pct": 7.0,
            "min_amount_yi": 5.0,
            "exclude_st": True,
            "sort_by": "amount_yi",
        },
    },
    "limit_surge": {
        "id": "limit_surge",
        "label": "强势冲板",
        "desc": "涨跌幅 ≥ 8% · 成交额 ≥ 3亿 · 排除 ST",
        "params": {
            "min_pct": 8.0,
            "max_pct": None,
            "min_amount_yi": 3.0,
            "exclude_st": True,
            "sort_by": "pct",
        },
    },
    "pullback": {
        "id": "pullback",
        "label": "放量低吸观察",
        "desc": "涨跌幅 -5%~-1.5% · 成交额 ≥ 3亿 · 排除 ST",
        "params": {
            "min_pct": -5.0,
            "max_pct": -1.5,
            "min_amount_yi": 3.0,
            "exclude_st": True,
            "sort_by": "amount_yi",
        },
    },
    "high_turnover": {
        "id": "high_turnover",
        "label": "高换手活跃",
        "desc": "换手率 ≥ 8% · 成交额 ≥ 5亿 · 排除 ST",
        "params": {
            "min_turnover": 8.0,
            "min_amount_yi": 5.0,
            "exclude_st": True,
            "sort_by": "turnover",
        },
    },
    "turnover_top": {
        "id": "turnover_top",
        "label": "成交额风向标",
        "desc": "全市场成交额 Top · 排除 ST",
        "params": {
            "min_amount_yi": 10.0,
            "exclude_st": True,
            "sort_by": "amount_yi",
        },
    },
}

_VALID_SORT_FIELDS = {"amount_yi", "pct", "turnover", "amplitude_pct", "vol_ratio", "mkt_cap_yi"}


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        if pd.isna(val):
            return None
        return float(val)
    except Exception:
        return None


def _load_universe_snapshot() -> tuple[pd.DataFrame, str]:
    """拉取全市场实时快照（带短缓存），离线时自动回退本地 SQLite WAL 快照。"""
    is_open = bool(market_phase_label().get("is_market_open"))
    ttl = 15 if is_open else 180
    cache_key = "client:screener_universe_v1"

    def _fetch() -> tuple[pd.DataFrame, str]:
        try:
            df = source.spot_all()
            if df is not None and not df.empty:
                return df, "live"
        except Exception:
            pass
        local_df = market_store.get_spot_snapshot()
        if local_df is not None and not local_df.empty:
            return local_df, "local_snapshot"
        return pd.DataFrame(), "empty"

    res = cache.cached(cache_key, ttl=ttl, fn=_fetch)
    if isinstance(res, tuple) and len(res) == 2:
        return res
    return pd.DataFrame(), "empty"


def _board_group(code: str, name: str) -> str:
    label = classify_board(code, name)
    if label.startswith("科创板"):
        return "kcb"
    if label.startswith("创业板"):
        return "cyb"
    if label.startswith("北交所"):
        return "bse"
    if label.startswith("ST"):
        return "st"
    if label.startswith("场内ETF"):
        return "etf"
    return "main"


def screen_a_share_stocks(
    *,
    preset: str = "",
    keyword: str = "",
    board: str = "all",
    min_pct: float | None = None,
    max_pct: float | None = None,
    min_amount_yi: float | None = None,
    min_turnover: float | None = None,
    min_amp: float | None = None,
    exclude_st: bool = True,
    sort_by: str = "amount_yi",
    limit: int = 30,
    df_override: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """按预设或自定义多维条件实时筛选 A 股异动标的。"""
    preset_key = str(preset or "").strip().lower()
    if preset_key in SCREENER_PRESETS:
        p_cfg = SCREENER_PRESETS[preset_key]["params"]
        if min_pct is None and "min_pct" in p_cfg:
            min_pct = p_cfg["min_pct"]
        if max_pct is None and "max_pct" in p_cfg:
            max_pct = p_cfg["max_pct"]
        if min_amount_yi is None and "min_amount_yi" in p_cfg:
            min_amount_yi = p_cfg["min_amount_yi"]
        if min_turnover is None and "min_turnover" in p_cfg:
            min_turnover = p_cfg["min_turnover"]
        if sort_by == "amount_yi" and p_cfg.get("sort_by"):
            sort_by = str(p_cfg["sort_by"])
        if "exclude_st" in p_cfg:
            exclude_st = bool(p_cfg["exclude_st"])

    if sort_by not in _VALID_SORT_FIELDS:
        sort_by = "amount_yi"
    safe_limit = max(1, min(int(limit or 30), 80))

    if df_override is not None:
        df, source_mode = df_override, "override"
    else:
        df, source_mode = _load_universe_snapshot()

    total_universe = int(len(df)) if df is not None else 0
    if df is None or df.empty:
        return {
            "ok": True,
            "updated_at": datetime.now().strftime("%H:%M:%S"),
            "source_mode": source_mode,
            "total_universe": 0,
            "matched_count": 0,
            "preset": preset_key,
            "presets": [
                {"id": v["id"], "label": v["label"], "desc": v["desc"]}
                for v in SCREENER_PRESETS.values()
            ],
            "items": [],
        }

    kw = str(keyword or "").strip().lower()
    board_norm = str(board or "all").strip().lower()

    matched: list[dict[str, Any]] = []
    for rec in df.to_dict("records"):
        code = str(rec.get("code") or "").zfill(6)
        if not code.isdigit() or is_etf_code(code):
            continue
        name = str(rec.get("name") or code).strip()
        if exclude_st and ("ST" in name.upper() or "退" in name):
            continue

        price = _safe_float(rec.get("price"))
        pct = _safe_float(rec.get("pct"))
        if price is None or price <= 0 or pct is None:
            continue

        pre_close = _safe_float(rec.get("pre_close"))
        high = _safe_float(rec.get("high"))
        low = _safe_float(rec.get("low"))
        amt = _safe_float(rec.get("amount"))
        amt_yi = round(amt / 1e8, 2) if (amt is not None and amt >= 0) else None
        amp_pct = (
            round((high - low) / pre_close * 100.0, 2)
            if (high is not None and low is not None and pre_close is not None and pre_close > 0)
            else None
        )
        turnover = _safe_float(rec.get("turnover"))
        vol_ratio = _safe_float(rec.get("vol_ratio"))
        mkt_cap = _safe_float(rec.get("mkt_cap"))
        mkt_cap_yi = round(mkt_cap / 1e8, 1) if (mkt_cap is not None and mkt_cap > 0) else None
        pe = _safe_float(rec.get("pe"))

        b_group = _board_group(code, name)
        if board_norm not in ("", "all") and b_group != board_norm:
            continue
        if kw and (kw not in code.lower() and kw not in name.lower()):
            continue
        if min_pct is not None and pct < min_pct:
            continue
        if max_pct is not None and pct > max_pct:
            continue
        if min_amount_yi is not None and (amt_yi is None or amt_yi < min_amount_yi):
            continue
        if min_turnover is not None and (turnover is None or turnover < min_turnover):
            continue
        if min_amp is not None and (amp_pct is None or amp_pct < min_amp):
            continue

        matched.append(
            {
                "code": code,
                "name": name,
                "board": classify_board(code, name),
                "price": round(price, 3 if price < 10 else 2),
                "pct": round(pct, 2),
                "amount_yi": amt_yi,
                "turnover": round(turnover, 2) if turnover is not None else None,
                "amplitude_pct": amp_pct,
                "vol_ratio": round(vol_ratio, 2) if vol_ratio is not None else None,
                "mkt_cap_yi": mkt_cap_yi,
                "pe": round(pe, 1) if (pe is not None and 0 < pe < 1000) else None,
            }
        )

    matched.sort(
        key=lambda x: (x.get(sort_by) is not None, x.get(sort_by) if x.get(sort_by) is not None else -1e18),
        reverse=True,
    )

    return {
        "ok": True,
        "updated_at": datetime.now().strftime("%H:%M:%S"),
        "source_mode": source_mode,
        "total_universe": total_universe,
        "matched_count": len(matched),
        "preset": preset_key,
        "presets": [
            {"id": v["id"], "label": v["label"], "desc": v["desc"]}
            for v in SCREENER_PRESETS.values()
        ],
        "items": matched[:safe_limit],
    }
