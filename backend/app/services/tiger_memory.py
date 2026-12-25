"""作者案例只保留判断依据。读者评论、持仓和历史价位不进入当日事实。"""
from __future__ import annotations
import json
from ..db import get_setting, set_setting
from .scenario_tracker_service import _load_archive

CASES = [
    ("都等着护盘，市场反而不会简单走", "缩量", "大家都在等承接，先看试探下沿后的卖压，别把护盘预期当成买盘。"),
    ("12月15日老虎早上抢先报", "冲高", "把消息到达时间和高点放在一起，看普通人看到消息后还有多少空间。"),
    ("对手变了，盘面却没变！", "冲高", "比较开盘、峰值和收盘，分清提前持有和盘中追入的体验。"),
    ("惊天大反击后，明天这样做！", "普涨", "比较前期调整时长、政策力度和领涨面，长期利好与短期兑现可并存。"),
    ("量能持续走低，何时才能见底？", "缩量", "量创新低还要看放量阳线中点和跌停来源，绩优股抱团可能出于防守。"),
    ("字少，事大！", "普跌", "回看提前记录的布局窗口和风险释放程度，连跌本身不足以推出机会。"),
    ("震荡企稳中，明天满上吧！", "横盘", "原本担心调整，缩量却横住，比较谁先反包。方向未明时先广泛跟踪，再去弱留强。"),
    ("震荡微涨，满仓过周末了！", "横盘", "回踩支撑后收复，风险判断可维持，主线留给资金筛选。"),
    ("持续回暖中，策略可以转变了！", "修复", "连续修复后从观望转向重视回调，区分转积极和今天追涨。"),
    ("拨云见日？低点形成，但还是别太激进！", "修复", "跟踪下跌后一两天的反包面和反弹时段，组合低点与趋势确认分开。"),
    ("4000点得而复失，慢慢寻找布局良机！", "冲高", "剥离外部事件，检查财报压力和主线缺位能否独立解释行情。"),
    ("反弹延续，但请看准这里！", "修复", "已有持仓与新增参与分开讨论，写清防守位置依据和验证周期。"),
    ("利好抢跑袭来，踏空这样应对！", "放量", "政策改变资金预期时承认节奏偏差，跟踪回落承接和节后增量。"),
    ("明天，按兵不动！", "放量", "冲高回落后核对资金进场逻辑，区分一次放量和成交中枢抬升。"),
    ("A股大涨的连锁反应！现在买票出游，还来得及么？", "普涨", "财富效应传到消费需要数据验证，区分预期与已兑现的需求。"),
]
RULE = """先定位日周线、前期高低点与箱体区间，结合经济政策周期、外围和事件窗口。再看板块产业、估值和量价，最后看核心股。
出现分歧优先采信核心股量价与盘口、ETF份额变化、持续赚钱和梯队，净流入统计只作旁证。区分主动进攻和避险抱团。
分别判断方向、风险变化、普通人能否赚钱、当下参与时机。震荡换手突破、假突破后收回、快速远离低点都可改变判断。
不用固定寒暄开场，首句直接给盘面定调。先点破盘面博弈真相，再像给熟悉的高净值客户发微信一样给出干脆的节奏态度与观察边界（不端架子、不说宣传单书面语，严禁给出具体个股/板块的买卖指令或买几层，也不用“咱们散户”等自媒体拉客口吻）。
比较昨日预期和实际反馈，缺失数据不推断。学习历史范文的节奏与应对方法，绝不复制旧日期、旧点位或旧成交额。
标题前半句可核实事实，后半句鲜明应对观点，避免复用近期标题。严禁“整体来看/值得注意的是/谨慎乐观/多看少动/首先其次”等 AI 公文套话与无数字空洞两头堵。"""


def journal(date, include_today=False):
    archive = _load_archive()
    rows = []
    for day in sorted(archive, reverse=True):
        if day > date:
            continue
        for part in ("review", "morning"):
            if day == date and not include_today and part == "review":
                continue
            node = archive[day].get(part) or {}
            if node:
                rows.append(dict(date=day, part=part, source=node.get("source_mode"),
                                 title=node.get("headline"), view=node.get("stage_verdict") or node.get("interpretation"),
                                 signals=node.get("watch_signals"), change=node.get("falsify_line")))
        if len(rows) >= 30:
            break
    return rows


def notebook():
    return get_setting("tiger_notes_v1", {}) or {}


def save_notes(payload):
    notes = {k: str(payload.get(k) or "").strip()[:500] for k in ("long", "stage", "short", "sectors")}
    notes["off"] = [t for t, _, _ in CASES if t in (payload.get("off") or [])]
    set_setting("tiger_notes_v1", notes)
    return notes


def memory_center():
    history = journal("9999", True)
    for day in {row["date"] for row in history}:
        node = get_setting(f"intraday_verdict_override_v2:{day}", {}) or get_setting(f"intraday_flash_last:{day}", {})
        if node and node.get("stage_verdict"):
            history.append(dict(date=day,part="intraday",view=node["stage_verdict"],signals=node.get("watch_signals")))
    history.sort(key=lambda row:(row["date"],["morning","intraday","review"].index(row["part"])), reverse=True)
    return dict(notes=notebook(), cases=CASES, history=history)


def context(date, research=None, phase="review"):
    notes = notebook()
    tags = (research or {}).get("tags", [])
    cases = [logic for title, tag, logic in CASES if tag in tags and title not in notes.get("off", [])]
    past = [p for p in journal(date) if phase != "morning" or p["date"]<date]
    history = past[:3] + [p for p in past[3:] if p["source"] == "custom"][:1]
    return RULE + "\n参考材料（历史案例只学方法）" + json.dumps({
        "本人长期/阶段/短期/板块笔记": {k:v for k,v in notes.items() if k != "off" and v},
        "相似案例": cases[:4] or [logic for title,tag,logic in CASES if title not in notes.get("off",[]) and tag in ("冲高","修复")][:2], "此前判断": history, "当日研究": research
    }, ensure_ascii=False, default=str)


def previous(day, phase):
    archive = _load_archive()
    rows = []
    def add(d, name, node):
        text = (node or {}).get("stage_verdict")
        if text:
            rows.append(dict(day=d, label=name, view=text[:280], signals=node.get("watch_signals") or []))
    if phase == "review":
        add(day, "盘中", get_setting(f"intraday_verdict_override_v2:{day}", {}) or
            get_setting(f"intraday_flash_last:{day}", {}))
    if phase != "morning":
        add(day, "盘前", archive.get(day, {}).get("morning"))
    for d in sorted((d for d in archive if d<day),reverse=True):
        if archive[d].get("review"):
            add(d, "收盘", archive[d]["review"])
            break
    return rows


def phase_prompt(day, phase, research=None, at=""):
    from .advisor_playbook_service import build_playbook_prompt_block
    if not research and phase in ("morning","intraday"):
        from .tiger_research import prior_position
        research = prior_position(day)
    phase_rules = {
        "morning":"盘前只引用隔夜与上一交易日事实。说明隔夜变化是否改变此前判断，给开盘验证方向和预案。不得假定今日已成交。",
        "intraday":"截至快照时间对照盘前预期，写超预期或偏弱的方向、领涨持续性和接下来如何应对。分清已成交、同比时点与全天预测。消息晚于异动不归因。",
        "review":"复核盘中与盘前判断，明确维持、加强、部分验证、修正或失效的依据，分别写当前应对与次日验证。"
    }
    from .dakang import GUIDE, approved, style_examples
    return (GUIDE + style_examples(day,phase,at) + "\n优先核对本人确认稿：" + json.dumps(approved(day,phase,at),ensure_ascii=False) + "\n" + build_playbook_prompt_block(max_memories=2, before=day)
            + context(day, research, phase) + "\n" + phase_rules[phase]
            + "\n前序记录：" + json.dumps(previous(day, phase)[:2],ensure_ascii=False))
