"""多源财经资讯与宏观经济指标适配器：
并发采集并标准化以下一手与主流财经源：
1. 财联社电报（stock_info_global_cls）
2. 东方财富 7×24 快讯（stock_info_global_em）
3. 同花顺全球财经快讯（stock_info_global_ths）
4. 央视新闻联播要闻（news_cctv — 国内重要政策风向）
5. 宏观经济数据日历（news_economic_baidu — 中美欧 GDP/PMI/CPI/PPI/PCE/非农/美联储利率等）
"""
from __future__ import annotations

import concurrent.futures
import logging
from datetime import datetime, timedelta
from typing import Any

import akshare as ak
import pandas as pd

log = logging.getLogger(__name__)

MACRO_INDICATOR_ALLOW_KWS = (
    "CPI", "PPI", "PCE", "GDP", "PMI", "非农", "失业率", "初请失业金",
    "社融", "社会融资", "M2", "人民币贷款", "工业增加值", "零售", "进出口",
    "贸易帐", "美联储", "利率决议", "FOMC", "央行", "LPR", "通胀",
)
MACRO_COUNTRY_ALLOW = ("中国", "美国", "欧元区", "日本")


def _safe_str(v: Any) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    s = str(v).strip()
    return "" if s.lower() == "nan" else s


def _fetch_ths_fast() -> list[dict[str, Any]]:
    df = ak.stock_info_global_ths()
    out: list[dict[str, Any]] = []
    if df is None or df.empty:
        return out
    c_title = next((c for c in df.columns if "标题" in str(c)), None)
    c_content = next((c for c in df.columns if "内容" in str(c) or "摘要" in str(c)), None)
    c_time = next((c for c in df.columns if "时间" in str(c) or "日期" in str(c)), None)
    c_url = next((c for c in df.columns if "链接" in str(c) or "url" in str(c).lower()), None)
    for _, r in df.head(60).iterrows():
        title = _safe_str(r.get(c_title)) if c_title else ""
        content = _safe_str(r.get(c_content)) if c_content else ""
        if not title and not content:
            continue
        if not title:
            title = content[:44] + ("..." if len(content) > 44 else "")
        pub_time = _safe_str(r.get(c_time)) if c_time else datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if len(pub_time) == 8 and ":" in pub_time:
            pub_time = f"{datetime.now().strftime('%Y-%m-%d')} {pub_time}"
        out.append({
            "source": "同花顺快讯",
            "title": title[:260],
            "content": content or title,
            "pub_time": pub_time[:19],
            "url": _safe_str(r.get(c_url)) if c_url else "",
            "hint": "",
        })
    return out


def _fetch_cctv_news() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    now = datetime.now()
    for delta in (0, 1):
        d_str = (now - timedelta(days=delta)).strftime("%Y%m%d")
        d_fmt = (now - timedelta(days=delta)).strftime("%Y-%m-%d")
        try:
            df = ak.news_cctv(date=d_str)
            if df is None or df.empty:
                continue
            c_title = next((c for c in df.columns if "title" in str(c).lower() or "标题" in str(c)), None)
            c_content = next((c for c in df.columns if "content" in str(c).lower() or "内容" in str(c)), None)
            for _, r in df.head(15).iterrows():
                title = _safe_str(r.get(c_title)) if c_title else ""
                content = _safe_str(r.get(c_content)) if c_content else ""
                if not title and not content:
                    continue
                if any(k in title for k in ("国际联播快讯", "天气预报")):
                    continue
                out.append({
                    "source": "央视要闻(官方)",
                    "title": (title or content[:44])[:260],
                    "content": content or title,
                    "pub_time": f"{d_fmt} 19:30:00",
                    "url": "",
                    "hint": "国内政策",
                })
            if out:
                break
        except Exception:
            continue
    return out


def _fetch_macro_economic_events() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    now = datetime.now()
    for delta in (0, 1):
        d_str = (now - timedelta(days=delta)).strftime("%Y%m%d")
        d_fmt = (now - timedelta(days=delta)).strftime("%Y-%m-%d")
        try:
            df = ak.news_economic_baidu(date=d_str)
            if df is None or df.empty:
                continue
            c_region = next((c for c in df.columns if "地区" in str(c) or "国家" in str(c)), None)
            c_event = next((c for c in df.columns if "事件" in str(c) or "指标" in str(c)), None)
            c_time = next((c for c in df.columns if "时间" in str(c)), None)
            c_pub = next((c for c in df.columns if "公布" in str(c)), None)
            c_exp = next((c for c in df.columns if "预期" in str(c)), None)
            c_prev = next((c for c in df.columns if "前值" in str(c)), None)
            c_imp = next((c for c in df.columns if "重要" in str(c)), None)
            for _, r in df.iterrows():
                region = _safe_str(r.get(c_region)) if c_region else ""
                ev = _safe_str(r.get(c_event)) if c_event else ""
                if not ev:
                    continue
                if region and not any(c in region for c in MACRO_COUNTRY_ALLOW):
                    continue
                imp = _safe_str(r.get(c_imp)) if c_imp else ""
                is_key_kw = any(k.lower() in ev.lower() for k in MACRO_INDICATOR_ALLOW_KWS)
                if not is_key_kw and imp not in ("3", "高", "★★★"):
                    continue
                pub_v = _safe_str(r.get(c_pub)) if c_pub else ""
                exp_v = _safe_str(r.get(c_exp)) if c_exp else ""
                prev_v = _safe_str(r.get(c_prev)) if c_prev else ""
                tm = _safe_str(r.get(c_time)) if c_time else "08:00"
                if len(tm) <= 5 and ":" in tm:
                    pub_time = f"{d_fmt} {tm}:00"
                else:
                    pub_time = f"{d_fmt} 08:00:00"
                parts = []
                if pub_v:
                    parts.append(f"公布值 {pub_v}")
                if exp_v:
                    parts.append(f"预期 {exp_v}")
                if prev_v:
                    parts.append(f"前值 {prev_v}")
                stat_str = "，".join(parts) if parts else "待公布/关注节点"
                full_title = f"【宏观数据】{region}{ev}：{stat_str}"
                out.append({
                    "source": "宏观经济指标(官方日历)",
                    "title": full_title[:260],
                    "content": f"{region}发布宏观经济指标「{ev}」：{stat_str}。",
                    "pub_time": pub_time[:19],
                    "url": "",
                    "hint": "宏观指标",
                })
        except Exception as e:
            log.debug("宏观经济日历 %s 获取跳过: %s", d_str, e)
    return out


def fetch_extra_curated_sources() -> list[dict[str, Any]]:
    """并发拉取同花顺快讯、央视要闻与宏观经济指标日历，补充到盘前候选池。"""
    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_ths = pool.submit(_fetch_ths_fast)
        f_cctv = pool.submit(_fetch_cctv_news)
        f_macro = pool.submit(_fetch_macro_economic_events)
        for name, fut in (("同花顺快讯", f_ths), ("央视要闻", f_cctv), ("宏观指标", f_macro)):
            try:
                items = fut.result(timeout=10) or []
                results.extend(items)
            except Exception as e:
                log.debug("多源扩展 [%s] 拉取异常: %s", name, e)
    return results
