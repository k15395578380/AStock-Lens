"""AKShare + 多源容错行情适配器。
设计亮点：
1. 针对东财 push2 易限流问题：内置 15 分钟自动熔断冷却，自动降级至腾讯/新浪/同花顺接口。
2. 新增腾讯极速批量行情（spot_quotes）：一次请求 0.2 秒拉取几十只自选股的现价、涨跌幅、换手、量比、PE、PB、总市值，全天稳定且休市时保留最新收盘快照。
3. 所有外部调用统一节流、计时并记录健康度，供系统设置页实时监控。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any, Callable

import akshare as ak
import httpx
import pandas as pd

from ..services.http_pool import get_http_client
from .base import DataSource
from .inflight import FrameReads

_frame_reads = FrameReads()

log = logging.getLogger(__name__)


def _patch_mini_racer_thread_safety() -> None:
    """py_mini_racer (V8 --single-threaded) 在多线程并发创建/调用 MiniRacer 时会触发
    `[FATAL:address_pool_manager.cc(67)] Check failed: !pool->IsInitialized()` 导致进程崩溃。
    在主线程预初始化 V8，并用可重入锁保护 MiniRacer 核心方法（仅毫秒级本地 JS 解密串行，不影响 HTTP 并发）。
    """
    try:
        import py_mini_racer

        if getattr(py_mini_racer.MiniRacer, "_astock_patched", False):
            return
        py_mini_racer.init_mini_racer(ignore_duplicate_init=True)
        v8_lock = threading.RLock()
        for method_name in ("__init__", "eval", "execute", "call", "close"):
            orig_fn = getattr(py_mini_racer.MiniRacer, method_name, None)
            if orig_fn is None:
                continue

            def _make_safe(fn: Callable[..., Any]) -> Callable[..., Any]:
                def _wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
                    with v8_lock:
                        return fn(self, *args, **kwargs)

                return _wrapped

            setattr(py_mini_racer.MiniRacer, method_name, _make_safe(orig_fn))
        setattr(py_mini_racer.MiniRacer, "_astock_patched", True)
    except Exception as e:  # noqa: BLE001
        log.debug("py_mini_racer 线程安全补丁跳过: %s", e)


_patch_mini_racer_thread_safety()


def _patch_domestic_direct_proxy_bypass() -> None:
    """防止 macOS 系统代理（Clash/Surge 127.0.0.1:1082 等）劫持 AKShare 底层 requests 对国内财经源的直连，
    根治 push2ex / proxy.finance.qq.com 出现 SSLEOFError 与 ReadTimeout 的顽疾（不影响 llm.py 显式配置的海外代理）。
    """
    import os
    import resource

    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        target = min(65536, hard) if hard > 0 else 65536
        if soft < target:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
    except Exception:
        pass

    domestic_suffixes = (
        "localhost,127.0.0.1,.eastmoney.com,.1234567.com.cn,.qq.com,.gtimg.cn,"
        ".sina.com.cn,.sinajs.cn,.10jqka.com.cn,.cninfo.com.cn,.cls.cn,.csindex.com.cn,"
        ".sse.com.cn,.szse.cn,.bse.cn,.chinamoney.com.cn,.stats.gov.cn,.pbc.gov.cn,.xueqiu.com,.baidu.com"
    )
    existing = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    if existing.strip() != "*":
        merged = ",".join(dict.fromkeys(x.strip() for x in f"{existing},{domestic_suffixes}".split(",") if x.strip()))
        os.environ["NO_PROXY"] = merged
        os.environ["no_proxy"] = merged


_patch_domestic_direct_proxy_bypass()

PUSH2_COOLDOWN = 15 * 60


class SourceUnavailable(Exception):
    pass


class _Health:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.stats: dict[str, dict[str, Any]] = {}
        self.push2_block_until = 0.0

    def record(self, name: str, ok: bool, cost: float, err: str = "") -> None:
        with self.lock:
            s = self.stats.setdefault(name, {"ok": 0, "fail": 0})
            s["ok" if ok else "fail"] += 1
            s["last_ok"] = ok
            s["last_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            s["last_cost"] = round(cost, 2)
            if ok:
                s["last_error"] = ""
            elif err:
                s["last_error"] = err[:200]

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            rem = max(0, int(self.push2_block_until - time.time()))
            return {
                "push2_cooldown_seconds": rem,
                "interfaces": {k: dict(v) for k, v in self.stats.items()},
            }


health = _Health()
_domain_locks: dict[str, threading.Lock] = {}
_domain_last_call: dict[str, float] = {}
_registry_lock = threading.Lock()

DOMAIN_MIN_INTERVALS: dict[str, float] = {
    "eastmoney": 0.30,
    "tencent": 0.05,
    "sina": 0.08,
    "ths": 0.10,
    "baidu": 0.10,
    "other": 0.10,
}


def _infer_domain(name: str) -> str:
    if "东财" in name or "push2" in name:
        return "eastmoney"
    if "腾讯" in name or "分时" in name:
        return "tencent"
    if "新浪" in name:
        return "sina"
    if "同花顺" in name:
        return "ths"
    if "百度" in name:
        return "baidu"
    if "雪球" in name:
        return "xueqiu"
    if "上交所" in name:
        return "sse"
    return "other"


def _get_domain_lock(domain: str) -> threading.Lock:
    with _registry_lock:
        lk = _domain_locks.get(domain)
        if lk is None:
            lk = threading.Lock()
            _domain_locks[domain] = lk
        return lk


def _call(name: str, fn: Callable[[], Any], push2: bool = False, retries: int = 1) -> Any:
    if push2 and time.time() < health.push2_block_until:
        raise SourceUnavailable(f"{name}: 东方财富 push2 接口限流冷却中")
    domain = _infer_domain(name)
    min_interval = DOMAIN_MIN_INTERVALS.get(domain, 0.10)
    d_lock = _get_domain_lock(domain)
    last_err: Exception | None = None
    for i in range(retries + 1):
        with d_lock:
            now_t = time.monotonic()
            last_t = _domain_last_call.get(domain, 0.0)
            slot_t = max(now_t, last_t + min_interval)
            _domain_last_call[domain] = slot_t
            wait = slot_t - now_t
        if wait > 0:
            time.sleep(wait)
        t = time.time()
        try:
            res = fn()
            health.record(name, True, time.time() - t)
            return res
        except Exception as e:  # noqa: BLE001
            last_err = e
            msg = f"{type(e).__name__}: {e}"
            health.record(name, False, time.time() - t, msg)
            err_str = str(e)
            if push2 and any(k in err_str for k in (
                "Connection aborted", "RemoteDisconnected", "Server disconnected",
                "RemoteProtocolError", "ReadTimeout", "ConnectTimeout", "ConnectError",
                "限流", "RateLimit", "ProxyError", "Max retries",
            )):
                health.push2_block_until = time.time() + PUSH2_COOLDOWN
                break
            if i < retries:
                time.sleep(0.25 * (i + 1))
    raise SourceUnavailable(f"{name} 获取失败：{last_err}")


def tracked_call(name: str, fn: Callable[[], Any], push2: bool = False, retries: int = 0) -> Any:
    """对外暴露的统一节流与健康度追踪调用包装器。"""
    return _call(name=name, fn=fn, push2=push2, retries=retries)


def parse_cn_num(s: Any) -> float | None:
    """'1.23亿' / '-2308.29万' / '12.3%' / '--' -> float（金额统一转为元，百分比保留数值）"""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return None if pd.isna(s) else float(s)
    txt = str(s).strip().replace(",", "").replace(" ", "")
    if txt in ("", "--", "-", "nan", "None", "False", "亏损"):
        return None
    mul = 1.0
    if txt.endswith("%"):
        txt = txt[:-1]
    if txt.endswith("万亿"):
        mul, txt = 1e12, txt[:-2]
    elif txt.endswith("亿"):
        mul, txt = 1e8, txt[:-1]
    elif txt.endswith("万"):
        mul, txt = 1e4, txt[:-1]
    elif txt.endswith("元"):
        txt = txt[:-1]
    try:
        return float(txt) * mul
    except ValueError:
        return None


def market_prefix(code: str) -> str:
    c = str(code).zfill(6)
    if c.startswith(("5", "6", "9")) and not c.startswith("92"):
        return "sh"
    if c.startswith(("4", "8", "92")):
        return "bj"
    return "sz"


def is_etf_code(code: str) -> bool:
    c = str(code).zfill(6)
    return c.startswith(("51", "56", "58", "159"))


class AkShareSource(DataSource):
    name = "akshare"

    # ---------- 基础与交易日历 ----------
    def trade_dates(self) -> list[str]:
        df = _call("交易日历(新浪)", ak.tool_trade_date_hist_sina)
        return sorted(
            d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)[:10]
            for d in df["trade_date"]
        )

    def stock_list(self) -> pd.DataFrame:
        df = _call("A股代码字典", ak.stock_info_a_code_name)
        df = df.rename(columns={"code": "code", "name": "name"})
        df["code"] = df["code"].astype(str).str.zfill(6)
        df["name"] = df["name"].astype(str).str.replace(" ", "").str.replace("\u3000", "")
        return df[["code", "name"]]

    # ---------- 极速批量行情（自选股/个股头） ----------
    def spot_quotes(self, codes: list[str]) -> pd.DataFrame:
        """通过腾讯财经轻量接口毫秒级获取多只股票或指数实时/收盘快照。"""
        if not codes:
            return pd.DataFrame()
        norm_codes = list(dict.fromkeys(str(c).zfill(6) for c in codes if c))

        def _fetch() -> pd.DataFrame:
            rows: list[dict[str, Any]] = []
            # 每批最多 60 只
            for idx in range(0, len(norm_codes), 60):
                batch = norm_codes[idx: idx + 60]
                symbols = ",".join(f"{market_prefix(c)}{c}" for c in batch)
                url = f"https://qt.gtimg.cn/q={symbols}"
                resp = get_http_client().get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10.0)
                resp.raise_for_status()
                text = resp.content.decode("gbk", errors="ignore")
                for line in text.strip().split(";"):
                    if "~" not in line:
                        continue
                    parts = line.split("~")
                    if len(parts) < 46:
                        continue
                    code = str(parts[2]).zfill(6)
                    # 腾讯字段：3现价, 4昨收, 5今开, 6成交量(手), 31涨跌额, 32涨跌幅%, 33最高, 34最低,
                    # 37成交额(万), 38换手率%, 39市盈率(动态/综合), 44流通市值(亿), 45总市值(亿), 46市净率,
                    # 49量比, 52市盈率TTM, 53市盈率(静)
                    vol_hand = parse_cn_num(parts[6])
                    amt_wan = parse_cn_num(parts[37])
                    float_yi = parse_cn_num(parts[44])
                    mkt_yi = parse_cn_num(parts[45])
                    pe_dyn = parse_cn_num(parts[39])
                    pe_ttm = parse_cn_num(parts[52]) if len(parts) > 52 else None
                    pe_static = parse_cn_num(parts[53]) if len(parts) > 53 else None
                    pe_best = pe_ttm if (pe_ttm is not None and pe_ttm > 0) else pe_dyn
                    rows.append({
                        "code": code,
                        "name": parts[1].replace(" ", ""),
                        "price": parse_cn_num(parts[3]),
                        "pre_close": parse_cn_num(parts[4]),
                        "open": parse_cn_num(parts[5]),
                        "high": parse_cn_num(parts[33]),
                        "low": parse_cn_num(parts[34]),
                        "chg": parse_cn_num(parts[31]),
                        "pct": parse_cn_num(parts[32]),
                        "volume": (vol_hand * 100) if vol_hand is not None else None,
                        "amount": (amt_wan * 1e4) if amt_wan is not None else None,
                        "turnover": parse_cn_num(parts[38]),
                        "pe": pe_best,
                        "pe_ttm": pe_ttm,
                        "pe_static": pe_static,
                        "pb": parse_cn_num(parts[46]),
                        "float_cap": (float_yi * 1e8) if float_yi is not None else None,
                        "mkt_cap": (mkt_yi * 1e8) if mkt_yi is not None else None,
                        "vol_ratio": parse_cn_num(parts[49]) if len(parts) > 49 else None,
                    })
            return pd.DataFrame(rows)

        return _frame_reads.read(
            (self, "tx.spot", tuple(norm_codes)),
            lambda: _call("批量快照(腾讯)", _fetch, retries=1),
        )

    # ---------- 全市场行情 ----------
    def spot_all(self, *, closing_tx=False) -> pd.DataFrame:
        cols = [
            "code", "name", "price", "pct", "chg", "open", "high", "low",
            "pre_close", "volume", "amount", "turnover", "vol_ratio", "pe", "pb", "mkt_cap", "float_cap",
        ]

        def _fetch_tx_all() -> pd.DataFrame:
            import concurrent.futures
            from ..market_store import market_store

            all_codes = [c for c in market_store.list_all_stock_codes() if not is_etf_code(c)]
            if len(all_codes) < 4000:
                s_df = self.stock_list()
                if s_df is not None and not s_df.empty:
                    market_store.upsert_stocks(s_df)
                    all_codes = [str(c).zfill(6) for c in s_df["code"].tolist() if not is_etf_code(str(c).zfill(6))]

            client = get_http_client()
            # 每日通过同一腾讯源自动补齐最新北交所 920xxx 上市代码（含当日 N 新股，避免跨平台混源）
            try:
                from datetime import date as _dt_date
                from ..services import cache as _mem_cache

                bse_sync_key = f"tx:bse920_synced:{_dt_date.today().isoformat()}"
                if not _mem_cache.get(bse_sync_key):
                    existing_set = set(all_codes)
                    missing_920 = [f"920{i:03d}" for i in range(1000) if f"920{i:03d}" not in existing_set]
                    new_bse: list[dict[str, str]] = []
                    for bi in range(0, len(missing_920), 500):
                        chunk = missing_920[bi: bi + 500]
                        q_sym = ",".join(f"bj{c}" for c in chunk)
                        r_bj = client.get(f"https://qt.gtimg.cn/q={q_sym}", headers={"User-Agent": "Mozilla/5.0"}, timeout=6.0)
                        if r_bj.status_code == 200:
                            for ln in r_bj.content.decode("gbk", errors="ignore").strip().split(";"):
                                if "~" not in ln:
                                    continue
                                pts = ln.split("~")
                                if len(pts) >= 46 and (parse_cn_num(pts[3]) or 0) > 0:
                                    cd = str(pts[2]).zfill(6)
                                    nm = pts[1].replace(" ", "")
                                    if nm and "退" not in nm:
                                        new_bse.append({"code": cd, "name": nm})
                    if new_bse:
                        market_store.upsert_stocks(pd.DataFrame(new_bse))
                        for item in new_bse:
                            all_codes.append(item["code"])
                    _mem_cache.set(bse_sync_key, True, ttl=43200)
            except Exception as _bse_err:
                log.debug("腾讯北交所920新代码同步跳过: %s", _bse_err)

            batches = [all_codes[i: i + 550] for i in range(0, len(all_codes), 550)]
            rows: list[dict[str, Any]] = []

            def _pull_batch(client: httpx.Client, batch: list[str]) -> list[dict[str, Any]]:
                symbols = ",".join(f"{market_prefix(c)}{c}" for c in batch)
                resp = client.get(f"https://qt.gtimg.cn/q={symbols}", headers={"User-Agent": "Mozilla/5.0"}, timeout=10.0)
                resp.raise_for_status()
                text = resp.content.decode("gbk", errors="ignore")
                part_rows: list[dict[str, Any]] = []
                for line in text.strip().split(";"):
                    if "~" not in line:
                        continue
                    parts = line.split("~")
                    if len(parts) < 46:
                        continue
                    px = parse_cn_num(parts[3])
                    if px is None or px <= 0:
                        continue
                    code = str(parts[2]).zfill(6)
                    vol_hand = parse_cn_num(parts[6])
                    amt_wan = parse_cn_num(parts[37])
                    float_yi = parse_cn_num(parts[44])
                    mkt_yi = parse_cn_num(parts[45])
                    part_rows.append({
                        "quote_time": parts[30],
                        "code": code,
                        "name": parts[1].replace(" ", ""),
                        "price": px,
                        "pre_close": parse_cn_num(parts[4]),
                        "open": parse_cn_num(parts[5]),
                        "high": parse_cn_num(parts[33]),
                        "low": parse_cn_num(parts[34]),
                        "chg": parse_cn_num(parts[31]),
                        "pct": parse_cn_num(parts[32]),
                        "volume": (vol_hand * 100) if vol_hand is not None else None,
                        "amount": (amt_wan * 1e4) if amt_wan is not None else None,
                        "turnover": parse_cn_num(parts[38]),
                        "pe": parse_cn_num(parts[39]),
                        "pb": parse_cn_num(parts[46]),
                        "float_cap": (float_yi * 1e8) if float_yi is not None else None,
                        "mkt_cap": (mkt_yi * 1e8) if mkt_yi is not None else None,
                        "vol_ratio": parse_cn_num(parts[49]) if len(parts) > 49 else None,
                    })
                return part_rows

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                for b_rows in pool.map(lambda b: _pull_batch(client, b), batches):
                    rows.extend(b_rows)

            if len(rows) < 3500:
                raise ValueError(f"腾讯批量全市场快照返回数量不足({len(rows)})")

            # 若盘中已有大面积成交，剔除当日停牌股（今开=0 且 成交量=0），防止停牌股虚增平盘家数
            active_cnt = sum(1 for r in rows if (r.get("volume") or 0) > 0)
            if active_cnt > 500:
                for r in rows:
                    if (r.get("volume") or 0) <= 0 and (r.get("open") is None or r.get("open") <= 0):
                        r["pct"] = None
            return pd.DataFrame(rows)

        if closing_tx:
            return _fetch_tx_all()
        try:
            df = _call("全市场行情(腾讯)", _fetch_tx_all, retries=1)
        except SourceUnavailable:
            try:
                df = _call("全市场行情(新浪)", ak.stock_zh_a_spot, retries=0)
                df = df.rename(columns={
                    "代码": "symbol", "名称": "name", "最新价": "price", "涨跌额": "chg",
                    "涨跌幅": "pct", "昨收": "pre_close", "今开": "open", "最高": "high",
                    "最低": "low", "成交量": "volume", "成交额": "amount",
                })
                df["code"] = df["symbol"].astype(str).str[-6:]
                df["name"] = df["name"].astype(str).str.replace(" ", "")
            except SourceUnavailable:
                df = _call("全市场行情(东财)", ak.stock_zh_a_spot_em, push2=True, retries=0)
                df = df.rename(columns={
                    "代码": "code", "名称": "name", "最新价": "price", "涨跌幅": "pct",
                    "涨跌额": "chg", "今开": "open", "最高": "high", "最低": "low",
                    "昨收": "pre_close", "成交量": "volume", "成交额": "amount",
                    "换手率": "turnover", "量比": "vol_ratio", "市盈率-动态": "pe",
                    "市净率": "pb", "总市值": "mkt_cap", "流通市值": "float_cap",
                })
                df["code"] = df["code"].astype(str).str.zfill(6)
                df["name"] = df["name"].astype(str).str.replace(" ", "")
                if "volume" in df.columns:
                    df["volume"] = pd.to_numeric(df["volume"], errors="coerce") * 100
        for c in cols:
            if c not in df.columns:
                df[c] = None
        for c in cols[2:]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        return df[cols].copy()

    def index_spot(self) -> pd.DataFrame:
        """获取核心宽基指数行情（腾讯极速源 + 新浪后备）。"""
        core_indices = [
            ("sh000001", "000001", "上证综指"),
            ("sz399106", "399106", "深证综指"),
            ("sh000680", "000680", "科创综指"),
            ("sz399006", "399006", "创业板指"),
            ("sh000300", "000300", "沪深300"),
            ("sh000688", "000688", "科创50"),
            ("sz399001", "399001", "深证成指"),
            ("bj899050", "899050", "北证50"),
        ]

        def _fetch_tx_idx() -> pd.DataFrame:
            q_str = ",".join(item[0] for item in core_indices)
            resp = get_http_client().get(
                f"https://qt.gtimg.cn/q={q_str}",
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=8.0,
            )
            resp.raise_for_status()
            text = resp.content.decode("gbk", errors="ignore")
            rows = []
            for (sym, code, label), line in zip(core_indices, text.strip().split(";")):
                if "~" not in line:
                    continue
                p = line.split("~")
                if len(p) < 38:
                    continue
                amt_wan = parse_cn_num(p[37])
                rows.append({
                    "symbol": sym,
                    "code": code,
                    "name": label,
                    "price": parse_cn_num(p[3]),
                    "pre_close": parse_cn_num(p[4]),
                    "open": parse_cn_num(p[5]),
                    "chg": parse_cn_num(p[31]),
                    "pct": parse_cn_num(p[32]),
                    "high": parse_cn_num(p[33]),
                    "low": parse_cn_num(p[34]),
                    "amount": (amt_wan * 1e4) if amt_wan is not None else None,
                })
            if not rows:
                raise ValueError("指数返回为空")
            return pd.DataFrame(rows)

        try:
            return _call("核心指数(腾讯)", _fetch_tx_idx, retries=0)
        except SourceUnavailable:
            df = _call("指数行情(新浪)", ak.stock_zh_index_spot_sina)
            df = df.rename(columns={
                "代码": "symbol", "名称": "name", "最新价": "price", "涨跌额": "chg",
                "涨跌幅": "pct", "昨收": "pre_close", "今开": "open", "最高": "high",
                "最低": "low", "成交量": "volume", "成交额": "amount",
            })
            target_syms = [x[0] for x in core_indices]
            df.attrs["fallback"] = "sina"
            return df[df["symbol"].isin(target_syms)].reset_index(drop=True)

    # ---------- 日线与分钟线 ----------
    def daily_bars(self, code: str, start: str, end: str, adjust: str = "qfq") -> pd.DataFrame:
        c = str(code).zfill(6)
        s, e = start.replace("-", ""), end.replace("-", "")
        try:
            df = _call(
                "个股日线(东财)",
                lambda: ak.stock_zh_a_hist(symbol=c, period="daily", start_date=s, end_date=e, adjust=adjust),
                push2=True,
                retries=0,
            )
            df = df.rename(columns={
                "日期": "date", "开盘": "open", "收盘": "close", "最高": "high", "最低": "low",
                "成交量": "volume", "成交额": "amount", "涨跌幅": "pct", "换手率": "turnover",
            })
            if "volume" in df.columns:
                df["volume"] = pd.to_numeric(df["volume"], errors="coerce") * 100
        except SourceUnavailable:
            try:
                df = _call(
                    "个股日线(腾讯)",
                    lambda: ak.stock_zh_a_hist_tx(symbol=market_prefix(c) + c, start_date=s, end_date=e, adjust=adjust),
                    retries=1,
                )
                for col in ("open", "close", "high", "low", "amount"):
                    if col in df.columns:
                        df[col] = pd.to_numeric(df[col], errors="coerce")
                if "amount" in df.columns:
                    # 腾讯 hist_tx 的 amount 单位为手，估算成交额 = 手 * 100 * 均价
                    avg_px = (df["close"] + df["open"] + df["high"] + df["low"]) / 4.0
                    df["volume"] = df["amount"] * 100
                    df["amount"] = df["volume"] * avg_px
                df["pct"] = df["close"].pct_change() * 100
                if "turnover" in df.columns:
                    df["turnover"] = pd.to_numeric(df["turnover"], errors="coerce") * 100
            except SourceUnavailable:
                from .tencent_fallback import fetch_tencent_klines

                df = _call(
                    "个股日线(腾讯直连)",
                    lambda: fetch_tencent_klines(c, period="day", adjust=adjust, count=640),
                    retries=0,
                )
                if df is not None and not df.empty:
                    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
                    start_iso = f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else start
                    end_iso = f"{e[:4]}-{e[4:6]}-{e[6:8]}" if len(e) == 8 else end
                    df = df[(df["date"] >= start_iso) & (df["date"] <= end_iso)].copy()
                    for col in ("open", "close", "high", "low", "volume"):
                        if col in df.columns:
                            df[col] = pd.to_numeric(df[col], errors="coerce")
                    avg_px = (df["close"] + df["open"] + df["high"] + df["low"]) / 4.0
                    df["volume"] = df["volume"] * 100
                    df["amount"] = df["volume"] * avg_px
                    df["pct"] = df["close"].pct_change() * 100
                    df["turnover"] = None
                    df.attrs["fallback"] = "tencent_direct"
        if df is None or df.empty:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"])
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        cols = ["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"]
        for col in cols:
            if col not in df.columns:
                df[col] = None
        return df[cols].reset_index(drop=True)

    def minute_bars(self, code: str, period: str = "5") -> pd.DataFrame:
        c = str(code).zfill(6)
        sym = f"{market_prefix(c)}{c}"
        df = _call("分钟K线(新浪)", lambda: ak.stock_zh_a_minute(symbol=sym, period=period, adjust="qfq"))
        df = df.rename(columns={
            "day": "time", "open": "open", "high": "high",
            "low": "low", "close": "close", "volume": "volume",
        })
        for col in ["open", "high", "low", "close", "volume"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        return df.tail(240).reset_index(drop=True)

    # ---------- 行业 / 概念板块 ----------
    def industry_boards(self) -> pd.DataFrame:
        cols = ["name", "pct", "amount", "net_inflow", "up", "down", "leader", "leader_pct"]
        try:
            df = _call("行业板块(同花顺)", ak.stock_board_industry_summary_ths, retries=0)
            df = df.rename(columns={
                "板块": "name", "涨跌幅": "pct", "总成交额": "amount", "净流入": "net_inflow",
                "上涨家数": "up", "下跌家数": "down", "领涨股": "leader", "领涨股-涨跌幅": "leader_pct",
            })
            for c in ["pct", "leader_pct"]:
                if c in df.columns:
                    df[c] = df[c].map(parse_cn_num)
            for c in ["amount", "net_inflow"]:
                if c in df.columns:
                    df[c] = pd.to_numeric(df[c], errors="coerce") * 1e8
            for c in ["up", "down"]:
                if c in df.columns:
                    df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int)
            if df is not None and not df.empty:
                return df[[c for c in cols if c in df.columns]].copy()
        except SourceUnavailable:
            pass

        df = _call("行业板块(新浪)", lambda: ak.stock_sector_spot(indicator="新浪行业"), retries=1)
        df = df.rename(columns={
            "板块": "name", "涨跌幅": "pct", "总成交额": "amount",
            "股票名称": "leader", "个股-涨跌幅": "leader_pct",
        })
        for c in ["pct", "leader_pct", "amount"]:
            if c in df.columns:
                df[c] = pd.to_numeric(df[c], errors="coerce")
        df.attrs["fallback"] = "sina"
        df["net_inflow"] = None
        df["up"] = 0
        df["down"] = 0
        return df[[c for c in cols if c in df.columns]].copy()

    def concept_boards(self) -> pd.DataFrame:
        """极速获取概念板块涨跌与领涨股（新浪单请求 <0.3s 优先，彻底淘汰同花顺多页 tqdm 爬虫与反爬崩溃）。"""
        from ..db import get_setting, set_setting

        cols = ["name", "pct", "net_inflow", "count", "leader", "leader_pct"]
        cache_key = "last_valid:concept_boards_v1"

        def _fetch_sina_concept() -> pd.DataFrame:
            raw = ak.stock_sector_spot(indicator="概念")
            if raw is None or raw.empty:
                raise ValueError("新浪概念板块返回为空")
            out_df = raw.rename(columns={
                "板块": "name", "涨跌幅": "pct", "公司家数": "count",
                "股票名称": "leader", "个股-涨跌幅": "leader_pct",
            })
            for c in ["pct", "leader_pct", "count"]:
                if c in out_df.columns:
                    out_df[c] = pd.to_numeric(out_df[c], errors="coerce")
            out_df["net_inflow"] = None
            return out_df[[c for c in cols if c in out_df.columns]].copy()

        def _fetch_em_concept() -> pd.DataFrame:
            raw = ak.stock_board_concept_name_em()
            if raw is None or raw.empty:
                raise ValueError("东财概念板块返回为空")
            out_df = raw.rename(columns={
                "板块名称": "name", "涨跌幅": "pct",
                "领涨股票": "leader", "领涨股票-涨跌幅": "leader_pct",
            })
            for c in ["pct", "leader_pct"]:
                if c in out_df.columns:
                    out_df[c] = pd.to_numeric(out_df[c], errors="coerce")
            if "上涨家数" in raw.columns and "下跌家数" in raw.columns:
                out_df["count"] = pd.to_numeric(raw["上涨家数"], errors="coerce").fillna(0) + pd.to_numeric(raw["下跌家数"], errors="coerce").fillna(0)
            else:
                out_df["count"] = None
            out_df["net_inflow"] = None
            return out_df[[c for c in cols if c in out_df.columns]].copy()

        df = pd.DataFrame()
        try:
            df = _call("概念板块(新浪)", _fetch_sina_concept, retries=1)
        except SourceUnavailable:
            try:
                df = _call("概念板块(东财)", _fetch_em_concept, push2=True, retries=0)
                df.attrs["fallback"] = "eastmoney"
            except SourceUnavailable:
                saved = get_setting(cache_key)
                if isinstance(saved, list) and saved:
                    log.info("概念板块实时通道暂不可用，已平滑回退最近有效快照(%d条)", len(saved))
                    restored = pd.DataFrame(saved)[[c for c in cols if c in saved[0]]].copy()
                    restored.attrs["fallback"] = "last_valid"
                    return restored
                raise

        if len(df) >= 10:
            try:
                snap = df.dropna(subset=["pct"]).sort_values("pct", ascending=False)
                keep = pd.concat([snap.head(20), snap.tail(15)]).drop_duplicates(subset=["name"])
                set_setting(cache_key, keep.where(pd.notna(keep), None).to_dict("records"))
            except Exception:
                pass
        return df

    # ---------- 涨跌停与短线情绪 ----------
    def limit_up_pool(self, date: str) -> pd.DataFrame:
        return _call("涨停股池(东财)", lambda: ak.stock_zt_pool_em(date=date.replace("-", "")))

    def limit_down_pool(self, date: str) -> pd.DataFrame:
        return _call("跌停股池(东财)", lambda: ak.stock_zt_pool_dtgc_em(date=date.replace("-", "")))

    def broken_pool(self, date: str) -> pd.DataFrame:
        return _call("炸板股池(东财)", lambda: ak.stock_zt_pool_zbgc_em(date=date.replace("-", "")))

    def prev_limit_up_pool(self, date: str) -> pd.DataFrame:
        return _call("昨日涨停表现(东财)", lambda: ak.stock_zt_pool_previous_em(date=date.replace("-", "")))

    def market_activity(self) -> pd.DataFrame:
        return _call("市场赚钱效应(乐咕)", ak.stock_market_activity_legu)

    def hsgt_summary(self) -> pd.DataFrame:
        return _call("沪深港通概况(东财)", ak.stock_hsgt_fund_flow_summary_em)

    def fund_flow_all(self) -> pd.DataFrame:
        df = _call("个股资金流(同花顺)", lambda: ak.stock_fund_flow_individual(symbol="即时"))
        df = df.rename(columns={
            "股票代码": "code", "股票简称": "name", "流入资金": "inflow",
            "流出资金": "outflow", "净额": "net", "成交额": "amount", "换手率": "turnover",
        })
        df["code"] = df["code"].astype(str).str.zfill(6)
        for c in ["inflow", "outflow", "net", "amount", "turnover"]:
            if c in df.columns:
                df[c] = df[c].map(parse_cn_num)
        return df[[c for c in ["code", "name", "inflow", "outflow", "net", "amount", "turnover"] if c in df.columns]]

    def fund_flow_top(self, limit: int = 20) -> pd.DataFrame:
        """极速获取主力净流入前 N 只个股（单次请求 0.2s + 浏览器头防断连 + 本地快照平滑兜底）。"""
        from ..db import get_setting, set_setting

        n = max(10, min(int(limit), 50))
        cache_key = "last_valid:fund_flow_top_v1"

        def _fetch_em_top() -> pd.DataFrame:
            url = "https://push2.eastmoney.com/api/qt/clist/get"
            params = {
                "pn": "1",
                "pz": str(n),
                "po": "1",
                "np": "1",
                "fltt": "2",
                "invt": "2",
                "fid": "f62",
                "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",
                "fields": "f12,f14,f8,f6,f62",
            }
            headers = {
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
                "Referer": "https://quote.eastmoney.com/",
                "Accept": "application/json, text/plain, */*",
            }
            r = get_http_client().get(url, params=params, headers=headers, timeout=4.5)
            r.raise_for_status()
            diff = ((r.json() or {}).get("data") or {}).get("diff") or []
            rows = []
            for it in diff:
                code = str(it.get("f12") or "").zfill(6)
                if not code.isdigit():
                    continue
                rows.append({
                    "code": code,
                    "name": str(it.get("f14") or "").strip(),
                    "net": parse_cn_num(it.get("f62")),
                    "amount": parse_cn_num(it.get("f6")),
                    "turnover": parse_cn_num(it.get("f8")),
                })
            if not rows:
                raise ValueError("东财主力净流入榜返回为空")
            return pd.DataFrame(rows)

        try:
            df = _call("主力资金TOP(东财)", _fetch_em_top, push2=True, retries=0)
        except SourceUnavailable as e:
            saved = get_setting(cache_key)
            if isinstance(saved, list) and saved:
                log.info("主力资金TOP(东财) 暂不可用，已平滑回退最近有效快照(%d只)", len(saved))
                return pd.DataFrame(saved)
            log.info("主力资金TOP(东财) 暂不可用且无历史快照，降级返回空表: %s", e)
            return pd.DataFrame(columns=["code", "name", "net", "amount", "turnover"])

        if not df.empty:
            try:
                set_setting(cache_key, df.head(n).where(pd.notna(df), None).to_dict("records"))
            except Exception:
                pass
        return df

    def stock_extra(self) -> pd.DataFrame:
        df = _call("千股千评(东财)", ak.stock_comment_em)
        df = df.rename(columns={
            "代码": "code", "换手率": "turnover", "市盈率": "pe", "主力成本": "main_cost",
            "机构参与度": "inst_part", "综合得分": "score", "目前排名": "rank",
            "上升": "rank_up", "关注指数": "attention",
        })
        df["code"] = df["code"].astype(str).str.zfill(6)
        cols = ["code", "turnover", "pe", "main_cost", "inst_part", "score", "rank", "rank_up", "attention"]
        return df[[c for c in cols if c in df.columns]]

    def hot_rank(self) -> pd.DataFrame:
        def _fetch_em_rank() -> list[dict[str, Any]]:
            url = "https://emappdata.eastmoney.com/stockrank/getAllCurrentList"
            payload = {
                "appId": "appId01",
                "globalId": "786e4c21-70dc-435a-93bb-38",
                "marketType": "",
                "pageNo": 1,
                "pageSize": 25,
            }
            headers = {
                "User-Agent": "Mozilla/5.0",
                "Content-Type": "application/json",
                "Referer": "https://guba.eastmoney.com/rank/",
            }
            r = get_http_client().post(url, json=payload, headers=headers, timeout=8.0)
            r.raise_for_status()
            return r.json().get("data") or []

        raw = _call("人气榜(东财)", _fetch_em_rank, push2=False, retries=1)
        if not raw:
            return pd.DataFrame(columns=["rank", "code", "name", "price", "pct"])
        rows = []
        codes = []
        for idx, it in enumerate(raw[:25], start=1):
            sc = str(it.get("sc") or "")
            code = sc[-6:].zfill(6) if len(sc) >= 6 else ""
            if not code.isdigit():
                continue
            codes.append(code)
            rows.append({"rank": int(it.get("rk") or idx), "code": code, "name": code, "price": None, "pct": None})
        qdf = self.spot_quotes(codes)
        if qdf is not None and not qdf.empty:
            qmap = {str(r["code"]).zfill(6): r for _, r in qdf.iterrows()}
            for r in rows:
                qr = qmap.get(r["code"])
                if qr is not None:
                    r["name"] = qr.get("name") or r["code"]
                    r["price"] = qr.get("price")
                    r["pct"] = qr.get("pct")
        return pd.DataFrame(rows, columns=["rank", "code", "name", "price", "pct"])

    # ---------- 个股深度维度 ----------
    def individual_info_em(self, code: str) -> dict[str, Any]:
        c = str(code).zfill(6)
        df = _call("个股基本资料(东财)", lambda: ak.stock_individual_info_em(symbol=c), push2=True, retries=0)
        if df is None or df.empty:
            return {}
        return dict(zip(df["item"].astype(str), df["value"]))

    def profile(self, code: str) -> dict[str, Any]:
        c = str(code).zfill(6)
        df = _call("公司概况(巨潮)", lambda: ak.stock_profile_cninfo(symbol=c))
        return df.iloc[0].to_dict() if df is not None and len(df) else {}

    def main_business(self, code: str) -> dict[str, Any]:
        c = str(code).zfill(6)
        df = _call("主营构成(同花顺)", lambda: ak.stock_zyjs_ths(symbol=c))
        return df.iloc[0].to_dict() if df is not None and len(df) else {}

    def financial_abstract(self, code: str) -> pd.DataFrame:
        c = str(code).zfill(6)
        return _frame_reads.read(
            (self, "ths.abstract", c),
            lambda: _call("财务摘要(同花顺)", lambda: ak.stock_financial_abstract_ths(symbol=c, indicator="按报告期")),
        )

    def valuation_history(self, code: str) -> pd.DataFrame:
        c = str(code).zfill(6)
        df = _call("历史估值(东财)", lambda: ak.stock_value_em(symbol=c))
        df = df.rename(columns={
            "数据日期": "date", "当日收盘价": "close", "总市值": "mkt_cap",
            "流通市值": "float_cap", "PE(TTM)": "pe_ttm", "PE(静)": "pe",
            "市净率": "pb", "PEG值": "peg", "市现率": "pcf", "市销率": "ps",
        })
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df.sort_values("date") if "date" in df.columns else df

    def dividends(self, code: str) -> pd.DataFrame:
        c = str(code).zfill(6)
        return _call("历史分红(同花顺)", lambda: ak.stock_fhps_detail_ths(symbol=c))

    def stock_fund_flow_hist(self, code: str) -> pd.DataFrame:
        c = str(code).zfill(6)
        mk = market_prefix(c)
        df = _call(
            "个股资金流历史(东财)",
            lambda: ak.stock_individual_fund_flow(stock=c, market=mk),
            push2=True,
            retries=0,
        )
        df = df.rename(columns={
            "日期": "date", "收盘价": "close", "涨跌幅": "pct",
            "主力净流入-净额": "main_net", "主力净流入-净占比": "main_ratio",
            "超大单净流入-净额": "xl_net", "大单净流入-净额": "l_net",
            "中单净流入-净额": "m_net", "小单净流入-净额": "s_net",
        })
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df.sort_values("date") if "date" in df.columns else df

    def hsgt_individual(self, code: str) -> pd.DataFrame:
        c = str(code).zfill(6)
        df = _call("北向个股持股(东财)", lambda: ak.stock_hsgt_individual_em(symbol=c))
        return df

    def lhb_stock_detail(self, start: str, end: str) -> pd.DataFrame:
        return _call(
            "龙虎榜明细(东财)",
            lambda: ak.stock_lhb_detail_em(start_date=start.replace("-", ""), end_date=end.replace("-", "")),
        )

    def margin_sse(self, date: str) -> pd.DataFrame:
        df = _call("融资融券(上交所)", lambda: ak.stock_margin_detail_sse(date=date.replace("-", "")))
        df = df.rename(columns={
            "标的证券代码": "code", "标的证券简称": "name",
            "融资余额": "fin_balance", "融资买入额": "fin_buy", "融券余量": "sec_volume",
        })
        df["code"] = df["code"].astype(str).str.zfill(6)
        return df[[c for c in ["code", "name", "fin_balance", "fin_buy", "sec_volume"] if c in df.columns]]

    def margin_szse(self, date: str) -> pd.DataFrame:
        df = _call("融资融券(深交所)", lambda: ak.stock_margin_detail_szse(date=date.replace("-", "")))
        df = df.rename(columns={
            "证券代码": "code", "证券简称": "name",
            "融资余额": "fin_balance", "融资买入额": "fin_buy", "融券余量": "sec_volume",
        })
        df["code"] = df["code"].astype(str).str.zfill(6)
        return df[[c for c in ["code", "name", "fin_balance", "fin_buy", "sec_volume"] if c in df.columns]]

    def stock_news(self, code: str) -> pd.DataFrame:
        c = str(code).zfill(6)
        df = _call("个股新闻(东财)", lambda: ak.stock_news_em(symbol=c))
        return df.rename(columns={
            "新闻标题": "title", "新闻内容": "content", "发布时间": "time",
            "文章来源": "source", "新闻链接": "url",
        })

    def cls_telegraph(self) -> pd.DataFrame:
        df = _call("财联社电报", lambda: ak.stock_info_global_cls(symbol="全部"))
        df["time"] = df["发布日期"].astype(str) + " " + df["发布时间"].astype(str)
        df["source"] = "财联社电报"
        df["url"] = ""
        return df.rename(columns={"标题": "title", "内容": "content"})[["time", "title", "content", "source", "url"]]

    def global_fast_news_em(self) -> pd.DataFrame:
        """东方财富 7x24 全球财经快讯（财联社电报备用/补充源）。"""
        df = _call("7x24快讯(东财)", ak.stock_info_global_em)
        df = df.rename(columns={"标题": "title", "摘要": "content", "发布时间": "time", "链接": "url"})
        df["source"] = "东方财富快讯"
        return df[["time", "title", "content", "source", "url"]]

    def cninfo_announcements(self, code: str, start: str, end: str) -> pd.DataFrame:
        """巨潮资讯网上市公司正式公告。"""
        c = str(code).zfill(6)
        s, e = start.replace("-", ""), end.replace("-", "")
        df = _call(
            "巨潮公司公告",
            lambda: ak.stock_zh_a_disclosure_report_cninfo(symbol=c, market="沪深京", start_date=s, end_date=e),
        )
        if df is None or df.empty:
            return pd.DataFrame(columns=["code", "name", "title", "time", "url"])
        df = df.rename(columns={
            "代码": "code", "简称": "name", "公告标题": "title", "公告时间": "time", "公告链接": "url",
        })
        df["code"] = df["code"].astype(str).str.zfill(6)
        return df[["code", "name", "title", "time", "url"]]

    def market_changes(self, symbol: str = "大笔买入") -> pd.DataFrame:
        """东方财富盘口异动雷达（可选：火箭发射 / 快速反弹 / 大笔买入 / 封涨停板 / 高台跳水 / 打开涨停板）。"""
        df = _call(f"盘口异动({symbol})", lambda: ak.stock_changes_em(symbol=symbol), push2=False, retries=0)
        if df is None or df.empty:
            return pd.DataFrame(columns=["time", "code", "name", "change_type", "info"])
        df = df.rename(columns={
            "时间": "time", "代码": "code", "名称": "name", "板块": "change_type", "相关信息": "info",
        })
        df["code"] = df["code"].astype(str).str.zfill(6)
        df["time"] = df["time"].astype(str)
        return df[["time", "code", "name", "change_type", "info"]]

    # ---------- 第三期：指数分时、宏观流动性与财经日历 ----------
    def index_intraday_curve(self, symbol: str = "sh000001") -> dict[str, Any]:
        """通过腾讯分时接口获取核心指数最新交易日 1 分钟级分时曲线（含涨跌幅%序列，休市时保留最近交易日完整曲线）。"""
        def _fetch() -> dict[str, Any]:
            url = f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={symbol}"
            r = get_http_client().get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=8.0)
            r.raise_for_status()
            payload = r.json()
            node = (payload.get("data") or {}).get(symbol) or {}
            m_data = (node.get("data") or {}).get("data") or []
            trade_date_raw = str((node.get("data") or {}).get("date") or "")
            qt_arr = (node.get("qt") or {}).get(symbol) or []
            pre_close = parse_cn_num(qt_arr[4]) if len(qt_arr) > 4 else None
            name = str(qt_arr[1]).strip() if len(qt_arr) > 1 else symbol

            points: list[dict[str, Any]] = []
            for row_str in m_data:
                parts = str(row_str).strip().split(" ")
                if len(parts) < 2:
                    continue
                hm = parts[0]
                t_fmt = f"{hm[:2]}:{hm[2:4]}" if len(hm) >= 4 else hm
                px = parse_cn_num(parts[1])
                if px is None:
                    continue
                if pre_close is None or pre_close <= 0:
                    pre_close = px
                pct = round((px - pre_close) / pre_close * 100.0, 2) if pre_close else 0.0
                cum_amt = parse_cn_num(parts[3]) if len(parts) > 3 else None
                points.append({"time": t_fmt, "price": round(px, 2), "pct": pct, "cum_amount": cum_amt})

            t_date = (
                f"{trade_date_raw[:4]}-{trade_date_raw[4:6]}-{trade_date_raw[6:8]}"
                if len(trade_date_raw) == 8
                else trade_date_raw
            )
            return {"symbol": symbol, "name": name, "date": t_date, "pre_close": pre_close, "points": points}

        return _call(f"指数分时({symbol})", _fetch, retries=1)

    def macro_bond_yields(self, start_date: str = "20240101") -> pd.DataFrame:
        try:
            df = _call("中美国债收益率", lambda: ak.bond_zh_us_rate(start_date=start_date))
            df = df.rename(columns={
                "日期": "date",
                "中国国债收益率2年": "cn_2y",
                "中国国债收益率10年": "cn_10y",
                "中国国债收益率30年": "cn_30y",
                "美国国债收益率10年": "us_10y",
            })
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
            cols = ["date", "cn_2y", "cn_10y", "cn_30y", "us_10y"]
            return df[[c for c in cols if c in df.columns]].sort_values("date").reset_index(drop=True)
        except SourceUnavailable:
            from .macro_rates_fallback import fetch_bond_yields

            df = _call("中美国债收益率(直连备用)", lambda: fetch_bond_yields(page_size=500), retries=0)
            if df is not None and not df.empty:
                start_iso = f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:8]}" if len(start_date) == 8 else start_date
                df = df[df["date"] >= start_iso].sort_values("date").reset_index(drop=True)
                df.attrs["fallback"] = "macro_rates_fallback"
            return df

    def macro_lpr(self) -> pd.DataFrame:
        try:
            df = _call("LPR贷款市场报价利率", ak.macro_china_lpr)
            df = df.rename(columns={"TRADE_DATE": "date", "LPR1Y": "lpr_1y", "LPR5Y": "lpr_5y"})
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
            return df[["date", "lpr_1y", "lpr_5y"]].dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
        except SourceUnavailable:
            from .macro_rates_fallback import fetch_lpr_history

            df = _call("LPR贷款市场报价利率(直连备用)", fetch_lpr_history, retries=0)
            if df is not None and not df.empty:
                df = df[["date", "lpr_1y", "lpr_5y"]].dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
                df.attrs["fallback"] = "macro_rates_fallback"
            return df

    def macro_money_supply(self) -> pd.DataFrame:
        try:
            df = _call("货币供应量M1/M2", ak.macro_china_money_supply)
            df = df.rename(columns={
                "月份": "month",
                "货币和准货币(M2)-同比增长": "m2_yoy",
                "货币(M1)-同比增长": "m1_yoy",
            })
            for c in ("m2_yoy", "m1_yoy"):
                if c in df.columns:
                    df[c] = pd.to_numeric(df[c], errors="coerce")
            df["scissors"] = df["m1_yoy"] - df["m2_yoy"]
            return df[["month", "m1_yoy", "m2_yoy", "scissors"]].iloc[::-1].reset_index(drop=True)
        except SourceUnavailable:
            from .macro_rates_fallback import fetch_money_supply

            df = _call("货币供应量M1/M2(直连备用)", fetch_money_supply, retries=0)
            if df is not None and not df.empty:
                df = df[["month", "m1_yoy", "m2_yoy", "scissors"]].reset_index(drop=True)
                df.attrs["fallback"] = "macro_rates_fallback"
            return df

    def macro_pmi(self) -> pd.DataFrame:
        try:
            df = _call("中国PMI景气指数", ak.macro_china_pmi)
            df = df.rename(columns={
                "月份": "month",
                "制造业-指数": "mfg_pmi",
                "非制造业-指数": "non_mfg_pmi",
            })
            for c in ("mfg_pmi", "non_mfg_pmi"):
                if c in df.columns:
                    df[c] = pd.to_numeric(df[c], errors="coerce")
            return df[["month", "mfg_pmi", "non_mfg_pmi"]].iloc[::-1].reset_index(drop=True)
        except SourceUnavailable:
            from .macro_rates_fallback import fetch_pmi

            df = _call("中国PMI景气指数(直连备用)", fetch_pmi, retries=0)
            if df is not None and not df.empty:
                df = df[["month", "mfg_pmi", "non_mfg_pmi"]].reset_index(drop=True)
                df.attrs["fallback"] = "macro_rates_fallback"
            return df

    def economic_calendar_baidu(self, date_str: str) -> pd.DataFrame:
        d_clean = date_str.replace("-", "")
        return _call("宏观经济日历(百度)", lambda: ak.news_economic_baidu(date=d_clean))

    def csi300_pe_history(self) -> pd.DataFrame:
        """沪深300历史滚动市盈率序列（用于白盒测算全市场 ERP 股权风险溢价及近5年分位）。"""
        df = _call("沪深300历史PE(乐咕)", lambda: ak.stock_index_pe_lg(symbol="沪深300"))
        df = df.rename(columns={"日期": "date", "滚动市盈率": "pe_ttm", "等权滚动市盈率": "pe_eq"})
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        df["pe_ttm"] = pd.to_numeric(df["pe_ttm"], errors="coerce")
        return df[["date", "pe_ttm"]].dropna().sort_values("date").reset_index(drop=True)

    def macro_cpi_ppi(self) -> pd.DataFrame:
        """中国月度 CPI 与 PPI 同比及 PPI-CPI 剪刀差。"""
        cpi_df = _call("中国CPI同比", ak.macro_china_cpi)
        ppi_df = _call("中国PPI同比", ak.macro_china_ppi)
        cpi_sub = cpi_df.rename(columns={"月份": "month", "全国-同比增长": "cpi_yoy"})[["month", "cpi_yoy"]].copy()
        ppi_sub = ppi_df.rename(columns={"月份": "month", "当月同比增长": "ppi_yoy"})[["month", "ppi_yoy"]].copy()
        cpi_sub["cpi_yoy"] = pd.to_numeric(cpi_sub["cpi_yoy"], errors="coerce")
        ppi_sub["ppi_yoy"] = pd.to_numeric(ppi_sub["ppi_yoy"], errors="coerce")
        merged = pd.merge(cpi_sub, ppi_sub, on="month", how="outer")
        merged["ppi_cpi_scissors"] = merged["ppi_yoy"] - merged["cpi_yoy"]
        return merged.sort_values("month").reset_index(drop=True)

    def macro_exports(self) -> pd.DataFrame:
        """中国以美元计出口同比增速（含预期值对比）。"""
        df = _call("中国出口同比", ak.macro_china_exports_yoy)
        df = df.rename(columns={"日期": "date", "今值": "actual", "预测值": "forecast", "前值": "prev"})
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df[["date", "actual", "forecast", "prev"]].dropna(subset=["actual"]).sort_values("date").reset_index(drop=True)

    def macro_social_financing(self) -> pd.DataFrame:
        """中国社会融资规模增量与人民币贷款结构。"""
        df = _call("社会融资规模", ak.macro_china_shrzgm)
        df = df.rename(columns={"月份": "month", "社会融资规模增量": "tsf_inc", "其中-人民币贷款": "rmb_loan"})
        for c in ("tsf_inc", "rmb_loan"):
            if c in df.columns:
                df[c] = pd.to_numeric(df[c], errors="coerce")
        return df[["month", "tsf_inc", "rmb_loan"]].dropna(subset=["tsf_inc"]).reset_index(drop=True)

    def macro_margin_total(self) -> pd.DataFrame:
        """沪深两市融资余额时序（A股场内杠杆微观活水指标）。"""
        df = _call("两市融资余额总量", ak.stock_margin_account_info)
        df = df.rename(columns={"日期": "date", "融资余额": "fin_balance", "融资买入额": "fin_buy"})
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        for c in ("fin_balance", "fin_buy"):
            if c in df.columns:
                s = pd.to_numeric(df[c], errors="coerce")
                # 统一单位为亿元（若原值 > 1e7 说明单位是元）
                df[c] = s / 1e8 if s.dropna().median() > 1e7 else s
        return df[["date", "fin_balance", "fin_buy"]].dropna(subset=["fin_balance"]).sort_values("date").reset_index(drop=True)

    def macro_fx_usdcny(self) -> float | None:
        """人民币兑美元即期中价参考。"""
        df = _call("人民币即期汇率", ak.fx_spot_quote)
        if df is None or df.empty:
            return None
        hit = df[df["货币对"].astype(str).str.contains("USD/CNY", na=False)]
        if hit.empty:
            return None
        r0 = hit.iloc[0]
        bid = parse_cn_num(r0.get("买报价"))
        ask = parse_cn_num(r0.get("卖报价"))
        if bid and ask:
            return round((bid + ask) / 2.0, 4)
        return bid or ask

    # ==================== 第四期新增：股票与场内 ETF 统一量化复权日线 ====================
    def security_daily_bars(self, code: str, start: str, end: str, adjust: str = "hfq") -> pd.DataFrame:
        """统一获取个股或场内 ETF 复权日线（量化回测默认 hfq 后复权含分红再投资真实总收益）。"""
        c = str(code).zfill(6)
        s, e = start.replace("-", ""), end.replace("-", "")
        if not is_etf_code(c):
            df = self.daily_bars(c, start, end, adjust=adjust)
            if not df.empty:
                df["pct"] = df["close"].pct_change() * 100.0
            return df

        df = pd.DataFrame()
        try:
            df = _call(
                "ETF复权日线(东财)",
                lambda: ak.fund_etf_hist_em(symbol=c, period="daily", start_date=s, end_date=e, adjust=adjust),
                push2=True,
                retries=0,
            )
            df = df.rename(columns={
                "日期": "date", "开盘": "open", "收盘": "close", "最高": "high", "最低": "low",
                "成交量": "volume", "成交额": "amount", "涨跌幅": "pct", "换手率": "turnover",
            })
            if "volume" in df.columns:
                df["volume"] = pd.to_numeric(df["volume"], errors="coerce") * 100.0
        except SourceUnavailable:
            try:
                df = _call(
                    "ETF复权日线(腾讯)",
                    lambda: ak.stock_zh_a_hist_tx(symbol=market_prefix(c) + c, start_date=s, end_date=e, adjust=adjust),
                    retries=1,
                )
                for col in ("open", "close", "high", "low", "amount"):
                    if col in df.columns:
                        df[col] = pd.to_numeric(df[col], errors="coerce")
                if "amount" in df.columns:
                    avg_px = (df["close"] + df["open"] + df["high"] + df["low"]) / 4.0
                    df["volume"] = df["amount"] * 100.0
                    df["amount"] = df["volume"] * avg_px
            except SourceUnavailable:
                df = _call(
                    "ETF日线(新浪)",
                    lambda: ak.fund_etf_hist_sina(symbol=market_prefix(c) + c),
                    retries=1,
                )
                df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
                df = df[(df["date"] >= start) & (df["date"] <= end)].copy()

        if df is None or df.empty:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"])
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        cols = ["date", "open", "high", "low", "close", "volume", "amount", "pct", "turnover"]
        for col in cols:
            if col not in df.columns:
                df[col] = None
        for num_col in cols[1:]:
            df[num_col] = pd.to_numeric(df[num_col], errors="coerce")
        df = df.sort_values("date").reset_index(drop=True)
        df["pct"] = df["close"].pct_change() * 100.0
        return df[cols]

    # ==================== 个股深度基本面扩展数据源（F10主营构成 / 十大流通股东 / 限售解禁） ====================
    def business_breakdown(self, code: str) -> pd.DataFrame:
        """获取个股按产品/行业/地区拆解的主营收入、主营利润与毛利率构成（东财F10）。"""
        c = str(code).zfill(6)
        sym = f"{market_prefix(c).upper()}{c}"
        return _call("主营业务构成(东财F10)", lambda: ak.stock_zygc_em(symbol=sym), retries=1)

    def top10_free_holders(self, code: str, candidate_dates: list[str] | None = None) -> tuple[str, pd.DataFrame]:
        """获取最新一期十大流通股东名单及增减持变动。"""
        c = str(code).zfill(6)
        sym = f"{market_prefix(c).lower()}{c}"
        dates = candidate_dates or ["20260930", "20260630", "20260331", "20251231", "20250930"]
        for dt in dates:
            clean_dt = dt.replace("-", "")[:8]
            try:
                df = _call(
                    f"十大流通股东({clean_dt})",
                    lambda d=clean_dt: ak.stock_gdfx_free_top_10_em(symbol=sym, date=d),
                    retries=0,
                )
                if df is not None and not df.empty:
                    return f"{clean_dt[:4]}-{clean_dt[4:6]}-{clean_dt[6:8]}", df
            except Exception:
                continue
        return "", pd.DataFrame()

    def restricted_releases(self, code: str) -> pd.DataFrame:
        """获取个股限售股解禁批次与排期（新浪财经）。"""
        c = str(code).zfill(6)
        return _call("限售解禁排期(新浪)", lambda: ak.stock_restricted_release_queue_sina(symbol=c), retries=1)

    # ==================== 买方投委会级穿透数据源（三表前瞻密码 & 机构一致预期） ====================
    def consensus_eps_forecast(self, code: str) -> pd.DataFrame:
        """获取未来 3 年券商研报盈利预测一致预期 EPS（最小值/均值/最大值/预测机构数）。"""
        c = str(code).zfill(6)
        return _frame_reads.read(
            (self, "ths.eps", c),
            lambda: _call(
                "机构一致预期EPS(同花顺)",
                lambda: ak.stock_profit_forecast_ths(symbol=c, indicator="预测年报每股收益"),
                retries=1,
            ),
        )

    def balance_sheet_ths(self, code: str) -> pd.DataFrame:
        """获取资产负债表按报告期明细（合同负债、货币资金、有息负债等前瞻科目）。"""
        c = str(code).zfill(6)
        return _call(
            "资产负债表明细(同花顺)",
            lambda: ak.stock_financial_debt_ths(symbol=c, indicator="按报告期"),
            retries=1,
        )

    def income_statement_ths(self, code: str) -> pd.DataFrame:
        """获取利润表按报告期明细（研发费用、利息费用/利息收入、银行利息净收入与信用减值损失等）。"""
        c = str(code).zfill(6)
        return _call(
            "利润表明细(同花顺)",
            lambda: ak.stock_financial_benefit_ths(symbol=c, indicator="按报告期"),
            retries=1,
        )

    def cashflow_statement_ths(self, code: str) -> pd.DataFrame:
        """获取现金流量表按报告期明细（经营现金流净额、购建固定资产资本开支 -> 真实自由现金流FCF）。"""
        c = str(code).zfill(6)
        return _call(
            "现金流量表明细(同花顺)",
            lambda: ak.stock_financial_cash_ths(symbol=c, indicator="按报告期"),
            retries=1,
        )


source = AkShareSource()
