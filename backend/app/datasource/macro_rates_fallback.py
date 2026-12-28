"""独立宏观与利率备用数据源适配器（免 Key、直连官方/数据中心接口、零入侵 periodic_data_ledger.py）。

定位：
- 当 AKShare 内置 macro_* / bond_* 封装异常或失效时，提供直连备用源：
  1. LPR 贷款市场报价利率：中国外汇交易中心 (CFETS) 官方接口优先，东财数据中心 RPTA_WEB_RATE 兜底；
  2. 中美国债收益率：东财数据中心 RPTA_WEB_TREASURYYIELD；
  3. 货币供应量 M1/M2 及剪刀差：东财数据中心 RPT_ECONOMY_CURRENCY_SUPPLY；
  4. 中国 PMI（制造业/非制造业）：东财数据中心 RPT_ECONOMY_PMI。
- 默认 trust_env=False 强制直连国内接口，避免系统代理导致 SSLEOFError / ReadTimeout；
- 所有输出列名与 AkShareSource.macro_* 严格对齐，便于后续按需一键接入。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx
import pandas as pd

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
}

_CFETS_LPR_URL = "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-currency/LprHis"
_EM_DATACENTER_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"


def _safe_float(val: Any) -> float | None:
    try:
        if val is None or val == "":
            return None
        s = str(val).strip()
        if not s or s in ("--", "-", "None", "nan"):
            return None
        return float(s)
    except (TypeError, ValueError):
        return None


def _norm_date(val: Any) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    return s[:10]


def parse_cfets_lpr_payload(payload: dict[str, Any]) -> pd.DataFrame:
    """解析中国外汇交易中心 LPR 历史 JSON（纯函数，便于单测）。"""
    records = (payload or {}).get("records") or []
    rows = []
    for item in records:
        if not isinstance(item, dict):
            continue
        dt = _norm_date(item.get("showDateCN"))
        if not dt:
            continue
        rows.append(
            {
                "date": dt,
                "lpr_1y": _safe_float(item.get("1Y")),
                "lpr_5y": _safe_float(item.get("5Y")),
            }
        )
    if not rows:
        return pd.DataFrame(columns=["date", "lpr_1y", "lpr_5y"])
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True)


def parse_em_lpr_payload(payload: dict[str, Any]) -> pd.DataFrame:
    """解析东财 RPTA_WEB_RATE LPR JSON。"""
    data = ((payload or {}).get("result") or {}).get("data") or []
    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        dt = _norm_date(item.get("TRADE_DATE"))
        if not dt:
            continue
        rows.append(
            {
                "date": dt,
                "lpr_1y": _safe_float(item.get("LPR1Y")),
                "lpr_5y": _safe_float(item.get("LPR5Y")),
            }
        )
    if not rows:
        return pd.DataFrame(columns=["date", "lpr_1y", "lpr_5y"])
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True)


def parse_em_bond_yields_payload(payload: dict[str, Any]) -> pd.DataFrame:
    """解析东财 RPTA_WEB_TREASURYYIELD 中美国债收益率 JSON。"""
    data = ((payload or {}).get("result") or {}).get("data") or []
    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        dt = _norm_date(item.get("SOLAR_DATE"))
        if not dt:
            continue
        rows.append(
            {
                "date": dt,
                "cn_2y": _safe_float(item.get("EMM00588704")),
                "cn_10y": _safe_float(item.get("EMM00166466")),
                "cn_30y": _safe_float(item.get("EMM00166469")),
                "us_10y": _safe_float(item.get("EMG00001310")),
            }
        )
    if not rows:
        return pd.DataFrame(columns=["date", "cn_2y", "cn_10y", "cn_30y", "us_10y"])
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True)


def parse_em_money_supply_payload(payload: dict[str, Any]) -> pd.DataFrame:
    """解析东财 RPT_ECONOMY_CURRENCY_SUPPLY M1/M2 JSON。"""
    data = ((payload or {}).get("result") or {}).get("data") or []
    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        month = str(item.get("TIME") or "").strip()
        if not month:
            continue
        m1 = _safe_float(item.get("CURRENCY_SAME"))
        m2 = _safe_float(item.get("BASIC_CURRENCY_SAME"))
        rows.append(
            {
                "month": month,
                "m1_yoy": m1,
                "m2_yoy": m2,
                "scissors": round(m1 - m2, 4) if (m1 is not None and m2 is not None) else None,
            }
        )
    if not rows:
        return pd.DataFrame(columns=["month", "m1_yoy", "m2_yoy", "scissors"])
    return pd.DataFrame(rows).iloc[::-1].reset_index(drop=True)


def parse_em_pmi_payload(payload: dict[str, Any]) -> pd.DataFrame:
    """解析东财 RPT_ECONOMY_PMI PMI JSON。"""
    data = ((payload or {}).get("result") or {}).get("data") or []
    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        month = str(item.get("TIME") or "").strip()
        if not month:
            continue
        rows.append(
            {
                "month": month,
                "mfg_pmi": _safe_float(item.get("MAKE_INDEX")),
                "non_mfg_pmi": _safe_float(item.get("NMAKE_INDEX")),
            }
        )
    if not rows:
        return pd.DataFrame(columns=["month", "mfg_pmi", "non_mfg_pmi"])
    return pd.DataFrame(rows).iloc[::-1].reset_index(drop=True)


def fetch_lpr_history(
    start_date: str | None = None,
    end_date: str | None = None,
    page_size: int = 120,
    timeout: float = 8.0,
) -> pd.DataFrame:
    """拉取 LPR 历史（CFETS 官方优先，失败自动回退东财 RPTA_WEB_RATE）。"""
    end_d = end_date or date.today().isoformat()
    start_d = start_date or (date.today() - timedelta(days=365)).isoformat()
    with httpx.Client(trust_env=False, timeout=timeout, headers=_HEADERS) as client:
        try:
            r = client.get(
                _CFETS_LPR_URL,
                params={"lang": "CN", "strStartDate": start_d, "strEndDate": end_d},
            )
            r.raise_for_status()
            df = parse_cfets_lpr_payload(r.json())
            if not df.empty:
                df.attrs["source"] = "cfets"
                return df
        except Exception:
            pass

        r = client.get(
            _EM_DATACENTER_URL,
            params={
                "reportName": "RPTA_WEB_RATE",
                "columns": "ALL",
                "pageNumber": "1",
                "pageSize": str(max(1, min(int(page_size), 500))),
                "sortColumns": "TRADE_DATE",
                "sortTypes": "-1",
            },
        )
        r.raise_for_status()
        df = parse_em_lpr_payload(r.json())
        df.attrs["source"] = "eastmoney_datacenter"
        return df


def fetch_bond_yields(page_size: int = 250, timeout: float = 8.0) -> pd.DataFrame:
    """拉取中美国债收益率曲线（2Y/10Y/30Y + 美债10Y）。"""
    with httpx.Client(trust_env=False, timeout=timeout, headers=_HEADERS) as client:
        r = client.get(
            _EM_DATACENTER_URL,
            params={
                "reportName": "RPTA_WEB_TREASURYYIELD",
                "columns": "ALL",
                "pageNumber": "1",
                "pageSize": str(max(1, min(int(page_size), 500))),
                "sortColumns": "SOLAR_DATE",
                "sortTypes": "-1",
            },
        )
        r.raise_for_status()
        df = parse_em_bond_yields_payload(r.json())
        df.attrs["source"] = "eastmoney_datacenter"
        return df


def fetch_money_supply(page_size: int = 36, timeout: float = 8.0) -> pd.DataFrame:
    """拉取月度货币供应量 M1/M2 同比与剪刀差。"""
    with httpx.Client(trust_env=False, timeout=timeout, headers=_HEADERS) as client:
        r = client.get(
            _EM_DATACENTER_URL,
            params={
                "reportName": "RPT_ECONOMY_CURRENCY_SUPPLY",
                "columns": "ALL",
                "pageNumber": "1",
                "pageSize": str(max(1, min(int(page_size), 200))),
                "sortColumns": "REPORT_DATE",
                "sortTypes": "-1",
            },
        )
        r.raise_for_status()
        df = parse_em_money_supply_payload(r.json())
        df.attrs["source"] = "eastmoney_datacenter"
        return df


def fetch_pmi(page_size: int = 36, timeout: float = 8.0) -> pd.DataFrame:
    """拉取月度制造业与非制造业 PMI。"""
    with httpx.Client(trust_env=False, timeout=timeout, headers=_HEADERS) as client:
        r = client.get(
            _EM_DATACENTER_URL,
            params={
                "reportName": "RPT_ECONOMY_PMI",
                "columns": "ALL",
                "pageNumber": "1",
                "pageSize": str(max(1, min(int(page_size), 200))),
                "sortColumns": "REPORT_DATE",
                "sortTypes": "-1",
            },
        )
        r.raise_for_status()
        df = parse_em_pmi_payload(r.json())
        df.attrs["source"] = "eastmoney_datacenter"
        return df
