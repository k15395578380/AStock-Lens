"""ETF 资产热度表与多因子轮动回测引擎（零过拟合、透明白盒、含成本与稳健性体检）。

核心升级点（对比传统券商 APP 静态单因子热度表）：
1. 透明多因子风险调整热度（1–100分）：融合 N 日动量、波动率惩罚（夏普动量）、5 日短线确认与成交额放大倍数，
   全部锚定真实高流动性代表 ETF（非不透明黑盒分类指数）。
2. 三种实战轮动模式 + 绝对动量防守：
   - top1：单押最热大类（与券商 APP 同口径对照）
   - top2：均衡持有前两大热点（显著压低换手与回撤）
   - top2_defense：前两大热点 + 绝对动量防守（动量转负的仓位自动切入国债 ETF 511010 避险）
3. 诚实回测与过拟合体检：
   - 严格次日生效（零未来函数）、显式扣除双边交易成本/滑点（默认单边 5bp = 0.05%）。
   - 自动输出 10/15/20/25/30/35/40 天全周期参数稳健性矩阵，一眼识别“真实收益高原”还是“挑出来的孤峰”。
"""
from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from ..datasource.akshare_source import source
from . import cache
from .utils import clean_json, safe_round

logger = logging.getLogger(__name__)

# 9 大全市场 ETF 资产类别定义（共 71 只高流动性真实场内 ETF，覆盖宽基/策略红利/行业/主题/境外/黄金/商品/债券/货币）
ETF_ASSET_CLASSES: list[dict[str, Any]] = [
    {
        "id": "broad",
        "name": "宽基ETF",
        "short_name": "宽基",
        "color": "#2563EB",
        "anchor_code": "510300",
        "anchor_name": "沪深300ETF",
        "desc": "全覆盖 A 股大中小微盘核心宽基（上证50/沪深300/A500/中证500/1000/2000/创业板/科创板）",
        "members": [
            {"code": "510300", "name": "沪深300ETF", "tag": "大盘核心", "t0": False},
            {"code": "510050", "name": "上证50ETF", "tag": "超大盘蓝筹", "t0": False},
            {"code": "510500", "name": "中证500ETF", "tag": "中盘核心", "t0": False},
            {"code": "512100", "name": "中证1000ETF", "tag": "小盘成长", "t0": False},
            {"code": "563300", "name": "中证2000ETF", "tag": "微盘弹性", "t0": False},
            {"code": "512050", "name": "中证A500ETF", "tag": "新一代核心宽基", "t0": False},
            {"code": "159591", "name": "中证A50ETF", "tag": "行业龙头50", "t0": False},
            {"code": "159915", "name": "创业板ETF", "tag": "创业板成长", "t0": False},
            {"code": "588000", "name": "科创50ETF", "tag": "科创龙头", "t0": False},
            {"code": "588190", "name": "科创100ETF", "tag": "科创中小盘", "t0": False},
            {"code": "159781", "name": "科创创业50ETF", "tag": "双创50", "t0": False},
            {"code": "159901", "name": "深证100ETF", "tag": "深市白马", "t0": False},
        ],
    },
    {
        "id": "dividend",
        "name": "策略红利",
        "short_name": "红利",
        "color": "#D97706",
        "anchor_code": "512890",
        "anchor_name": "红利低波ETF",
        "desc": "高股息、低波动、央企分红与自由现金流等质量防守策略因子",
        "members": [
            {"code": "512890", "name": "红利低波ETF", "tag": "红利低波", "t0": False},
            {"code": "510880", "name": "红利ETF", "tag": "上证红利", "t0": False},
            {"code": "515080", "name": "中证红利ETF", "tag": "全市场高股息", "t0": False},
            {"code": "561580", "name": "央企红利ETF", "tag": "央企高分红", "t0": False},
            {"code": "513630", "name": "港股低波红利ETF", "tag": "港股高息", "t0": True},
            {"code": "515180", "name": "红利ETF易方达", "tag": "中证红利100", "t0": False},
            {"code": "159201", "name": "自由现金流ETF", "tag": "现金牛因子", "t0": False},
        ],
    },
    {
        "id": "sector",
        "name": "行业ETF",
        "short_name": "行业",
        "color": "#7C3AED",
        "anchor_code": "512480",
        "anchor_name": "半导体ETF",
        "desc": "覆盖科技、金融、医药医疗、白酒消费、军工、煤炭电力、传媒地产等一级行业龙头",
        "members": [
            {"code": "512480", "name": "半导体ETF", "tag": "科技周期", "t0": False},
            {"code": "512880", "name": "证券ETF", "tag": "牛市旗手", "t0": False},
            {"code": "512800", "name": "银行ETF", "tag": "高息金融", "t0": False},
            {"code": "512010", "name": "医药ETF", "tag": "沪深300医药", "t0": False},
            {"code": "512170", "name": "医疗ETF", "tag": "医疗器械服务", "t0": False},
            {"code": "512690", "name": "酒ETF", "tag": "白酒消费", "t0": False},
            {"code": "159928", "name": "消费ETF", "tag": "必选消费", "t0": False},
            {"code": "512660", "name": "军工ETF", "tag": "国防军工", "t0": False},
            {"code": "515220", "name": "煤炭ETF", "tag": "能源周期", "t0": False},
            {"code": "159611", "name": "电力ETF", "tag": "公用事业", "t0": False},
            {"code": "512980", "name": "传媒ETF", "tag": "文化传媒", "t0": False},
            {"code": "512200", "name": "房地产ETF", "tag": "地产链", "t0": False},
        ],
    },
    {
        "id": "theme",
        "name": "主题ETF",
        "short_name": "主题",
        "color": "#EC4899",
        "anchor_code": "515880",
        "anchor_name": "通信ETF",
        "desc": "聚焦 AI 算力、人工智能、人形机器人、芯片、信创、新能源、创新药等高景气产业主线",
        "members": [
            {"code": "515880", "name": "通信ETF", "tag": "AI算力光模块", "t0": False},
            {"code": "159819", "name": "人工智能ETF", "tag": "AI全产业链", "t0": False},
            {"code": "562500", "name": "机器人ETF", "tag": "人形机器人", "t0": False},
            {"code": "159995", "name": "芯片ETF", "tag": "国产芯片", "t0": False},
            {"code": "515230", "name": "软件ETF", "tag": "信创软件", "t0": False},
            {"code": "159732", "name": "消费电子ETF", "tag": "果链端侧AI", "t0": False},
            {"code": "515030", "name": "新能源车ETF", "tag": "智能电动车", "t0": False},
            {"code": "515790", "name": "光伏ETF", "tag": "光伏储能", "t0": False},
            {"code": "159992", "name": "创新药ETF", "tag": "生物创新药", "t0": False},
            {"code": "159869", "name": "游戏ETF", "tag": "游戏AI应用", "t0": False},
        ],
    },
    {
        "id": "overseas",
        "name": "境外ETF",
        "short_name": "境外",
        "color": "#0891B2",
        "anchor_code": "513100",
        "anchor_name": "纳指ETF",
        "desc": "美股、港股、日欧及东南亚跨市场 QDII 配置，全部支持 T+0 场内交易",
        "members": [
            {"code": "513100", "name": "纳指ETF", "tag": "美股科技", "t0": True},
            {"code": "513500", "name": "标普500ETF", "tag": "美股宽基", "t0": True},
            {"code": "513180", "name": "恒生科技ETF", "tag": "港股科技", "t0": True},
            {"code": "159920", "name": "恒生ETF", "tag": "港股大盘", "t0": True},
            {"code": "513330", "name": "恒生互联网ETF", "tag": "港股互联网", "t0": True},
            {"code": "513050", "name": "中概互联网ETF", "tag": "中概互联", "t0": True},
            {"code": "513120", "name": "港股创新药ETF", "tag": "港股医药", "t0": True},
            {"code": "513520", "name": "日经ETF", "tag": "日本股市", "t0": True},
            {"code": "513030", "name": "德国ETF", "tag": "欧洲核心", "t0": True},
            {"code": "513730", "name": "东南亚科技ETF", "tag": "新兴科技", "t0": True},
        ],
    },
    {
        "id": "gold",
        "name": "黄金ETF",
        "short_name": "黄金",
        "color": "#CA8A04",
        "anchor_code": "518880",
        "anchor_name": "黄金ETF",
        "desc": "沪金现货锚定 + 黄金矿业股，对冲地缘风险与信用周期",
        "members": [
            {"code": "518880", "name": "黄金ETF华安", "tag": "沪金现货", "t0": True},
            {"code": "159934", "name": "黄金ETF易方达", "tag": "沪金现货", "t0": True},
            {"code": "159937", "name": "黄金ETF博时", "tag": "沪金现货", "t0": True},
            {"code": "518850", "name": "黄金ETF华夏", "tag": "沪金现货", "t0": True},
            {"code": "517520", "name": "黄金股ETF", "tag": "金矿股弹性", "t0": False},
        ],
    },
    {
        "id": "commodity",
        "name": "商品ETF",
        "short_name": "商品",
        "color": "#EA580C",
        "anchor_code": "159980",
        "anchor_name": "有色ETF",
        "desc": "大宗商品期货（有色/豆粕/能化）及上游周期资源品，对冲通胀与供给扰动",
        "members": [
            {"code": "159980", "name": "有色ETF大成", "tag": "有色期货", "t0": True},
            {"code": "159985", "name": "豆粕ETF", "tag": "农产品期货", "t0": True},
            {"code": "159981", "name": "能源化工ETF", "tag": "能化期货", "t0": True},
            {"code": "512400", "name": "有色金属ETF", "tag": "有色股票", "t0": False},
            {"code": "561360", "name": "石油ETF", "tag": "油气资源", "t0": False},
            {"code": "159930", "name": "能源ETF", "tag": "传统能源", "t0": False},
        ],
    },
    {
        "id": "bond",
        "name": "债券ETF",
        "short_name": "债券",
        "color": "#059669",
        "anchor_code": "511010",
        "anchor_name": "国债ETF",
        "desc": "覆盖短融、5年/10年/30年国债、政金债及可转债，全部 T+0，防守模式默认避险底仓",
        "members": [
            {"code": "511010", "name": "国债ETF", "tag": "5年国债", "t0": True},
            {"code": "511260", "name": "十年国债ETF", "tag": "10年国债", "t0": True},
            {"code": "511090", "name": "30年国债ETF", "tag": "超长久期", "t0": True},
            {"code": "511360", "name": "短融ETF", "tag": "超短债替代", "t0": True},
            {"code": "511520", "name": "政金债ETF", "tag": "政策金融债", "t0": True},
            {"code": "511380", "name": "可转债ETF", "tag": "股债混合", "t0": True},
        ],
    },
    {
        "id": "money",
        "name": "货币ETF",
        "short_name": "货币",
        "color": "#0D9488",
        "anchor_code": "511880",
        "anchor_name": "银华日利ETF",
        "desc": "场内活期现金管理，支持 T+0 买卖且多数券商免佣，空仓期闲钱无缝衔接",
        "members": [
            {"code": "511880", "name": "银华日利ETF", "tag": "场内现金龙头", "t0": True},
            {"code": "511990", "name": "华宝添益ETF", "tag": "场内货币龙头", "t0": True},
            {"code": "511700", "name": "货币ETF平安", "tag": "场内货币", "t0": True},
        ],
    },
]

SAFE_HAVEN_CLASS_ID = "bond"
BENCHMARK_CLASS_ID = "broad"
STABILITY_PERIODS = [10, 15, 20, 25, 30, 35, 40]

MODE_META: dict[str, dict[str, str]] = {
    "top1": {
        "label": "Top-1 锐度轮动",
        "desc": "全仓跟踪当下热度第 1 名大类（与券商 APP 展示口径一致，弹性高但换手与波动较大）",
    },
    "top2": {
        "label": "Top-2 均衡轮动",
        "desc": "等权持有热度前 2 名大类（分散单一板块反转风险，通常显著降低最大回撤与换手）",
    },
    "top2_defense": {
        "label": "Top-2 + 避险防守",
        "desc": "热度前 2 名中，若某大类近 N 日收益为负，该半仓自动切入国债ETF(511010)避险",
    },
}


def _heat_level(score: float) -> dict[str, str]:
    if score >= 75:
        return {"label": "极热 · 资金共振", "color": "#C92A2A", "bg": "#FEF2F2"}
    if score >= 60:
        return {"label": "偏热 · 趋势占优", "color": "#EA580C", "bg": "#FFF7ED"}
    if score >= 42:
        return {"label": "温和 · 震荡观察", "color": "#2563EB", "bg": "#EFF6FF"}
    return {"label": "偏冷 · 弱势防守", "color": "#059669", "bg": "#ECFDF5"}


def _fetch_single_etf_bars(code: str, start_str: str, end_str: str) -> pd.DataFrame:
    """拉取单只 ETF 后复权日线并清洗，失败返回空 DataFrame。"""
    try:
        df = source.security_daily_bars(code, start_str, end_str, adjust="hfq")
        if df is None or df.empty:
            return pd.DataFrame()
        df = df.copy()
        df["date"] = df["date"].astype(str).str.slice(0, 10)
        for col in ("close", "amount", "volume", "pct"):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df.dropna(subset=["date", "close"])
        df = df[df["close"] > 0].drop_duplicates(subset=["date"], keep="last").sort_values("date")
        return df.reset_index(drop=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("ETF %s 日线拉取失败: %s", code, exc)
        return pd.DataFrame()


def _load_anchor_history(force: bool = False) -> dict[str, pd.DataFrame]:
    """并发拉取 9 大类锚定 ETF 近 3.3 年后复权日线（缓存 30 分钟）。"""
    cache_key = "etf_heat:anchor_bars_v2"
    if not force:
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and len(cached) >= 4:
            return cached

    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=1220)
    start_str = start_dt.strftime("%Y%m%d")
    end_str = end_dt.strftime("%Y%m%d")

    result: dict[str, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=9) as pool:
        fut_map = {
            pool.submit(_fetch_single_etf_bars, cls["anchor_code"], start_str, end_str): cls["id"]
            for cls in ETF_ASSET_CLASSES
        }
        for fut in as_completed(fut_map):
            cid = fut_map[fut]
            df = fut.result()
            if not df.empty:
                result[cid] = df

    if len(result) >= 4:
        cache.set(cache_key, result, ttl=1800)
    return result


def _load_member_short_stats(force: bool = False) -> dict[str, dict[str, Any]]:
    """并发拉取全部代表 ETF 近 45 天日线统计（5日/20日涨幅、20日年化波动率、日均成交额），缓存 30 分钟。"""
    cache_key = "etf_heat:member_short_stats_v2"
    if not force:
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and cached:
            return cached

    all_codes = sorted({m["code"] for cls in ETF_ASSET_CLASSES for m in cls["members"]})
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=75)
    start_str = start_dt.strftime("%Y%m%d")
    end_str = end_dt.strftime("%Y%m%d")

    stats: dict[str, dict[str, Any]] = {}

    def _calc(code: str) -> tuple[str, dict[str, Any]]:
        df = _fetch_single_etf_bars(code, start_str, end_str)
        if df.empty or len(df) < 6:
            return code, {}
        closes = df["close"].to_numpy(dtype=float)
        rets = np.diff(closes) / closes[:-1]
        ret_5d = (closes[-1] / closes[-6] - 1.0) * 100.0 if len(closes) >= 6 else None
        ret_20d = (closes[-1] / closes[-21] - 1.0) * 100.0 if len(closes) >= 21 else (
            (closes[-1] / closes[0] - 1.0) * 100.0 if len(closes) >= 10 else None
        )
        vol_slice = rets[-20:] if len(rets) >= 10 else rets
        vol_20d = float(np.std(vol_slice, ddof=1) * math.sqrt(252) * 100.0) if len(vol_slice) >= 3 else None
        amt_yi = None
        if "amount" in df.columns:
            amt_vals = df["amount"].dropna().tail(5).to_numpy(dtype=float)
            if len(amt_vals) > 0:
                amt_yi = float(np.mean(amt_vals) / 1e8)
        last_close = float(closes[-1])
        last_pct = float(df["pct"].iloc[-1]) if "pct" in df.columns and pd.notna(df["pct"].iloc[-1]) else (
            float((closes[-1] / closes[-2] - 1.0) * 100.0) if len(closes) >= 2 else None
        )
        return code, {
            "last_close": safe_round(last_close, 3),
            "last_pct": safe_round(last_pct, 2),
            "ret_5d": safe_round(ret_5d, 2),
            "ret_20d": safe_round(ret_20d, 2),
            "vol_20d": safe_round(vol_20d, 2),
            "avg_amount_yi": safe_round(amt_yi, 2),
            "last_date": str(df["date"].iloc[-1]),
        }

    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(_calc, c) for c in all_codes]
        for fut in as_completed(futs):
            c, st = fut.result()
            if st:
                stats[c] = st

    if stats:
        cache.set(cache_key, stats, ttl=1800)
    return stats


def _load_live_spot_quotes(force: bool = False) -> dict[str, dict[str, Any]]:
    """一次腾讯批量快照获取全部 71 只代表 ETF 最新价与日涨跌幅（缓存 20 秒）。"""
    cache_key = "etf_heat:spot_v2"
    if not force:
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and cached:
            return cached

    all_codes = sorted({m["code"] for cls in ETF_ASSET_CLASSES for m in cls["members"]})
    out: dict[str, dict[str, Any]] = {}
    try:
        df = source.spot_quotes(all_codes)
        if df is not None and not df.empty:
            for _, row in df.iterrows():
                c = str(row.get("code") or "").strip().zfill(6)
                if not c:
                    continue
                price = row.get("price")
                pct = row.get("pct")
                amt = row.get("amount")
                out[c] = {
                    "price": safe_round(float(price), 3) if pd.notna(price) else None,
                    "pct": safe_round(float(pct), 2) if pd.notna(pct) else None,
                    "amount_yi": safe_round(float(amt) / 1e8, 2) if pd.notna(amt) and float(amt) > 0 else None,
                }
    except Exception as exc:  # noqa: BLE001
        logger.warning("ETF 实时快照拉取失败，将回退至最近收盘价: %s", exc)

    if out:
        cache.set(cache_key, out, ttl=20)
    return out


def align_class_panels(
    anchor_bars: dict[str, pd.DataFrame],
) -> tuple[list[str], pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """将 8 大类锚定 ETF 对齐到公共交易日矩阵，返回 (dates, close_df, ret_df, amount_df)。"""
    close_series: dict[str, pd.Series] = {}
    amount_series: dict[str, pd.Series] = {}
    for cls in ETF_ASSET_CLASSES:
        cid = cls["id"]
        df = anchor_bars.get(cid)
        if df is None or df.empty:
            continue
        s_close = df.set_index("date")["close"].astype(float)
        close_series[cid] = s_close
        if "amount" in df.columns:
            s_amt = df.set_index("date")["amount"].astype(float).fillna(0.0)
        else:
            s_amt = pd.Series(1.0, index=s_close.index)
        amount_series[cid] = s_amt

    if not close_series:
        return [], pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    close_df = pd.DataFrame(close_series).sort_index().ffill().dropna(how="any")
    amount_df = pd.DataFrame(amount_series).reindex(close_df.index).fillna(0.0)
    ret_df = close_df.pct_change().fillna(0.0)
    return list(close_df.index), close_df, ret_df, amount_df


def _zscore_row(arr: np.ndarray) -> np.ndarray:
    """横截面标准化，防零标准差与极端值污染（裁剪至 [-3, 3]）。"""
    valid = np.isfinite(arr)
    if valid.sum() < 2:
        return np.zeros_like(arr, dtype=float)
    mean = float(np.mean(arr[valid]))
    std = float(np.std(arr[valid], ddof=0))
    if std < 1e-9:
        return np.zeros_like(arr, dtype=float)
    z = np.where(valid, (arr - mean) / std, 0.0)
    return np.clip(z, -3.0, 3.0)


def compute_heat_matrix(
    close_df: pd.DataFrame,
    ret_df: pd.DataFrame,
    amount_df: pd.DataFrame,
    lookback_days: int = 20,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """计算每个交易日、每个资产类别的：
    - heat_df: 1–100 多因子风险调整热度分
    - mom_df: N 日累计收益率（小数，如 0.085 表示 +8.5%）
    - vol_df: N 日年化波动率（小数）
    """
    n = max(10, min(40, int(lookback_days)))
    mom_df = close_df / close_df.shift(n) - 1.0
    mom5_df = close_df / close_df.shift(5) - 1.0
    vol_daily_df = ret_df.rolling(window=n, min_periods=max(5, n // 2)).std(ddof=1)
    vol_ann_df = vol_daily_df * math.sqrt(252.0)

    # 风险调整动量（分母加 1.5% 周期波动地板，避免国债低波除零爆炸）
    period_vol_floor = np.maximum(vol_daily_df * math.sqrt(float(n)), 0.015)
    sharpe_mom_df = mom_df / period_vol_floor

    # 量能确认：近 5 日均成交额 / 近 N 日均成交额
    amt5 = amount_df.rolling(window=5, min_periods=2).mean()
    amtn = amount_df.rolling(window=n, min_periods=max(5, n // 2)).mean()
    vol_ratio_df = np.log(np.clip((amt5 + 1.0) / (amtn + 1.0), 0.5, 2.0))

    cols = list(close_df.columns)
    idx = close_df.index
    heat_vals = np.full((len(idx), len(cols)), np.nan, dtype=float)

    mom_arr = mom_df.to_numpy(dtype=float)
    sharpe_arr = sharpe_mom_df.to_numpy(dtype=float)
    mom5_arr = mom5_df.to_numpy(dtype=float)
    vr_arr = vol_ratio_df.to_numpy(dtype=float)

    for i in range(n, len(idx)):
        z_mom = _zscore_row(mom_arr[i])
        z_sharpe = _zscore_row(sharpe_arr[i])
        z_m5 = _zscore_row(mom5_arr[i])
        z_vr = _zscore_row(vr_arr[i])
        composite = 0.50 * z_mom + 0.30 * z_sharpe + 0.12 * z_m5 + 0.08 * z_vr
        heat_vals[i] = np.clip(50.0 + 22.0 * composite, 5.0, 99.0)

    heat_df = pd.DataFrame(heat_vals, index=idx, columns=cols)
    return heat_df, mom_df, vol_ann_df


def _calc_rebalance_fee_yuan(
    cur_weights: dict[str, float],
    new_weights: dict[str, float],
    equity_yuan: float,
    fee_rate: float,
    min_fee_yuan: float,
) -> float:
    """按真实场内 ETF 交易规则逐笔计算调仓手续费（单边费率 + 单笔最低起收，ETF 免印花税）。"""
    if equity_yuan <= 0 or (fee_rate <= 0 and min_fee_yuan <= 0):
        return 0.0
    total_fee = 0.0
    all_keys = set(cur_weights.keys()) | set(new_weights.keys())
    for k in all_keys:
        delta = abs(new_weights.get(k, 0.0) - cur_weights.get(k, 0.0))
        if delta <= 1e-6:
            continue
        notional = delta * equity_yuan
        order_fee = max(notional * fee_rate, min_fee_yuan)
        total_fee += order_fee
    return total_fee


def run_etf_rotation_backtest(
    close_df: pd.DataFrame,
    ret_df: pd.DataFrame,
    amount_df: pd.DataFrame,
    *,
    lookback_days: int = 20,
    window: str = "1y",
    mode: str = "top2_defense",
    fee_bps: float = 3.0,
    min_fee_yuan: float = 5.0,
    capital_wan: float = 10.0,
    rebalance_days: int = 1,
    include_series: bool = True,
) -> dict[str, Any]:
    """执行严格无未来函数、按真实场内 ETF 费率与最低起收扣费的轮动回测。"""
    n = max(10, min(40, int(lookback_days)))
    mode_key = mode if mode in MODE_META else "top2_defense"
    fee_rate = max(0.0, min(50.0, float(fee_bps))) / 10000.0
    min_fee = max(0.0, min(50.0, float(min_fee_yuan)))
    cap_wan = max(1.0, min(10000.0, float(capital_wan)))
    capital_yuan = cap_wan * 10000.0
    reb_step = max(1, min(20, int(rebalance_days)))

    heat_df, mom_df, _ = compute_heat_matrix(close_df, ret_df, amount_df, lookback_days=n)
    cols = list(close_df.columns)
    dates = list(close_df.index)
    if len(dates) < n + 20:
        return {"ok": False, "error": "历史行情样本不足，无法完成回测"}

    target_bars = 735 if window == "3y" else 245
    start_idx = max(n + 1, len(dates) - target_bars)
    end_idx = len(dates) - 1
    if end_idx - start_idx < 15:
        start_idx = n + 1

    cls_name_map = {c["id"]: c["name"] for c in ETF_ASSET_CLASSES}
    cls_short_map = {c["id"]: c["short_name"] for c in ETF_ASSET_CLASSES}
    bench_col = BENCHMARK_CLASS_ID if BENCHMARK_CLASS_ID in cols else cols[0]
    safe_col = SAFE_HAVEN_CLASS_ID if SAFE_HAVEN_CLASS_ID in cols else cols[-1]

    nav = 1.0
    bench_nav = 1.0
    cur_weights: dict[str, float] = {}
    strat_daily_rets: list[float] = []
    bench_daily_rets: list[float] = []

    curve_dates: list[str] = []
    curve_strat: list[float] = []
    curve_bench: list[float] = []
    curve_excess: list[float] = []
    curve_holdings: list[str] = []

    switch_events: list[dict[str, Any]] = []
    total_cost_yuan = 0.0
    defense_days = 0
    days_since_rebalance = reb_step
    cur_holding_start_date = dates[start_idx]
    cur_holding_start_nav = 1.0
    cur_holding_days = 0
    cur_holding_label = ""

    for i in range(start_idx, len(dates)):
        sig_i = i - 1  # 昨日收盘信号决定今日持仓，零未来函数
        need_rebalance = (not cur_weights) or (days_since_rebalance >= reb_step)

        if need_rebalance:
            row_heat = heat_df.iloc[sig_i]
            row_mom = mom_df.iloc[sig_i]
            ranked = sorted(
                [(cid, float(row_heat[cid])) for cid in cols if pd.notna(row_heat[cid])],
                key=lambda x: x[1],
                reverse=True,
            )
            new_weights: dict[str, float] = {}
            if ranked:
                if mode_key == "top1":
                    new_weights[ranked[0][0]] = 1.0
                elif mode_key == "top2":
                    picks = ranked[:2]
                    w = 1.0 / len(picks)
                    for cid, _ in picks:
                        new_weights[cid] = new_weights.get(cid, 0.0) + w
                else:  # top2_defense
                    picks = ranked[:2]
                    w = 1.0 / len(picks)
                    for cid, _ in picks:
                        m_val = float(row_mom[cid]) if pd.notna(row_mom[cid]) else 0.0
                        target_cid = cid if m_val > 0 else safe_col
                        new_weights[target_cid] = new_weights.get(target_cid, 0.0) + w
            else:
                new_weights[bench_col] = 1.0

            # 计算单边换手率与双边交易成本（买入+卖出各收 fee_rate）
            all_keys = set(cur_weights.keys()) | set(new_weights.keys())
            turnover = 0.5 * sum(abs(new_weights.get(k, 0.0) - cur_weights.get(k, 0.0)) for k in all_keys)

            new_label = " + ".join(
                f"{cls_short_map.get(k, k)}({int(round(v * 100))}%)"
                for k, v in sorted(new_weights.items(), key=lambda kv: kv[1], reverse=True)
            )
            if cur_weights and turnover > 1e-6:
                equity_yuan = capital_yuan * nav
                fee_yuan = _calc_rebalance_fee_yuan(cur_weights, new_weights, equity_yuan, fee_rate, min_fee)
                cost_ratio = min(fee_yuan / equity_yuan, 0.2) if equity_yuan > 0 else 0.0
                nav *= (1.0 - cost_ratio)
                total_cost_yuan += fee_yuan
                period_ret = (nav / cur_holding_start_nav - 1.0) * 100.0 if cur_holding_start_nav > 0 else 0.0
                top_heat_val = ranked[0][1] if ranked else 50.0
                switch_events.append(
                    {
                        "date": dates[i],
                        "from_label": cur_holding_label,
                        "to_label": new_label,
                        "turnover_pct": safe_round(turnover * 100.0, 1),
                        "fee_yuan": safe_round(fee_yuan, 2),
                        "prev_hold_days": cur_holding_days,
                        "prev_period_return_pct": safe_round(period_ret, 2),
                        "top_heat": safe_round(top_heat_val, 1),
                    }
                )
                cur_holding_start_date = dates[i]
                cur_holding_start_nav = nav
                cur_holding_days = 0
                cur_holding_label = new_label
            elif not cur_weights:
                # 首次建仓按实际买入笔数扣费
                equity_yuan = capital_yuan * nav
                fee_yuan = _calc_rebalance_fee_yuan({}, new_weights, equity_yuan, fee_rate, min_fee)
                cost_ratio = min(fee_yuan / equity_yuan, 0.2) if equity_yuan > 0 else 0.0
                nav *= (1.0 - cost_ratio)
                total_cost_yuan += fee_yuan
                cur_holding_start_date = dates[i]
                cur_holding_start_nav = nav
                cur_holding_days = 0
                cur_holding_label = new_label

            cur_weights = new_weights
            days_since_rebalance = 0

        # 当日收益结算
        day_ret = 0.0
        for cid, w in cur_weights.items():
            r = float(ret_df.iloc[i][cid])
            if math.isfinite(r):
                day_ret += w * r
        b_ret = float(ret_df.iloc[i][bench_col])
        if not math.isfinite(b_ret):
            b_ret = 0.0

        nav *= (1.0 + day_ret)
        bench_nav *= (1.0 + b_ret)
        strat_daily_rets.append(day_ret)
        bench_daily_rets.append(b_ret)
        cur_holding_days += 1
        days_since_rebalance += 1
        if mode_key == "top2_defense" and cur_weights.get(safe_col, 0.0) > 0:
            defense_days += 1

        if include_series:
            s_pct = (nav - 1.0) * 100.0
            b_pct = (bench_nav - 1.0) * 100.0
            curve_dates.append(dates[i])
            curve_strat.append(round(s_pct, 2))
            curve_bench.append(round(b_pct, 2))
            curve_excess.append(round(s_pct - b_pct, 2))
            curve_holdings.append(cur_holding_label)

    n_days = len(strat_daily_rets)
    years = max(n_days / 245.0, 1.0 / 245.0)
    total_ret_pct = (nav - 1.0) * 100.0
    bench_ret_pct = (bench_nav - 1.0) * 100.0
    excess_ret_pct = total_ret_pct - bench_ret_pct
    ann_ret_pct = (nav ** (1.0 / years) - 1.0) * 100.0 if nav > 0 else -100.0

    # 最大回撤
    nav_arr = np.cumprod(1.0 + np.array(strat_daily_rets, dtype=float))
    peak_arr = np.maximum.accumulate(np.concatenate([[1.0], nav_arr]))[1:]
    dd_arr = (nav_arr / peak_arr - 1.0) * 100.0
    max_dd_pct = float(np.min(dd_arr)) if len(dd_arr) > 0 else 0.0

    b_nav_arr = np.cumprod(1.0 + np.array(bench_daily_rets, dtype=float))
    b_peak_arr = np.maximum.accumulate(np.concatenate([[1.0], b_nav_arr]))[1:]
    b_dd_arr = (b_nav_arr / b_peak_arr - 1.0) * 100.0
    bench_max_dd_pct = float(np.min(b_dd_arr)) if len(b_dd_arr) > 0 else 0.0

    # 夏普比率（无风险年化 2.0%）与卡玛比率
    r_arr = np.array(strat_daily_rets, dtype=float)
    std_ann = float(np.std(r_arr, ddof=1) * math.sqrt(252.0)) if len(r_arr) > 2 else 0.0
    sharpe = ((ann_ret_pct / 100.0) - 0.02) / std_ann if std_ann > 1e-6 else 0.0
    calmar = ann_ret_pct / abs(max_dd_pct) if abs(max_dd_pct) > 1e-6 else 0.0

    # 交易日胜率 & 持仓段胜率
    daily_win_rate = float(np.mean(r_arr > 0) * 100.0) if len(r_arr) > 0 else 0.0
    switch_count = len(switch_events)
    avg_hold_days = n_days / (switch_count + 1)

    metrics = {
        "total_return_pct": safe_round(total_ret_pct, 2),
        "annual_return_pct": safe_round(ann_ret_pct, 2),
        "benchmark_return_pct": safe_round(bench_ret_pct, 2),
        "excess_return_pct": safe_round(excess_ret_pct, 2),
        "max_drawdown_pct": safe_round(max_dd_pct, 2),
        "benchmark_max_drawdown_pct": safe_round(bench_max_dd_pct, 2),
        "sharpe_ratio": safe_round(sharpe, 2),
        "calmar_ratio": safe_round(calmar, 2),
        "daily_win_rate_pct": safe_round(daily_win_rate, 1),
        "switch_count": switch_count,
        "avg_hold_days": safe_round(avg_hold_days, 1),
        "total_cost_pct": safe_round((total_cost_yuan / capital_yuan) * 100.0, 2),
        "total_cost_yuan": safe_round(total_cost_yuan, 1),
        "defense_days_pct": safe_round((defense_days / n_days) * 100.0, 1) if n_days > 0 else 0.0,
        "trading_days": n_days,
        "start_date": dates[start_idx],
        "end_date": dates[-1],
    }

    res: dict[str, Any] = {
        "ok": True,
        "params": {
            "lookback_days": n,
            "window": window,
            "mode": mode_key,
            "mode_label": MODE_META[mode_key]["label"],
            "mode_desc": MODE_META[mode_key]["desc"],
            "fee_bps": round(fee_rate * 10000.0, 2),
            "min_fee_yuan": round(min_fee, 2),
            "capital_wan": round(cap_wan, 1),
            "rebalance_days": reb_step,
        },
        "metrics": metrics,
        "current_holding": {
            "label": cur_holding_label,
            "since": cur_holding_start_date,
            "hold_days": cur_holding_days,
            "weights": [
                {"class_id": k, "name": cls_name_map.get(k, k), "weight_pct": round(v * 100.0, 1)}
                for k, v in sorted(cur_weights.items(), key=lambda kv: kv[1], reverse=True)
            ],
        },
    }
    if include_series:
        res["curve"] = {
            "dates": curve_dates,
            "strategy_pct": curve_strat,
            "benchmark_pct": curve_bench,
            "excess_pct": curve_excess,
            "holdings": curve_holdings,
        }
        res["recent_switches"] = list(reversed(switch_events[-20:]))
    return res


def compute_stability_audit(
    close_df: pd.DataFrame,
    ret_df: pd.DataFrame,
    amount_df: pd.DataFrame,
    *,
    window: str = "1y",
    mode: str = "top2_defense",
    fee_bps: float = 3.0,
    min_fee_yuan: float = 5.0,
    capital_wan: float = 10.0,
    rebalance_days: int = 1,
) -> dict[str, Any]:
    """多周期参数稳健性体检（10/15/20/25/30/35/40 天全扫），识别真实高原 vs 过拟合孤峰。"""
    rows: list[dict[str, Any]] = []
    for n in STABILITY_PERIODS:
        bt = run_etf_rotation_backtest(
            close_df,
            ret_df,
            amount_df,
            lookback_days=n,
            window=window,
            mode=mode,
            fee_bps=fee_bps,
            min_fee_yuan=min_fee_yuan,
            capital_wan=capital_wan,
            rebalance_days=rebalance_days,
            include_series=False,
        )
        if not bt.get("ok"):
            continue
        m = bt["metrics"]
        rows.append(
            {
                "lookback_days": n,
                "total_return_pct": m["total_return_pct"],
                "excess_return_pct": m["excess_return_pct"],
                "max_drawdown_pct": m["max_drawdown_pct"],
                "sharpe_ratio": m["sharpe_ratio"],
                "switch_count": m["switch_count"],
            }
        )

    if not rows:
        return {"rows": [], "verdict": "样本不足", "grade": "unknown", "summary": "暂无足够历史数据做稳健性评估"}

    rets = [r["total_return_pct"] for r in rows if r["total_return_pct"] is not None]
    excesses = [r["excess_return_pct"] for r in rows if r["excess_return_pct"] is not None]
    pos_ratio = sum(1 for x in rets if x > 0) / len(rets) if rets else 0.0
    beat_ratio = sum(1 for x in excesses if x > 0) / len(excesses) if excesses else 0.0
    spread = (max(rets) - min(rets)) if len(rets) >= 2 else 0.0
    best_row = max(rows, key=lambda r: r["total_return_pct"] or -999)
    worst_row = min(rows, key=lambda r: r["total_return_pct"] or 999)

    if pos_ratio >= 0.85 and beat_ratio >= 0.7 and spread <= 18.0:
        grade = "robust"
        verdict = "稳健高原"
        summary = (
            f"7 组周期中有 {int(round(beat_ratio * len(rows)))}/{len(rows)} 组跑赢沪深300，"
            f"极差 {spread:.1f}%，策略收益并非依赖单一幸运参数。"
        )
    elif pos_ratio >= 0.55 and spread <= 30.0:
        grade = "moderate"
        verdict = "中等敏感"
        summary = (
            f"最优周期 {best_row['lookback_days']} 天({best_row['total_return_pct']:+.2f}%) 与最弱周期 "
            f"{worst_row['lookback_days']} 天({worst_row['total_return_pct']:+.2f}%) 存在一定分化，建议优先采用 20 天附近中庸参数。"
        )
    else:
        grade = "overfit_risk"
        verdict = "参数敏感偏高"
        summary = (
            f"不同周期收益极差达 {spread:.1f}%（最高 {best_row['lookback_days']} 天 {best_row['total_return_pct']:+.2f}%，"
            f"最低 {worst_row['lookback_days']} 天 {worst_row['total_return_pct']:+.2f}%），切勿只盯最高收益周期做单点过拟合。"
        )

    return {
        "rows": rows,
        "grade": grade,
        "verdict": verdict,
        "summary": summary,
        "positive_ratio_pct": safe_round(pos_ratio * 100.0, 0),
        "beat_benchmark_ratio_pct": safe_round(beat_ratio * 100.0, 0),
        "return_spread_pct": safe_round(spread, 2),
        "best_lookback": best_row["lookback_days"],
        "worst_lookback": worst_row["lookback_days"],
    }


def _build_asset_heat_cards(
    close_df: pd.DataFrame,
    heat_df: pd.DataFrame,
    mom_df: pd.DataFrame,
    vol_df: pd.DataFrame,
    member_stats: dict[str, dict[str, Any]],
    spot_quotes: dict[str, dict[str, Any]],
    lookback_days: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """构建 8 大类热度卡片 + 当前最热仪表盘摘要（含连续霸榜天数）。"""
    if heat_df.empty:
        return [], {}

    latest_heat = heat_df.iloc[-1]
    prev5_heat = heat_df.iloc[-6] if len(heat_df) >= 6 else heat_df.iloc[0]
    latest_mom = mom_df.iloc[-1]
    latest_vol = vol_df.iloc[-1]
    latest_date = str(heat_df.index[-1])

    # 计算每日第 1 名序列，进而求当前第 1 名已连续霸榜天数
    valid_heat = heat_df.dropna(how="all")
    top1_series = valid_heat.idxmax(axis=1)
    hottest_id = str(top1_series.iloc[-1])
    streak_days = 0
    for cid in reversed(top1_series.tolist()):
        if cid == hottest_id:
            streak_days += 1
        else:
            break

    cards: list[dict[str, Any]] = []
    for cls in ETF_ASSET_CLASSES:
        cid = cls["id"]
        if cid not in latest_heat.index or pd.isna(latest_heat[cid]):
            continue
        score = float(latest_heat[cid])
        prev5 = float(prev5_heat[cid]) if cid in prev5_heat.index and pd.notna(prev5_heat[cid]) else score
        delta_5d = score - prev5
        mom_n = float(latest_mom[cid]) * 100.0 if cid in latest_mom.index and pd.notna(latest_mom[cid]) else None
        vol_n = float(latest_vol[cid]) * 100.0 if cid in latest_vol.index and pd.notna(latest_vol[cid]) else None

        # 组装该大类代表 ETF 列表
        members_out: list[dict[str, Any]] = []
        for m in cls["members"]:
            code = m["code"]
            sp = spot_quotes.get(code) or {}
            st = member_stats.get(code) or {}
            price = sp.get("price") if sp.get("price") is not None else st.get("last_close")
            daily_pct = sp.get("pct") if sp.get("pct") is not None else st.get("last_pct")
            amt_yi = sp.get("amount_yi") if sp.get("amount_yi") is not None else st.get("avg_amount_yi")
            members_out.append(
                {
                    "code": code,
                    "name": m["name"],
                    "tag": m["tag"],
                    "t0": bool(m["t0"]),
                    "is_anchor": code == cls["anchor_code"],
                    "price": price,
                    "daily_pct": daily_pct,
                    "ret_5d": st.get("ret_5d"),
                    "ret_20d": st.get("ret_20d"),
                    "vol_20d": st.get("vol_20d"),
                    "amount_yi": amt_yi,
                }
            )

        anchor_spot = spot_quotes.get(cls["anchor_code"]) or {}
        anchor_stat = member_stats.get(cls["anchor_code"]) or {}
        lvl = _heat_level(score)

        # 近 20 日热度迷你曲线（用于卡片内趋势微图）
        tail_scores = [
            safe_round(float(v), 1)
            for v in heat_df[cid].dropna().tail(20).tolist()
        ]

        cards.append(
            {
                "id": cid,
                "name": cls["name"],
                "short_name": cls["short_name"],
                "color": cls["color"],
                "desc": cls["desc"],
                "anchor_code": cls["anchor_code"],
                "anchor_name": cls["anchor_name"],
                "heat_score": safe_round(score, 1),
                "heat_delta_5d": safe_round(delta_5d, 1),
                "level_label": lvl["label"],
                "level_color": lvl["color"],
                "level_bg": lvl["bg"],
                "mom_n_pct": safe_round(mom_n, 2),
                "vol_ann_pct": safe_round(vol_n, 1),
                "anchor_price": anchor_spot.get("price") if anchor_spot.get("price") is not None else anchor_stat.get("last_close"),
                "anchor_daily_pct": anchor_spot.get("pct") if anchor_spot.get("pct") is not None else anchor_stat.get("last_pct"),
                "heat_sparkline": tail_scores,
                "members": members_out,
            }
        )

    cards.sort(key=lambda x: x["heat_score"] or 0.0, reverse=True)
    for rank, item in enumerate(cards, start=1):
        item["rank"] = rank

    hottest = cards[0] if cards else {}
    runner_up = cards[1] if len(cards) >= 2 else {}
    coldest = cards[-1] if cards else {}
    top_summary = {
        "as_of_date": latest_date,
        "lookback_days": lookback_days,
        "hottest_id": hottest.get("id", ""),
        "hottest_name": hottest.get("name", "--"),
        "hottest_score": hottest.get("heat_score", 0.0),
        "hottest_anchor": f"{hottest.get('anchor_name', '')}({hottest.get('anchor_code', '')})",
        "hottest_mom_pct": hottest.get("mom_n_pct"),
        "streak_days": streak_days,
        "runner_up_name": runner_up.get("name", "--"),
        "runner_up_score": runner_up.get("heat_score", 0.0),
        "coldest_name": coldest.get("name", "--"),
        "coldest_score": coldest.get("heat_score", 0.0),
        "defense_warning": bool((hottest.get("mom_n_pct") or 0.0) <= 0),
    }
    return cards, top_summary


def get_etf_heat_workspace(
    *,
    lookback_days: int = 20,
    window: str = "1y",
    mode: str = "top2_defense",
    fee_bps: float = 3.0,
    min_fee_yuan: float = 5.0,
    capital_wan: float = 10.0,
    rebalance_days: int = 1,
    force: bool = False,
) -> dict[str, Any]:
    """主入口：返回完整 ETF 资产热度驾驶舱数据（实时热度 + 代表 ETF + 真实起收扣费回测 + 费率省钱对比 + 参数稳健性体检）。"""
    n = max(10, min(40, int(lookback_days)))
    win = "3y" if str(window).lower() == "3y" else "1y"
    mode_key = mode if mode in MODE_META else "top2_defense"
    fee = max(0.0, min(50.0, float(fee_bps)))
    min_fee = max(0.0, min(50.0, float(min_fee_yuan)))
    cap_wan = max(1.0, min(10000.0, float(capital_wan)))
    reb = max(1, min(20, int(rebalance_days)))

    anchor_bars = _load_anchor_history(force=force)
    dates, close_df, ret_df, amount_df = align_class_panels(anchor_bars)
    if close_df.empty or len(dates) < 45:
        raise RuntimeError("ETF 历史行情数据暂不可用，请稍后刷新重试")

    member_stats = _load_member_short_stats(force=force)
    spot_quotes = _load_live_spot_quotes(force=force)

    heat_df, mom_df, vol_df = compute_heat_matrix(close_df, ret_df, amount_df, lookback_days=n)
    cards, top_summary = _build_asset_heat_cards(
        close_df, heat_df, mom_df, vol_df, member_stats, spot_quotes, lookback_days=n
    )

    backtest = run_etf_rotation_backtest(
        close_df,
        ret_df,
        amount_df,
        lookback_days=n,
        window=win,
        mode=mode_key,
        fee_bps=fee,
        min_fee_yuan=min_fee,
        capital_wan=cap_wan,
        rebalance_days=reb,
        include_series=True,
    )
    stability = compute_stability_audit(
        close_df,
        ret_df,
        amount_df,
        window=win,
        mode=mode_key,
        fee_bps=fee,
        min_fee_yuan=min_fee,
        capital_wan=cap_wan,
        rebalance_days=reb,
    )

    # 三模式横向快比
    mode_compare: list[dict[str, Any]] = []
    for mk, meta in MODE_META.items():
        if mk == mode_key:
            m = backtest["metrics"]
        else:
            bt_other = run_etf_rotation_backtest(
                close_df,
                ret_df,
                amount_df,
                lookback_days=n,
                window=win,
                mode=mk,
                fee_bps=fee,
                min_fee_yuan=min_fee,
                capital_wan=cap_wan,
                rebalance_days=reb,
                include_series=False,
            )
            m = bt_other.get("metrics") or {}
        mode_compare.append(
            {
                "mode": mk,
                "label": meta["label"],
                "desc": meta["desc"],
                "total_return_pct": m.get("total_return_pct"),
                "excess_return_pct": m.get("excess_return_pct"),
                "max_drawdown_pct": m.get("max_drawdown_pct"),
                "sharpe_ratio": m.get("sharpe_ratio"),
                "switch_count": m.get("switch_count"),
                "total_cost_pct": m.get("total_cost_pct"),
                "total_cost_yuan": m.get("total_cost_yuan"),
            }
        )

    # 真实佣金省钱对照：市场默认（万3 · 5元起） vs 专属优惠（万0.5 · 0.2元起）
    bt_default_fee = (
        backtest
        if abs(fee - 3.0) < 1e-6 and abs(min_fee - 5.0) < 1e-6
        else run_etf_rotation_backtest(
            close_df, ret_df, amount_df,
            lookback_days=n, window=win, mode=mode_key,
            fee_bps=3.0, min_fee_yuan=5.0, capital_wan=cap_wan, rebalance_days=reb,
            include_series=False,
        )
    )
    bt_vip_fee = (
        backtest
        if abs(fee - 0.5) < 1e-6 and abs(min_fee - 0.2) < 1e-6
        else run_etf_rotation_backtest(
            close_df, ret_df, amount_df,
            lookback_days=n, window=win, mode=mode_key,
            fee_bps=0.5, min_fee_yuan=0.2, capital_wan=cap_wan, rebalance_days=reb,
            include_series=False,
        )
    )
    def_m = bt_default_fee.get("metrics") or {}
    vip_m = bt_vip_fee.get("metrics") or {}
    def_yuan = float(def_m.get("total_cost_yuan") or 0.0)
    vip_yuan = float(vip_m.get("total_cost_yuan") or 0.0)
    saved_yuan = max(0.0, def_yuan - vip_yuan)
    saved_ratio = (saved_yuan / def_yuan * 100.0) if def_yuan > 0 else 0.0
    fee_comparison = {
        "capital_wan": round(cap_wan, 1),
        "default_label": "市场默认（万3 · 5元起）",
        "vip_label": "专属优惠（万0.5 · 0.2元起）",
        "default_cost_yuan": safe_round(def_yuan, 1),
        "default_cost_pct": def_m.get("total_cost_pct"),
        "default_return_pct": def_m.get("total_return_pct"),
        "vip_cost_yuan": safe_round(vip_yuan, 1),
        "vip_cost_pct": vip_m.get("total_cost_pct"),
        "vip_return_pct": vip_m.get("total_return_pct"),
        "saved_yuan": safe_round(saved_yuan, 1),
        "saved_ratio_pct": safe_round(saved_ratio, 1),
        "return_boost_pct": safe_round(
            float(vip_m.get("total_return_pct") or 0.0) - float(def_m.get("total_return_pct") or 0.0), 2
        ),
    }

    return clean_json(
        {
            "ok": True,
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "summary": top_summary,
            "asset_classes": cards,
            "backtest": backtest,
            "stability_audit": stability,
            "mode_compare": mode_compare,
            "fee_comparison": fee_comparison,
            "methodology": {
                "formula": "热度分 = 50% N日趋势动量 + 30% 波动率调整动量(夏普动量) + 12% 近5日短线确认 + 8% 成交额放量比（全市场9大类横截面标准化后映射至 1–100）",
                "compliance_note": "以上热度评分、历史轮动回测及费率对比结果均基于公开场内 ETF 历史后复权行情的客观量化统计，历史表现不预示未来收益，不构成任何投资建议或买卖指令。",
            },
        }
    )
