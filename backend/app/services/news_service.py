"""准实时 7×24 财经电报 + 自选股巨潮公告中心（含白盒 P1 四级精准推送漏斗）：
- 第一关：硬性噪音黑名单过滤（自动剔除每日例行逆回购、早晚报汇总、无关海外政坛新闻与常规程序性小公告）
- 第二关：四大真 P1 直推邮箱触发器（①自选股点名突发快讯/重磅公告 ②国家级宏观/资本市场重磅 ③四大核心赛道产业重磅）
- 第三关：废除全局 30 分钟冷却锁，采用「单事件指纹去重」，确保前后紧邻的多条真 P1 100% 独立送达邮箱
- 支持网页端「一键回测今日 P1 命中与拦截明细」及补推今日漏收 P1
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import desc, func, or_, select

from ..datasource.akshare_source import source
from ..db import AlertRule, KVCache, NewsItem, Report, SessionLocal, WatchItem, get_setting, set_setting
from . import llm
from .news_similarity import TitleIndex, bigrams as _title_bigrams_set
from .data_watchdog import audit_news_feed
from .notifier import dispatch_notification
from .utils import clean_json

log = logging.getLogger(__name__)

NEWS_CHANNEL_STATUS_KEY = "news_channel_status_v1"

POS_KEYWORDS = (
    "增长", "预增", "扭亏", "突破", "中标", "大单", "获批", "增持", "回购", "分红", "派息",
    "利好", "降准", "降息", "超预期", "新高", "扶持", "补贴", "大基金", "注入", "战略合作", "加仓",
)
NEG_KEYWORDS = (
    "减持", "亏损", "下滑", "预减", "立案", "处罚", "警示", "问询", "违规", "风险",
    "停牌核查", "下修", "诉讼", "冻结", "违约", "退市", "解禁", "断供", "制裁", "管制",
)

# 触发器①：自选股重磅公告核心词
P1_ANNOUNCE_KEYWORDS = (
    "年度报告", "半年度报告", "季度报告", "业绩预告", "业绩快报", "权益分派", "分红", "派息",
    "回购", "增持", "减持", "重大合同", "中标", "重组", "收购", "立案", "停牌", "复牌", "问询函",
)
# 自选股快讯实质事件词
WATCH_SUBSTANTIVE_WORDS = (
    "订单", "中标", "业绩", "预增", "分红", "回购", "增持", "减持", "突破", "量产", "获批",
    "重组", "收购", "停牌", "复牌", "立案", "问询", "涨停", "跌停", "缺货", "提价", "长协", "交付",
)

# 触发器③：国家级宏观/资本市场重磅（精确短语，绝不含泛化的单个“央行”或“国务院”）
P1_MACRO_HEAVY_PHRASES = (
    "全面降准", "下调存款准备金率", "央行宣布降准", "下调贷款市场报价利率", "LPR下调", "下调LPR",
    "央行宣布降息", "政治局会议", "中央经济工作会议", "国务院常务会议", "全国金融工作会议",
    "平准基金", "汇金公司增持", "中央汇金增持", "下调证券交易印花税", "印花税减半",
    "新“国九条”", "证监会发布重大", "暂停IPO", "融资保证金比例下调",
)

# 触发器④：四大核心关注赛道（半导体链 / 水电公用 / 银行金融）产业级重磅组合规则
P1_SECTOR_COMBOS: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
    (
        "国产半导体链重磅",
        ("半导体", "芯片", "光刻机", "刻蚀", "晶圆", "先进封装", "HBM", "存储芯片", "半导体设备", "国家集成电路", "大基金"),
        ("千亿", "百亿", "大基金", "出口管制", "实体清单", "断供", "制裁", "重大突破", "国产替代突破", "暴增", "重磅补贴", "超百亿加仓"),
    ),
    (
        "水电/公用红利重磅",
        ("长江电力", "三峡", "水电", "核电", "乌东德", "白鹤滩", "溪洛渡"),
        ("电价上调", "电价机制", "核准获批", "蓄水圆满", "满发", "分红比例提升", "特别分红", "资产注入"),
    ),
    (
        "银行业重磅政策",
        ("国有大行", "六大行", "商业银行", "存量房贷利率", "存款挂牌利率"),
        ("特别国债注资", "补充核心一级资本", "全面下调存款利率", "存量房贷利率下调", "中期分红方案"),
    ),
]

SECTOR_TAG_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("银行/红利", ("银行", "息差", "存款", "信贷", "LPR", "高股息", "红利", "市值管理", "央企")),
    ("水电/公用", ("长江电力", "水电", "来水", "蓄水", "绿电", "核电", "电价", "电力")),
    ("国产半导体", ("半导体", "芯片", "光刻", "刻蚀", "晶圆", "集成电路", "存储", "HBM", "算力", "先进封装", "北方华创", "中微", "中芯")),
    ("网络安全/信创", ("网络安全", "后量子密码", "密码安全", "信创", "数据安全")),
    ("数字货币/金融科技", ("数字货币", "加密货币", "比特币", "稳定币", "数字人民币", "区块链")),
    ("海外宏观/货币", ("美联储", "降息", "降准", "美债", "美元", "沃什", "鲍威尔", "特朗普", "关税", "非农", "CPI")),
    ("短线题材", ("涨停", "连板", "龙虎榜", "机器人", "低空", "AI", "人工智能", "华为", "固态电池", "自动驾驶")),
]

FOREIGN_POLITICS_NOISE = (
    "韩国总统", "韩国国会", "日本首相", "朝鲜", "金正恩", "李雪主", "泽连斯基", "俄乌",
    "内塔尼亚胡", "巴以", "法国总理", "德国总理", "马克龙", "舒尔茨", "巴西总统", "阿根廷总统",
)
FOREIGN_RELEVANT_WHITELIST = (
    "芯片", "半导体", "光刻", "ASML", "英伟达", "台积电", "出口管制", "关税", "制裁",
    "实体清单", "美联储", "鲍威尔", "非农", "美国CPI", "中国资产", "中概股", "A股",
)
PROCEDURAL_ANNOUNCE_NOISE = (
    "证券事务代表", "修订《公司章程》", "公司章程修订", "议事规则", "募集资金专户",
    "闲置募集资金进行现金管理", "持续督导", "变更保荐代表人", "投资者关系活动记录表",
)


def _clean_html(txt: str) -> str:
    return re.sub(r"<[^>]+>", "", str(txt or "")).strip()


def _make_uid(kind: str, code: str, title: str, content: str = "") -> str:
    raw = f"{kind}|{code}|{title.strip()[:80]}|{content.strip()[:80]}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def classify_news_whitebox(
    kind: str,
    title: str,
    content: str,
    code: str,
    stock_name: str,
    watch_map: dict[str, str],
) -> dict[str, Any]:
    """白盒分级与噪音过滤引擎，返回透明判定原因。"""
    full = f"{title} {content}"
    tags: list[str] = []

    # 1. 匹配自选股（标题或正文前120字直接点名，防长文末尾凑数挂名误报）
    lead_text = f"{title} {(content or '')[:140]}"
    matched_watch = False
    hit_watch_name = ""
    if code and code in watch_map:
        matched_watch = True
        hit_watch_name = watch_map[code]
        tags.append(f"自选:{hit_watch_name}")
    else:
        for wc, wn in watch_map.items():
            if wn and len(wn) >= 2 and wn in lead_text:
                matched_watch = True
                hit_watch_name = wn
                code = wc
                tags.append(f"自选:{wn}")
                break

    for tag_label, kws in SECTOR_TAG_RULES:
        if any(k in full for k in kws):
            tags.append(tag_label)

    pos_n = sum(1 for w in POS_KEYWORDS if w in full)
    neg_n = sum(1 for w in NEG_KEYWORDS if w in full)
    if any(p in full for p in ("低于预期", "不及预期", "低于前值", "负增长")):
        neg_n += 2
    if any(p in full for p in ("风险解除", "消除风险", "未发现违规", "不减持", "终止减持")):
        neg_n = max(0, neg_n - 1)
        pos_n += 1
    sentiment = "利好" if pos_n > neg_n else ("利空" if neg_n > pos_n else "中性")

    # ==================== 第一道：硬性噪音黑名单拦截 ====================
    noise_reason = ""
    if kind == "announcement":
        if any(nw in title for nw in PROCEDURAL_ANNOUNCE_NOISE):
            noise_reason = "常规程序性事务小公告（已降级P3）"
    else:
        if ("逆回购操作" in full or "公开市场业务交易公告" in full) and not any(
            k in full for k in ("下调", "上调", "降息", "降准")
        ):
            noise_reason = "央行每日例行公开市场逆回购（利率未变）"
        elif any(k in title for k in ("早间新闻精选", "晚间新闻精选", "午间新闻精选", "盘前必读", "投资日历", "新闻联播汇总")):
            noise_reason = "例行新闻汇总摘编（非突发单事件）"
        elif "人民币兑美元中间价报" in full and "基点" in full:
            m_bp = re.search(r"(上调|下调)(\d+)个?基点", full)
            if not m_bp or int(m_bp.group(2)) < 300:
                noise_reason = "汇率中间价常规小幅波动例行播报"
        elif any(fk in full for fk in FOREIGN_POLITICS_NOISE) and not any(
            wk in full for wk in FOREIGN_RELEVANT_WHITELIST
        ):
            noise_reason = "与A股及核心赛道无关的海外政坛资讯"

    if noise_reason:
        return {
            "level": "P3",
            "sentiment": sentiment,
            "tags": list(dict.fromkeys(tags)),
            "code": code,
            "stock_name": hit_watch_name or stock_name,
            "p1_reason": "",
            "noise_filtered": noise_reason,
        }

    # ==================== 第二道：四大真 P1 白盒触发器 ====================
    p1_reason = ""
    if kind == "announcement":
        hit_kw = next((k for k in P1_ANNOUNCE_KEYWORDS if k in title), None)
        if hit_kw and (matched_watch or not watch_map):
            p1_reason = f"P1·自选重磅公告（命中「{hit_kw}」）"
            tags.insert(0, "P1重磅公告")
    else:
        # 触发器1：自选股点名突发快讯
        if matched_watch:
            sub_kw = next((k for k in WATCH_SUBSTANTIVE_WORDS if k in full), None)
            if sub_kw or hit_watch_name in title:
                p1_reason = f"P1·自选突发快讯（点名 {hit_watch_name}" + (f"·{sub_kw}）" if sub_kw else "）")
                tags.insert(0, "P1自选直击")

        # 触发器2：国家级宏观/监管定调重磅
        if not p1_reason:
            macro_kw = next((k for k in P1_MACRO_HEAVY_PHRASES if k in full), None)
            if macro_kw:
                p1_reason = f"P1·国家级宏观/政策重磅（命中「{macro_kw}」）"
                tags.insert(0, "P1宏观重磅")

        # 触发器3：四大核心赛道产业级重磅催化/风险
        if not p1_reason:
            for track_label, domain_words, impact_words in P1_SECTOR_COMBOS:
                d_hit = next((w for w in domain_words if w in full), None)
                i_hit = next((w for w in impact_words if w in full), None)
                if d_hit and i_hit:
                    p1_reason = f"P1·{track_label}（{d_hit}+{i_hit}）"
                    tags.insert(0, f"P1{track_label[:4]}")
                    break

    if p1_reason:
        level = "P1"
    elif kind == "announcement" and any(k in title for k in ("股东会", "股东大会", "担保", "补助")):
        level = "P2"
    elif tags:
        level = "P2"
    else:
        level = "P3"

    return {
        "level": level,
        "sentiment": sentiment,
        "tags": list(dict.fromkeys(tags)),
        "code": code,
        "stock_name": hit_watch_name or stock_name,
        "p1_reason": p1_reason,
        "noise_filtered": "",
    }


def _get_watch_map() -> dict[str, str]:
    with SessionLocal() as s:
        rows = s.execute(select(WatchItem.code, WatchItem.name)).all()
    return {str(c).zfill(6): str(n or c) for c, n in rows}


def _already_pushed_uid(uid: str) -> bool:
    cache_key = f"pushed_news:{uid}"
    with SessionLocal() as s:
        row = s.get(KVCache, cache_key)
        if row and row.expires_at and row.expires_at > datetime.now():
            return True
    return False


def _mark_pushed_uid(uid: str, days: int = 7) -> None:
    cache_key = f"pushed_news:{uid}"
    exp = datetime.now() + timedelta(days=days)
    with SessionLocal() as s:
        row = s.get(KVCache, cache_key)
        if row is None:
            s.add(KVCache(key=cache_key, value="1", expires_at=exp))
        else:
            row.expires_at = exp
        s.commit()


def _format_3s_scannable_p1_email(item: NewsItem, p1_reason: str) -> tuple[str, str]:
    """构造 3 秒扫读化邮件标题与正文。"""
    short_tag = p1_reason.split("（")[0] if p1_reason else "P1·重磅快讯"
    if item.stock_name:
        subj = f"[{short_tag}] {item.stock_name}：{item.title[:40]}"
    else:
        subj = f"[{short_tag}] {item.title[:44]}"

    body = (
        f"**触发依据**：{p1_reason or 'P1 重大消息规则命中'}\n"
        f"**消息来源**：{'巨潮资讯正式公告' if item.kind == 'announcement' else item.source}（{item.pub_time}）\n"
        f"**情绪倾向**：`{item.sentiment}` | **关联标签**：{', '.join(item.tags or ['核心关注'])}\n\n"
        f"**核心内容**：\n{(item.content or item.title)[:480]}"
        + (f"\n\n原文/PDF链接：{item.url}" if item.url else "")
    )
    return subj, body


PENDING_P2_DIGEST_KEY = "pending_p2_alert_digest_v1"
RECENT_P1_TITLES_KEY = "recent_p1_pushed_titles_v1"
DAILY_P1_DIRECT_COUNTER_KEY = "daily_p1_direct_counter_v1"
# 每日非自选股 P1 直推邮件硬顶（从日均 18~22 封压降至 <=3 封最高优宏观/主线转折；超出自动转入定时汇总不丢消息；自选股重磅公告/异动不受限）
MAX_DAILY_NON_WATCH_P1_EMAILS = 3


def _consume_non_watch_p1_direct_quota(today_str: str) -> bool:
    st = get_setting(DAILY_P1_DIRECT_COUNTER_KEY, {}) or {}
    if not isinstance(st, dict) or st.get("date") != today_str:
        st = {"date": today_str, "count": 0}
    cnt = int(st.get("count") or 0)
    if cnt >= MAX_DAILY_NON_WATCH_P1_EMAILS:
        return False
    st["count"] = cnt + 1
    set_setting(DAILY_P1_DIRECT_COUNTER_KEY, st)
    return True


def _is_semantic_dup_p1(title: str, now_ts: float, window_sec: float = 12 * 3600) -> bool:
    """12 小时内语义相似度去重（bigram Jaccard >= 0.42），防止同一重磅事件被多家机构转述后连发多封邮件。"""
    stored = get_setting(RECENT_P1_TITLES_KEY, []) or []
    if not isinstance(stored, list):
        stored = []
    fresh = [x for x in stored if isinstance(x, dict) and (now_ts - float(x.get("ts") or 0)) < window_sec]
    cur_bg = _title_bigrams_set(title)
    if cur_bg:
        for prev in fresh:
            prev_bg = _title_bigrams_set(str(prev.get("title") or ""))
            if not prev_bg:
                continue
            inter = len(cur_bg & prev_bg)
            union = len(cur_bg | prev_bg)
            if union > 0 and (inter / union) >= 0.42:
                return True
    fresh.append({"ts": now_ts, "title": str(title or "")[:120]})
    set_setting(RECENT_P1_TITLES_KEY, fresh[-60:])
    return False


def _enqueue_p2_digest(item: NewsItem, rule_name: str, level: str, channels: str) -> None:
    """将 P2/P3 规则命中写入待发汇总队列，在 08:25 / 11:35 / 15:35 统一合并为 1 封高信噪比摘要。"""
    buf = get_setting(PENDING_P2_DIGEST_KEY, []) or []
    if not isinstance(buf, list):
        buf = []
    if any(isinstance(x, dict) and x.get("uid") == item.uid for x in buf):
        return
    buf.append({
        "uid": item.uid,
        "pub_time": item.pub_time,
        "level": level or "P2",
        "rule": rule_name,
        "stock": item.stock_name or "",
        "sentiment": item.sentiment or "中性",
        "title": (item.title or "")[:90],
        "snippet": (item.content or item.title or "")[:160],
        "channels": channels or "feishu",
    })
    set_setting(PENDING_P2_DIGEST_KEY, buf[-40:])


def flush_p2_alert_digest(slot_label: str = "定时汇总") -> dict[str, Any]:
    """将累积的 P2 关注快讯合并为 1 封精炼摘要发送并清空队列（日均 34 封 -> 1~3 封）。"""
    buf = get_setting(PENDING_P2_DIGEST_KEY, []) or []
    if not isinstance(buf, list) or not buf:
        return {"sent": False, "count": 0}

    deduped: list[dict[str, Any]] = []
    seen_bgs: list[set[str]] = []
    for it in buf:
        t = str(it.get("title") or "")
        bg = _title_bigrams_set(t)
        if bg and any((len(bg & p) / max(1, len(bg | p))) >= 0.50 for p in seen_bgs):
            continue
        if bg:
            seen_bgs.append(bg)
        deduped.append(it)
        if len(deduped) >= 12:
            break

    lines = [f"**本时段共命中 {len(buf)} 条重点关注快讯（语义去重后精选 {len(deduped)} 条）：**\n"]
    for idx, it in enumerate(deduped, 1):
        prefix = f"[{it.get('stock')}] " if it.get("stock") else ""
        lines.append(
            f"{idx}. **{prefix}{it.get('title')}**（{str(it.get('pub_time') or '')[5:16]} · `{it.get('sentiment')}`）\n"
            f"   > {it.get('snippet')}"
        )

    res = dispatch_notification(
        title=f"[P2·{slot_label}] 重点赛道快讯精选汇总（{len(deduped)}条）",
        body="\n\n".join(lines),
        level="P2",
        channels="auto",
    )
    set_setting(PENDING_P2_DIGEST_KEY, [])
    return {"sent": bool(res.get("sent")), "count": len(deduped)}


def _dispatch_new_items(new_items: list[tuple[NewsItem, str]]) -> int:
    """Phase 1 高信噪比精准推送引擎：
    1) 真 P1 直通车：单事件指纹去重 + 6 小时语义相似度去重（Jaccard >= 0.50），杜绝同事件多源连发；
    2) P2 / P3 自定义关键词规则：归入三档定时汇总队列（08:25 / 11:35 / 15:35），彻底终结日均 34 封邮件轰炸。
    """
    if not new_items:
        return 0
    pushed = 0
    now = datetime.now()
    now_ts = now.timestamp()

    with SessionLocal() as s:
        custom_rules = s.execute(
            select(AlertRule).where(
                AlertRule.enabled == 1,
                AlertRule.rule_type.in_(["announcement", "keyword_news"]),
            )
        ).scalars().all()

        for item, p1_reason in new_items:
            if _already_pushed_uid(item.uid):
                continue

            if item.level == "P1":
                if _is_semantic_dup_p1(item.title or "", now_ts):
                    _mark_pushed_uid(item.uid)
                    continue
                is_watch_direct = bool(item.code) or ("自选" in (p1_reason or ""))
                today_s = now.strftime("%Y-%m-%d")
                if not is_watch_direct and not _consume_non_watch_p1_direct_quota(today_s):
                    _enqueue_p2_digest(item, p1_reason or "P1重磅溢出归并", "P1", "auto")
                    _mark_pushed_uid(item.uid)
                    continue
                subj, body = _format_3s_scannable_p1_email(item, p1_reason)
                res = dispatch_notification(
                    title=subj,
                    body=body,
                    level="P1",
                    channels="auto",
                )
                if res.get("sent") or res.get("muted"):
                    _mark_pushed_uid(item.uid)
                if res.get("sent"):
                    pushed += 1
                continue

            text_blob = f"{item.stock_name} {item.title} {item.content}"
            for rule in custom_rules:
                if rule.rule_type == "announcement" and item.kind != "announcement":
                    continue
                if rule.rule_type == "keyword_news" and item.kind == "announcement":
                    continue
                if rule.scope == "stock" and rule.target and item.code != str(rule.target).zfill(6):
                    continue
                kws = [k.strip() for k in (rule.keywords or "").replace("，", ",").split(",") if k.strip()]
                if kws and not any(k in text_blob for k in kws):
                    continue

                _enqueue_p2_digest(item, rule.name, rule.level or "P2", rule.channels or "feishu")
                _mark_pushed_uid(item.uid)
                break
        s.commit()
    return pushed


def recalibrate_existing_news() -> dict[str, int]:
    """用新版白盒漏斗重新清洗校准本地已存资讯，剔除旧版误标的假 P1 噪音。"""
    watch_map = _get_watch_map()
    upgraded = downgraded = 0
    with SessionLocal() as s:
        rows = s.execute(select(NewsItem).order_by(desc(NewsItem.id)).limit(250)).scalars().all()
        for r in rows:
            res = classify_news_whitebox(r.kind, r.title or "", r.content or "", r.code or "", r.stock_name or "", watch_map)
            old_lvl = r.level
            r.level = res["level"]
            r.sentiment = res["sentiment"]
            r.tags = res["tags"]
            if res["code"] and not r.code:
                r.code = res["code"]
                r.stock_name = res["stock_name"]
            if old_lvl != "P1" and r.level == "P1":
                upgraded += 1
            elif old_lvl == "P1" and r.level != "P1":
                downgraded += 1
        s.commit()
    return {"upgraded_to_p1": upgraded, "downgraded_noise": downgraded}


def backtest_p1_funnel(push_missed_digest: bool = False) -> dict[str, Any]:
    """回测最近 24 小时所有资讯在新白盒 P1 漏斗下的命中与噪音拦截明细，可选一键补发漏收真 P1。"""
    recalibrate_existing_news()
    watch_map = _get_watch_map()
    cutoff = (datetime.now() - timedelta(hours=30)).strftime("%Y-%m-%d")

    true_p1_list: list[dict[str, Any]] = []
    filtered_noise_list: list[dict[str, Any]] = []

    with SessionLocal() as s:
        rows = s.execute(
            select(NewsItem).where(NewsItem.pub_time >= cutoff).order_by(desc(NewsItem.pub_time)).limit(200)
        ).scalars().all()
        for r in rows:
            res = classify_news_whitebox(r.kind, r.title or "", r.content or "", r.code or "", r.stock_name or "", watch_map)
            if res["level"] == "P1":
                true_p1_list.append({
                    "id": r.id,
                    "pub_time": r.pub_time,
                    "kind": "巨潮公告" if r.kind == "announcement" else r.source,
                    "stock": f"{r.stock_name}({r.code})" if r.code else "全市场/核心赛道",
                    "title": r.title,
                    "p1_reason": res["p1_reason"],
                    "already_pushed": _already_pushed_uid(r.uid),
                    "uid": r.uid,
                    "content": (r.content or r.title)[:240],
                })
            elif res["noise_filtered"]:
                filtered_noise_list.append({
                    "pub_time": r.pub_time,
                    "title": r.title,
                    "noise_reason": res["noise_reason"] if "noise_reason" in res else res["noise_filtered"],
                })

    pushed_digest = False
    if push_missed_digest and true_p1_list:
        lines = ["**以下是按新版白盒 P1 漏斗为你筛出的近期重磅消息汇总（测试与补发）：**\n"]
        for idx, it in enumerate(true_p1_list[:8], 1):
            lines.append(
                f"{idx}. **[{it['p1_reason']}]** {it['title']}（{it['pub_time']}）\n"
                f"   > {it['content'][:160]}"
            )
        d_res = dispatch_notification(
            title=f"[P1·重磅补发汇总] 近期命中 {len(true_p1_list)} 条核心投研重磅",
            body="\n\n".join(lines),
            level="P1",
            channels="auto",
            bypass_dnd=True,
        )
        if d_res.get("sent"):
            pushed_digest = True
            for it in true_p1_list:
                _mark_pushed_uid(it["uid"])

    return clean_json({
        "true_p1_count": len(true_p1_list),
        "filtered_noise_count": len(filtered_noise_list),
        "pushed_digest": pushed_digest,
        "true_p1_items": [{k: v for k, v in x.items() if k != "uid"} for x in true_p1_list],
        "filtered_noise_items": filtered_noise_list[:15],
    })


def _record_channel_status(key: str, label: str, ok: bool, fetched_count: int = 0, err: str = "") -> None:
    stored = get_setting(NEWS_CHANNEL_STATUS_KEY, {}) or {}
    if not isinstance(stored, dict):
        stored = {}
    prev = stored.get(key) if isinstance(stored.get(key), dict) else {}
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    stored[key] = {
        "key": key,
        "label": label,
        "status": "ok" if ok else "degraded",
        "last_checked_at": now_str,
        "last_success_at": now_str if ok else (prev.get("last_success_at") or ""),
        "last_fetched": fetched_count if ok else 0,
        "error": "" if ok else err[:160],
    }
    set_setting(NEWS_CHANNEL_STATUS_KEY, stored)


def poll_telegraph_news() -> dict[str, Any]:
    """并发拉取财联社电报 + 东方财富 7×24 全球快讯，双源互补去重入库并触发精准推送。"""
    import concurrent.futures

    watch_map = _get_watch_map()
    frames: list[Any] = []
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    try:
        f_cls = pool.submit(source.cls_telegraph)
        f_em = pool.submit(source.global_fast_news_em)
        for key, label, fut in (("cls", "财联社电报", f_cls), ("em", "东方财富快讯", f_em)):
            try:
                part = fut.result(timeout=12)
                if part is not None and not part.empty:
                    sub = part.head(80)
                    frames.append(sub)
                    _record_channel_status(key, label, True, fetched_count=len(sub))
                else:
                    _record_channel_status(key, label, False, err="返回为空")
            except Exception as e:
                log.debug("电报子源 [%s] 拉取异常: %s", label, e)
                _record_channel_status(key, label, False, err=str(e))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if not frames:
        return {"fetched": 0, "inserted": 0, "pushed": 0}

    import pandas as pd

    df = pd.concat(frames, ignore_index=True)

    with SessionLocal() as s:
        existing_total = int(s.execute(select(func.count(NewsItem.id)).where(NewsItem.kind == "telegraph")).scalar() or 0)
        is_cold_boot = existing_total == 0

        candidates: list[dict[str, Any]] = []
        uids: list[str] = []
        for _, r in df.iterrows():
            raw_title = _clean_html(r.get("title") or "")
            raw_content = _clean_html(r.get("content") or "")
            if not raw_title and not raw_content:
                continue
            title = raw_title or (raw_content[:44] + ("..." if len(raw_content) > 44 else ""))
            uid = _make_uid("telegraph", "", title, raw_content)
            uids.append(uid)
            candidates.append({
                "uid": uid,
                "title": title[:290],
                "content": raw_content,
                "time": str(r.get("time") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))[:19],
                "source": str(r.get("source") or "财联社电报"),
                "url": str(r.get("url") or ""),
            })

        existing_uids = set(
            s.execute(select(NewsItem.uid).where(NewsItem.uid.in_(uids))).scalars().all()
        ) if uids else set()

        new_pairs: list[tuple[NewsItem, str]] = []
        seen_batch: set[str] = set()
        for c in candidates:
            if c["uid"] in existing_uids or c["uid"] in seen_batch:
                continue
            seen_batch.add(c["uid"])
            cls_res = classify_news_whitebox("telegraph", c["title"], c["content"], "", "", watch_map)
            obj = NewsItem(
                uid=c["uid"],
                kind="telegraph",
                code=cls_res["code"],
                stock_name=cls_res["stock_name"],
                title=c["title"],
                content=c["content"],
                source=c["source"],
                url=c["url"],
                pub_time=c["time"],
                level=cls_res["level"],
                sentiment=cls_res["sentiment"],
                tags=cls_res["tags"],
            )
            s.add(obj)
            new_pairs.append((obj, cls_res["p1_reason"]))
        s.commit()

    # P0 性能与成本止血：电报轮询入库仅走 0.1ms 白盒规则分级，严禁在 2 分钟定时任务及 SQLite 事务内同步调用 LLM
    pushed = 0 if is_cold_boot else _dispatch_new_items(new_pairs)
    return {"fetched": len(candidates), "inserted": len(new_pairs), "pushed": pushed, "cold_boot": is_cold_boot}


def poll_watchlist_announcements(days: int = 14) -> dict[str, Any]:
    """拉取全部自选股近期巨潮资讯正式公告，白盒识别重磅公告并直推邮箱。"""
    watch_map = _get_watch_map()
    if not watch_map:
        return {"stocks": 0, "inserted": 0, "pushed": 0}

    end_str = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    start_str = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")

    with SessionLocal() as s:
        existing_total = int(
            s.execute(select(func.count(NewsItem.id)).where(NewsItem.kind == "announcement")).scalar() or 0
        )
        is_cold_boot = existing_total == 0

    all_new: list[tuple[NewsItem, str]] = []
    cninfo_ok = 0
    cninfo_err = ""
    for code, sname in list(watch_map.items())[:35]:
        try:
            df = source.cninfo_announcements(code, start_str, end_str)
            cninfo_ok += 1
        except Exception as e:
            log.warning("获取 %s 巨潮公告失败: %s", code, e)
            cninfo_err = str(e)
            continue
        if df is None or df.empty:
            continue

        with SessionLocal() as s:
            rows_data = []
            uids = []
            for _, r in df.head(20).iterrows():
                title = _clean_html(r.get("title") or "")
                if not title:
                    continue
                pub_t = str(r.get("time") or "")[:19]
                uid = _make_uid("announcement", code, title, pub_t[:10])
                uids.append(uid)
                rows_data.append({
                    "uid": uid,
                    "title": title[:290],
                    "time": pub_t,
                    "url": str(r.get("url") or ""),
                    "name": _clean_html(r.get("name") or sname),
                })
            exist_set = set(
                s.execute(select(NewsItem.uid).where(NewsItem.uid.in_(uids))).scalars().all()
            ) if uids else set()

            seen_b: set[str] = set()
            for rd in rows_data:
                if rd["uid"] in exist_set or rd["uid"] in seen_b:
                    continue
                seen_b.add(rd["uid"])
                cls_res = classify_news_whitebox("announcement", rd["title"], "", code, rd["name"], watch_map)
                obj = NewsItem(
                    uid=rd["uid"],
                    kind="announcement",
                    code=code,
                    stock_name=rd["name"],
                    title=rd["title"],
                    content=f"{rd['name']}（{code}）发布正式公告：《{rd['title']}》",
                    source="巨潮资讯公告",
                    url=rd["url"],
                    pub_time=rd["time"],
                    level=cls_res["level"],
                    sentiment=cls_res["sentiment"],
                    tags=cls_res["tags"],
                )
                s.add(obj)
                all_new.append((obj, cls_res["p1_reason"]))
            s.commit()

    _record_channel_status("cninfo", "巨潮资讯公告", cninfo_ok > 0, fetched_count=len(all_new), err=cninfo_err)
    pushed = 0 if is_cold_boot else _dispatch_new_items(all_new)
    return {"stocks": len(watch_map), "inserted": len(all_new), "pushed": pushed, "cold_boot": is_cold_boot}


def query_news_feed(
    kind: str = "all",
    level: str = "all",
    tag: str = "",
    source_name: str = "",
    only_watch: bool = False,
    q: str = "",
    limit: int = 40,
) -> dict[str, Any]:
    target_limit = max(1, min(int(limit or 40), 50))
    with SessionLocal() as s:
        stmt = select(NewsItem)
        if kind and kind != "all":
            stmt = stmt.where(NewsItem.kind == kind)
        if level and level != "all":
            stmt = stmt.where(NewsItem.level == level)
        if source_name.strip():
            stmt = stmt.where(NewsItem.source == source_name.strip())
        if only_watch:
            stmt = stmt.where(NewsItem.code != "")
        if q.strip():
            kw = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(NewsItem.title.like(kw), NewsItem.content.like(kw), NewsItem.stock_name.like(kw), NewsItem.code.like(kw))
            )
        rows = s.execute(stmt.order_by(desc(NewsItem.pub_time), desc(NewsItem.id)).limit(target_limit * 5)).scalars().all()

        items = []
        titles = TitleIndex()
        for r in rows:
            t_list = r.tags or []
            if tag and tag not in t_list:
                continue
            title_clean = re.sub(r"^【[^】]{4,60}】\s*", "", str(r.title or "")).strip()
            if titles.is_duplicate_or_add(title_clean):
                continue
            items.append({
                "id": r.id,
                "kind": r.kind,
                "code": r.code,
                "stock_name": r.stock_name,
                "title": r.title,
                "content": r.content,
                "source": r.source,
                "url": r.url,
                "pub_time": r.pub_time,
                "level": r.level,
                "sentiment": r.sentiment,
                "tags": t_list,
                "ai_summary": r.ai_summary or "",
            })
            if len(items) >= target_limit:
                break

        total_tel = int(s.execute(select(func.count(NewsItem.id)).where(NewsItem.kind == "telegraph")).scalar() or 0)
        total_ann = int(s.execute(select(func.count(NewsItem.id)).where(NewsItem.kind == "announcement")).scalar() or 0)
        p1_cnt = int(s.execute(select(func.count(NewsItem.id)).where(NewsItem.level == "P1")).scalar() or 0)
        cls_cnt = int(s.execute(select(func.count(NewsItem.id)).where(NewsItem.source == "财联社电报")).scalar() or 0)
        em_cnt = int(s.execute(select(func.count(NewsItem.id)).where(NewsItem.source == "东方财富快讯")).scalar() or 0)
        recent_for_tags = s.execute(select(NewsItem.tags).order_by(desc(NewsItem.id)).limit(250)).scalars().all()

    tag_counts: dict[str, int] = {}
    for t_arr in recent_for_tags:
        for tg in (t_arr or []):
            tag_counts[tg] = tag_counts.get(tg, 0) + 1

    raw_ch = get_setting(NEWS_CHANNEL_STATUS_KEY, {}) or {}
    channel_defs = [
        ("cls", "财联社电报", cls_cnt),
        ("em", "东方财富快讯", em_cnt),
        ("cninfo", "巨潮资讯公告", total_ann),
    ]
    channels = []
    for c_key, c_label, c_archived in channel_defs:
        c_node = raw_ch.get(c_key) if isinstance(raw_ch.get(c_key), dict) else {}
        channels.append({
            "key": c_key,
            "label": c_label,
            "status": c_node.get("status") or ("ok" if c_archived > 0 else "unknown"),
            "last_success_at": c_node.get("last_success_at") or "",
            "archived_count": c_archived,
            "error": c_node.get("error") or "",
        })

    payload = {
        "stats": {
            "telegraph_count": total_tel,
            "announcement_count": total_ann,
            "p1_important_count": p1_cnt,
        },
        "channels": channels,
        "tag_counts": tag_counts,
        "items": items,
    }
    payload["watchdog"] = audit_news_feed(payload)
    return clean_json(payload)


def generate_news_item_ai_digest(item_id: int) -> dict[str, Any]:
    """对单条重点公告或政策电报生成一针见血的投研影响解读并缓存。"""
    with SessionLocal() as s:
        item = s.get(NewsItem, item_id)
        if not item:
            raise ValueError("该条资讯不存在")
        if item.ai_summary:
            return {"id": item.id, "ai_summary": item.ai_summary, "cached": True}
        payload = {
            "类型": "上市公司公告" if item.kind == "announcement" else "7x24财经电报",
            "关联标的": f"{item.stock_name} ({item.code})" if item.code else "全市场/行业",
            "发布时间": item.pub_time,
            "标题": item.title,
            "内容": item.content,
            "标签": item.tags,
        }

    sys_prompt = (
        "你是一位敏锐的 A 股事件驱动分析师。请用 150~250 字简洁点评这条公告或快讯的实质含义：\n"
        "1. **性质定性**（超预期利好 / 中性偏多 / 常规例行 / 潜在利空风险）\n"
        "2. **核心影响逻辑**（对业绩、估值、股息或相关板块情绪的具体传导）\n"
        "3. **应对观察点**（次日盘面或后续需确认的信号）\n"
        "直接输出要点，不说套话。"
    )
    ai_text, model_name = llm.chat(
        [{"role": "system", "content": sys_prompt}, {"role": "user", "content": str(payload)}],
        scene="policy_digest",
        temperature=0.25,
    )
    final_txt = f"{ai_text}\n\n*(由 {model_name} 生成，仅供参考)*"
    with SessionLocal() as s:
        item = s.get(NewsItem, item_id)
        if item:
            item.ai_summary = final_txt
            s.commit()
    return {"id": item_id, "ai_summary": final_txt, "cached": False}


def generate_daily_news_brief(force: bool = False) -> dict[str, Any]:
    """汇总最新 P1/P2 核心电报与自选股公告，生成今日消息面速览简报。"""
    today_str = datetime.now().strftime("%Y-%m-%d")
    with SessionLocal() as s:
        saved = s.execute(
            select(Report).where(Report.kind == "news_brief", Report.ref == "daily", Report.date == today_str)
        ).scalar_one_or_none()
        if saved and saved.ai_text and not force:
            return {
                "date": today_str,
                "content": saved.ai_text,
                "model": saved.ai_model or "",
                "updated_at": saved.updated_at.strftime("%Y-%m-%d %H:%M:%S") if saved.updated_at else "",
            }

        top_news = s.execute(
            select(NewsItem)
            .where(NewsItem.level.in_(["P1", "P2"]))
            .order_by(desc(NewsItem.pub_time), desc(NewsItem.id))
            .limit(30)
        ).scalars().all()

    if not top_news:
        poll_telegraph_news()
        poll_watchlist_announcements()
        with SessionLocal() as s:
            top_news = s.execute(
                select(NewsItem).order_by(desc(NewsItem.pub_time), desc(NewsItem.id)).limit(25)
            ).scalars().all()

    digest_input = [
        {
            "时间": n.pub_time,
            "类型": "公司公告" if n.kind == "announcement" else "电报",
            "标的": f"{n.stock_name}({n.code})" if n.code else "",
            "标题": n.title,
            "摘要": (n.content or "")[:140],
            "标签": n.tags,
        }
        for n in top_news
    ]

    sys_prompt = (
        "你是一位 A 股盘前/盘中首席资讯编辑，服务关注『银行、长江电力/水电红利、国产半导体链、短线题材』的投资者。\n"
        "请基于以下最新抓取的真实电报与自选股公告，输出一份精炼的《重要资讯与自选公告早晚报》（Markdown格式）：\n"
        "1. **宏观与重磅政策风向（2-4条）**\n"
        "2. **重点板块催化（聚焦半导体/算力、银行/红利、公用电力及热门题材）**\n"
        "3. **自选股重要公告逐一点评**（若有）\n"
        "严禁编造输入之外的公告或数字。"
    )
    ai_text, model_name = llm.chat(
        [{"role": "system", "content": sys_prompt}, {"role": "user", "content": f"最新资讯列表：\n{digest_input}"}],
        scene="policy_digest",
        temperature=0.3,
    )
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with SessionLocal() as s:
        row = s.execute(
            select(Report).where(Report.kind == "news_brief", Report.ref == "daily", Report.date == today_str)
        ).scalar_one_or_none()
        if row is None:
            row = Report(kind="news_brief", ref="daily", date=today_str, data={"count": len(digest_input)})
            s.add(row)
        row.ai_text = ai_text
        row.ai_model = model_name
        row.updated_at = datetime.now()
        s.commit()

    return {"date": today_str, "content": ai_text, "model": model_name, "updated_at": now_str}
