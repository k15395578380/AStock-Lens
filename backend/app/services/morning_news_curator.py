"""盘前「昨夜今晨核心资讯」精选与去噪引擎（重构版）：

重点解决：
1. 绝不漏掉核心宏观与政策：建立「国内重要政策 / 美联储与海外央行 / 增长指标 / 通胀指标」四维强白名单，
   短快讯（如 CPI/PMI/GDP/非农/议息结果）一律豁免字数拦截并赋予最高权重。
2. 坚决拦截流水账与噪音：过滤盘中涨停异动、机构口水研报、小公司琐事与纯价格播报。
3. 多源互补 + 单次高精准精选：聚合财联社、东方财富、同花顺快讯、央视官方要闻与宏观经济指标日历，
   宁缺毋滥，只输出真正影响今日开盘的核心硬核资讯，每条带清晰分类与 A 股映射方向。
"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import json
import logging
import re
import threading
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import desc, select

from ..db import NewsItem, SessionLocal, get_setting, set_setting
from . import cache, llm
from .market_calendar import is_trade_date, latest_trade_date
from .news_service import poll_telegraph_news
from .news_sources_adapter import fetch_extra_curated_sources
from .utils import extract_json_safely

log = logging.getLogger(__name__)

_morning_inflight: set[str] = set()
_morning_inflight_lock = threading.Lock()

# 四维核心白名单
DOMESTIC_POLICY_KWS = (
    "国务院", "政治局", "中央经济工作", "全国金融工作", "央行", "人民银行", "证监会",
    "发改委", "财政部", "工信部", "商务部", "金融监管总局", "外汇局", "国资委",
    "降准", "降息", "LPR", "MLF", "特别国债", "国九条", "印花税", "平准基金",
    "以旧换新", "消费品", "新质生产力", "大规模设备更新", "稳增长", "财政赤字",
)
FED_OVERSEAS_KWS = (
    "美联储", "FOMC", "议息", "利率决议", "点阵图", "鲍威尔", "联储", "褐皮书",
    "缩表", "美债收益率", "欧洲央行", "日本央行", "特朗普", "关税", "出口管制", "实体清单",
)
GROWTH_INDICATOR_KWS = (
    "GDP", "PMI", "制造业PMI", "非制造业PMI", "财新", "社融", "社会融资", "M2",
    "新增人民币贷款", "工业增加值", "消费品零售", "固定资产投资", "进出口", "贸易顺差",
    "非农", "失业率", "初请失业金", "ADP", "耐用品订单", "零售销售",
)
INFLATION_INDICATOR_KWS = (
    "CPI", "PPI", "PCE", "核心PCE", "核心CPI", "通胀", "物价指数",
)
INDUSTRY_EVENT_KWS = (
    "华为", "昇腾", "鸿蒙", "英伟达", "NVIDIA", "特斯拉", "FSD", "苹果", "OpenAI", "微软", "谷歌", "Meta",
    "光刻", "ASML", "半导体", "芯片", "算力", "液冷", "光模块", "服务器", "大模型", "人形机器人", "机器人",
    "光伏", "硅料", "储能", "固态电池", "锂电", "新能源车", "智驾", "自动驾驶",
    "航展", "商业航天", "低空经济", "军工", "创新药", "黄金储备", "央行购金", "融资余额", "融资保证金",
    "发布会", "大会", "开幕", "峰会", "法案", "制裁", "断供", "涨价", "减产", "限产", "停产", "招标", "23小时",
)

ALL_CORE_EXEMPT_KWS = (
    DOMESTIC_POLICY_KWS + FED_OVERSEAS_KWS + GROWTH_INDICATOR_KWS + INFLATION_INDICATOR_KWS + INDUSTRY_EVENT_KWS
)

FORBIDDEN_CLIENT_NEWS_PATTERNS = (
    r"【财联社早知道】",
    r"【风口研报",
    r"【盘中宝】",
    r"【九点特供】",
    r"【狙击龙虎榜】",
    r"【电报解读】",
    r"【财联社VIP",
    r"【公告全知道】",
    r"这家公司",
    r"\d+天\d+板",
    r"股票交易异常波动",
    r"多股涨停",
    r"涨停潮",
    r"跌停",
    r"连板",
    r"早盘",
    r"午盘",
    r"午后",
    r"尾盘",
    r"盘中拉升",
    r"盘中异动",
    r"年度策略会",
)

REHASHED_OPINION_PATTERNS = (
    r"机构称",
    r"机构认为",
    r"机构指出",
    r"分析师认为",
    r"分析师指出",
    r"策略会",
    r"研报指出",
    r"券商认为",
    r"专家解读",
    r"分析人士",
)


def _clean_prefix(text: str) -> str:
    txt = (text or "").strip()
    txt = re.sub(r"^【(?!宏观数据)[^】]{4,80}】\s*", "", txt)
    txt = re.sub(r"^(?:财联社|证券时报|上证报|中证报|央视新闻|新华社)?\s*\d{0,2}月?\d{0,2}日?电[，,:：]?\s*", "", txt)
    return txt.strip()


def _prev_trade_date(ref_date_str: str) -> str:
    dt = datetime.strptime(ref_date_str, "%Y-%m-%d")
    for offset in range(1, 30):
        cand = (dt - timedelta(days=offset)).strftime("%Y-%m-%d")
        if is_trade_date(cand):
            return cand
    return (dt - timedelta(days=1)).strftime("%Y-%m-%d")


def _next_trade_date(ref_date_str: str) -> str:
    dt = datetime.strptime(ref_date_str, "%Y-%m-%d")
    for offset in range(1, 30):
        cand = (dt + timedelta(days=offset)).strftime("%Y-%m-%d")
        if is_trade_date(cand):
            return cand
    return (dt + timedelta(days=1)).strftime("%Y-%m-%d")


def _compute_overnight_windows(now: datetime | None = None) -> tuple[tuple[str, str], tuple[str, str]]:
    """严格按交易日历计算『昨夜今晨』窗口：上一交易日 15:00:00 ～ 下一交易日 09:00:00（天然跨周末与长假）。"""
    now = now or datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    hm = now.hour * 60 + now.minute

    if is_trade_date(today_str):
        if hm >= 15 * 60:
            nxt = _next_trade_date(today_str)
            prv = _prev_trade_date(today_str)
            return (
                (f"{today_str} 15:00:00", f"{nxt} 09:00:00"),
                (f"{prv} 15:00:00", f"{today_str} 09:00:00"),
            )
        prv = _prev_trade_date(today_str)
        prv2 = _prev_trade_date(prv)
        return (
            (f"{prv} 15:00:00", f"{today_str} 09:00:00"),
            (f"{prv2} 15:00:00", f"{prv} 09:00:00"),
        )

    last_td = latest_trade_date()
    nxt_td = _next_trade_date(today_str)
    prv_td = _prev_trade_date(last_td)
    return (
        (f"{last_td} 15:00:00", f"{nxt_td} 09:00:00"),
        (f"{prv_td} 15:00:00", f"{last_td} 09:00:00"),
    )


def _in_time_window(pub_time: str, window: tuple[str, str]) -> bool:
    pt = (pub_time or "").strip()
    if len(pt) < 10:
        return False
    if len(pt) == 10:
        pt += " 08:00:00"
    elif len(pt) == 16:
        pt += ":00"
    return window[0] <= pt <= window[1]


def _classify_focus_category(text: str, hint: str = "") -> str:
    low = text.lower()
    if any(k.lower() in low for k in INFLATION_INDICATOR_KWS):
        return "宏观与政策"
    if any(k.lower() in low for k in GROWTH_INDICATOR_KWS):
        return "宏观与政策"
    if any(k.lower() in low for k in INDUSTRY_EVENT_KWS):
        return "产业催化与前瞻"
    if any(k in text for k in FED_OVERSEAS_KWS):
        return "海外与大类资产"
    if any(k in text for k in DOMESTIC_POLICY_KWS) or hint == "国内政策":
        return "宏观与政策"
    if hint == "宏观指标":
        return "宏观与政策"
    return "产业催化与前瞻"


def _is_hard_noise(title: str, body: str) -> bool:
    txt = f"{title} {body}".strip()
    if not txt or len(txt) < 10:
        return True
    for pat in FORBIDDEN_CLIENT_NEWS_PATTERNS:
        if re.search(pat, txt):
            return True

    is_core = any(k.lower() in txt.lower() for k in ALL_CORE_EXEMPT_KWS)
    if is_core:
        return False

    tick_kws = (
        "现货黄金", "现货白银", "纽约期金", "纽约期银", "COMEX", "WTI原油", "布伦特原油",
        "波罗的海干散货", "美元指数", "日内涨", "日内跌", "现报", "失守", "站上",
    )
    if any(k in txt for k in tick_kws) and len(body) < 130:
        return True

    company_noise = ("问询函", "回复函", "减持", "增持", "质押", "辞职", "聘任", "股票交易", "异常波动", "闲置募集资金")
    if any(k in txt for k in company_noise):
        return True

    if len(body) < 50:
        return True
    return False


def _infer_sector_safe(text: str, focus_cat: str) -> str:
    if focus_cat in ("美联储/海外", "通胀指标", "增长指标"):
        if any(k in text for k in ("人工智能", "AI", "算力", "芯片", "半导体")):
            return "海外科技 / 算力产业链"
        if any(k in text for k in ("中国", "社融", "M2", "消费", "制造业PMI", "GDP")):
            return "国内宏观总量 / 顺周期与内需"
        return "海外流动性 / 美债利率与大类资产"

    rules = [
        ("宏观政策 / 货币与财政", DOMESTIC_POLICY_KWS),
        ("半导体 / 算力 / 科技", ("半导体", "芯片", "光刻", "算力", "人工智能", "AI", "大模型", "服务器")),
        ("电力 / 新能源 / 公用", ("核电", "水电", "电力", "电网", "储能", "光伏", "新能源")),
        ("金融 / 高股息红利", ("银行", "保险", "券商", "高股息", "分红", "红利")),
        ("消费 / 医药 / 出行", ("消费", "家电", "汽车", "新能源车", "医药", "创新药", "文旅")),
        ("地产 / 基建 / 周期", ("房地产", "楼市", "基建", "有色", "煤炭", "钢铁", "化工")),
    ]
    matched = [label for label, kws in rules if any(k in text for k in kws)]
    return "；".join(matched[:2]) if matched else "宏观与市场综合"


def _build_clean_title_and_detail(raw_title: str, raw_body: str) -> tuple[str, str]:
    title = _clean_prefix(raw_title)
    body = _clean_prefix(raw_body) or title

    if title.endswith("...") or len(title) < 12:
        first_sent = re.split(r"[。；\n]", body)[0].strip()
        if len(first_sent) >= 12:
            title = first_sent[:52] + ("..." if len(first_sent) > 52 else "")

    detail = body
    if title and detail.startswith(title[:12]) and len(detail) > len(title) + 10:
        rest = detail[len(title):].lstrip("，,。.:：;； ")
        if len(rest) >= 10:
            detail = rest

    if len(detail) > 220:
        detail = detail[:218].rstrip("，,、 ") + "。"
    return title, detail


def _score_candidate(title: str, body: str, level: str, focus_cat: str, source_name: str, in_primary: bool) -> int:
    score = 85 if level == "P1" else 55 if level == "P2" else 25
    if in_primary:
        score += 45

    txt = f"{title} {body}"
    low = txt.lower()
    # 四维均衡提权，不再让宏观单方面碾压重磅产业催化与前瞻事件
    if focus_cat == "宏观与政策":
        score += 95
    elif focus_cat == "海外与大类资产":
        score += 95
    elif focus_cat == "产业催化与前瞻":
        score += 90

    # 有具体前瞻时间节点/大会/数据预期差的额外加分
    if any(k in txt for k in ("发布会", "大会", "开幕", "表决", "法案", "落地", "前瞻", "预期", "环比", "同比")):
        score += 20

    # 官方源仅在包含实质财经/政策/产业关键词时加分，避免非财经常规播报霸榜
    if "官方" in source_name:
        if any(k.lower() in low for k in ALL_CORE_EXEMPT_KWS):
            score += 20
        else:
            score -= 40

    if any(re.search(pat, txt) for pat in REHASHED_OPINION_PATTERNS):
        score -= 55
    if re.search(r"\b(?:60|00|30|68)\d{4}\b", txt):
        score -= 25
    if len(body) >= 80:
        score += 10
    return score


def _is_similar_event(norm_a: str, seen_tokens: list[set[str]]) -> bool:
    """基于中文 2-gram 集合做轻量语义去重，避免同一事件被财联社/东财/同花顺/央视重复刷屏。"""
    clean = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", norm_a)
    if len(clean) < 8:
        return False
    toks = {clean[i : i + 2] for i in range(len(clean) - 1)}
    if not toks:
        return False
    for prev in seen_tokens:
        inter = len(toks & prev)
        union = len(toks | prev)
        if union > 0 and (inter / union) >= 0.45:
            return True
    seen_tokens.append(toks)
    return False


def _collect_candidates(max_pool: int = 50) -> list[dict[str, Any]]:
    primary_win, fallback_win = _compute_overnight_windows()

    with SessionLocal() as s:
        db_rows = (
            s.execute(select(NewsItem).where(NewsItem.kind == "telegraph").order_by(desc(NewsItem.id)).limit(500))
            .scalars()
            .all()
        )

    raw_pool: list[dict[str, Any]] = []
    for r in db_rows:
        raw_pool.append({
            "id": r.id,
            "pub_time": str(r.pub_time or "").strip(),
            "source": str(r.source or "财联社电报").strip(),
            "level": r.level or "P3",
            "sentiment": r.sentiment or "中性",
            "title": str(r.title or "").strip(),
            "content": str(r.content or "").strip(),
            "hint": "",
        })

    # 合并多源适配器实时拉取（同花顺快讯 + 央视官方要闻 + 宏观经济指标日历）
    extra_items = cache.cached("morning:extra_sources_v1", ttl=300, fn=fetch_extra_curated_sources) or []
    synthetic_id = 9_000_000
    for ex in extra_items:
        synthetic_id += 1
        raw_pool.append({
            "id": synthetic_id,
            "pub_time": str(ex.get("pub_time") or "").strip(),
            "source": str(ex.get("source") or "财经快讯").strip(),
            "level": "P1" if ex.get("hint") in ("国内政策", "宏观指标") else "P2",
            "sentiment": "中性",
            "title": str(ex.get("title") or "").strip(),
            "content": str(ex.get("content") or "").strip(),
            "hint": str(ex.get("hint") or ""),
        })

    seen: set[str] = set()
    seen_tokens: list[set[str]] = []
    primary_scored: list[tuple[int, int, dict[str, Any]]] = []
    fallback_scored: list[tuple[int, int, dict[str, Any]]] = []

    for item in raw_pool:
        raw_t = item["title"]
        raw_b = item["content"]
        norm = _clean_prefix(raw_t or raw_b)
        key = re.sub(r"\W+", "", norm)[:16]
        if not key or key in seen:
            continue
        if _is_similar_event(norm[:80], seen_tokens):
            continue
        seen.add(key)

        pt = item["pub_time"]
        in_pri = _in_time_window(pt, primary_win)
        in_fb = _in_time_window(pt, fallback_win)
        if not in_pri and not in_fb:
            continue

        if _is_hard_noise(raw_t, raw_b):
            continue

        full_txt = f"{raw_t} {raw_b}"
        focus_cat = _classify_focus_category(full_txt, item.get("hint", ""))
        sc = _score_candidate(raw_t, raw_b, item["level"], focus_cat, item["source"], in_pri)
        # 过滤低分流水账（未命中任何核心维度且分值过低）
        if sc < 70:
            continue

        title, detail = _build_clean_title_and_detail(raw_t, raw_b)
        node = {
            "id": item["id"],
            "pub_time": pt,
            "source": item["source"],
            "level": item["level"],
            "sentiment": item["sentiment"],
            "focus_category": focus_cat,
            "headline": title,
            "detail": detail,
            "sector": _infer_sector_safe(full_txt, focus_cat),
            "raw_body": _clean_prefix(raw_b)[:320],
        }
        if in_pri:
            primary_scored.append((sc, item["id"], node))
        else:
            fallback_scored.append((sc, item["id"], node))

    primary_scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    fallback_scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    combined = primary_scored if len(primary_scored) >= 6 else (primary_scored + fallback_scored)

    # 分桶均衡召回：避免单一维度（如宏观/官方）把送给 AI 的名额全部占满
    buckets: dict[str, list[dict[str, Any]]] = {
        "产业催化与前瞻": [],
        "宏观与政策": [],
        "海外与大类资产": [],
    }
    for _, _, node in combined:
        cat = node.get("focus_category") or "产业催化与前瞻"
        buckets.setdefault(cat, []).append(node)

    balanced: list[dict[str, Any]] = []
    picked_ids: set[int] = set()
    for quota_cat, quota_n in (("产业催化与前瞻", 16), ("宏观与政策", 14), ("海外与大类资产", 12)):
        for n in buckets.get(quota_cat, [])[:quota_n]:
            if n["id"] not in picked_ids:
                balanced.append(n)
                picked_ids.add(n["id"])
    for _, _, node in combined:
        if len(balanced) >= max_pool:
            break
        if node["id"] not in picked_ids:
            balanced.append(node)
            picked_ids.add(node["id"])
    return balanced[:max_pool]


def _ai_curate_single_pass(candidates: list[dict[str, Any]], limit: int) -> list[dict[str, Any]] | None:
    """单次高精准 AI 精选+质检（替代旧版三岗串行），聚焦国内政策/美联储/增长与通胀指标。"""
    if not candidates or not llm.available():
        return None

    pack = [
        {
            "id": c["id"],
            "t": str(c["pub_time"])[5:16],
            "cat": c["focus_category"],
            "title": str(c["headline"])[:64],
            "b": str(c["raw_body"] or c["detail"])[:110],
        }
        for c in candidates[:24]
    ]
    target_k = min(limit, 12, len(pack))

    sys_prompt = (
        "你是资深买方宏观与产业盘前主编。从候选中挑出真正影响今日 A 股开盘定价的核心资讯"
        f"（最多 {target_k} 条，宁缺毋滥，同事件只留 1 条，剔除小公司琐事/口水研报）。\n"
        "【增量输出规则（极速省 Token）】：不要重复输出原文 title 和 detail，仅输出紧凑 JSON 数组，每条仅含 5 个字段：\n"
        '[{"id":原整数id,"cat":"产业催化与前瞻|宏观与政策|海外与大类资产","sector":"真实A股映射板块(16字内)",'
        '"sentiment":"利好|中性|利空","wp":"18~42字盘前观察点(看什么兑现/防什么误区；无右侧催化留空；禁荐股喊单)"}]'
    )

    try:
        parsed, _ = llm.chat_json(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": json.dumps(pack, ensure_ascii=False, separators=(",", ":"))},
            ],
            scene="morning_news_editor",
            temperature=0.1,
            max_tokens=1400,
            expected_type=list,
            read_timeout=40.0,
        )
    except Exception as e:
        log.warning("盘前资讯 AI 精选降级至白盒规则排序: %s", e)
        return None

    by_id = {int(c["id"]): c for c in candidates}
    out: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for p in parsed:
        if not isinstance(p, dict) or p.get("id") is None:
            continue
        try:
            cid = int(p["id"])
        except (TypeError, ValueError):
            continue
        orig = by_id.get(cid)
        if not orig or cid in seen_ids:
            continue
        seen_ids.add(cid)
        cat_val = str(p.get("cat") or p.get("focus_category") or orig["focus_category"]).strip()
        wp_val = str(p.get("wp") or p.get("watchpoint") or "").strip()
        out.append({
            **orig,
            "focus_category": cat_val,
            "headline": str(p.get("title") or orig["headline"]).strip(),
            "detail": str(p.get("detail") or orig["detail"]).strip(),
            "watchpoint": wp_val,
            "sector": str(p.get("sector") or orig["sector"]).strip(),
            "sentiment": p.get("sentiment") or orig["sentiment"],
            "pub_time": orig["pub_time"],
            "source": orig["source"],
        })
    require_numeric_grounding(out[:limit], candidates)
    return out[:limit]


def _run_morning_curation_sync(limit: int, cache_key: str, win_tag: str, force: bool = False) -> list[dict[str, Any]]:
    if force:
        cache.set("morning:telegraph_sync_v1", None, -1)
        cache.set("morning:extra_sources_v1", None, -1)
    try:
        cache.cached("morning:telegraph_sync_v1", ttl=300, fn=poll_telegraph_news)
    except Exception as e:
        log.debug("盘前电报补拉跳过: %s", e)

    candidates = _collect_candidates(max_pool=40)
    curated = None
    if llm.available(scene="morning_news_editor") and llm.check_scene_daily_quota("morning_news_editor", is_manual=force, consume=True):
        curated = _ai_curate_single_pass(candidates, limit=limit)
    if curated:
        picked_ids = {c["id"] for c in curated}
        rest = [c for c in candidates if c["id"] not in picked_ids]
        final_items = (curated + rest)[:limit]
    else:
        final_items = candidates[:limit]

    for idx, p in enumerate(final_items):
        p["default_selected"] = idx < 5
        p["tags"] = [p.get("focus_category") or "宏观资讯"]

    if final_items:
        # 6 小时稳定缓存（按窗口 + 头部指纹失效，不再每 30 分钟强行过期重跑）
        cache.set(cache_key, final_items, ttl=21600)
        set_setting(f"morning_curated_last:{win_tag}", final_items)
    return final_items


def get_curated_morning_news_with_status(
    limit: int = 30,
    force: bool = False,
    allow_sync_ai: bool = False,
) -> tuple[list[dict[str, Any]], bool]:
    """对外统一入口：按隔夜窗口 + 持久化冻结复用（休市日/无新重磅时 0 LLM 调用）；非强制模式后台异步。"""
    now = datetime.now()
    primary_win, _ = _compute_overnight_windows(now)
    win_tag = primary_win[0][:13].replace(" ", "_")
    # 移除 30 分钟强制过期桶：改用隔夜窗口主指纹，配合 6h TTL 与 SQLite 持久化
    cache_key = f"morning:curated_news:v9:{win_tag}:{limit}"

    if not force:
        cached_items = cache.get(cache_key)
        if isinstance(cached_items, list) and cached_items:
            return cached_items, False
        # 若该隔夜窗口已在 SQLite 有持久化精选结果（例如周末/已开盘后），直接 0ms 复用并回填缓存
        last_valid = get_setting(f"morning_curated_last:{win_tag}")
        if isinstance(last_valid, list) and last_valid:
            # 仅在交易日盘前（07:00-09:25）允许后台刷新一次，其余时段（盘中/收盘/周末）直接冻结 0 调用
            hm = now.hour * 100 + now.minute
            is_premarket_refresh = (now.weekday() < 5) and (700 <= hm <= 925)
            if not is_premarket_refresh:
                cache.set(cache_key, last_valid[:limit], ttl=21600)
                return last_valid[:limit], False

    if allow_sync_ai or force or not llm.available(scene="morning_news_editor"):
        return _run_morning_curation_sync(limit=limit, cache_key=cache_key, win_tag=win_tag, force=force), False

    if not llm.check_scene_daily_quota("morning_news_editor", is_manual=False, consume=False):
        last_valid = get_setting(f"morning_curated_last:{win_tag}")
        if isinstance(last_valid, list) and last_valid:
            return last_valid[:limit], False
        candidates = _collect_candidates(max_pool=limit)
        for idx, p in enumerate(candidates):
            p["default_selected"] = idx < 5
            p["tags"] = [p.get("focus_category") or "宏观资讯"]
        return candidates, False

    with _morning_inflight_lock:
        should_spawn = cache_key not in _morning_inflight
        if should_spawn:
            _morning_inflight.add(cache_key)

    if should_spawn:
        def _bg() -> None:
            try:
                _run_morning_curation_sync(limit=limit, cache_key=cache_key, win_tag=win_tag, force=False)
            except Exception as e:
                log.debug("盘前资讯后台 AI 精选异常: %s", e)
            finally:
                with _morning_inflight_lock:
                    _morning_inflight.discard(cache_key)

        threading.Thread(target=_bg, daemon=True).start()

    last_valid = get_setting(f"morning_curated_last:{win_tag}")
    if isinstance(last_valid, list) and last_valid:
        return last_valid[:limit], True

    candidates = _collect_candidates(max_pool=limit)
    for idx, p in enumerate(candidates):
        p["default_selected"] = idx < 5
        p["tags"] = [p.get("focus_category") or "宏观资讯"]
    return candidates, True


def get_curated_morning_news(limit: int = 30, force: bool = False) -> list[dict[str, Any]]:
    items, _ = get_curated_morning_news_with_status(limit=limit, force=force, allow_sync_ai=True)
    return items


def _batch_calibrate_sentiments(items: list[dict[str, Any]]) -> None:
    """对未被主精选覆盖的候选项批量做上下文语义级 利好/中性/利空 校准。"""
    if not items or not llm.available():
        return
    pack = [
        {"id": it["id"], "title": it["headline"], "body": (it.get("raw_body") or it.get("detail") or "")[:160]}
        for it in items[:25]
    ]
    sys_prompt = (
        "你是A股宏观与产业分析师，请结合完整上下文（含否定词、宏观预期差、产业传导）判断每条资讯对A股相关板块或整体风险偏好的性质。\n"
        "严格输出 JSON 数组：[{\"id\": 原整数id, \"sentiment\": \"利好\"|\"中性\"|\"利空\"}]，不要输出其他文字。"
    )
    try:
        parsed, _ = llm.chat_json(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": json.dumps(pack, ensure_ascii=False, separators=(',', ':'))},
            ],
            scene="morning_sentiment_calibrate",
            temperature=0.05,
            expected_type=list,
        )
        if isinstance(parsed, list):
            s_map = {int(x["id"]): str(x["sentiment"]).strip() for x in parsed if isinstance(x, dict) and x.get("id") is not None}
            for it in items:
                val = s_map.get(int(it["id"]))
                if val in ("利好", "中性", "利空"):
                    it["sentiment"] = val
    except Exception as e:
        log.debug("盘前补全资讯情绪校准跳过: %s", e)
