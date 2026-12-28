"""全站通用「数据质检哨兵（Runtime Watchdog）」模块。

职责：
1. 在数据交付给前端前自动体检，捕获 `0.00%` 清零、竞价单点、时间穿越、量能暴走、接口限流降级、模板缺段等硬伤；
2. 输出全站统一协议 `{status, checked_at, module, checked_count, checked_items, warnings}`，供通用前端 `<WatchdogBanner />` 展示；
3. 当前率先覆盖「盘前速递」与「盘中看盘驾驶舱」，后续任意新模块只需新增 `audit_xxx()` 即可快速接入。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any


def _finalize_report(
    module: str,
    checked_items: list[str],
    warnings: list[dict[str, str]],
) -> dict[str, Any]:
    has_error = any(w.get("level") == "error" for w in warnings)
    status = "error" if has_error else ("warn" if warnings else "ok")
    return {
        "status": status,
        "checked_at": datetime.now().strftime("%H:%M:%S"),
        "module": module,
        "checked_count": len(checked_items),
        "checked_items": checked_items,
        "warnings": warnings,
    }


def audit_morning_brief(ws: dict[str, Any]) -> dict[str, Any]:
    """盘前速递数据质量体检。"""
    checked_items = [
        "外盘与港股分时轨迹完整性",
        "上一交易日行业领涨/领跌非零校验",
        "昨夜今晨资讯数量与时间/来源溯源",
        "微信话术定调与观察信号完整性",
    ]
    warnings: list[dict[str, str]] = []
    today_str = str(ws.get("today_date") or "")

    # 1. 港股/外盘分时检查
    intraday = ws.get("overseas_intraday") or []
    hk_items = [x for x in intraday if str(x.get("code") or "").startswith("hk")]
    if len(hk_items) < 2:
        warnings.append({
            "code": "hk_intraday_missing",
            "level": "warn",
            "title": "港股分时指数数量不足",
            "detail": f"当前仅获取到 {len(hk_items)} 个港股指数（恒指/恒科），可能受网络波动影响。",
            "auto_action": "请稍后点击「刷新外盘分时与要闻」重试。",
        })
    else:
        for hk in hk_items:
            pts = hk.get("points") or []
            s_date = str(hk.get("session_date") or "")
            if len(pts) < 2:
                warnings.append({
                    "code": f"hk_single_point:{hk.get('code')}",
                    "level": "warn",
                    "title": f"{hk.get('name')} 暂无完整分时轨迹",
                    "detail": "当前接口处于盘前竞价切换瞬间且暂无历史缓存走势。",
                    "auto_action": "09:30 港股正式开盘后将自动恢复实时分时曲线。",
                })
            elif s_date and today_str and s_date < today_str and datetime.now().strftime("%H:%M") >= "09:15" and datetime.now().strftime("%H:%M") < "09:35":
                warnings.append({
                    "code": f"hk_auction_fallback:{hk.get('code')}",
                    "level": "warn",
                    "title": f"{hk.get('name')} 处于盘前竞价切换期",
                    "detail": f"今日新交易日尚未连续成交，当前展示的是 {s_date} 收盘完整走势。",
                    "auto_action": "已自动回退上一交易日有效曲线，09:30 开盘后自动切回今日实时。",
                })

    # 2. 昨日行业领涨/领跌非零检查
    ind_rank = (ws.get("yesterday_snapshot") or {}).get("industry_rank") or {}
    ind_top = ind_rank.get("top") or []
    ind_bot = ind_rank.get("bottom") or []
    if not ind_top or not any(abs(float(x.get("pct") or 0)) > 0.01 for x in ind_top):
        warnings.append({
            "code": "industry_rank_zero",
            "level": "error",
            "title": "上一交易日行业领涨/领跌数据为空或全为 0.00%",
            "detail": "同花顺实时行业接口可能处于早盘集合竞价重置期，且未命中昨日复盘记录。",
            "auto_action": "已拦截 0.00% 脏数据缓存，请在 09:30 后刷新或先执行一次昨日盘后复盘。",
        })
    elif not ind_bot:
        warnings.append({
            "code": "industry_bottom_missing",
            "level": "warn",
            "title": "回调行业板块列表为空",
            "detail": "未获取到上一交易日领跌前四行业数据。",
            "auto_action": "可点击刷新重试，不影响其余模块使用。",
        })

    # 3. 新闻资讯与溯源检查
    news_list = ws.get("overnight_news") or []
    if not news_list:
        warnings.append({
            "code": "overnight_news_empty",
            "level": "warn",
            "title": "昨夜今晨精选资讯为空",
            "detail": "当前时间窗口内未匹配到符合标准的政策与产业电报。",
            "auto_action": "可点击刷新补拉双源电报，或使用「+ 补充自备线索」手动加入。",
        })
    else:
        missing_trace = [n for n in news_list if not n.get("source") or not n.get("pub_time")]
        if missing_trace:
            warnings.append({
                "code": "news_trace_incomplete",
                "level": "warn",
                "title": f"有 {len(missing_trace)} 条资讯缺少时间或来源溯源",
                "detail": "部分条目未携带完整的 pub_time 或 source 字段。",
                "auto_action": "请在发送前核对对应条目出处。",
            })

    # 4. 微信话术黄金三段式（阶段定调 / 核心变量 / 观察信号）结构检查
    wechat_txt = (ws.get("drafts") or {}).get("wechat_short") or ""
    has_verdict = "盘面阶段定调" in wechat_txt or "当前盘面定调" in wechat_txt
    has_watch = "关键观察" in wechat_txt or "观察与应对路标" in wechat_txt
    has_new_structure = has_verdict and has_watch
    has_legacy_structure = "今日三态观察锚点" in wechat_txt
    if not (has_new_structure or has_legacy_structure):
        warnings.append({
            "code": "wechat_anchor_missing",
            "level": "warn",
            "title": "微信直接复制话术缺少盘面定调与观察路标段落",
            "detail": "当前文本中未检测到完整的「🎯 当前盘面定调」与「👀 观察与应对路标」段落。",
            "auto_action": "建议刷新工作台或重新点击 AI 定制生成。",
        })

    return _finalize_report("morning_brief", checked_items, warnings)


def audit_intraday_cockpit(data: dict[str, Any]) -> dict[str, Any]:
    """盘中看盘驾驶舱数据质量体检。"""
    checked_items = [
        "盘中快报催化时间门禁校验",
        "成交量能预估合理性与脉冲检查",
        "快报定调徽章与四大指数方向一致性",
        "全市场涨跌分布可用性",
    ]
    warnings: list[dict[str, str]] = []

    brief = data.get("instant_brief") or {}
    curve_date = str(brief.get("curve_date") or data.get("curve_date") or "")
    snap_time = str(brief.get("snapshot_time") or "15:00")
    cutoff = f"{curve_date} {snap_time}:59" if curve_date and len(snap_time) >= 5 else ""

    # 1. 快报催化时间门禁核验
    catalysts = brief.get("news_catalysts") or []
    if cutoff:
        future_cats = [c for c in catalysts if str(c.get("pub_time") or "") > cutoff]
        if future_cats:
            warnings.append({
                "code": "catalyst_time_leak",
                "level": "error",
                "title": f"发现 {len(future_cats)} 条超前于 {snap_time} 的催化线索",
                "detail": f"快报时间锚点为 {snap_time}，但检测到发布时间晚于 {cutoff} 的消息。",
                "auto_action": "请点击右上角「刷新实时数据」强制重清缓存。",
            })

    # 2. 量能预估合理性检查
    vp = (data.get("five_gauges") or {}).get("volume_pulse") or {}
    vol_diff_pct = vp.get("vol_diff_pct")
    est_yi = vp.get("est_full_day_yi")
    if est_yi is None:
        warnings.append({
            "code": "volume_est_missing",
            "level": "warn",
            "title": "全天成交额预估缺失",
            "detail": "未能获取实时指数成交额或昨日基准成交额。",
            "auto_action": "请稍后刷新实时数据。",
        })
    elif vol_diff_pct is not None and (float(vol_diff_pct) > 65 or float(vol_diff_pct) < -55):
        warnings.append({
            "code": "volume_est_extreme",
            "level": "warn",
            "title": f"盘中量能预估偏离幅度较大（{float(vol_diff_pct):+.1f}%）",
            "detail": f"当前预估全天 {est_yi} 亿，相对昨日变动超过常规波动阈值。",
            "auto_action": "若处于早盘前 15 分钟脉冲期，请结合实际已成交额与昨日同期参考。",
        })

    # 3. 定调徽章与四大指数方向一致性检查
    badge_txt = str((brief.get("verdict_badge") or {}).get("text") or "")
    indices_bar = data.get("indices_bar") or []
    neg_cnt = sum(1 for x in indices_bar[:4] if x.get("pct") is not None and float(x["pct"]) < 0)
    if "权重普涨" in badge_txt and neg_cnt >= 3:
        warnings.append({
            "code": "badge_index_mismatch",
            "level": "error",
            "title": "快报定调徽章与四大指数方向不一致",
            "detail": f"当前 {neg_cnt} 个主要宽基指数收绿，但徽章仍标注为「{badge_txt}」。",
            "auto_action": "请点击「刷新实时数据」重新校验徽章。",
        })

    # 4. 全市场快照可用性
    breadth = data.get("breadth") or {}
    if not breadth.get("available"):
        warnings.append({
            "code": "breadth_unavailable",
            "level": "warn",
            "title": "全市场 9 档涨跌幅分布暂不可用",
            "detail": "全市场实时快照接口可能处于限流冷却中。",
            "auto_action": "已自动降级使用同花顺行业汇总统计涨跌家数。",
        })

    return _finalize_report("intraday_cockpit", checked_items, warnings)


def audit_news_feed(feed: dict[str, Any]) -> dict[str, Any]:
    """市场资讯与公告中心数据质量体检。"""
    checked_items = [
        "多源电报与公告通道连通性",
        "资讯归档数量与时间鲜度校验",
        "条目来源与发布时间溯源完整性",
    ]
    warnings: list[dict[str, str]] = []

    channels = feed.get("channels") or []
    degraded = [c for c in channels if c.get("status") == "degraded"]
    if channels and len(degraded) == len(channels):
        warnings.append({
            "code": "news_all_degraded",
            "level": "error",
            "title": "全部资讯采集通道暂处于降级状态",
            "detail": "财联社、东方财富及巨潮通道本轮均未成功拉取，当前展示已保留的本地历史归档。",
            "auto_action": "请检查网络后点击「立即拉取最新电报/公告」重试。",
        })
    elif degraded:
        names = "、".join(str(c.get("label") or c.get("key")) for c in degraded)
        warnings.append({
            "code": "news_partial_degraded",
            "level": "warn",
            "title": f"部分资讯通道异常（{names}）",
            "detail": "其余正常通道仍在持续补充入库，未受影响；异常通道已保留最近成功数据。",
            "auto_action": "后台轮询将在下个周期自动重试恢复。",
        })

    items = feed.get("items") or []
    if not items:
        warnings.append({
            "code": "news_feed_empty",
            "level": "warn",
            "title": "当前筛选条件下资讯列表为空",
            "detail": "可能是本地尚无归档或筛选条件过窄。",
            "auto_action": "可放宽筛选或点击「立即拉取最新电报/公告」。",
        })
    else:
        missing_trace = [it for it in items[:30] if not it.get("pub_time") or not it.get("source")]
        if missing_trace:
            warnings.append({
                "code": "news_missing_trace",
                "level": "warn",
                "title": f"检测到 {len(missing_trace)} 条资讯缺少时间或来源",
                "detail": "部分消息记录的 pub_time 或 source 字段为空。",
                "auto_action": "请核对对应条目原文链接。",
            })

    return _finalize_report("news_feed", checked_items, warnings)


def audit_macro_panel(overview: dict[str, Any]) -> dict[str, Any]:
    """宏观流动性与红利白盒面板数据质量体检。"""
    checked_items = [
        "沪深300 ERP 股债性价比模型可用性",
        "10年期国债与中美利差基准校验",
        "宏观四维计分卡与两融微观活水完整性",
        "红利白盒体检池数据可用性",
    ]
    warnings: list[dict[str, str]] = []

    erp = overview.get("erp_model") or {}
    if not erp.get("available"):
        warnings.append({
            "code": "macro_erp_unavailable",
            "level": "warn",
            "title": "沪深300 ERP 5年走廊暂不可用",
            "detail": "沪深300历史PE或中债10年国债序列未完整拉取。",
            "auto_action": "请点击右上角「重算全部白盒指标」重试。",
        })

    summary = overview.get("summary") or {}
    if summary.get("cn_10y") is None:
        warnings.append({
            "code": "macro_bond_missing",
            "level": "error",
            "title": "中国 10 年期国债收益率缺失",
            "detail": "无风险利率总锚缺失将影响 ERP 与红利利差定价。",
            "auto_action": "请稍后点击重算刷新宏观数据源。",
        })

    scorecard = overview.get("scorecard") or []
    empty_cards = [c.get("name") for c in scorecard if c.get("latest") in (None, "", "--")]
    if len(empty_cards) >= 3:
        warnings.append({
            "code": "macro_scorecard_gaps",
            "level": "warn",
            "title": f"宏观计分卡有 {len(empty_cards)} 项指标暂缺最新值",
            "detail": f"缺失项包括：{'、'.join(str(x) for x in empty_cards[:4])}。",
            "auto_action": "可能受部分统计接口波动影响，可稍后重算。",
        })

    div_stocks = (overview.get("dividend_panel") or {}).get("stocks") or []
    if not div_stocks:
        warnings.append({
            "code": "macro_dividend_empty",
            "level": "warn",
            "title": "红利白盒体检池为空",
            "detail": "未能计算红利标的实时股息率与利差分位。",
            "auto_action": "请检查自选池或点击重算刷新。",
        })

    return _finalize_report("macro_panel", checked_items, warnings)


def audit_market_review(data: dict[str, Any]) -> dict[str, Any]:
    """盘后复盘与对客写作数据质量体检。"""
    checked_items = [
        "六大核心指数收盘与两市成交额合理性",
        "全市场涨跌家数与涨跌停池非空校验",
        "同花顺领涨/领跌行业板块非零核验",
        "宽基 ETF 份额数据鲜度与对客定调结构校验",
    ]
    warnings: list[dict[str, str]] = []
    date_str = str(data.get("date") or "")
    is_open = bool((data.get("market_status") or {}).get("is_market_open"))

    # 1. 核心指数与两市成交额校验
    indices = data.get("indices") or []
    if len(indices) < 6:
        warnings.append({
            "code": "review_indices_incomplete",
            "level": "error" if not indices else "warn",
            "title": f"核心指数数量不足（当前 {len(indices)}/6 个）",
            "detail": "部分宽基指数快照未返回，对客复盘长卡指数栏可能显示不全。",
            "auto_action": "请点击右上角「刷新大盘数据」重新拉取。",
        })

    tot_yi = data.get("total_turnover_yi")
    if tot_yi is None or float(tot_yi) <= 0:
        warnings.append({
            "code": "review_turnover_missing",
            "level": "error",
            "title": "沪深两市总成交额缺失",
            "detail": "未能从指数快照合成有效两市成交额。",
            "auto_action": "请点击「刷新大盘数据」重算。",
        })
    elif not is_open and float(tot_yi) < 3500:
        warnings.append({
            "code": "review_turnover_abnormal_low",
            "level": "warn",
            "title": f"收盘两市成交额偏低（{tot_yi} 亿）",
            "detail": "当前并非盘中早段，但总成交额显著低于常规全天水平，可能是盘中残留快照。",
            "auto_action": "建议点击「刷新大盘数据」同步收盘定格数据。",
        })

    # 2. 涨跌家数与涨跌停池检查
    breadth = data.get("breadth") or {}
    up_dn_sum = int(breadth.get("up") or 0) + int(breadth.get("down") or 0)
    if up_dn_sum < 1000:
        warnings.append({
            "code": "review_breadth_missing",
            "level": "error",
            "title": "全市场涨跌家数统计异常",
            "detail": f"当前涨跌合计仅 {up_dn_sum} 家，赚钱效应接口可能未正常返回。",
            "auto_action": "请点击「刷新大盘数据」重新采集。",
        })

    zt_cnt = int(breadth.get("limit_up") or 0)
    if zt_cnt == 0 and not is_open:
        warnings.append({
            "code": "review_zt_pool_empty",
            "level": "warn",
            "title": "涨停股池与连板阶梯为空（0 家）",
            "detail": "涨停股池接口可能处于限流或指定历史日期暂未归档涨停池。",
            "auto_action": "发送对客长图前请留意连板阶梯栏，或稍后点击刷新重试。",
        })

    # 3. 领涨/领跌行业非零核验
    ind_top = data.get("industry_top") or []
    if not ind_top or not any(abs(float(x.get("pct") or 0)) > 0.01 for x in ind_top):
        warnings.append({
            "code": "review_industry_zero",
            "level": "error",
            "title": "行业板块涨跌幅为空或全为 0.00%",
            "detail": "同花顺行业汇总未返回有效涨跌幅，主线识别可能失真。",
            "auto_action": "请避开 09:15-09:25 竞价重置窗口后点击「刷新大盘数据」。",
        })

    # 4. 宽基 ETF 份额鲜度提示（T-1 披露属正常，滞后过多时提示）
    etf_sum = data.get("etf_flow_summary") or {}
    if not etf_sum.get("available"):
        warnings.append({
            "code": "review_etf_unavailable",
            "level": "warn",
            "title": "宽基 ETF 份额资金摘要暂不可用",
            "detail": "上交所 ETF 规模接口暂未返回，复盘卡已自动切换为文字兜底说明。",
            "auto_action": "不影响大盘复盘主干内容，可稍后在 ETF 标签页刷新。",
        })
    else:
        etf_dt = str(etf_sum.get("latest_date") or "")
        if etf_dt and date_str and etf_dt < date_str:
            # 上交所当日份额通常晚间或次日更新，差距超过 5 天才告警
            try:
                d_gap = (datetime.strptime(date_str, "%Y-%m-%d") - datetime.strptime(etf_dt, "%Y-%m-%d")).days
                if d_gap > 5:
                    warnings.append({
                        "code": "review_etf_stale",
                        "level": "warn",
                        "title": f"宽基 ETF 份额数据停留在 {etf_dt}",
                        "detail": f"距离复盘基准日 {date_str} 已间隔 {d_gap} 天（长假除外）。",
                        "auto_action": "可切换至「宽基 ETF 资金观察」标签页点击刷新补齐。",
                    })
            except Exception:
                pass

    return _finalize_report("market_review", checked_items, warnings)
