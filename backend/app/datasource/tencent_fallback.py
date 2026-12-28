"""独立腾讯财经备用数据源适配器（免 Key、抗封 IP、零入侵现有 akshare_source.py）。

定位：
- 当东财 push2 处于限流冷却期时，提供可随时调用的全市场批量快照与日/周/月前后复权 K 线备用源；
- 默认 trust_env=False 强制直连国内行情源，避免系统代理导致 SSLEOFError / ReadTimeout；
- 所有输出字段统一归一化为 DataFrame，方便后续无缝接入 DataSource / market_store。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from typing import Iterable

import httpx
import pandas as pd

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://gu.qq.com/",
}

_KLINE_ENDPOINTS = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
)


def to_tencent_symbol(code: str) -> str:
    """将 6 位 A 股 / ETF / 北交所代码转换为腾讯前缀格式（sh/sz/bj）。"""
    c = str(code or "").strip().lower()
    if c.startswith(("sh", "sz", "bj")) and len(c) == 8 and c[2:].isdigit():
        return c
    digits = "".join(ch for ch in c if ch.isdigit())
    if len(digits) != 6:
        return ""
    if digits.startswith(("6", "5", "9")) and not digits.startswith("92"):
        return f"sh{digits}"
    if digits.startswith(("4", "8", "92")):
        return f"bj{digits}"
    return f"sz{digits}"


def _safe_float(val: object, default: float | None = None) -> float | None:
    try:
        s = str(val).strip()
        if not s or s in ("--", "-", "None", "nan"):
            return default
        return float(s)
    except (TypeError, ValueError):
        return default


def parse_tencent_quote_text(raw_text: str) -> list[dict]:
    """解析 qt.gtimg.cn 返回的批量行情文本（纯函数，便于单测）。"""
    rows: list[dict] = []
    if not raw_text:
        return rows
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or '="' not in line:
            continue
        payload = line.split('="', 1)[1].rsplit('"', 1)[0]
        parts = payload.split("~")
        if len(parts) < 40:
            continue
        code = parts[2].strip()
        name = parts[1].strip()
        if not code or not name:
            continue
        price = _safe_float(parts[3], 0.0) or 0.0
        prev_close = _safe_float(parts[4], 0.0) or 0.0
        amount_wan = _safe_float(parts[37], 0.0) or 0.0
        if amount_wan <= 0 and len(parts) > 35:
            # 兜底：部分指数/证券在 parts[35] 为 "价/量/额(元)"
            slash = parts[35].split("/")
            if len(slash) >= 3:
                amt_yuan = _safe_float(slash[2], 0.0) or 0.0
                amount_wan = amt_yuan / 10000.0
        rows.append(
            {
                "code": code,
                "name": name,
                "price": price,
                "prev_close": prev_close,
                "open": _safe_float(parts[5], 0.0) or 0.0,
                "volume_hand": _safe_float(parts[6], 0.0) or 0.0,
                "change": _safe_float(parts[31], 0.0) or 0.0,
                "pct": _safe_float(parts[32], 0.0) or 0.0,
                "high": _safe_float(parts[33], 0.0) or 0.0,
                "low": _safe_float(parts[34], 0.0) or 0.0,
                "amount_yi": round(amount_wan / 10000.0, 4),
                "turnover": _safe_float(parts[38]),
                "pe_ttm": _safe_float(parts[39]),
                "amplitude_pct": _safe_float(parts[43]) if len(parts) > 43 else None,
                "float_cap_yi": _safe_float(parts[44]) if len(parts) > 44 else None,
                "mkt_cap_yi": _safe_float(parts[45]) if len(parts) > 45 else None,
                "pb": _safe_float(parts[46]) if len(parts) > 46 else None,
                "vol_ratio": _safe_float(parts[49]) if len(parts) > 49 else None,
                "limit_up_price": _safe_float(parts[47]) if len(parts) > 47 else None,
                "limit_down_price": _safe_float(parts[48]) if len(parts) > 48 else None,
                "suspended": price <= 0 and prev_close > 0,
            }
        )
    return rows


def fetch_tencent_batch_quotes(codes: Iterable[str], timeout: float = 8.0) -> pd.DataFrame:
    """单批请求腾讯实时行情（建议每批 <= 80 只）。"""
    syms = []
    seen = set()
    for c in codes:
        s = to_tencent_symbol(c)
        if s and s not in seen:
            seen.add(s)
            syms.append(s)
    if not syms:
        return pd.DataFrame()

    url = f"https://qt.gtimg.cn/q={','.join(syms)}"
    with httpx.Client(trust_env=False, timeout=timeout, headers=_HEADERS) as client:
        resp = client.get(url)
        resp.raise_for_status()
        text = resp.content.decode("gbk", errors="ignore")
    return pd.DataFrame(parse_tencent_quote_text(text))


def fetch_tencent_spot_all(
    codes: Iterable[str],
    batch_size: int = 80,
    max_workers: int = 4,
    timeout: float = 8.0,
) -> pd.DataFrame:
    """并发分批拉取全市场快照（含沪深北），单次失败批次不影响其他批次。"""
    unique_syms = []
    seen = set()
    for c in codes:
        s = to_tencent_symbol(c)
        if s and s not in seen:
            seen.add(s)
            unique_syms.append(s)
    if not unique_syms:
        return pd.DataFrame()

    chunks = [unique_syms[i : i + batch_size] for i in range(0, len(unique_syms), batch_size)]
    frames: list[pd.DataFrame] = []

    def _run(chunk: list[str]) -> pd.DataFrame:
        try:
            return fetch_tencent_batch_quotes(chunk, timeout=timeout)
        except Exception:
            return pd.DataFrame()

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(chunks)))) as ex:
        futures = [ex.submit(_run, ch) for ch in chunks]
        for fut in as_completed(futures):
            df = fut.result()
            if not df.empty:
                frames.append(df)

    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    return out.drop_duplicates(subset=["code"], keep="first").reset_index(drop=True)


def parse_tencent_kline_payload(payload: dict, symbol: str, period: str = "day", adjust: str = "qfq") -> list[dict]:
    """解析腾讯 K 线 JSON 响应为标准 OHLCV 记录列表（纯函数，便于单测）。"""
    data = (payload or {}).get("data")
    if not isinstance(data, dict):
        return []
    node = data.get(symbol)
    if not isinstance(node, dict):
        return []
    adj = adjust if adjust in ("qfq", "hfq") else ""
    key_candidates = [f"{adj}{period}", period] if adj else [period]
    bars = None
    for k in key_candidates:
        if isinstance(node.get(k), list):
            bars = node[k]
            break
    if not bars:
        return []

    rows: list[dict] = []
    for item in bars:
        if not isinstance(item, (list, tuple)) or len(item) < 6:
            continue
        rows.append(
            {
                "date": str(item[0]).strip(),
                "open": _safe_float(item[1], 0.0) or 0.0,
                "close": _safe_float(item[2], 0.0) or 0.0,
                "high": _safe_float(item[3], 0.0) or 0.0,
                "low": _safe_float(item[4], 0.0) or 0.0,
                "volume": _safe_float(item[5], 0.0) or 0.0,
            }
        )
    return rows


def fetch_tencent_klines(
    code: str,
    period: str = "day",
    adjust: str = "qfq",
    count: int = 240,
    timeout: float = 8.0,
) -> pd.DataFrame:
    """多入口轮换拉取腾讯日/周/月前后复权 K 线（不含北交所历史 K 线）。"""
    sym = to_tencent_symbol(code)
    if not sym or sym.startswith("bj"):
        return pd.DataFrame()
    if period not in ("day", "week", "month"):
        raise ValueError(f"不支持的 K 线周期: {period}")
    adj = adjust if adjust in ("qfq", "hfq") else ""
    param = f"{sym},{period},,,{max(1, min(int(count), 640))},{adj}"

    last_err: Exception | None = None
    with httpx.Client(trust_env=False, timeout=timeout, headers=_HEADERS) as client:
        for base_url in _KLINE_ENDPOINTS:
            try:
                resp = client.get(base_url, params={"param": param})
                resp.raise_for_status()
                payload = json.loads(resp.text)
                rows = parse_tencent_kline_payload(payload, sym, period=period, adjust=adj)
                if rows:
                    return pd.DataFrame(rows)
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                continue
    if last_err:
        raise last_err
    return pd.DataFrame()
