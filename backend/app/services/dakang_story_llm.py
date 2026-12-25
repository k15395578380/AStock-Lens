"""dakang 今日主线「冰山架构 × 四幕剧」LLM 叙事引擎。

核心设计哲学（内化总观 × 极简外显）：
1. **四幕剧角色严格分立**（彻底终结各阶段报告雷同）：
   - `morning`（08:00 盘前设锚 · 剧本官）：承接昨日盘后落锚 + 隔夜变量 + 今日高开/低开双向应对剧本 + 内部立下可验证赌注；
   - `midday` （11:30 午盘验真 · 裁判员）：对照盘前剧本做半日验真/体面纠偏 + 半日量能推算 + 指数与个股体感剪刀差 + 领涨方向真伪；
   - `preclose`（14:30 尾盘前哨 · 交易员）：只讲午后相对 11:30 的增量变化（Delta）+ 立场阈值触发判定 + 最后半小时动作（无增量时触发静默守门员，收缩为 50~85 字呼吸感短卡）；
   - `review` （15:30 盘后落锚 · 复盘师）：全天收盘数据盖棺定论 + 整场博弈本质一句话穿透 + 盘前剧本全天回响 + 明日观察伏笔。
2. **冰山架构严格隔离**：
   - 冰山之下（`internal_brief`，仅审阅台主理人可见）：周期海拔、资金洋流、散户心理陷阱、毒舌副驾（反共识提醒）、1~5 级交响乐音量、剧本核验、发前 3 盏红队体检灯；
   - 冰山之上（`card_a` / `card_b`，对客 100~180 字单卡）：剥离一切内部隐喻术语与宏大黑话，海明威电报式减法 + 条件式笃定语法，100% 数字可回溯、零 AI 套话。
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK, audit_anti_ai_slop
from .snapshot_precompute_service import verify_numbers_traceable, weekday_label

log = logging.getLogger(__name__)

# 严禁泄露到对客卡片标题/正文中的内部冰山术语
INTERNAL_JARGON_BLACKLIST = (
    "总观效应",
    "周期海拔",
    "情绪海拔",
    "资金洋流",
    "洋流报告",
    "散户沙盘",
    "心理沙盘",
    "毒舌副驾",
    "反共识雷达",
    "静默守门员",
    "音量曲线",
    "第一幕",
    "第二幕",
    "第三幕",
    "第四幕",
    "海明威",
    "冰山架构",
)

COMPLIANCE_SENSITIVE_WORDS = (
    "必涨",
    "稳赚",
    "保本",
    "翻倍",
    "满仓梭哈",
    "无脑买",
    "无脑冲",
    "保证收益",
    "绝佳抄底良机",
)

ACT_SPECS: dict[str, dict[str, Any]] = {
    "morning": {
        "act_index": 1,
        "act_title": "盘前设锚",
        "default_hhmm": "08:00",
        "base_phase": "morning",
        "role_badge": "剧本官",
        "core_question": "承接昨日收盘留下的悬念，结合隔夜变量，今天盯哪条线、高开/低开各自怎么应对？",
        "must_include": "① 自然承接昨日盘后结论或前日量能/箱体矛盾（半句即可）；② 隔夜外盘或催化对开盘情绪的映射；③ 今日条件式双向预案（若高开冲高怎么处理、若先跌回踩怎么处理）。",
        "forbidden": "禁止复读昨日全天流水账；禁止把隔夜外盘涨跌直接等同于A股全天涨跌；禁止使用收盘复盘口吻。",
    },
    "midday": {
        "act_index": 2,
        "act_title": "午盘验真",
        "default_hhmm": "11:30",
        "base_phase": "intraday",
        "role_badge": "裁判员",
        "core_question": "上午半天走完，盘前设下的剧本兑现了吗？半日量能和个股真实体感说明了什么？",
        "must_include": "① 直接回应盘前预判（印证了什么，或哪项信号超预期需微调）；② 半日成交推算全天量能与阈值距离；③ 指数表现与涨跌家数体感对比、领涨方向是真承接还是电风扇轮动；④ 午后应对纪律。",
        "forbidden": "禁止重讲隔夜外盘；禁止下全天收盘定论（禁用“今日收于”“全天定格”）；禁止与盘前或盘后句式雷同。",
    },
    "preclose": {
        "act_index": 3,
        "act_title": "尾盘前哨",
        "default_hhmm": "14:30",
        "base_phase": "intraday",
        "role_badge": "交易员",
        "core_question": "相比中午 11:30，午后盘面发生了什么增量变化？收盘前最后半小时动手还是管住手？",
        "must_include": "① 只聚焦午后相对午盘的增量变化（资金是回流修复、缩量横盘躺平，还是放量走弱）；② 明确判定是否触及立场触发线（极致缩量线或防守线）；③ 给出收盘前30分钟最干脆的动作指令。",
        "forbidden": "禁止写宏观大道理；禁止重复上午已经讲过的背景铺垫；禁用收盘后口吻。",
    },
    "review": {
        "act_index": 4,
        "act_title": "盘后落锚",
        "default_hhmm": "15:30",
        "base_phase": "review",
        "role_badge": "复盘师",
        "core_question": "今天全天盖棺定论走出了什么本质？对当前立场意味着什么？明天盯哪个锚点？",
        "must_include": "① 用全天最终收盘点位、真实成交额与涨跌家数盖棺定论；② 一句话穿透今日整场多空博弈的本质（并与盘前预期形成闭环回响）；③ 明确重申或微调中期操作立场，并给明日留一个清晰的观察锚。",
        "forbidden": "禁止出现“预估成交”“午后留意”“最后半小时”等盘中未收盘词汇；禁止照搬午盘或尾盘的原句。",
    },
}


def normalize_act_key(phase: str, at_hhmm: str = "") -> str:
    """将任意 phase + at_hhmm 归一化为标准四幕标识（morning / midday / preclose / review）。"""
    p = str(phase or "").strip().lower()
    if p in ACT_SPECS:
        return p
    if p == "intraday":
        hm = str(at_hhmm or "").replace(":", "").strip()
        if hm and hm.isdigit() and int(hm) >= 1330:
            return "preclose"
        return "midday"
    return "review"


def act_to_base_phase(act_key: str) -> str:
    """映射回底层事实快照/认知引擎所需的三态（morning / intraday / review）。"""
    return ACT_SPECS.get(act_key, ACT_SPECS["review"])["base_phase"]


def _fmt_yi_or_wanyi(yi: float | None) -> str:
    if yi is None:
        return "存量水位"
    f = float(yi)
    if abs(f) >= 10000:
        return f"{f / 10000.0:.2f}万亿"
    return f"{f:.1f}亿"


def compute_act_delta(
    act_key: str,
    anchors: dict[str, Any],
    prior_acts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """计算当前幕相对于上一幕（或昨收）的确定性增量变化（Delta），用于上下文接力与静默守门员判定。"""
    prior_acts = prior_acts or {}
    delta: dict[str, Any] = {
        "has_prev_intraday": False,
        "prev_act_key": "",
        "sh_pct_delta": None,
        "sh_pt_delta": None,
        "turnover_est_delta_yi": None,
        "up_count_delta": None,
        "top_sector_changed": False,
        "prev_top_sector": "",
        "cur_top_sector": ((anchors.get("top_sectors") or [{}])[0]).get("name") or "",
        "summary": "",
    }

    ref_pack = None
    if act_key == "preclose":
        ref_pack = prior_acts.get("midday")
        delta["prev_act_key"] = "midday"
    elif act_key == "review":
        ref_pack = prior_acts.get("preclose") or prior_acts.get("midday")
        delta["prev_act_key"] = "preclose" if prior_acts.get("preclose") else "midday"
    elif act_key == "midday":
        ref_pack = prior_acts.get("morning")
        delta["prev_act_key"] = "morning"
    elif act_key == "morning":
        ref_pack = prior_acts.get("yesterday_review")
        delta["prev_act_key"] = "yesterday_review"

    if not isinstance(ref_pack, dict):
        return delta

    ref_anchors = ref_pack.get("anchors") or {}
    cur_top = delta["cur_top_sector"]
    prev_top = ((ref_anchors.get("top_sectors") or [{}])[0]).get("name") or ""
    delta["prev_top_sector"] = prev_top
    if cur_top and prev_top and cur_top != prev_top:
        delta["top_sector_changed"] = True

    if act_key in ("preclose", "review") and delta["prev_act_key"] in ("midday", "preclose"):
        delta["has_prev_intraday"] = True
        if anchors.get("sh_pct") is not None and ref_anchors.get("sh_pct") is not None:
            delta["sh_pct_delta"] = round(float(anchors["sh_pct"]) - float(ref_anchors["sh_pct"]), 2)
        if anchors.get("sh_int") is not None and ref_anchors.get("sh_int") is not None:
            delta["sh_pt_delta"] = int(anchors["sh_int"]) - int(ref_anchors["sh_int"])
        if anchors.get("turnover_yi") is not None and ref_anchors.get("turnover_yi") is not None:
            delta["turnover_est_delta_yi"] = int(round(float(anchors["turnover_yi"]) - float(ref_anchors["turnover_yi"])))
        if anchors.get("up_count") is not None and ref_anchors.get("up_count") is not None:
            delta["up_count_delta"] = int(anchors["up_count"]) - int(ref_anchors["up_count"])

        parts: list[str] = []
        if delta["sh_pct_delta"] is not None:
            d_pct = delta["sh_pct_delta"]
            if abs(d_pct) < 0.12:
                parts.append("指数午后基本横盘")
            elif d_pct > 0:
                parts.append(f"沪指午后回升{d_pct:+.2f}%")
            else:
                parts.append(f"沪指午后回落{d_pct:+.2f}%")
        if delta["up_count_delta"] is not None:
            du = delta["up_count_delta"]
            if abs(du) >= 180:
                parts.append(f"红盘家数较上一节点{'增加' if du > 0 else '减少'}{abs(du)}家")
        if delta["turnover_est_delta_yi"] is not None:
            dtv = delta["turnover_est_delta_yi"]
            if abs(dtv) >= 250:
                parts.append(f"全天预估量能{'上修' if dtv > 0 else '下修'}{abs(dtv)}亿")
        if delta["top_sector_changed"]:
            parts.append(f"领涨方向由{prev_top}切换为{cur_top}")
        delta["summary"] = "，".join(parts) if parts else "午后盘面波澜不惊，核心指标与上一节点几乎持平"

    return delta


def evaluate_silence_gatekeeper(
    act_key: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    delta: dict[str, Any],
    anomalies: list[dict[str, Any]] | None = None,
) -> tuple[bool, str]:
    """静默守门员：当盘中尾盘节点相比午盘几乎无增量变化且未触发关键立场阈值时，建议跳过不发以保持稀缺感。"""
    if act_key != "preclose":
        return False, ""

    high_anomalies = [a for a in (anomalies or []) if a.get("tone") == "warn"]
    shrink_yi = float(stance.get("extreme_shrink_yi") or 13000.0)
    tv_yi = anchors.get("turnover_yi")
    hit_shrink = bool(tv_yi and float(tv_yi) <= shrink_yi)
    if high_anomalies or hit_shrink:
        return False, ""

    if delta.get("has_prev_intraday"):
        d_pct = abs(float(delta.get("sh_pct_delta") or 0.0))
        d_tv = abs(float(delta.get("turnover_est_delta_yi") or 0.0))
        d_up = abs(int(delta.get("up_count_delta") or 0))
        if d_pct < 0.22 and d_tv < 450 and d_up < 320 and not delta.get("top_sector_changed"):
            return (
                True,
                "午后指数、量能斜率与涨跌家数较 11:30 几乎无增量变化，建议本幕留白跳过（已备好极简呼吸感短卡供按需发送）。",
            )

    # 无 11:30 参照时：若全天极度窄幅且无明显放缩量，也提示低信息熵
    sh_pct = abs(float(anchors.get("sh_pct") or 0.0))
    diff_prev = abs(float(anchors.get("diff_prev_yi") or 0.0))
    if sh_pct < 0.18 and diff_prev < 400 and not (anomalies or []):
        return (
            True,
            "当前盘面处于极窄幅无增量垃圾时间，建议保持克制跳过不发（已备好极简按兵不动短卡）。",
        )
    return False, ""


def _evaluate_script_bets(
    act_key: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    prior_acts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """核验盘前设下的剧本赌注（立 Flag -> 兑现/纠偏闭环）。"""
    prior_acts = prior_acts or {}
    shrink_label = str(stance.get("extreme_shrink_label") or "1.3万亿")
    shrink_yi = float(stance.get("extreme_shrink_yi") or 13000.0)
    box_range = str(stance.get("box_range") or "3600至3652")

    if act_key == "morning":
        bets = [
            f"若早盘冲高但预估量能未能有效放大，按存量诱多处理、不追脉冲",
            f"盯紧{shrink_label}极致缩量线与{box_range}箱体下沿承接，缩量回踩不恐慌",
        ]
        return {
            "status": "set",
            "label": "今日剧本已设锚",
            "summary": "已设定开盘量价与箱体双向验证锚点，待午盘与盘后实盘核验。",
            "bets": bets,
        }

    morning_pack = prior_acts.get("morning")
    prev_bets = (
        ((morning_pack or {}).get("internal_brief") or {}).get("script_check", {}).get("bets")
        if isinstance(morning_pack, dict)
        else None
    ) or [f"存量环境下盯紧{shrink_label}量能水位与脉冲承接"]

    sh_pct = float(anchors.get("sh_pct") or 0.0)
    tv_yi = float(anchors.get("turnover_yi") or 0.0)
    up_cnt = int(anchors.get("up_count") or 0)
    down_cnt = int(anchors.get("down_count") or 0)
    diff_prev = float(anchors.get("diff_prev_yi") or 0.0)

    # 判断盘面是否走出超预期放量普涨（打破缩量防守预期）
    if diff_prev >= 1800 and sh_pct >= 0.8 and up_cnt > down_cnt * 2:
        return {
            "status": "falsified",
            "label": "盘面超预期走强 · 建议体面修正",
            "summary": f"今日显著放量且{up_cnt}家普涨，强于盘前存量弱平衡预期，话术宜体面承认增量回流并把焦点转向承接持续性。",
            "bets": prev_bets,
        }
    if tv_yi > 0 and tv_yi <= shrink_yi:
        return {
            "status": "confirmed",
            "label": f"核心条件触发 · 触及{shrink_label}地量线",
            "summary": f"成交已落入{shrink_label}极致缩量目标区，前期耐心等待的地量观察条件正式兑现。",
            "bets": prev_bets,
        }
    if sh_pct >= -0.2 and down_cnt > up_cnt * 1.4:
        return {
            "status": "confirmed",
            "label": "剧本兑现 · 指数掩护存量分化",
            "summary": f"指数波动有限但{down_cnt}家个股走弱，完全印证盘前“存量弱平衡、追涨易挨打”的预判。",
            "bets": prev_bets,
        }
    return {
        "status": "confirmed",
        "label": "剧本框架内运行",
        "summary": "量能与指数结构仍运行在盘前设定的箱体存量框架内，防守反击逻辑未破。",
        "bets": prev_bets,
    }


def compute_volume_curve(
    act_key: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    silence_recommended: bool,
    anomalies: list[dict[str, Any]] | None = None,
) -> tuple[int, str]:
    """计算 1~5 级交响乐音量曲线（仅主理人可见，用于控制外显字数与语气轻重）。"""
    if silence_recommended:
        return 1, "1级 · 留白轻声（无增量垃圾时间，极简短句或跳过）"

    sh_pct = abs(float(anchors.get("sh_pct") or 0.0))
    diff_prev = abs(float(anchors.get("diff_prev_yi") or 0.0))
    tv_yi = float(anchors.get("turnover_yi") or 0.0)
    shrink_yi = float(stance.get("extreme_shrink_yi") or 13000.0)
    has_high_warn = any(a.get("tone") == "warn" for a in (anomalies or []))

    if (tv_yi > 0 and tv_yi <= shrink_yi) or sh_pct >= 1.5 or diff_prev >= 2500:
        return 5, "5级 · 关键惊雷（触及核心阈值/大级别变盘，语气笃定锋利）"
    if sh_pct >= 0.85 or diff_prev >= 1200 or has_high_warn:
        return 4, "4级 · 重点提振（结构矛盾突出，明确点出攻防分界）"
    if act_key in ("morning", "review"):
        return 3, "3级 · 标准定调（平稳叙事，给清条件与底线）"
    return 2, "2级 · 克制巡航（常规磨底拉锯，少形容词多给边界）"


def run_red_team_preflight(
    headline: str,
    body: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    prior_acts: dict[str, Any] | None = None,
) -> dict[str, dict[str, str]]:
    """发前 1 秒红队体检灯（歧义灯 / 连贯灯 / 合规灯）。"""
    full_txt = f"{headline} {body}"

    # 1. 歧义灯：是否在防守期写出容易被焦虑客户误读为“立刻满仓抄底”的表述
    ambig_hits = [w for w in ("全面满仓", "立刻抄底", "重仓出击", "反转确立") if w in full_txt]
    strategy = str(stance.get("current_strategy") or "")
    if ambig_hits and ("不追" in strategy or "试探" in strategy or "防守" in strategy):
        ambiguity = {
            "status": "yellow",
            "label": "歧义提醒",
            "note": f"当前立场偏防守试探，但文中含「{ambig_hits[0]}」，焦虑客户可能误读为重仓信号。",
        }
    else:
        ambiguity = {
            "status": "green",
            "label": "边界清晰",
            "note": "条件与动作绑定明确，不易产生满仓梭哈或恐慌清仓误读。",
        }

    # 2. 连贯灯：与上一幕/当前立场核心策略是否自相矛盾且无过渡交代
    coherence = {
        "status": "green",
        "label": "前后连贯",
        "note": "与当前全局立场参数及前序幕次叙事方向保持一致。",
    }
    if "不追" in strategy and ("积极追涨" in full_txt or "大胆追进" in full_txt):
        coherence = {
            "status": "yellow",
            "label": "立场跳跃",
            "note": "全局立场设定为“不追”，但正文出现追涨表述，请确认是否需先更新全局立场。",
        }

    # 3. 合规灯：承诺收益/绝对化违规词或 6 位个股代码检测
    comp_hits = [w for w in COMPLIANCE_SENSITIVE_WORDS if w in full_txt]
    stock_codes = [
        m for m in re.findall(r"(?<!\d)(?:00\d{4}|30\d{4}|60\d{4}|68\d{4})(?!\d)", full_txt)
        if m not in ("000001", "000300", "399006")
    ]
    if comp_hits or stock_codes:
        bad = comp_hits[0] if comp_hits else f"疑似个股代码 {stock_codes[0]}"
        compliance = {
            "status": "yellow",
            "label": "合规留意",
            "note": f"检测到敏感表达（{bad}），建议发前微调为客观条件表述。",
        }
    else:
        compliance = {
            "status": "green",
            "label": "合规安全",
            "note": "无承诺收益字眼、无具体个股推荐代码。",
        }

    return {
        "ambiguity": ambiguity,
        "coherence": coherence,
        "compliance": compliance,
    }


def build_deterministic_internal_brief(
    *,
    act_key: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    regime: dict[str, Any],
    anomalies: list[dict[str, Any]] | None = None,
    prior_acts: dict[str, Any] | None = None,
    delta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建确定性的『冰山之下 · 宇航员内部驾驶舱』底座（即使离线也 100% 准确可用，LLM 可在此基础上精炼）。"""
    spec = ACT_SPECS.get(act_key, ACT_SPECS["review"])
    delta = delta or compute_act_delta(act_key, anchors, prior_acts)
    silence_rec, silence_reason = evaluate_silence_gatekeeper(act_key, anchors, stance, delta, anomalies)
    vol_level, vol_label = compute_volume_curve(act_key, anchors, stance, silence_rec, anomalies)
    script_check = _evaluate_script_bets(act_key, anchors, stance, prior_acts)

    tv_str = _fmt_yi_or_wanyi(anchors.get("turnover_yi"))
    shrink_label = str(stance.get("extreme_shrink_label") or "1.3万亿")
    dist_yi = anchors.get("dist_shrink_round100_yi")
    box_range = str(stance.get("box_range") or "3600至3652")
    up_cnt = anchors.get("up_count")
    down_cnt = anchors.get("down_count")
    top_secs = [s["name"] for s in (anchors.get("top_sectors") or [])[:2] if s.get("name")]
    bot_secs = [s["name"] for s in (anchors.get("bottom_sectors") or [])[:2] if s.get("name")]

    # 1. 周期海拔
    if dist_yi is not None:
        cycle_alt = f"处于{box_range}箱体存量磨底阶段，当前量能（{tv_str}）距{shrink_label}地量出清锚点相差约{dist_yi}亿。"
    else:
        cycle_alt = f"处于{box_range}箱体拉锯周期，量能维持在{tv_str}水位，尚未脱离存量博弈区间。"

    # 2. 资金洋流
    if top_secs and bot_secs:
        cap_cur = f"活跃资金向{'、'.join(top_secs)}局部聚拢，同时从{'、'.join(bot_secs)}撤出，总量未放大前仍属存量高低切换。"
    elif top_secs:
        cap_cur = f"盘面资金围绕{'、'.join(top_secs)}试探进攻，但缺乏增量共振，尚未形成全局主升风向。"
    else:
        cap_cur = "场内资金观望情绪浓厚，板块呈快速轮动特征，缺乏持续性主线合力。"

    # 3. 散户心理沙盘
    if regime.get("family") == "下跌" or (down_cnt and up_cnt and down_cnt > up_cnt * 1.6):
        retail_trap = "看着绿盘家数放大产生窒息感，最容易在缩量低温区情绪化割肉在波段地板上。"
    elif regime.get("family") == "上涨":
        retail_trap = "看到普涨红盘后踏空焦虑飙升，最容易在日内分时高潮处盲目追高后排跟风票。"
    else:
        retail_trap = "在无序电风扇轮动里频繁换股追脉冲，结果左右挨耳光、白白损耗本金与心态。"

    # 4. 毒舌副驾（反共识提醒）
    cy_pct = anchors.get("cy_pct")
    sh_pct = anchors.get("sh_pct")
    diff_prev = anchors.get("diff_prev_yi")
    if (diff_prev and float(diff_prev) > 800) or (cy_pct is not None and float(cy_pct) >= 1.0):
        devil = "警惕惯性看空盲区：盘面已出现局部放量或弹性方向回暖信号，若次日量能继续抬升，死守空仓将面临踏空先手风险。"
    elif sh_pct is not None and float(sh_pct) >= 0 and down_cnt and up_cnt and down_cnt > up_cnt * 1.5:
        devil = "警惕指数假象：权重护盘掩盖了多数个股失血，切忌因沪指红盘而放松仓位风控。"
    else:
        devil = f"警惕路径依赖：若量能迟迟不缩到{shrink_label}就直接放量突破箱体上沿，需准备好右侧跟随预案，避免教条死等。"

    return {
        "act_key": act_key,
        "act_index": spec["act_index"],
        "act_title": spec["act_title"],
        "role_badge": spec["role_badge"],
        "core_question": spec["core_question"],
        "cycle_altitude": cycle_alt,
        "capital_current": cap_cur,
        "retail_trap": retail_trap,
        "devil_advocate": devil,
        "volume_level": vol_level,
        "volume_label": vol_label,
        "silence_recommended": silence_rec,
        "silence_reason": silence_reason,
        "script_check": script_check,
        "delta_summary": delta.get("summary") or "",
        "generation_mode": "deterministic_fallback",
    }


def audit_iceberg_no_leak(text: str) -> list[str]:
    """确保内部冰山概念词（总观、洋流、周期海拔、第X幕等）绝不泄露到对客文案中。"""
    s = str(text or "")
    return [w for w in INTERNAL_JARGON_BLACKLIST if w in s]


def compose_distinct_act_fallback(
    *,
    act_key: str,
    date_str: str,
    at_hhmm: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    regime: dict[str, Any],
    catalyst_line: str,
    delta: dict[str, Any],
    internal_brief: dict[str, Any],
    director_note: str = "",
) -> tuple[dict[str, str], dict[str, str]]:
    """四幕完全独立的确定性高质量兜底稿（即使无 LLM，四幕的切入视角、句式、时间态也绝无一句雷同）。"""
    wd_base = weekday_label(date_str, "review") or "今日"
    tv_yi = anchors.get("turnover_yi")
    tv_wanyi = anchors.get("turnover_wanyi")
    tv_str = f"{tv_wanyi:.2f}万亿" if tv_wanyi else _fmt_yi_or_wanyi(tv_yi)
    cur_tv_str = _fmt_yi_or_wanyi(anchors.get("cur_turnover_yi"))

    sh_int = anchors.get("sh_int") or anchors.get("sh_close")
    sh_pct = anchors.get("sh_pct")
    cy_pct = anchors.get("cy_pct")
    up_cnt = anchors.get("up_count")
    down_cnt = anchors.get("down_count")
    lu_cnt = anchors.get("limit_up")
    ld_cnt = anchors.get("limit_down")
    dist_yi = anchors.get("dist_shrink_round100_yi")
    diff_yi = anchors.get("diff_prev_yi")

    shrink_label = str(stance.get("extreme_shrink_label") or "1.3万亿")
    shrink_yi = float(stance.get("extreme_shrink_yi") or 13000.0)
    strategy = str(stance.get("current_strategy") or "诱多坚决不追，诱空可逢低试探")
    add_node = str(stance.get("add_position_node") or "月底或极致缩量")
    outlook = str(stance.get("mid_term_outlook") or "博弈2027年开年行情")
    box_range = str(stance.get("box_range") or "3600至3652")
    defense_line = str(stance.get("defense_line") or "箱体下沿")
    show_op = bool(stance.get("show_operation_block", True))

    top_sec = ((anchors.get("top_sectors") or [{}])[0]).get("name") or ""
    ov_lead = (anchors.get("overseas") or [{}])[0] if anchors.get("overseas") else {}
    note_clean = str(director_note or "").strip().rstrip("。！!；;")
    note_clause = f"{note_clean}。" if note_clean else ""

    # ========== 第一幕：08:00 盘前设锚（剧本官） ==========
    if act_key == "morning":
        if ov_lead.get("name") and ov_lead.get("pct") is not None:
            ov_fact = f"隔夜{ov_lead['name']}{'走强' if ov_lead['pct'] >= 0 else '调整'}{abs(ov_lead['pct']):.2f}%"
        elif catalyst_line:
            ov_fact = catalyst_line.split("；")[0][:12]
        else:
            ov_fact = f"前日成交{tv_str}存量待变"

        hl_a = f"{ov_fact}，今日紧盯量能不追高开脉冲"
        hl_b = f"{ov_fact}，开盘先涨别上头、留足后手！"

        box_txt = f"沪指{sh_int}点仍处{box_range}箱体，" if sh_int else f"指数仍处{box_range}箱体，"
        body_a = (
            f"{wd_base}盘前定调：{box_txt}前日成交{tv_str}距{shrink_label}地量线已近。"
            + note_clause
            + "今日看盘重点不在开盘高低，而在首小时量能跟进：高开缩量冲高按存量诱多处理，早盘直接回踩下沿也不必恐慌。"
            + (f"应对上，{strategy}，耐心等{add_node}信号。" if show_op else "")
        )
        body_b = (
            f"{wd_base}开盘前把剧本摆明：外盘扰动改不了场内{tv_str}的存量底色。"
            + note_clause
            + f"只要量能没放大，早盘急拉就是兑现点而非买点；反过来急跌砸向{defense_line}附近才有性价比。"
            + (f"记住一条铁律：{strategy}，子弹留到{add_node}再打！" if show_op else "")
        )
        return {"headline": hl_a, "body": body_a}, {"headline": hl_b, "body": body_b}

    # ========== 第二幕：11:30 午盘验真（裁判员） ==========
    if act_key == "midday":
        sh_txt = f"沪指半日{sh_pct:+.2f}%报{sh_int}点" if (sh_int and sh_pct is not None) else "早盘指数窄幅拉锯"
        breadth_txt = f"{up_cnt}家红盘、{down_cnt}家绿盘" if (up_cnt is not None and down_cnt is not None) else "个股分化明显"
        sec_txt = f"，资金仅在{top_sec}局部抱团" if top_sec else ""

        if regime.get("family") == "上涨":
            hl_a = f"半日预估{tv_str}修复回暖，午后验证前排承接力"
            hl_b = f"上午{up_cnt or '多数'}股回血，有底仓拿稳、空手别追日内高点！"
        elif regime.get("family") == "下跌":
            hl_a = f"早盘{down_cnt or ''}股走弱释放浮筹，午后看下沿缩量止跌"
            hl_b = f"上午体感偏冷{down_cnt or ''}股绿盘，别在情绪低点乱砍仓！"
        else:
            hl_a = f"半日预估{tv_str}印证存量拉锯，脉冲轮动勿追高"
            hl_b = f"早盘剧本兑现：{breadth_txt}电风扇轮动，管住追涨的手！"

        vol_cmp = f"已成交{cur_tv_str}、全天预估{tv_str}" if cur_tv_str != tv_str else f"半日推算全天约{tv_str}"
        body_a = (
            f"{wd_base}午间验真：{sh_txt}，{vol_cmp}，场内{breadth_txt}{sec_txt}。"
            + note_clause
            + f"上午走势印证了存量博弈预判——多头缺乏连续逼空弹药，脉冲冲高后跟风盘承接有限。"
            + (f"午后维持原判，{strategy}，看{shrink_label}量能锚点进一步明朗。" if show_op else "")
        )
        body_b = (
            f"上午半场跑完，{sh_txt}，但体感是{breadth_txt}，全天量能预估在{tv_str}左右。"
            + note_clause
            + ("盘面情绪虽然偏冷，但缩量回落本身是在挤出最后浮筹，这时候割肉最吃亏。" if (down_cnt and up_cnt and down_cnt > up_cnt * 1.3)
               else "典型的电风扇轮动局，早盘看着热闹的脉冲追进去很容易下午吃面。")
            + (f"下午继续按计划来：{strategy}，不到{add_node}不轻易加码！" if show_op else "")
        )
        return {"headline": hl_a, "body": body_a}, {"headline": hl_b, "body": body_b}

    # ========== 第三幕：14:30 尾盘前哨（交易员 + 静默守门员呼吸感） ==========
    if act_key == "preclose":
        is_silent = bool(internal_brief.get("silence_recommended"))
        delta_txt = delta.get("summary") or "午后盘面延续窄幅横盘"

        if is_silent:
            # 呼吸感极简短卡（55~85字）：今天不值得多费口舌
            hl_a = f"午后波澜不惊预估{tv_str}，尾盘按兵不动"
            hl_b = f"午后无新增信号，最后半小时管住手休息！"
            body_a = (
                f"14:30尾盘速览：{delta_txt}，全天预估成交{tv_str}。"
                + note_clause
                + (f"未触及{shrink_label}地量线与变盘条件，尾盘无需操作，留足主动权。" if show_op else "盘面无增量催化，维持观望。")
            )
            body_b = (
                f"午后盘面几乎没新变化，预估量能{tv_str}，多空都在等方向。"
                + note_clause
                + (f"没有达标买点就不勉强出手，最后半小时看戏即可！" if show_op else "尾盘继续静观其变。")
            )
            return {"headline": hl_a, "body": body_a}, {"headline": hl_b, "body": body_b}

        hit_shrink = bool(tv_yi and float(tv_yi) <= shrink_yi)
        trig_txt = (
            f"预估量能{tv_str}已触及{shrink_label}观察区"
            if hit_shrink
            else f"预估量能{tv_str}距{shrink_label}仍差约{dist_yi or 0}亿"
        )
        hl_a = f"尾盘量能定格{tv_str}附近，收盘前{'可按计划试探' if hit_shrink else '不抢右侧先手'}"
        hl_b = f"最后半小时看清信号：{trig_txt}，{'分批试探别一把梭' if hit_shrink else '忍住手痒等收盘'}！"

        body_a = (
            f"临近尾盘，{delta_txt}，目前沪指{sh_pct:+.2f}%（{sh_int}点），{trig_txt}。"
            + note_clause
            + (
                f"收盘前决策很明确：{'地量条件初步触发，仅限底仓方向小步低吸试探' if hit_shrink else f'右侧放量与极致缩量均未完全到位，尾盘延续{strategy}' }。"
                if show_op
                else "尾盘重点观察权重与弹性方向有无抢筹或兑现异动。"
            )
        )
        body_b = (
            f"距离收盘还有半小时，{delta_txt}，场内{up_cnt or '--'}涨{down_cnt or '--'}跌。"
            + note_clause
            + (
                f"{'量能终于缩进目标区，恐慌盘砸不动了，尾盘可以按纪律拿一点试探仓！' if hit_shrink else f'既然还没缩透也没放量突破，尾盘抢先手赔率不高，继续按{add_node}纪律耐心蹲守！'}"
                if show_op
                else ""
            )
        )
        return {"headline": hl_a, "body": body_a}, {"headline": hl_b, "body": body_b}

    # ========== 第四幕：15:30 盘后落锚（复盘师） ==========
    diff_clause = (
        f"较前日{'放量' if float(diff_yi) >= 0 else '缩量'}{abs(int(round(float(diff_yi))))}亿，"
        if diff_yi is not None
        else ""
    )
    if tv_yi and float(tv_yi) <= shrink_yi:
        shrink_verdict = f"正式落入{shrink_label}极致缩量区间，空头宣泄接近尾声"
    elif dist_yi is not None and dist_yi <= 2200:
        shrink_verdict = f"离{shrink_label}地量锚点仅差约{dist_yi}亿，出清进程已入后半程"
    else:
        shrink_verdict = f"距{shrink_label}地量锚点仍有距离，筹码换手尚需时间"

    if regime.get("family") == "上涨":
        hl_a = f"全天成交{tv_str}收涨{sh_pct:+.2f}%，次日重点考验主线持续承接"
        hl_b = f"{up_cnt or '多数'}股红盘收盘回血，反弹先看量能守住水位！"
        body_a = (
            f"{wd_base}收盘定调：沪指收于{sh_int}点（{sh_pct:+.2f}%），全天成交{tv_str}，{diff_clause}{up_cnt}家收红、涨停{lu_cnt or 0}家。"
            + note_clause
            + f"今日回暖修复了短线情绪低点，但单日反弹尚不足以宣告脱离{box_range}箱体。"
            + (f"先手底仓去弱留强，明天紧盯成交维持在高位，切忌次日高开盲目追涨，{outlook}。" if show_op else "")
        )
        body_b = (
            f"{wd_base}尘埃落定，沪指收报{sh_int}点（{sh_pct:+.2f}%），{up_cnt}家上涨总算给市场回了一口血，成交定格{tv_str}。"
            + note_clause
            + "越是普涨盘后越要冷静：区分超跌反抽与主升反转的关键，就看明天分歧时前排有没有真金白银接力。"
            + (f"底仓拿稳核心方向，新增仓位等回踩站稳再动手，{outlook}！" if show_op else "")
        )
    elif regime.get("family") == "下跌":
        hl_a = f"沪指收跌{abs(sh_pct or 0):.2f}%成交{tv_str}，浮筹出清期守住底线勿杀跌"
        hl_b = f"全天{down_cnt or '多数'}股调整熬人，越近低温区越别交带血筹码！"
        body_a = (
            f"{wd_base}收盘复盘：沪指收报{sh_int}点（{sh_pct:+.2f}%），全市场成交{tv_str}，{diff_clause}{down_cnt}家下跌、跌停{ld_cnt or 0}家。"
            + note_clause
            + f"全天亏钱效应集中释放，但结合量能看，{shrink_verdict}。"
            + (f"低位严禁情绪化杀跌，守好{defense_line}控回撤，明天紧盯早盘惯性下探后的缩量止跌信号。" if show_op else "")
        )
        body_b = (
            f"{wd_base}收盘体感确实难熬，{down_cnt}家绿盘、成交{tv_str}，不少人在尾盘动摇了。"
            + note_clause
            + f"但把镜头拉回成交额看，{shrink_verdict}——调整本身正在帮市场完成最后出清。"
            + (f"黎明前最忌乱砍地板仓，管住手留好机动资金，等{add_node}右侧共振再发力！" if show_op else "")
        )
    else:
        hl_a = f"全天成交{tv_str}收于{sh_int}点，弱平衡未破静待量能落锚"
        hl_b = (
            f"沪指{sh_pct:+.2f}%背后{down_cnt}股收绿，守住纪律等{shrink_label}信号！"
            if (down_cnt and up_cnt and down_cnt > up_cnt * 1.3)
            else f"成交定格{tv_str}磨底继续，不追轮动静候出清节点！"
        )
        body_a = (
            f"{wd_base}全天收官：沪指收于{sh_int}点（{sh_pct:+.2f}%），全市场成交{tv_str}，{diff_clause}场内{up_cnt}涨{down_cnt}跌。"
            + note_clause
            + f"整场博弈本质仍是空头砸不深、多头拉不动的弱平衡，且{shrink_verdict}。"
            + (f"策略无需摇摆：{strategy}，明日继续盯紧量能斜率，等{add_node}再做加法，{outlook}。" if show_op else "")
        )
        body_b = (
            f"{wd_base}收盘交卷：指数看着波澜不惊（沪指{sh_int}点，{sh_pct:+.2f}%），实则{up_cnt}涨{down_cnt}跌体感偏磨人，成交定格{tv_str}。"
            + note_clause
            + f"这种缩量磨底局拼的就是耐心，{shrink_verdict}。"
            + (f"操作上继续执行“{strategy}”，把子弹留给{add_node}，{outlook}！" if show_op else "")
        )

    return {"headline": hl_a, "body": body_a}, {"headline": hl_b, "body": body_b}


def _build_prior_context_block(act_key: str, prior_acts: dict[str, Any] | None, delta: dict[str, Any]) -> str:
    """组装前序幕次与昨日盘后的上下文接力摘要，让 LLM 写出严丝合缝的连续剧感。"""
    prior_acts = prior_acts or {}
    lines: list[str] = []

    y_rev = prior_acts.get("yesterday_review")
    if isinstance(y_rev, dict):
        yc = y_rev.get("confirmed_card") or y_rev.get("card_a") or {}
        if yc.get("headline") or yc.get("body"):
            lines.append(f"- 【昨日盘后落锚回顾（{y_rev.get('date', '昨收')}）】标题：{yc.get('headline', '')}｜正文：{yc.get('body', '')}")

    for k, label in (("morning", "今日08:00盘前设锚"), ("midday", "今日11:30午盘验真"), ("preclose", "今日14:30尾盘前哨")):
        if k == act_key:
            break
        pk = prior_acts.get(k)
        if isinstance(pk, dict):
            cc = pk.get("confirmed_card") or pk.get("card_a") or {}
            if cc.get("headline") or cc.get("body"):
                lines.append(f"- 【{label}已发内容】标题：{cc.get('headline', '')}｜正文：{cc.get('body', '')}")

    if delta.get("summary"):
        lines.append(f"- 【相比上一节点的实盘增量变化（Delta）】{delta['summary']}")

    if not lines:
        return "（当前为独立首幕，无前序已发节点，请直接基于事实快照落笔）"
    return "\n".join(lines)


def _build_llm_messages(
    *,
    act_key: str,
    date_str: str,
    at_hhmm: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    regime: dict[str, Any],
    few_shot_info: dict[str, Any],
    catalyst_line: str,
    prior_acts: dict[str, Any] | None,
    delta: dict[str, Any],
    base_internal: dict[str, Any],
    director_note: str = "",
    repair_feedback: str = "",
) -> list[dict[str, str]]:
    spec = ACT_SPECS.get(act_key, ACT_SPECS["review"])
    is_silent = bool(base_internal.get("silence_recommended"))
    min_chars, max_chars = (48, 92) if is_silent else (95, 185)
    show_op = bool(stance.get("show_operation_block", True))

    samples_txt = ""
    for i, s in enumerate((few_shot_info.get("samples") or [])[:2], start=1):
        samples_txt += f"  样本{i}：标题「{s.get('headline', '')}」 正文「{s.get('body', '')}」\n"
    pos_phrases = "、".join((few_shot_info.get("positive_phrases") or [])[:8])
    neg_phrases = "、".join((few_shot_info.get("negative_phrases") or [])[:10])

    # 根据行情体感自动决定 B 稿的情绪对冲姿态
    down_cnt = int(anchors.get("down_count") or 0)
    up_cnt = int(anchors.get("up_count") or 0)
    if regime.get("family") == "下跌" or (down_cnt and up_cnt and down_cnt > up_cnt * 1.6):
        b_persona = "B稿（实战鲜明 + 冰点稳军心风：先用半句共情盘面磨人体感，再用量能/底线锚稳住客户防止恐慌割在地板，语气有主见有温度）"
    elif regime.get("family") == "上涨" or (up_cnt and down_cnt and up_cnt > down_cnt * 2.0):
        b_persona = "B稿（实战鲜明 + 亢奋防追高风：肯定回暖赚钱效应，但果断给上头情绪泼冷水，点明不追日内高潮、等分歧承接）"
    else:
        b_persona = "B稿（实战老炮鲜明判断风：短句有力、直指盘面真伪与散户易犯错点，拒绝模棱两可）"

    wd_short = weekday_label(date_str, "review")
    tv_wanyi = anchors.get("turnover_wanyi")
    shrink_label = str(stance.get("extreme_shrink_label") or "1.3万亿")
    vol_fmt_hint = (
        f"- 星期与量能表达规范：每版 `body` 首句必须自然带上当日星期词「{wd_short}」；成交额请优先使用万亿口径「{tv_wanyi:.2f}万亿」，与极致缩量目标线「{shrink_label}」保持同一量纲对比。\n"
        if (wd_short and tv_wanyi)
        else (f"- 星期表达规范：每版 `body` 首句自然带上当日星期词「{wd_short}」。\n" if wd_short else "")
    )

    sys_prompt = f"""你是资深 A 股投顾主理人 `dakang` 的幕后总编剧。采用【冰山架构：内化总观 × 极简外显】创作今日主线的当前幕对客单卡。

【第一铁律：冰山隔离（内化总观，绝不外显炫技）】
1. 你必须在 JSON 的 `internal_brief` 中先完成深层推演（周期海拔、资金洋流、散户此刻最易犯的错、最可能打脸当前立场的反面提醒）。
2. 但在写对客的 `card_a` 和 `card_b` 时，必须把 1000 字的深层洞察用“海明威减法”压榨成极平实、举重若轻、有分寸的大白话！
3. 对客标题与正文中**严禁出现**以下内部概念词或说教比喻：{ "、".join(INTERNAL_JARGON_BLACKLIST) }。客户看到的只是一位一直在盯盘、判断前后闭环、说话干脆的老友。

【第二铁律：四幕角色严格分立（当前是：{spec['act_title']} · {spec['role_badge']}）】
- 本幕唯一核心任务：{spec['core_question']}
- 必须包含：{spec['must_include']}
- 严禁越界：{spec['forbidden']}
- 若提供了前序已发节点，必须用极自然的半句话形成呼应或验证（如印证预判或体面微调），绝不能像失忆一样重写一遍相同套话！

【第三铁律：100% 数字零幻觉 & 条件式笃定语法】
- 文中出现的**每一个阿拉伯数字**（点位、涨跌幅、成交额、家数、阈值、年份）必须 100% 原样取自下方提供的【确定性事实锚点】或【全局立场参数】！严禁自行心算新差值、严禁编造任何未提供的数字或个股代码！
{vol_fmt_hint}- 采用“条件式笃定语法”：不赌涨跌，把笃定判断建立在可观察的量能与位置条件上。
- 全市场口径规范：成交额与涨跌家数均为沪、深、京（含北交所）全市场统计，请统一写为「全市场成交」或「A股成交」，不要写局限于沪深的「两市成交」。
- 字数硬约束：每版 `body` 严格控制在 **{min_chars}~{max_chars} 个汉字**（一段紧凑连贯主文，不换行分段、不用项目符号）。
- `headline` 格式：用中文逗号 `，` 分隔为前后两半句（前半句核心事实/变化，后半句动作/定性，总长 14~26 字）。
{ "- 对客正文中不要写具体加减仓操作建议（show_operation_block=False），只做客观盘面与条件定性。" if not show_op else "" }
{ANTI_AI_SLOP_PROMPT_BLOCK}

请严格只输出如下 JSON 对象（不要 markdown 代码块包裹之外的任何解释）：
{{
  "internal_brief": {{
    "cycle_altitude": "给主理人看的周期位置一句话（35字内）",
    "capital_current": "给主理人看的资金流向本质一句话（35字内）",
    "retail_trap": "此刻散户最容易犯的致命操作错误（35字内）",
    "devil_advocate": "毒舌副驾：今天最可能打脸当前惯性立场的反面信号提醒（45字内）"
  }},
  "card_a": {{
    "headline": "前半句核心事实，后半句克制定性",
    "body": "A稿（克制机构简报结论风，{min_chars}~{max_chars}字一段话）"
  }},
  "card_b": {{
    "headline": "前半句核心事实，后半句鲜明判断",
    "body": "{b_persona}（{min_chars}~{max_chars}字一段话）"
  }}
}}"""

    prior_block = _build_prior_context_block(act_key, prior_acts, delta)
    director_block = (
        f"\n【🎬 导演最高批注（必须作为本幕卡片的灵魂核心立意展开！）】\n「{director_note.strip()}」\n"
        if director_note and director_note.strip()
        else ""
    )
    silence_block = (
        f"\n【🔇 静默守门员已触发】午后几乎无增量变化，请刻意写成 {min_chars}~{max_chars} 字的极简留白短卡，传递“没新信号就不废话、管住手”的克制感。\n"
        if is_silent
        else ""
    )
    repair_block = (
        f"\n【⚠️ 上一次生成未通过硬护栏校验，请立即修正以下问题】\n{repair_feedback}\n"
        if repair_feedback
        else ""
    )

    user_prompt = f"""【当前时间节点】{date_str} {at_hhmm or spec['default_hhmm']} · {spec['act_title']}（星期标签：{anchors.get('weekday') or ''}）
【行情分类】{regime.get('family')} · {regime.get('label')}
【内部音量等级】{base_internal.get('volume_label')}
【剧本核验状态】{base_internal.get('script_check', {}).get('label')} — {base_internal.get('script_check', {}).get('summary')}
{director_block}{silence_block}
【确定性事实锚点（所有引用数字必须100%出自此处或立场参数）】
{json.dumps(anchors, ensure_ascii=False)}

【相关催化资讯（无则忽略，严禁编造）】
{catalyst_line or "暂无经核实的重点催化"}

【dakang 全局立场参数】
- 极致缩量目标线：{stance.get('extreme_shrink_label')}（{stance.get('extreme_shrink_yi')}亿）
- 核心箱体区间：{stance.get('box_range')}
- 防守底线：{stance.get('defense_line') or '箱体下沿'}
- 当前策略主轴：{stance.get('current_strategy')}
- 加仓触发节点：{stance.get('add_position_node')}
- 中期展望：{stance.get('mid_term_outlook')}

【前序节点与增量接力（务必写出时间推进感，严禁复读前序原话）】
{prior_block}

【dakang 历史偏好参考（学神韵与节奏，勿抄旧数字）】
{samples_txt or "  （暂无同细分行情确认母本，请保持克制干脆的实战投顾口吻）"}
{f"偏好表达：{pos_phrases}" if pos_phrases else ""}
{f"禁用词：{neg_phrases}" if neg_phrases else ""}
{repair_block}"""

    return [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _validate_generated_pair(
    parsed: dict[str, Any],
    *,
    date_str: str,
    anchors: dict[str, Any],
    extra_sources: list[str],
    is_silent: bool,
) -> tuple[bool, list[str]]:
    """对 LLM 生成的 A/B 双稿做三道硬护栏核验：数字100%回溯 + 冰山术语零泄露 + 去AI腔 + 字数边界。"""
    errors: list[str] = []
    min_c, max_c = (35, 115) if is_silent else (75, 225)
    wd_short = weekday_label(date_str, "review")

    for key in ("card_a", "card_b"):
        c = parsed.get(key)
        if not isinstance(c, dict):
            errors.append(f"缺少 {key} 对象")
            continue
        hl = str(c.get("headline") or "").strip()
        bd = str(c.get("body") or "").strip()
        if len(hl) < 8 or len(hl) > 36:
            errors.append(f"{key}.headline 长度异常({len(hl)}字)")
        if len(bd) < min_c or len(bd) > max_c:
            errors.append(f"{key}.body 字数({len(bd)}字)超出允许范围({min_c}~{max_c}字)")
        if wd_short and not is_silent and wd_short not in bd:
            errors.append(f"{key}.body 缺少当日星期标识「{wd_short}」")

        full_text = f"{hl} {bd}"
        trace = verify_numbers_traceable(full_text, anchors, extra_texts=extra_sources)
        if not trace["passed"]:
            errors.append(f"{key} 含未溯源数字 {trace['untraced']}，请删除或改为事实锚点中的原数字")

        leaked = audit_iceberg_no_leak(full_text)
        if leaked:
            errors.append(f"{key} 泄露了内部冰山术语 {leaked}，对客文案必须剥离此类词汇")

        slop = audit_anti_ai_slop(f"{hl}\n{bd}")
        if not slop["passed"]:
            hits = slop.get("hits") or slop.get("banned_phrases") or ["AI套话或格式违规"]
            errors.append(f"{key} 触发去AI腔规则：{hits[:3]}")

    return (len(errors) == 0), errors


def generate_act_story(
    *,
    act_key: str,
    date_str: str,
    at_hhmm: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    regime: dict[str, Any],
    few_shot_info: dict[str, Any],
    catalyst_line: str,
    metrics: list[str],
    anomalies: list[dict[str, Any]] | None = None,
    prior_acts: dict[str, Any] | None = None,
    director_note: str = "",
) -> dict[str, Any]:
    """主入口：生成指定幕次的冰山推演（internal_brief）与对客 A/B 双稿原始标题正文。
    优先 LLM 驱动生成（带 1 次硬护栏自动修复重试）；若 LLM 不可用或校验未过则平滑降级至四幕独立兜底稿。
    """
    from . import llm

    act_key = normalize_act_key(act_key, at_hhmm)
    delta = compute_act_delta(act_key, anchors, prior_acts)
    internal_brief = build_deterministic_internal_brief(
        act_key=act_key,
        anchors=anchors,
        stance=stance,
        regime=regime,
        anomalies=anomalies,
        prior_acts=prior_acts,
        delta=delta,
    )
    if director_note and director_note.strip():
        internal_brief["director_note"] = director_note.strip()

    extra_sources = [
        str(stance.get("extreme_shrink_label") or "1.3万亿"),
        str(stance.get("extreme_shrink_yi") or "13000"),
        str(stance.get("current_strategy") or ""),
        str(stance.get("add_position_node") or ""),
        str(stance.get("mid_term_outlook") or "2027"),
        str(stance.get("box_range") or "3600至3652"),
        str(stance.get("defense_line") or ""),
        str(delta.get("summary") or ""),
        at_hhmm,
        catalyst_line,
        director_note,
        *metrics,
    ]
    is_silent = bool(internal_brief.get("silence_recommended"))

    raw_a: dict[str, str] | None = None
    raw_b: dict[str, str] | None = None
    scene_name = f"dakang_story_{act_key}"

    if llm.available(scene_name) or llm.available("dakang_0"):
        repair_feedback = ""
        for attempt in range(2):
            try:
                msgs = _build_llm_messages(
                    act_key=act_key,
                    date_str=date_str,
                    at_hhmm=at_hhmm,
                    anchors=anchors,
                    stance=stance,
                    regime=regime,
                    few_shot_info=few_shot_info,
                    catalyst_line=catalyst_line,
                    prior_acts=prior_acts,
                    delta=delta,
                    base_internal=internal_brief,
                    director_note=director_note,
                    repair_feedback=repair_feedback,
                )
                parsed, model_tag = llm.chat_json(
                    msgs,
                    scene=scene_name,
                    temperature=0.35 if attempt == 0 else 0.2,
                    max_tokens=1100,
                    read_timeout=38.0,
                    bypass_cache=bool(director_note or attempt > 0),
                )
                if isinstance(parsed, dict):
                    ok, errs = _validate_generated_pair(
                        parsed,
                        date_str=date_str,
                        anchors=anchors,
                        extra_sources=extra_sources,
                        is_silent=is_silent,
                    )
                    if ok:
                        raw_a = {
                            "headline": str(parsed["card_a"]["headline"]).strip(),
                            "body": re.sub(r"\s+", "", str(parsed["card_a"]["body"]).strip()),
                        }
                        raw_b = {
                            "headline": str(parsed["card_b"]["headline"]).strip(),
                            "body": re.sub(r"\s+", "", str(parsed["card_b"]["body"]).strip()),
                        }
                        llm_ib = parsed.get("internal_brief")
                        if isinstance(llm_ib, dict):
                            for fld in ("cycle_altitude", "capital_current", "retail_trap", "devil_advocate"):
                                val = str(llm_ib.get(fld) or "").strip()
                                if val:
                                    internal_brief[fld] = val
                        internal_brief["generation_mode"] = "llm_iceberg"
                        internal_brief["model_tag"] = model_tag
                        break
                    repair_feedback = "；".join(errs)
                    log.info("dakang 四幕剧 LLM 第 %d 次校验未通过(%s): %s", attempt + 1, act_key, repair_feedback)
            except Exception as exc:
                log.warning("dakang 四幕剧 LLM 生成异常(%s, attempt=%d): %s", act_key, attempt + 1, exc)
                break

    if not raw_a or not raw_b:
        raw_a, raw_b = compose_distinct_act_fallback(
            act_key=act_key,
            date_str=date_str,
            at_hhmm=at_hhmm,
            anchors=anchors,
            stance=stance,
            regime=regime,
            catalyst_line=catalyst_line,
            delta=delta,
            internal_brief=internal_brief,
            director_note=director_note,
        )
        internal_brief["generation_mode"] = "four_act_fallback"

    # 发前 1 秒红队体检灯（基于默认主推的 A 稿，同时兼容前端切 B 稿展示）
    internal_brief["red_team_lights"] = run_red_team_preflight(
        raw_a["headline"], raw_a["body"], anchors, stance, prior_acts
    )
    internal_brief["red_team_lights_b"] = run_red_team_preflight(
        raw_b["headline"], raw_b["body"], anchors, stance, prior_acts
    )

    return {
        "act_key": act_key,
        "delta": delta,
        "internal_brief": internal_brief,
        "raw_a": raw_a,
        "raw_b": raw_b,
    }
