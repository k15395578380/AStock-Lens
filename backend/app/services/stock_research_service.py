"""跨市场（A股 + 港股）产业与个股深度研究引擎（V2 白盒买方版）。

核心能力：
1. A+H 混合名单解析与毫秒级并发行情快照（腾讯 A 股 + 腾讯港股 r_hk）。
2. A+H 近 3~4 年财务趋势序列与盈利质量验真（净现比 / ROE 均值 / 毛利率斜率 / 质量评级）。
3. 声明式分行业估值范式 + 样本置信度熔断 + 白盒估值算式说明书 + 3×3 隐含预期敏感性矩阵。
4. 同赛道横向 PK 结论 + 四象限定位分组 + 仅自用“客户尖锐追问弹药库” + SQLite 假设微调沙盘。
5. L3 私行顾问节奏的 AI 护城河提炼与合规微信回复底稿。
"""
from __future__ import annotations

import concurrent.futures
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

import akshare as ak
import numpy as np
import pandas as pd

from ..datasource.akshare_source import parse_cn_num, source, tracked_call
from ..services.http_pool import get_http_client
from . import cache, llm
from .compliance_guard import check_advisor_compliance
from ..market_store import market_store
from .research_observations import observe
from .cross_market_resolver import resolve_client_stocks_text
from .hk_f10_provider import compute_a_ttm_dividend_yield, fetch_hk_f10_bundle
from .stock_data_guard import (
    audit_ai_reply_numbers,
    is_cacheable_stock_payload,
    sanitize_and_audit_stock_item,
)
from .stock_deep_fundamentals import get_stock_deep_fundamentals, recent_industry_rollup
from .master_frameworks_service import evaluate_master_frameworks
from .stock_research_analytics import (
    build_advisor_qa_ammo,
    build_sector_pk_summary,
    compute_whitebox_valuation,
    extract_a_financial_trends,
    extract_hk_financial_trends,
    get_stock_assumptions,
)
from .utils import clean_json, safe_round
from .valuation_paradigms import resolve_stock_paradigm

log = logging.getLogger(__name__)

DEFAULT_RESEARCH_COMPLIANCE_FOOTER = (
    "风险提示：以上多期财务数据、估值算式与情景敏感性测算均基于公开市场数据客观推导，"
    "仅供投研交流参考，不构成任何具体证券的买卖建议或目标价承诺。"
)


def _fetch_hk_quotes(hk_codes: list[str]) -> dict[str, dict[str, Any]]:
    """通过腾讯财经 r_hk 批量拉取港股实时/收盘快照（仅读取已验证字段，避免错位读取 PB/股息率）。"""
    if not hk_codes:
        return {}
    clean_codes = list(dict.fromkeys(str(c).zfill(5) for c in hk_codes if c))
    out: dict[str, dict[str, Any]] = {}
    try:
        for i in range(0, len(clean_codes), 40):
            batch = clean_codes[i: i + 40]
            q_str = ",".join(f"r_hk{c}" for c in batch)
            resp = get_http_client().get(
                f"https://qt.gtimg.cn/q={q_str}",
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=8.0,
            )
            resp.raise_for_status()
            text = resp.content.decode("gbk", errors="ignore")
            for line in text.strip().split(";"):
                if "~" not in line:
                    continue
                p = line.split("~")
                if len(p) < 38:
                    continue
                code = str(p[2]).strip().zfill(5)
                px = parse_cn_num(p[3])
                pre_c = parse_cn_num(p[4])
                pct = parse_cn_num(p[32])
                if pct is None and px and pre_c and pre_c > 0:
                    pct = (px - pre_c) / pre_c * 100.0
                pe_v = parse_cn_num(p[39]) if len(p) > 39 else None
                mkt_yi = parse_cn_num(p[45]) if len(p) > 45 else None
                out[code] = {
                    "code": code,
                    "name": str(p[1] or "").strip(),
                    "price": safe_round(px, 2),
                    "pre_close": safe_round(pre_c, 2),
                    "pct": safe_round(pct, 2),
                    "pe": safe_round(pe_v, 1) if pe_v and 0 < pe_v < 1000 else None,
                    "mkt_cap_yi": safe_round(mkt_yi, 1) if mkt_yi and mkt_yi > 0 else None,
                }
    except Exception as e:  # noqa: BLE001
        log.debug("腾讯港股批量行情拉取失败: %s", e)
    return out


def _pick_col_num(row: pd.Series, candidates: list[str]) -> float | None:
    cols = list(row.index)
    for cand in candidates:
        cand_low = cand.lower()
        for col in cols:
            if cand_low == str(col).strip().lower():
                v = parse_cn_num(row.get(col))
                if v is not None:
                    return v
    for cand in candidates:
        cand_low = cand.lower()
        for col in cols:
            if cand_low in str(col).strip().lower():
                v = parse_cn_num(row.get(col))
                if v is not None:
                    return v
    return None


def _fetch_a_valuation_history_stats(code: str) -> dict[str, Any]:
    """拉取 A 股近 5 年历史 PE-TTM / PB 分位统计（12 小时缓存）。"""
    c = str(code).zfill(6)
    day_key = datetime.now().strftime("%Y-%m-%d")

    def _load() -> dict[str, Any]:
        try:
            df = source.valuation_history(c)
            if df is None or df.empty:
                return {}
            cutoff = (datetime.now() - timedelta(days=365 * 5)).strftime("%Y-%m-%d")
            if "date" in df.columns:
                sub = df[df["date"] >= cutoff]
                if len(sub) >= 60:
                    df = sub
            res: dict[str, Any] = {"sample_days": int(len(df))}
            if "pe_ttm" in df.columns:
                pe_s = pd.to_numeric(df["pe_ttm"], errors="coerce").dropna()
                pe_s = pe_s[(pe_s > 0) & (pe_s < 500)]
                if len(pe_s) >= 20:
                    cur_pe = float(pe_s.iloc[-1])
                    pe_mean = float(pe_s.mean())
                    res["cur_pe_ttm"] = safe_round(cur_pe, 1)
                    res["pe_pct_5y"] = safe_round(float((pe_s <= cur_pe).mean() * 100.0), 1)
                    res["pe_p25"] = safe_round(float(np.percentile(pe_s, 25)), 1)
                    res["pe_p50"] = safe_round(float(np.percentile(pe_s, 50)), 1)
                    res["pe_p75"] = safe_round(float(np.percentile(pe_s, 75)), 1)
                    res["pe_cv"] = safe_round(float(pe_s.std() / pe_mean), 2) if pe_mean > 0 else None
            if "pb" in df.columns:
                pb_s = pd.to_numeric(df["pb"], errors="coerce").dropna()
                pb_s = pb_s[(pb_s > 0) & (pb_s < 100)]
                if len(pb_s) >= 20:
                    cur_pb = float(pb_s.iloc[-1])
                    pb_mean = float(pb_s.mean())
                    res["cur_pb"] = safe_round(cur_pb, 2)
                    res["pb_pct_5y"] = safe_round(float((pb_s <= cur_pb).mean() * 100.0), 1)
                    res["pb_p25"] = safe_round(float(np.percentile(pb_s, 25)), 2)
                    res["pb_p50"] = safe_round(float(np.percentile(pb_s, 50)), 2)
                    res["pb_p75"] = safe_round(float(np.percentile(pb_s, 75)), 2)
                    res["pb_cv"] = safe_round(float(pb_s.std() / pb_mean), 2) if pb_mean > 0 else None
            observe(c, "valuation", res)
            return res
        except Exception as e:  # noqa: BLE001
            log.debug("A 股历史估值分位 %s 跳过: %s", c, e)
            return {}

    return cache.cached(f"research:a_val_hist_v1:{c}:{day_key}", ttl=43200, fn=_load) or {}


def _fetch_a_fundamental_and_trends(
    code: str, quote: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], pd.DataFrame | None]:
    """单次拉取同花顺财务摘要 + 一致预期 EPS，同时产出最新财报指标与近 3~4 期趋势（消除重复请求，效率翻倍）。"""
    c = str(code).zfill(6)
    q = quote or {}
    day_key = datetime.now().strftime("%Y-%m-%d")

    # 同一缓存周期复用同花顺原始预测行，不从摘要反推预测。
    fresh_eps = None

    def _load() -> dict[str, Any]:
        nonlocal fresh_eps
        res: dict[str, Any] = {
            "report_period": None,
            "rev_yoy": None,
            "profit_yoy": None,
            "gross_margin": None,
            "net_margin": None,
            "roe": None,
            "ocfps": None,
            "debt_asset_ratio": None,
            "cur_fy": None,
            "cur_eps": None,
            "next_eps": None,
            "fwd_eps_growth": None,
            "analyst_count": None,
            "trends": extract_a_financial_trends(None),
        }
        try:
            fa = source.financial_abstract(c)
            if fa is not None and not fa.empty and "报告期" in fa.columns:
                res["trends"] = extract_a_financial_trends(fa)
                fa_sorted = fa.sort_values("报告期")
                last = fa_sorted.iloc[-1]
                res["report_period"] = str(last.get("报告期") or "")[:10]
                res["rev_yoy"] = safe_round(parse_cn_num(last.get("营业总收入同比增长率")), 2)
                py_v = parse_cn_num(last.get("归母净利润同比增长率"))
                if py_v is None:
                    py_v = parse_cn_num(last.get("净利润同比增长率"))
                res["profit_yoy"] = safe_round(py_v, 2)
                res["gross_margin"] = safe_round(parse_cn_num(last.get("销售毛利率")), 2)
                res["net_margin"] = safe_round(parse_cn_num(last.get("销售净利率")), 2)
                roe_v = parse_cn_num(last.get("净资产收益率"))
                if roe_v is None:
                    roe_v = parse_cn_num(last.get("净资产收益率-摊薄"))
                res["roe"] = safe_round(roe_v, 2)
                ocfps_v = _pick_col_num(last, ["每股经营现金流", "每股经营现金流量"])
                res["ocfps"] = safe_round(ocfps_v, 3) if ocfps_v is not None else None
                debt_v = _pick_col_num(last, ["资产负债率"])
                res["debt_asset_ratio"] = safe_round(debt_v, 1) if debt_v is not None else None
        except Exception as e:  # noqa: BLE001
            log.debug("同花顺财务摘要 %s 跳过: %s", c, e)

        try:
            ep = source.consensus_eps_forecast(c)
            if ep is not None and not ep.empty and "年度" in ep.columns and "均值" in ep.columns:
                fresh_eps = ep
                res["eps_rows"] = ep.to_dict("records")
                ep_work = ep.copy()
                ep_work["_yr_num"] = pd.to_numeric(
                    ep_work["年度"].astype(str).str.extract(r"(20\d{2})")[0],
                    errors="coerce",
                )
                cur_yr = datetime.now().year
                ep_future = ep_work[ep_work["_yr_num"] >= cur_yr].sort_values("_yr_num").reset_index(drop=True)
                ep_s = ep_future if not ep_future.empty else ep_work.sort_values("年度").reset_index(drop=True)
                r0 = ep_s.iloc[0]
                eps0 = parse_cn_num(r0.get("均值"))
                cnt0 = parse_cn_num(r0.get("预测机构数"))
                res["cur_fy"] = str(r0.get("年度") or "")
                res["cur_eps"] = eps0
                res["analyst_count"] = int(cnt0) if cnt0 is not None else None
                if len(ep_s) >= 2:
                    eps1 = parse_cn_num(ep_s.iloc[1].get("均值"))
                    res["next_eps"] = eps1
                    if eps0 is not None and eps1 is not None and abs(eps0) > 0.02:
                        res["fwd_eps_growth"] = safe_round((eps1 - eps0) / abs(eps0) * 100.0, 1)
        except Exception as e:  # noqa: BLE001
            log.debug("同花顺一致预期 %s 跳过: %s", c, e)
        observe(c, "finance", res)
        return res

    fin = cache.cached(f"research:a_fin_trends_v3:{c}:{day_key}", ttl=43200, fn=_load) or {}
    if fresh_eps is None and fin.get("eps_rows"):
        fresh_eps = pd.DataFrame(fin["eps_rows"])
    px = parse_cn_num(q.get("price"))
    cur_eps = fin.get("cur_eps")
    fwd_pe = safe_round(px / cur_eps, 1) if (px and cur_eps and cur_eps > 0) else None
    mkt_cap = q.get("mkt_cap")
    amt = q.get("amount")
    nm = str(q.get("name") or "").strip() or (market_store.get_stock_names([c]).get(c) or c)
    base = {
        "code": c,
        "name": nm,
        "price": safe_round(px, 2),
        "pct": safe_round(q.get("pct"), 2),
        "turnover": safe_round(q.get("turnover"), 2),
        "amount_yi": safe_round(float(amt) / 1e8, 2) if amt is not None and pd.notna(amt) else None,
        "mkt_cap_yi": safe_round(float(mkt_cap) / 1e8, 1) if mkt_cap is not None and pd.notna(mkt_cap) else None,
        "pe": safe_round(q.get("pe"), 1),
        "pb": safe_round(q.get("pb"), 2),
        "fwd_pe": fwd_pe,
        "report_period": fin.get("report_period"),
        "rev_yoy": fin.get("rev_yoy"),
        "profit_yoy": fin.get("profit_yoy"),
        "gross_margin": fin.get("gross_margin"),
        "net_margin": fin.get("net_margin"),
        "roe": fin.get("roe"),
        "ocfps": fin.get("ocfps"),
        "debt_asset_ratio": fin.get("debt_asset_ratio"),
        "fwd_eps_growth": fin.get("fwd_eps_growth"),
        "analyst_count": fin.get("analyst_count"),
    }
    trends = fin.get("trends") or extract_a_financial_trends(None)
    return base, trends, fresh_eps


def _fetch_a_dividend_yield(code: str, price: float | None) -> dict[str, Any]:
    """从同花顺历史分红解析最近完整年度每股派息（严格去重+过滤未实施预案，24 小时缓存）。"""
    c = str(code).zfill(6)
    day_key = datetime.now().strftime("%Y-%m-%d")

    def _load_dps() -> float | None:
        try:
            df = source.dividends(c)
            if df is None or df.empty:
                return None
            plan_col = next((col for col in df.columns if "方案" in str(col)), None)
            date_col = next((col for col in df.columns if "报告期" in str(col) or "公告" in str(col)), None)
            status_col = next((col for col in df.columns if any(k in str(col) for k in ("进度", "状态", "实施"))), None)
            if not plan_col:
                return None
            work = df.copy()
            if status_col:
                impl = work[work[status_col].astype(str).str.contains("实施|派息|分红", na=False)]
                if not impl.empty:
                    work = impl
            if date_col:
                work = work.sort_values(date_col, ascending=False)
            for _, row in work.head(6).iterrows():
                plan_txt = str(row.get(plan_col) or "").strip()
                m = re.search(r"10\s*派\s*([0-9]+(?:\.[0-9]+)?)\s*元", plan_txt)
                if m:
                    per_10 = float(m.group(1))
                    yr_tag = str(row.get(date_col) or "")[:4] if date_col else ""
                    if yr_tag.isdigit():
                        total_10 = 0.0
                        seen_keys: set[tuple[str, str]] = set()
                        for _, r2 in work.head(10).iterrows():
                            dt_str = str(r2.get(date_col) or "")[:10]
                            if dt_str[:4] != yr_tag:
                                continue
                            p2 = str(r2.get(plan_col) or "").strip()
                            dedup_key = (dt_str, p2)
                            if dedup_key in seen_keys:
                                continue
                            m2 = re.search(r"10\s*派\s*([0-9]+(?:\.[0-9]+)?)\s*元", p2)
                            if m2:
                                seen_keys.add(dedup_key)
                                total_10 += float(m2.group(1))
                        if total_10 > 0:
                            return round(total_10 / 10.0, 4)
                    return round(per_10 / 10.0, 4)
            return None
        except Exception as e:  # noqa: BLE001
            log.debug("A 股分红解析 %s 跳过: %s", c, e)
            return None

    dps = cache.cached(f"research:a_dps_v2:{c}:{day_key}", ttl=86400, fn=_load_dps)
    div_yield = safe_round((dps / price) * 100.0, 2) if (dps and price and price > 0) else None
    return {"dps": dps, "div_yield_pct": div_yield}


def _fetch_hk_fundamentals_and_history(code: str, quote: dict[str, Any]) -> dict[str, Any]:
    """拉取港股财务指标与多期趋势（东财 24h 缓存）+ 腾讯港股近 3~5 年日线分位代理。"""
    c = str(code).zfill(5)
    day_key = datetime.now().strftime("%Y-%m-%d")

    def _load_hk_fin() -> dict[str, Any]:
        out: dict[str, Any] = {"trends": extract_hk_financial_trends(None)}
        try:
            df = tracked_call(
                f"港股财务指标({c})",
                lambda: ak.stock_hk_financial_indicator_em(symbol=c),
                push2=False,
                retries=1,
            )
            if df is not None and not df.empty:
                out["trends"] = extract_hk_financial_trends(df)
                dt_col = next((col for col in df.columns if any(k in str(col).upper() for k in ("REPORT_DATE", "报告期", "截止日期"))), None)
                if dt_col:
                    df = df.sort_values(dt_col, ascending=False)
                row = df.iloc[0]
                out["eps"] = _pick_col_num(row, ["EPS_TTM", "BASIC_EPS", "基本每股收益", "每股收益"])
                out["bps"] = _pick_col_num(row, ["BPS", "每股净资产"])
                out["roe"] = safe_round(_pick_col_num(row, ["ROE_AVG", "ROE", "净资产收益率"]), 2)
                out["gross_margin"] = safe_round(_pick_col_num(row, ["GROSS_PROFIT_RATIO", "销售毛利率", "毛利率"]), 2)
                out["net_margin"] = safe_round(_pick_col_num(row, ["NET_PROFIT_RATIO", "销售净利率", "净利率"]), 2)
                out["rev_yoy"] = safe_round(_pick_col_num(row, ["OPERATE_INCOME_YOY", "营业总收入同比增长", "营收同比增长"]), 2)
                out["profit_yoy"] = safe_round(_pick_col_num(row, ["HOLDER_PROFIT_YOY", "净利润同比增长", "归母净利润同比增长"]), 2)
                out["pe"] = safe_round(_pick_col_num(row, ["PE_TTM", "市盈率", "PE"]), 1)
                out["pb"] = safe_round(_pick_col_num(row, ["PB", "市净率"]), 2)
                out["div_yield_pct"] = safe_round(_pick_col_num(row, ["DIVIDEND_YIELD", "股息率"]), 2)
                out["report_period"] = str(row.get(dt_col) if dt_col else "")[:10]
        except Exception as e:  # noqa: BLE001
            log.debug("港股财务指标 %s 跳过: %s", c, e)
        return out

    def _load_hk_kline_pct() -> dict[str, Any]:
        try:
            end_y = datetime.now().year
            start_y = end_y - 4
            resp = get_http_client().get(
                "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
                params={"_var": "kline_day", "param": f"hk{c},day,{start_y}-01-01,{end_y}-12-31,900,qfq"},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=8.0,
            )
            resp.raise_for_status()
            txt = resp.text
            eq_pos = txt.find("={")
            payload = json.loads(txt[eq_pos + 1:] if eq_pos >= 0 else txt)
            node = (payload.get("data") or {}).get(f"hk{c}") or {}
            arr = node.get("qfqday") or node.get("day") or []
            closes = [float(it[2]) for it in arr if isinstance(it, list) and len(it) >= 3 and parse_cn_num(it[2])]
            if len(closes) < 20:
                return {}
            s = pd.Series(closes, dtype=float)
            cur = float(s.iloc[-1])
            return {
                "sample_days": len(closes),
                "px_pct_5y": safe_round(float((s <= cur).mean() * 100.0), 1),
                "px_p25": safe_round(float(np.percentile(s, 25)), 2),
                "px_p50": safe_round(float(np.percentile(s, 50)), 2),
                "px_p75": safe_round(float(np.percentile(s, 75)), 2),
            }
        except Exception as e:  # noqa: BLE001
            log.debug("腾讯港股 K 线 %s 跳过: %s", c, e)
            return {}

    fin = cache.cached(f"research:hk_fin_v3:{c}:{day_key}", ttl=86400, fn=_load_hk_fin) or {}
    px_hist = cache.cached(f"research:hk_kline_pct_v1:{c}:{day_key}", ttl=43200, fn=_load_hk_kline_pct) or {}

    price = quote.get("price")
    pe = quote.get("pe") or fin.get("pe")
    pb = fin.get("pb")
    div_yield = fin.get("div_yield_pct")
    dps = round(price * div_yield / 100.0, 4) if (price and div_yield and div_yield > 0) else None

    eps = fin.get("eps") or (round(price / pe, 4) if (price and pe and pe > 0) else None)
    bps = fin.get("bps") or (round(price / pb, 4) if (price and pb and pb > 0) else None)

    # 港股严禁用股价分位冒充 PE/PB 估值分位：仅保留股价历史位置 px_pct_5y 并标记隔离
    val_hist: dict[str, Any] = {
        "sample_days": px_hist.get("sample_days"),
        "is_price_position_only": True,
    }
    if px_hist.get("px_pct_5y") is not None:
        val_hist["px_pct_5y"] = px_hist["px_pct_5y"]
        val_hist["px_p25"] = px_hist.get("px_p25")
        val_hist["px_p50"] = px_hist.get("px_p50")
        val_hist["px_p75"] = px_hist.get("px_p75")

    return {
        "pe": pe,
        "pe_em": fin.get("pe"),
        "pb": pb,
        "fwd_pe": None,
        "eps": eps,
        "bps": bps,
        "dps": dps,
        "div_yield_pct": div_yield,
        "report_period": fin.get("report_period"),
        "rev_yoy": fin.get("rev_yoy"),
        "profit_yoy": fin.get("profit_yoy"),
        "gross_margin": fin.get("gross_margin"),
        "net_margin": fin.get("net_margin"),
        "roe": fin.get("roe"),
        "fwd_eps_growth": None,
        "analyst_count": None,
        "trends": fin.get("trends") or extract_hk_financial_trends(None),
        "val_hist": val_hist,
    }


def _fetch_stock_external_evidence(canonical: str, name: str) -> list[dict[str, Any]]:
    """复用现有免费东财资讯搜索 + 本地电报库，拉取近 90 天个股外部客观线索（12h 缓存，破除 AI 闭环）。"""
    clean_nm = re.sub(r"[\s·\-（()）]", "", str(name or "")).strip()
    if not clean_nm or len(clean_nm) < 2:
        return []
    day_key = datetime.now().strftime("%Y-%m-%d")

    def _load() -> list[dict[str, Any]]:
        try:
            from .morning_news_search_service import _search_eastmoney_news, _search_live_feeds_and_db
        except Exception:
            return []
        raw_items: list[dict[str, Any]] = []
        try:
            raw_items.extend(_search_eastmoney_news(f"{clean_nm} 财报 业绩 研报", limit=6) or [])
        except Exception as e:  # noqa: BLE001
            log.debug("个股外部东财资讯检索 %s 跳过: %s", clean_nm, e)
        if len(raw_items) < 2:
            try:
                raw_items.extend(_search_eastmoney_news(clean_nm, limit=5) or [])
            except Exception as e:  # noqa: BLE001
                log.debug("个股外部东财宽搜 %s 跳过: %s", clean_nm, e)
        try:
            raw_items.extend(_search_live_feeds_and_db(clean_nm, limit=4) or [])
        except Exception:
            pass

        seen: set[str] = set()
        out: list[dict[str, Any]] = []
        for it in raw_items:
            title = str(it.get("title") or "").strip()
            if not title:
                continue
            key = re.sub(r"\W+", "", title)[:18]
            if key in seen:
                continue
            seen.add(key)
            content = str(it.get("content") or title).strip()
            out.append({
                "title": title[:60],
                "snippet": content[:180],
                "source": str(it.get("source") or "东财资讯")[:24],
                "pub_time": str(it.get("pub_time") or "")[:10],
            })
            if len(out) >= 5:
                break
        return out

    return cache.cached(f"research:ext_news_v1:{canonical}:{day_key}", ttl=43200, fn=_load) or []


def _evaluate_red_flags(
    item: dict[str, Any],
    paradigm: dict[str, Any],
    val_anchors: dict[str, Any],
    trends: dict[str, Any],
) -> list[dict[str, str]]:
    """纯规则财务排雷引擎（零 AI 幻觉）。"""
    flags: list[dict[str, str]] = []
    rule_ids = set(paradigm.get("red_flags") or [])
    rev_yoy = item.get("rev_yoy")
    profit_yoy = item.get("profit_yoy")
    roe = item.get("roe")
    gm = item.get("gross_margin")
    pe = item.get("pe")
    div_yield = item.get("div_yield_pct")
    div_cov = item.get("div_cash_coverage")
    debt_ratio = item.get("debt_asset_ratio")
    pct_val = val_anchors.get("percentile")
    ocf_to_np = trends.get("ocf_to_np")
    ocf_exempt = bool(trends.get("ocf_exempt"))

    if not val_anchors.get("history_valid"):
        flags.append({"level": "info", "text": val_anchors.get("history_warning") or "历史样本不足或触发范式切换，不适用历史分位"})
    if "negative_rev_growth" in rule_ids and rev_yoy is not None and rev_yoy < 0:
        flags.append({"level": "warn", "text": f"营收同比负增长 ({rev_yoy:+.1f}%)"})
    if "negative_profit_growth" in rule_ids and profit_yoy is not None and profit_yoy < 0:
        flags.append({"level": "warn", "text": f"净利润同比下滑 ({profit_yoy:+.1f}%)"})
    if ocf_to_np is not None and ocf_to_np < 0.5 and not ocf_exempt:
        flags.append({"level": "warn", "text": f"盈利含金量偏弱：净现比仅 {ocf_to_np:.2f}x（经营现金流低于净利，关注存货/应收占款）"})
    if not ocf_exempt and div_yield is not None and div_yield >= 4.0 and div_cov is not None and div_cov < 1.0:
        flags.append({"level": "warn", "text": f"高派息现金覆盖不足：派息现金覆盖率仅 {div_cov:.2f}x，警惕耗现或举债分红"})
    if not ocf_exempt and debt_ratio is not None and debt_ratio > 68.0:
        flags.append({"level": "warn", "text": f"资产负债率偏高 ({debt_ratio:.1f}%)"})
    if "roe_below_8" in rule_ids and roe is not None and roe < 8.0:
        flags.append({"level": "info", "text": f"ROE 偏低 ({roe:.1f}% < 8%)"})
    if "gross_margin_thin" in rule_ids and gm is not None and gm < 15.0:
        flags.append({"level": "info", "text": f"毛利率偏薄 ({gm:.1f}%)"})
    if "valuation_overheated" in rule_ids and pct_val is not None and pct_val >= 80.0:
        flags.append({"level": "warn", "text": f"估值处于近5年 {pct_val:.0f}% 高分位，安全边际收窄"})
    if pe is not None and pe > 55.0 and profit_yoy is not None and profit_yoy < 20.0:
        flags.append({"level": "warn", "text": f"静态 PE ({pe:.1f}x) 偏高但净利增速 ({profit_yoy:+.1f}%) 匹配度一般"})
    return flags


def _source_workers(a_count: int) -> int:
    # 单股原上限 6。最多 8 只并行、每只至多 8 个源，两轮调度即可覆盖整批。
    # 纯港股不会向此池提交任务，ThreadPoolExecutor 按需创建线程。
    return max(1, min(a_count * 6, 32))


def analyze_client_stock_list(
    raw_text: str,
    force: bool = False,
    overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """解析客户股票文本并执行 A+H 跨市场白盒基本面、3年趋势、3×3 敏感性矩阵与同赛道 PK 分析。"""
    resolved = resolve_client_stocks_text(raw_text)
    targets = resolved["items"]
    unresolved = resolved["unresolved"]
    if not targets:
        return {
            "ok": True,
            "count": 0,
            "items": [],
            "unresolved": unresolved,
            "groups": [],
            "quadrants": [],
            "compliance_footer": DEFAULT_RESEARCH_COMPLIANCE_FOOTER,
        }

    a_codes = [t["code"] for t in targets if t["market"] == "A"]
    hk_codes = [t["code"] for t in targets if t["market"] == "HK"]
    saved_assumptions = get_stock_assumptions()

    a_quotes: dict[str, dict[str, Any]] = {}
    if a_codes:
        try:
            qdf = source.spot_quotes(a_codes)
            if qdf is not None and not qdf.empty:
                for _, r in qdf.iterrows():
                    a_quotes[str(r["code"]).zfill(6)] = r.to_dict()
        except Exception as e:  # noqa: BLE001
            log.debug("A 股批量行情跳过: %s", e)

    hk_quotes = _fetch_hk_quotes(hk_codes) if hk_codes else {}
    industry_rollup = recent_industry_rollup() if a_codes else None
    day_key = datetime.now().strftime("%Y-%m-%d")

    def _process_one(idx: int, t: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        market = t["market"]
        code = t["code"]
        canonical = t["canonical"]
        req_ov = (overrides or {}).get(canonical)
        user_asm = saved_assumptions.get(canonical.upper()) or {}
        base_cache_key = f"research:stock_base_v6:{canonical}:{day_key}"

        fresh_eps = None
        cached_payload = None if force else cache.get(base_cache_key)
        if isinstance(cached_payload, dict):
            item = dict(cached_payload)
            val_hist = dict(item.get("val_hist") or {})
            trends = dict(item.get("trends") or extract_a_financial_trends(None))
            q = (a_quotes.get(code) if market == "A" else hk_quotes.get(code)) or {}
            if q.get("price") is not None:
                item["price"] = q.get("price")
            if q.get("pct") is not None:
                item["pct"] = q.get("pct")
            if q.get("mkt_cap_yi") is not None:
                item["mkt_cap_yi"] = q.get("mkt_cap_yi")
            if item.get("dps") and item.get("price") and item["price"] > 0:
                item["div_yield_pct"] = safe_round((item["dps"] / item["price"]) * 100.0, 2)
        elif market == "A":
            q = a_quotes.get(code) or {}
            try:
                base, trends, fresh_eps = _fetch_a_fundamental_and_trends(code, q)
            except Exception as e:  # noqa: BLE001
                log.warning("A股基本面 %s 降级为行情快照: %s", canonical, e)
                trends = extract_a_financial_trends(None)
                base = {
                    "name": q.get("name") or t["name"],
                    "price": q.get("price"),
                    "pct": q.get("pct"),
                    "pe": q.get("pe"),
                    "pb": q.get("pb"),
                    "mkt_cap_yi": q.get("mkt_cap_yi"),
                }
            px = base.get("price")
            val_hist = _fetch_a_valuation_history_stats(code)
            div_info = compute_a_ttm_dividend_yield(code, px)
            a_dps = div_info.get("dps")
            a_ocfps = base.get("ocfps")
            a_div_cov = (
                safe_round(float(a_ocfps) / float(a_dps), 2)
                if (a_ocfps is not None and a_dps is not None and float(a_dps) > 0.01)
                else None
            )
            item = {
                **t,
                **base,
                "name": base.get("name") or t["name"],
                "dps": a_dps,
                "dps_detail": div_info.get("dps_detail"),
                "dps_source": div_info.get("dps_source"),
                "div_yield_pct": div_info.get("div_yield_pct"),
                "div_cash_coverage": a_div_cov,
                "trends": trends,
                "val_hist": val_hist,
            }
            cache.set(base_cache_key, item, ttl=14400 if is_cacheable_stock_payload(item) else 60)
        else:
            q = hk_quotes.get(code) or {}
            try:
                hk_data = fetch_hk_f10_bundle(code, q)
            except Exception as e:  # noqa: BLE001
                log.warning("港股基本面 %s 降级为行情快照: %s", canonical, e)
                hk_data = {"pe": q.get("pe"), "trends": extract_hk_financial_trends(None), "val_hist": {"is_price_position_only": True}}
            val_hist = hk_data.pop("val_hist", {"is_price_position_only": True})
            trends = hk_data.get("trends") or extract_hk_financial_trends(None)
            item = {
                **t,
                "name": q.get("name") or t["name"],
                "price": q.get("price"),
                "pct": q.get("pct"),
                "mkt_cap_yi": q.get("mkt_cap_yi"),
                **hk_data,
                "val_hist": val_hist,
            }
            cache.set(base_cache_key, item, ttl=14400 if is_cacheable_stock_payload(item) else 60)

        paradigm = resolve_stock_paradigm(
            canonical=canonical,
            name=item["name"],
            ths_l1=item.get("ths_l1") or "",
            ths_l2=item.get("ths_l2") or "",
            request_override=req_ov,
        )
        # Layer 1~3 客观数据防错清洗、会计口径归一化与多源交叉审计
        data_audit = sanitize_and_audit_stock_item(
            item,
            paradigm,
            val_hist,
            trends,
            pe_alt_em=item.get("pe_em"),
        )
        val_anchors = compute_whitebox_valuation(item, val_hist, paradigm, trends, assumption=user_asm)
        red_flags = _evaluate_red_flags(item, paradigm, val_anchors, trends)
        advisor_qa = build_advisor_qa_ammo(item, val_anchors, trends)
        external_evidence = _fetch_stock_external_evidence(canonical, item["name"])

        deep_fundamentals = None
        if market == "A":
            try:
                deep_fundamentals = get_stock_deep_fundamentals(
                    code=code,
                    name=item["name"],
                    mkt_cap_yi=item.get("mkt_cap_yi"),
                    div_yield_pct=item.get("div_yield_pct"),
                    ths_l1=item.get("ths_l1") or "",
                    ths_l2=item.get("ths_l2") or "",
                    paradigm_id=paradigm["id"],
                    val_anchors=val_anchors,
                    trends=trends,
                    force=force,
                    fresh_eps=fresh_eps,
                    source_pool=source_pool,
                    financial_period=item.get("report_period"),
                    industry_rollup=industry_rollup,
                )
                unlock_info = (deep_fundamentals.get("three_stmt_audit") or {}).get("unlocks") or {}
                if unlock_info.get("has_upcoming_6m"):
                    red_flags.append({"level": "warn", "text": unlock_info.get("summary") or "未来6个月存在限售股解禁"})
            except Exception as e:  # noqa: BLE001
                log.debug("P2 深度四层基本面 %s 跳过: %s", canonical, e)

        return idx, {
            **item,
            "trends": trends,
            "data_audit": data_audit,
            "user_assumption": user_asm,
            "paradigm_id": paradigm["id"],
            "paradigm_name": paradigm["name"],
            "paradigm_short_tag": paradigm["short_tag"],
            "primary_anchor": paradigm["primary_anchor"],
            "anchor_label": paradigm["anchor_label"],
            "metrics_slots": paradigm["metrics_slots"],
            "manual_anchors": paradigm["manual_anchors"],
            "ai_focus": paradigm["ai_focus"],
            "valuation_anchors": val_anchors,
            "red_flags": red_flags,
            "advisor_qa": advisor_qa,
            "external_evidence": external_evidence,
            "deep_fundamentals": deep_fundamentals,
            "master_frameworks": evaluate_master_frameworks(item, val_anchors, trends, red_flags),
        }

    indexed_items: list[tuple[int, dict[str, Any]]] = []
    # 全批股票共享有界数据源线程池。外层与叶子任务分池，避免互相等待。
    with (
        concurrent.futures.ThreadPoolExecutor(max_workers=_source_workers(len(a_codes)), thread_name_prefix="f10") as source_pool,
        concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="research") as pool,
    ):
        fut_map = {pool.submit(_process_one, idx, t): (idx, t) for idx, t in enumerate(targets)}
        for f, (idx, t) in fut_map.items():
            try:
                indexed_items.append(f.result(timeout=22))
            except Exception as e:  # noqa: BLE001
                log.warning("个股体检线程异常 (%s): %s", t.get("canonical"), e)
                q = (a_quotes.get(t["code"]) if t["market"] == "A" else hk_quotes.get(t["code"])) or {}
                paradigm = resolve_stock_paradigm(
                    canonical=t["canonical"],
                    name=t["name"],
                    ths_l1=t.get("ths_l1") or "",
                    ths_l2=t.get("ths_l2") or "",
                    request_override=(overrides or {}).get(t["canonical"]),
                )
                empty_trends = extract_a_financial_trends(None)
                fallback_item = {
                    **t,
                    "price": q.get("price"),
                    "pct": q.get("pct"),
                    "pe": q.get("pe"),
                    "pb": q.get("pb"),
                    "mkt_cap_yi": q.get("mkt_cap_yi"),
                    "trends": empty_trends,
                }
                val_anchors = compute_whitebox_valuation(fallback_item, {}, paradigm, empty_trends, assumption={})
                indexed_items.append((idx, {
                    **fallback_item,
                    "user_assumption": {},
                    "paradigm_id": paradigm["id"],
                    "paradigm_name": paradigm["name"],
                    "paradigm_short_tag": paradigm["short_tag"],
                    "primary_anchor": paradigm["primary_anchor"],
                    "anchor_label": paradigm["anchor_label"],
                    "metrics_slots": paradigm["metrics_slots"],
                    "manual_anchors": paradigm["manual_anchors"],
                    "ai_focus": paradigm["ai_focus"],
                    "valuation_anchors": val_anchors,
                    "red_flags": [],
                    "advisor_qa": build_advisor_qa_ammo(fallback_item, val_anchors, empty_trends),
                    "master_frameworks": evaluate_master_frameworks(fallback_item, val_anchors, empty_trends, []),
                }))

    indexed_items.sort(key=lambda x: x[0])
    items = [it for _, it in indexed_items]

    # 1) 按赛道范式聚类 + 生成同赛道横向 PK 结论
    group_map: dict[str, dict[str, Any]] = {}
    for it in items:
        pid = it["paradigm_id"]
        if pid not in group_map:
            group_map[pid] = {
                "paradigm_id": pid,
                "paradigm_name": it["paradigm_name"],
                "short_tag": it["paradigm_short_tag"],
                "items": [],
            }
        group_map[pid]["items"].append(it)

    groups_out: list[dict[str, Any]] = []
    for g in group_map.values():
        g["pk_summary"] = build_sector_pk_summary(g["items"])
        groups_out.append(g)

    # 2) 按四象限定位聚类（对客 L1 地图）
    quad_order = [
        "dividend_fortress",
        "value_quality",
        "paradigm_shift_game",
        "high_yield_trap_check",
        "hk_peg_watch",
        "quality_watch",
        "turnaround_check",
        "growth_new",
    ]
    quad_map: dict[str, dict[str, Any]] = {}
    for it in items:
        q_info = (it.get("valuation_anchors") or {}).get("quadrant") or {
            "id": "quality_watch",
            "label": "核心标的 · 中枢/偏高观察区",
            "desc": "",
        }
        qid = q_info["id"]
        if qid not in quad_map:
            quad_map[qid] = {
                "id": qid,
                "label": q_info["label"],
                "desc": q_info["desc"],
                "items": [],
            }
        quad_map[qid]["items"].append(it)
    quadrants_out = [quad_map[qid] for qid in quad_order if qid in quad_map]

    low_cnt = sum(1 for x in items if (x.get("valuation_anchors") or {}).get("watermark_code") == "low")
    mid_cnt = sum(1 for x in items if (x.get("valuation_anchors") or {}).get("watermark_code") == "mid")
    high_cnt = sum(1 for x in items if (x.get("valuation_anchors") or {}).get("watermark_code") == "high")
    new_cnt = sum(1 for x in items if (x.get("valuation_anchors") or {}).get("watermark_code") == "new_sample")
    paradigm_shift_cnt = sum(1 for x in items if (x.get("valuation_anchors") or {}).get("watermark_code") == "paradigm_shift")
    hk_px_only_cnt = sum(1 for x in items if (x.get("valuation_anchors") or {}).get("watermark_code") == "hk_px_only")
    data_gap_cnt = sum(1 for x in items if (x.get("valuation_anchors") or {}).get("watermark_code") == "data_gap")

    return clean_json({
        "ok": True,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(items),
        "a_count": sum(1 for x in items if x["market"] == "A"),
        "hk_count": sum(1 for x in items if x["market"] == "HK"),
        "summary_counts": {
            "low": low_cnt,
            "mid": mid_cnt,
            "high": high_cnt,
            "new_sample": new_cnt,
            "paradigm_shift": paradigm_shift_cnt,
            "hk_px_only": hk_px_only_cnt,
            "data_gap": data_gap_cnt,
        },
        "items": items,
        "groups": groups_out,
        "quadrants": quadrants_out,
        "unresolved": unresolved,
        "ai_available": llm.available("stock_research_digest"),
        "compliance_footer": DEFAULT_RESEARCH_COMPLIANCE_FOOTER,
    })


def generate_stock_deep_ai_digest(items: list[dict[str, Any]], custom_focus: str = "") -> dict[str, Any]:
    """L3 买方红蓝对抗 AI 深度提炼：融合反向隐含预期 + 健康度排雷 + 外部资讯线索，打破 AI 自我闭环。"""
    if not items:
        raise ValueError("缺少待分析标的列表")
    if not llm.available("stock_research_digest"):
        raise llm.LLMError("尚未配置 AI 模型 Key，请先在系统设置中完成配置")

    compact_rows = []
    for it in items[:25]:
        va = it.get("valuation_anchors") or {}
        tr = it.get("trends") or {}
        ua = it.get("user_assumption") or {}
        rev_exp = va.get("reverse_expectation") or {}
        ext_news = [
            f"[{n.get('pub_time') or ''}] {n.get('title') or ''}：{n.get('snippet') or ''}"[:140]
            for n in (it.get("external_evidence") or [])[:4]
        ]
        dfund = it.get("deep_fundamentals") or {}
        b_canvas = dfund.get("business_canvas") or {}
        i_ctx = dfund.get("industry_context") or {}
        t_audit = dfund.get("three_stmt_audit") or {}
        compact_rows.append({
            "canonical": it.get("canonical"),
            "name": it.get("name"),
            "market": it.get("market"),
            "currency": it.get("currency"),
            "paradigm": it.get("paradigm_short_tag"),
            "quadrant": (va.get("quadrant") or {}).get("label"),
            "ai_focus": it.get("ai_focus"),
            "price": it.get("price"),
            "quick_anchor": va.get("quick_anchor"),
            "trend": f"{tr.get('trend_label')}（{tr.get('trend_detail')}）",
            "quality_grade": tr.get("quality_grade"),
            "quality_note": tr.get("quality_note"),
            "history_valid": va.get("history_valid"),
            "paradigm_shift_triggered": va.get("paradigm_shift_triggered"),
            "reverse_expectation": {
                "mid_implied_change_pct": rev_exp.get("mid_implied_change_pct"),
                "pricing_tone": rev_exp.get("pricing_tone"),
                "summary": rev_exp.get("summary"),
            } if rev_exp else None,
            "health_checks": [
                f"{hc.get('label')}:{hc.get('value')}({hc.get('status')}-{hc.get('note')})"
                for hc in (va.get("health_checks") or [])
            ],
            "deep_fundamentals_f10": {
                "business_model_tag": b_canvas.get("business_model_tag"),
                "top_products": [
                    f"{p.get('name')} 占营收{p.get('rev_ratio_pct')}%/毛利{p.get('gross_margin_pct')}%"
                    for p in (b_canvas.get("products") or [])[:3]
                ],
                "overseas_ratio_pct": b_canvas.get("overseas_ratio_pct"),
                "macro_bucket_bias": f"{i_ctx.get('macro_bucket')}:{i_ctx.get('macro_bias')}" if i_ctx else None,
                "fcf": t_audit.get("fcf"),
                "contract_liab": t_audit.get("contract_liab"),
                "net_cash": t_audit.get("net_cash"),
                "rd_intensity": t_audit.get("rd_intensity"),
                "holders_summary": (t_audit.get("holders") or {}).get("summary"),
                "unlocks_summary": (t_audit.get("unlocks") or {}).get("summary"),
            } if dfund else None,
            "implied_expectation": va.get("implied_expectation_text"),
            "red_flags": [rf["text"] for rf in (it.get("red_flags") or [])],
            "external_evidence": ext_news,
            "advisor_note": ua.get("custom_catalyst") or ua.get("custom_verdict") or "",
        })

    sys_prompt = (
        "你是一位资深买方投研总监兼私行持牌投顾，正在为高净值客户做【红蓝对抗式】个股基本面验真。\n"
        "严格遵守以下铁律：\n"
        "1. 合规红线：绝对禁止使用'建议买入'、'目标价XX元'、'抄底'、'稳赚'等违规荐股词；用'当前股价隐含的盈利预期'、'现金流覆盖度'、'赔率与证伪线'替代。\n"
        "2. 严禁自我闭环：绝不能只看到低 PE/低分位就无脑唱多！必须优先解释【市场为什么给这个低倍数/高倍数】（market_pricing_why），并结合 health_checks（净现比/派息现金覆盖率/资产负债率）与 external_evidence（外部最新资讯线索）给出针锋相对的多空红蓝对抗。\n"
        "3. 范式切换与熔断纪律：若 history_valid 为 false 或 paradigm_shift_triggered 为 true，严禁引用历史分位，必须基于 reverse_expectation（同业稳态反向隐含预期）拆解市场正在定价怎样的业绩变化。\n"
        "4. 每只标的必须给出具体的【核心赌注 core_bet】与【硬核证伪线 falsification_line】（例如：若下季同店增速跌破X%或净现比持续<0.5x则逻辑证伪）。\n"
        "5. client_reply_draft 严禁写成逐个报菜名的流水账！必须按【私行顾问三段式节奏】撰写：\n"
        "   - 第一段（3句话定调组合格局）：区分真实高股息防线、稳健低估、范式切换/高息待验博弈标的的分布与共性；\n"
        "   - 第二段（挑 3~4 只反差最大的标的拆透红蓝对抗）：讲清“市场在怕什么、当下股价隐含了多悲观/多乐观的预期、核心看什么证伪指标”；\n"
        "   - 第三段（自然互动钩子 + 合规风险提示）：温和询问客户最想优先深挖哪 2~3 只标的的单票白盒测算。\n"
        "返回严格 JSON：{\n"
        '  "stocks": {\n'
        '    "<canonical>": {\n'
        '      "one_liner": "对客1句话核心判断（不超过28字，讲清质地+当前价格隐含预期）",\n'
        '      "market_pricing_why": "先回答市场为什么给当下这个估值倍数（1~2句话，直指市场核心担忧或溢价来源）",\n'
        '      "bull_points": ["多头红方核心论据1（基于真实数据或外部线索）", "多头论据2"],\n'
        '      "bear_points": ["空头蓝方核心质疑1（直击现金流/存货/增速换挡/行业周期痛点）", "空头质疑2"],\n'
        '      "core_bet": "当下博弈的唯一核心赌注（1句话）",\n'
        '      "falsification_line": "逻辑证伪线：出现什么可观测财务/经营信号即说明逻辑破产（1句话）",\n'
        '      "business_model": "1句话核心商业模式",\n'
        '      "moat_points": ["护城河1", "护城河2"],\n'
        '      "core_contradiction": "当下基本面与估值的核心矛盾（1句话）",\n'
        '      "watch_metrics": ["下季唯一必盯指标1", "指标2"]\n'
        "    }\n"
        "  },\n"
        '  "client_reply_draft": "按私行顾问三段式节奏撰写的微信回复底稿"\n'
        "}"
    )
    user_prompt = json.dumps(
        {"custom_focus": custom_focus.strip(), "stocks": compact_rows},
        ensure_ascii=False,
    )

    parsed, model_tag = llm.chat_json(
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        scene="stock_research_digest",
        temperature=0.25,
        max_tokens=4000,
    )
    if not isinstance(parsed, dict):
        parsed = {}
    reply_txt = str(parsed.get("client_reply_draft") or "").strip()
    comp = check_advisor_compliance(reply_txt) if reply_txt else {"passed": True, "hits": []}
    num_audit = audit_ai_reply_numbers(reply_txt, items) if reply_txt else {"passed": True, "checked_count": 0, "unverified": []}
    return {
        "ok": True,
        "stocks": parsed.get("stocks") or {},
        "client_reply_draft": reply_txt,
        "compliance": comp,
        "number_audit": num_audit,
        "model": model_tag or "",
    }
