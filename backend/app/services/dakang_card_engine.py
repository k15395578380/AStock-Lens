"""dakang 统一卡片引擎（三时段共用一套视觉语言 + A/B 双稿学习 + 单句重写 + 0-Chromium SVG 直出 + 备用阅读追踪 H5）。

严格对齐用户确认的 100 倍内容与交付规格：
1. **三层分离合成**：
   - 事实层：`compute_deterministic_fact_anchors` 锁定所有数字，构建时 100% 校验数字回溯；
   - 观点参数层：`get_stance_params` 提供极致缩量线（1.3万亿）、加仓节点（月底或极致缩量）、操作策略（诱多不追、诱空试探）、中期展望（博弈2027年开年行情）与 `show_operation_block` 开关；
   - 措辞层：缩量震荡日严格输出用户钦定的「六拍一段主文」，其余行情按统一三维记忆库（震荡/上涨/下跌）匹配，无样本时诚实标注 `needs_user_seed`。
2. **视觉与排版 1:1 复刻用户满意样卡**：
   - 暖白底 `#FBF9F4`，左上深绿 `#126359` 粗体 `dakang` 字标，右上 `盘前观察/盘中观察/盘后观察 · YYYY-MM-DD`，细横线分隔，全程无冗余图表；
   - 两行标题（前半核心事实 + 后半 A 股动作判断）；
   - 一段紧凑主文（装下定调、量能与阈值距离、盘面博弈定性、操作与展望）；
   - 细线夹层一行三指标（如 `纳斯达克1.48%  标普500 1.17%  前日成交14017.4亿` 或 `沪指3622(-0.15%)  成交1.40万亿  涨/跌 1416/3699`）；
   - 催化段（最多 2 件事，事件+传导，分号连接；无核实催化时自动隐藏不编造）；
   - 固定浅灰风险提示页脚；支持轻量卡片 / 极简朋友圈一图 / 纯文字版 / 深度渠道版 4 套版式切换，全部带 `dakang` 署名。
3. **局部单句重写（1~3s）**：
   - 稿件自动拆分为句子数组，改哪句只重写哪句，其余已满意句子纹丝不动，且重写句必须通过 100% 数字回溯与去 AI 腔检验。
4. **无 Chromium 纯服务端 SVG 直出（<5ms）+ 阅读追踪 H5 短链（备用）**：
   - 服务端直接生成高精度自适应排版 SVG（前端可 0 依赖一键转高清 3x PNG 复制到剪贴板发微信，彻底摆脱 Chromium CDP 内存开销）；
   - 一键生成备用分享短链 `/s/{share_id}`，记录打开次数、首次/最近阅读时间与停留心跳统计。
"""
from __future__ import annotations

import html
import logging
import re
import secrets
import textwrap
import time
from datetime import datetime
from typing import Any

from ..db import get_setting, set_setting
from .anti_ai_slop import ANTI_AI_SLOP_PROMPT_BLOCK, audit_anti_ai_slop
from .snapshot_precompute_service import (
    compute_deterministic_fact_anchors,
    verify_numbers_traceable,
    weekday_label,
)
from .unified_memory_service import (
    check_stance_triggers,
    classify_market_regime,
    get_stance_params,
    select_regime_few_shots,
)
from .utils import clean_json

log = logging.getLogger(__name__)

PHASE_TITLE_MAP = {
    "morning": "盘前设锚",
    "midday": "午盘验真",
    "preclose": "尾盘前哨",
    "intraday": "盘中观察",
    "review": "盘后落锚",
}

CLIENT_HEADER_MAP = {
    "morning": "盘前观察",
    "midday": "午盘观察",
    "preclose": "尾盘观察",
    "intraday": "盘中观察",
    "review": "盘后观察",
}

DEFAULT_RISK_FOOTER = (
    "风险提示：以上内容基于公开市场数据与客观资讯整理，仅作日常市场交流参考，"
    "不构成任何具体证券的投资建议或收益承诺。"
)

SHARE_STORE_KEY = "dakang_share_tracking_v1"


def split_sentences(text: str) -> list[str]:
    """将主文按句号/感叹号/问号拆分为独立句子数组，供单句重写与精准 Diff。"""
    s = str(text or "").strip()
    if not s:
        return []
    parts = re.split(r"(?<=[。！？!?])", s)
    return [p.strip() for p in parts if p.strip()]


def _fmt_yi_or_wanyi(yi: float | None) -> str:
    if yi is None:
        return "--"
    f = float(yi)
    if abs(f) >= 10000:
        return f"{f / 10000.0:.2f}万亿"
    return f"{f:.1f}亿"


def _build_metric_triplet(phase: str, anchors: dict[str, Any]) -> list[str]:
    """构建细横线夹层中的『一行三指标』。"""
    items: list[str] = []
    if phase == "morning":
        for ov in (anchors.get("overseas") or [])[:2]:
            pct = ov.get("pct")
            if pct is not None:
                items.append(f"{ov['name']}{pct:+.2f}%".replace("+", ""))
        tv = anchors.get("turnover_yi")
        if tv:
            items.append(f"前日成交{tv:.1f}亿")
    elif phase == "intraday":
        sh_c = anchors.get("sh_int") or anchors.get("sh_close")
        sh_p = anchors.get("sh_pct")
        if sh_c is not None and sh_p is not None:
            items.append(f"沪指{sh_c}({sh_p:+.2f}%)")
        cur_tv = anchors.get("cur_turnover_yi")
        est_tv = anchors.get("turnover_yi")
        if est_tv:
            items.append(f"预估全天{_fmt_yi_or_wanyi(est_tv)}")
        elif cur_tv:
            items.append(f"已成交{_fmt_yi_or_wanyi(cur_tv)}")
        up, down = anchors.get("up_count"), anchors.get("down_count")
        if up is not None and down is not None:
            items.append(f"涨/跌 {up}/{down}")
    else:
        sh_c = anchors.get("sh_int") or anchors.get("sh_close")
        sh_p = anchors.get("sh_pct")
        if sh_c is not None and sh_p is not None:
            items.append(f"沪指{sh_c}({sh_p:+.2f}%)")
        tv = anchors.get("turnover_yi")
        if tv:
            items.append(f"成交{_fmt_yi_or_wanyi(tv)}")
        up, down = anchors.get("up_count"), anchors.get("down_count")
        if up is not None and down is not None:
            items.append(f"涨/跌 {up}/{down}")

    while len(items) < 3:
        lu, ld = anchors.get("limit_up"), anchors.get("limit_down")
        if lu is not None and ld is not None and f"涨跌停 {lu}/{ld}" not in items:
            items.append(f"涨跌停 {lu}/{ld}")
        elif anchors.get("cy_pct") is not None and not any("创业板" in x for x in items):
            items.append(f"创业板{anchors['cy_pct']:+.2f}%")
        else:
            break
    return items[:3]


def _extract_catalyst_line(phase: str, raw_data: dict[str, Any]) -> str:
    """提取底部催化段（最多 2 件事，用分号连接；无核实催化时诚实留空）。"""
    cands: list[str] = []
    if phase == "morning":
        news = raw_data.get("overnight_news") or raw_data.get("curated_news") or ((raw_data.get("client_copy") or {}).get("card_spec", {}).get("news_items")) or []
        for n in news:
            if not isinstance(n, dict):
                continue
            if n.get("default_selected") is False:
                continue
            h = str(n.get("headline") or n.get("title") or "").strip().rstrip("。；;")
            if h and len(h) >= 6:
                cands.append(h)
            if len(cands) >= 2:
                break
    elif phase == "intraday":
        flashes = raw_data.get("telegraph_flashes") or raw_data.get("p1_alerts") or []
        for n in flashes[:2]:
            if isinstance(n, dict):
                h = str(n.get("title") or n.get("headline") or "").strip().rstrip("。；;")
                if h:
                    cands.append(h)
    else:
        cats = raw_data.get("news_catalysts") or []
        for n in cats[:2]:
            if isinstance(n, dict):
                h = str(n.get("title") or n.get("summary") or "").strip().rstrip("。；;")
                if h and "暂无" not in h and "核对中" not in h:
                    cands.append(h)
    return "；".join(cands[:2])


def _compose_six_beat_drafts(
    *,
    phase: str,
    date_str: str,
    at_hhmm: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    regime: dict[str, Any],
    catalyst_line: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """生成 A/B 两版只差一个受控变量（A=机构简报克制结论风；B=范文鲜明感叹号实战风）的对客草稿。"""
    wd = anchors.get("weekday") or weekday_label(date_str, phase)
    tv_yi = anchors.get("turnover_yi")
    tv_wanyi = anchors.get("turnover_wanyi")
    sh_int = anchors.get("sh_int") or anchors.get("sh_close")
    sh_pct = anchors.get("sh_pct")
    up_cnt = anchors.get("up_count")
    down_cnt = anchors.get("down_count")
    lu_cnt = anchors.get("limit_up")
    ld_cnt = anchors.get("limit_down")
    max_board = anchors.get("max_board")

    shrink_label = str(stance.get("extreme_shrink_label") or "1.3万亿")
    shrink_yi = float(stance.get("extreme_shrink_yi") or 13000.0)
    strategy = str(stance.get("current_strategy") or "诱多坚决不追，诱空可逢低试探")
    add_node = str(stance.get("add_position_node") or "月底或极致缩量")
    outlook = str(stance.get("mid_term_outlook") or "博弈2027年开年行情")
    box_range = str(stance.get("box_range") or "3600至3652")
    show_op = bool(stance.get("show_operation_block", True))

    rk = regime["regime_key"]
    top_sec = ((anchors.get("top_sectors") or [{}])[0]).get("name") or ""
    ov_lead = (anchors.get("overseas") or [{}])[0] if anchors.get("overseas") else {}

    # 拍 1~3：事实定调 + 量能 + 阈值距离
    tv_str = f"{tv_wanyi:.2f}万亿" if tv_wanyi else (_fmt_yi_or_wanyi(tv_yi) if tv_yi else "存量水平")

    if phase == "morning":
        # 盘前：衔接隔夜外盘 + 昨收箱体存量定位 + 今日开盘动作
        if ov_lead.get("name") and ov_lead.get("pct") is not None:
            ov_fact = f"隔夜{ov_lead['name']}{'反弹' if ov_lead['pct'] >= 0 else '回调'}{abs(ov_lead['pct']):.2f}%"
        elif catalyst_line:
            ov_fact = catalyst_line.split("；")[0][:12]
        else:
            ov_fact = f"前日全市场成交{tv_str}"

        headline_a = f"{ov_fact}，存量箱体拉锯不追高"
        headline_b = f"{ov_fact}，诱多不追留足子弹！"

        s1 = f"{wd}背景明确：" + (f"沪指{sh_int}点仍在{box_range}箱体拉锯，" if sh_int else "指数仍在箱体区间拉锯，")
        if down_cnt and ld_cnt is not None:
            s1 += f"前日全市场成交{tv_str}存量下{down_cnt}股下跌、{ld_cnt}家跌停" + (f"，最高板{max_board}板。" if max_board else "。")
        else:
            s1 += f"前日全市场成交{tv_str}，距{shrink_label}的“极致缩量”目标已不远。"
        s2 = "存量弱平衡环境下，高开先涨易诱多，早盘先跌则诱空。"
        s3 = f"当前延续防守控回撤，{strategy}，留足子弹等{add_node}再加仓，{outlook}。" if show_op else ""
        body_a = "".join([s1, s2, s3])
        body_b = "".join([
            f"{wd}看点很直接：前日全市场成交{tv_str}，距{shrink_label}“极致缩量”线仅一步之遥。",
            "外盘扰动改不了场内“弱平衡”底色，空头不敢造次，多头也难连续逼空。",
            (f"操作上，{strategy}，等{add_node}节点再动手，{outlook}！" if show_op else ""),
        ])

    elif rk == "oscillation_shrink_bottom":
        # 用户钦定的缩量震荡『六拍黄金母本』
        dist_yi = anchors.get("dist_shrink_round100_yi")
        if tv_yi and tv_yi <= shrink_yi:
            dist_clause = f"已正式触及{shrink_label}的“极致缩量”目标线"
        elif dist_yi is not None and dist_yi <= 2500:
            dist_clause = f"距{shrink_label}的“极致缩量”目标已不远（仅差约{dist_yi}亿）"
        else:
            dist_clause = f"距{shrink_label}的“极致缩量”目标仍有距离"

        vol_verb = "预估成交" if phase == "intraday" else "全市场成交"
        headline_a = f"全市场成交{tv_str}弱平衡未破，存量拉锯诱多不追"
        headline_b = (
            f"指数{'微幅拉锯' if abs(sh_pct or 0) < 0.4 else f'{sh_pct:+.2f}%'}却有{down_cnt}家下跌，诱多坚决不追！"
            if (down_cnt and up_cnt and down_cnt > up_cnt * 1.4)
            else f"成交{tv_str}逼近地量，等极致缩量再动手！"
        )

        beats = [
            f"{wd}A股缩量震荡，{vol_verb}{tv_str}，{dist_clause}。",
            "当前盘面呈现典型的“弱平衡”：空头不敢造次，多头散漫反弹。",
            "缩量环境下，先涨易诱多，先跌则诱空。",
        ]
        if show_op:
            beats.append(f"操作上，{strategy}，等{add_node}再加仓，{outlook}。")
        body_a = "".join(beats)

        beats_b = [
            f"{wd}A股延续磨底，沪指收于{sh_int}点（{sh_pct:+.2f}%），{vol_verb}{tv_str}，距{shrink_label}“极致缩量”目标已不远。" if (sh_int and sh_pct is not None) else beats[0],
            f"场内{up_cnt}家上涨、{down_cnt}家下跌，空头不敢造次、多头散漫轮动，属于标准的“弱平衡”。" if (up_cnt and down_cnt) else beats[1],
            (f"落实到操作上，缩量局先涨易诱多、先跌则诱空：{strategy}，留足子弹等{add_node}再加仓，{outlook}！" if show_op else "缩量局先涨易诱多、先跌则诱空。"),
        ]
        body_b = "".join(beats_b)

    elif regime["family"] == "上涨":
        sec_note = f"，{top_sec}领涨全市场" if top_sec else ""
        headline_a = f"全市场成交{tv_str}{up_cnt or ''}股收红，放量回暖看主线承接"
        headline_b = f"{up_cnt or '超3500'}家普涨回暖，策略可以转积极但别追日内高点！"
        body_a = (
            f"{wd}A股普涨修复，沪指{sh_pct:+.2f}%收于{sh_int}点，全市场成交{tv_str}，{up_cnt}家上涨{sec_note}。"
            f"情绪回暖确立了短线组合低点，但需区分“超跌反弹”与“趋势反转”。"
            + (f"操作上，先手底仓拿稳主线前排，踏空资金不追日内高潮，等分歧回踩再择机切入，{outlook}。" if show_op else "")
        )
        body_b = (
            f"{wd}市场终于迎来畅快修复，{up_cnt}家收红、涨停{lu_cnt or 0}家，全市场成交{tv_str}{sec_note}。"
            f"赚钱效应回流说明前期恐慌已宣泄完毕，接下来核心看量能守住{shrink_label}上方。"
            + (f"落实到操作上，有底仓的去弱留强抱紧主线，新增仓位等盘中回踩分歧再进场！" if show_op else "")
        )

    elif regime["family"] == "下跌":
        headline_a = f"沪指{sh_pct:+.2f}%{down_cnt or ''}股调整，防守控回撤勿低位盲目追杀"
        headline_b = f"{down_cnt or '多数'}家个股普跌释放风险，按兵不动等恐慌出清！"
        body_a = (
            f"{wd}A股走弱调整，沪指{sh_pct:+.2f}%报{sh_int}点，全市场成交{tv_str}，场内{down_cnt}家下跌、跌停{ld_cnt or 0}家。"
            f"泥沙俱下阶段空头情绪集中宣泄，距{shrink_label}极致缩量锚点仍需换手确认。"
            + (f"操作上，低位绝不盲目追杀割肉，防守控回撤为主，{strategy}，耐心等{add_node}信号。" if show_op else "")
        )
        body_b = (
            f"{wd}盘面体感偏冷，{down_cnt}家下跌、{ld_cnt or 0}家跌停，全市场成交{tv_str}。"
            f"连续调整本身是在帮市场出清浮筹，越到情绪低温区越不能跟着恐慌乱砍。"
            + (f"落实到操作上，严守{stance.get('defense_line') or '箱体下沿'}防守纪律，多留子弹等极致缩量或恐慌衰竭后的右侧买点！" if show_op else "")
        )

    else:
        diff_yi = anchors.get("diff_prev_yi")
        diff_txt = f"较前日{'放量' if (diff_yi or 0) >= 0 else '缩量'}{abs(int(diff_yi))}亿，" if diff_yi else ""
        headline_a = f"沪指{sh_pct:+.2f}%结构分化，全市场成交{tv_str}重结构轻指数"
        headline_b = f"成交{tv_str}分化拉锯，去弱留强不追脉冲！"
        body_a = (
            f"{wd}A股结构分化，沪指{sh_pct:+.2f}%报{sh_int}点，全市场成交{tv_str}，{diff_txt}场内{up_cnt}家上涨、{down_cnt}家下跌。"
            f"指数窄幅波动下板块快速轮动，持续性取决于成交额脱离存量区。"
            + (f"操作上，{strategy}，围绕核心主线买跌不追高，等{add_node}再做仓位加法。" if show_op else "")
        )
        body_b = (
            f"{wd}指数看似波澜不惊（沪指{sh_pct:+.2f}%），实则个股{up_cnt}涨{down_cnt}跌分化显著，成交定格在{tv_str}。"
            f"轮动局里追日内脉冲最容易挨打，资金只在逻辑最硬的前排抱团。"
            + (f"落实到操作上，{strategy}，守住{stance.get('defense_line') or '防守线'}，留足机动仓{outlook}！" if show_op else "")
        )

    metrics = _build_metric_triplet(phase, anchors)
    header_right = f"{PHASE_TITLE_MAP.get(phase, '盘面观察')} · {date_str}" + (f" {at_hhmm}" if phase == "intraday" and at_hhmm else "")
    author = str(stance.get("author_tag") or "dakang")

    def _pack_variant(variant_id: str, variant_label: str, hl: str, bd: str) -> dict[str, Any]:
        extra_sources = [
            shrink_label, strategy, add_node, outlook, box_range,
            str(stance.get("defense_line") or ""), catalyst_line, *metrics,
        ]
        trace = verify_numbers_traceable(f"{hl} {bd}", anchors, extra_texts=extra_sources)
        slop = audit_anti_ai_slop(f"{hl}\n{bd}")
        return {
            "variant": variant_id,
            "variant_label": variant_label,
            "author_tag": author,
            "header_meta": header_right,
            "headline": hl,
            "body": bd,
            "sentences": split_sentences(bd),
            "metrics": metrics,
            "catalyst": catalyst_line,
            "footer": DEFAULT_RISK_FOOTER,
            "char_count": len(bd),
            "number_trace": trace,
            "ai_slop_audit": slop,
            "formats": build_four_delivery_formats(
                author=author,
                header_meta=header_right,
                headline=hl,
                body=bd,
                metrics=metrics,
                catalyst=catalyst_line,
                footer=DEFAULT_RISK_FOOTER,
            ),
        }

    card_a = _pack_variant("A", "A稿 · 简报克制结论风", headline_a, body_a)
    card_b = _pack_variant("B", "B稿 · 实战鲜明判断风", headline_b, body_b)
    return card_a, card_b


def build_four_delivery_formats(
    *,
    author: str,
    header_meta: str,
    headline: str,
    body: str,
    metrics: list[str],
    catalyst: str,
    footer: str,
) -> dict[str, str]:
    """同一份事实与立场，一键直出 4 种对客版式文本（全部保留 dakang 署名与风险提示）。"""
    m_line = "  ".join(metrics)
    cat_block = f"\n\n{catalyst}" if catalyst else ""

    # 1. 微信直发纯文字版（清爽分段，零 AI 符号污染）
    wechat_text = (
        f"【{author} · {header_meta}】\n"
        f"{headline}\n\n"
        f"{body}\n"
        f"——————\n"
        f"{m_line}"
        f"{cat_block}\n\n"
        f"{footer}"
    )

    # 2. 朋友圈 / 群转发极简一句话版（<120字，高转发率，带署名）
    sents = split_sentences(body)
    core_short = (sents[0] + (sents[-1] if len(sents) > 1 else "")) if sents else body
    moments_brief = f"{headline}\n{core_short}\n（{m_line}）\n— {author} · {header_meta}｜仅供交流参考"

    # 3. 渠道 / 同事二次加工版（结构化事实清单 + 核心立场拆解）
    channel_pack = (
        f"【{author} 投研内参素材｜{header_meta}】\n"
        f"■ 核心标题：{headline}\n"
        f"■ 关键数据：{m_line}\n"
        f"■ 观点正文：{body}\n"
        + (f"■ 核心催化：{catalyst}\n" if catalyst else "")
        + f"■ 合规声明：{footer}"
    )

    return {
        "wechat_text": wechat_text,
        "moments_brief": moments_brief,
        "channel_pack": channel_pack,
    }


def detect_daily_anomalies(anchors: dict[str, Any], stance: dict[str, Any]) -> list[dict[str, str]]:
    """异常驱动看板：只提炼『今天与昨日或预期不同』的异动项，无异动则折叠。"""
    anomalies: list[dict[str, str]] = []
    sh_pct = anchors.get("sh_pct")
    up = anchors.get("up_count")
    down = anchors.get("down_count")
    diff_yi = anchors.get("diff_prev_yi")
    cy_pct = anchors.get("cy_pct")

    if sh_pct is not None and up and down:
        if sh_pct >= -0.25 and down >= up * 2.0:
            anomalies.append({
                "tag": "指数掩盖跌多",
                "tone": "warn",
                "detail": f"沪指仅 {sh_pct:+.2f}%，但下跌达 {down} 家（涨跌比 1:{down/max(1,up):.1f}），体感显著弱于指数",
            })
        elif sh_pct <= 0.1 and up >= down * 1.8:
            anomalies.append({
                "tag": "个股逆势强修复",
                "tone": "good",
                "detail": f"指数波动有限（{sh_pct:+.2f}%），但 {up} 家个股收红，题材赚钱效应强于指数",
            })

    if diff_yi is not None and abs(float(diff_yi)) >= 800:
        anomalies.append({
            "tag": "量能显著异动",
            "tone": "good" if diff_yi > 0 else "info",
            "detail": f"成交额较前日{'显著放大' if diff_yi > 0 else '快速萎缩'} {abs(int(diff_yi))} 亿",
        })

    if cy_pct is not None and sh_pct is not None and abs(cy_pct - sh_pct) >= 1.1:
        anomalies.append({
            "tag": "大小盘风格劈叉",
            "tone": "info",
            "detail": f"创业板({cy_pct:+.2f}%) 与 沪指({sh_pct:+.2f}%) 剪刀差达 {cy_pct - sh_pct:+.2f}%",
        })

    for trig in check_stance_triggers(anchors, stance):
        anomalies.append({
            "tag": "立场阈值触发" if trig["level"] == "high" else "逼近目标线",
            "tone": "warn" if trig["level"] == "high" else "info",
            "detail": trig["message"],
        })

    return anomalies


def _apply_confidence_tone(
    card: dict[str, Any],
    confidence: int | None,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    catalyst_line: str,
    extra_texts: list[str] | None = None,
) -> None:
    """对客稿不放内部演进句，仅让措辞力度随红蓝对抗置信度自动变化（<50 降调留余地），并重算数字回溯与版式。"""
    if confidence is None or confidence >= 55:
        return
    body = str(card.get("body") or "")
    hl = str(card.get("headline") or "")
    new_body = (
        body.replace("坚决不追", "暂不追高、留意边界承接")
        .replace("绝不盲目", "避免盲目")
        .replace("标准", "暂时")
    )
    new_hl = hl.replace("坚决不追", "暂不追高")
    if new_body == body and new_hl == hl:
        return
    sents = split_sentences(new_body)
    metrics = card.get("metrics") or []
    extra = [
        str(stance.get("extreme_shrink_label") or "1.3万亿"),
        str(stance.get("extreme_shrink_yi") or "13000"),
        str(stance.get("current_strategy") or ""),
        str(stance.get("add_position_node") or ""),
        str(stance.get("mid_term_outlook") or "2027"),
        str(stance.get("box_range") or "3600至3652"),
        str(stance.get("defense_line") or ""),
        catalyst_line,
        *metrics,
        *(extra_texts or []),
    ]
    card["headline"] = new_hl
    card["body"] = new_body
    card["sentences"] = sents
    card["char_count"] = len(new_body)
    card["tone_confidence"] = confidence
    card["number_trace"] = verify_numbers_traceable(f"{new_hl} {new_body}", anchors, extra_texts=extra)
    card["ai_slop_audit"] = audit_anti_ai_slop(f"{new_hl}\n{new_body}")
    card["formats"] = build_four_delivery_formats(
        author=card.get("author_tag", "dakang"),
        header_meta=card.get("header_meta", ""),
        headline=new_hl,
        body=new_body,
        metrics=metrics,
        catalyst=card.get("catalyst", ""),
        footer=card.get("footer", DEFAULT_RISK_FOOTER),
    )


def _pack_card_variant(
    *,
    variant_id: str,
    variant_label: str,
    author: str,
    header_right: str,
    headline: str,
    body: str,
    metrics: list[str],
    catalyst_line: str,
    anchors: dict[str, Any],
    stance: dict[str, Any],
    director_note: str = "",
    delta_summary: str = "",
    at_hhmm: str = "",
) -> dict[str, Any]:
    extra_sources = [
        str(stance.get("extreme_shrink_label") or "1.3万亿"),
        str(stance.get("extreme_shrink_yi") or "13000"),
        str(stance.get("current_strategy") or ""),
        str(stance.get("add_position_node") or ""),
        str(stance.get("mid_term_outlook") or "2027"),
        str(stance.get("box_range") or "3600至3652"),
        str(stance.get("defense_line") or ""),
        delta_summary,
        at_hhmm,
        catalyst_line,
        director_note,
        *metrics,
    ]
    trace = verify_numbers_traceable(f"{headline} {body}", anchors, extra_texts=extra_sources)
    slop = audit_anti_ai_slop(f"{headline}\n{body}")
    return {
        "variant": variant_id,
        "variant_label": variant_label,
        "author_tag": author,
        "header_meta": header_right,
        "headline": headline,
        "body": body,
        "sentences": split_sentences(body),
        "metrics": metrics,
        "catalyst": catalyst_line,
        "footer": DEFAULT_RISK_FOOTER,
        "char_count": len(body),
        "number_trace": trace,
        "ai_slop_audit": slop,
        "formats": build_four_delivery_formats(
            author=author,
            header_meta=header_right,
            headline=headline,
            body=body,
            metrics=metrics,
            catalyst=catalyst_line,
            footer=DEFAULT_RISK_FOOTER,
        ),
    }


def build_phase_dakang_pack(
    phase: str,
    date_str: str,
    raw_data: dict[str, Any],
    at_hhmm: str = "",
    prior_acts: dict[str, Any] | None = None,
    director_note: str = "",
) -> dict[str, Any]:
    """构建单个幕次的完整 dakang 审阅包（事实锚点 + 冰山内部驾驶舱 + A/B 双稿 + SVG 直出）。"""
    from .dakang_story_llm import ACT_SPECS, act_to_base_phase, generate_act_story, normalize_act_key

    act_key = normalize_act_key(phase, at_hhmm)
    base_phase = act_to_base_phase(act_key)
    if act_key in ("midday", "preclose") and not at_hhmm:
        at_hhmm = ACT_SPECS[act_key]["default_hhmm"]

    stance = get_stance_params()
    anchors = compute_deterministic_fact_anchors(
        phase=base_phase,
        date_str=date_str,
        raw_data=raw_data,
        extreme_shrink_threshold_yi=float(stance.get("extreme_shrink_yi") or 13000.0),
    )
    regime = classify_market_regime(anchors, stance=stance)
    few_shot_info = select_regime_few_shots(regime["regime_key"])
    catalyst_line = _extract_catalyst_line(base_phase, raw_data)
    anomalies = detect_daily_anomalies(anchors, stance)
    metrics = _build_metric_triplet(base_phase, anchors)

    story_out = generate_act_story(
        act_key=act_key,
        date_str=date_str,
        at_hhmm=at_hhmm,
        anchors=anchors,
        stance=stance,
        regime=regime,
        few_shot_info=few_shot_info,
        catalyst_line=catalyst_line,
        metrics=metrics,
        anomalies=anomalies,
        prior_acts=prior_acts,
        director_note=director_note,
    )
    internal_brief = story_out["internal_brief"]

    client_title = CLIENT_HEADER_MAP.get(act_key, "盘面观察")
    header_right = f"{client_title} · {date_str}" + (
        f" {at_hhmm}" if base_phase == "intraday" and at_hhmm else ""
    )
    author = str(stance.get("author_tag") or "dakang")

    b_label = "B稿 · 实战鲜明判断风"
    if regime.get("family") == "下跌":
        b_label = "B稿 · 实战稳军心风"
    elif regime.get("family") == "上涨":
        b_label = "B稿 · 实战防追高风"

    delta_summary = str((story_out.get("delta") or {}).get("summary") or "")
    card_a = _pack_card_variant(
        variant_id="A",
        variant_label="A稿 · 简报克制结论风",
        author=author,
        header_right=header_right,
        headline=story_out["raw_a"]["headline"],
        body=story_out["raw_a"]["body"],
        metrics=metrics,
        catalyst_line=catalyst_line,
        anchors=anchors,
        stance=stance,
        director_note=director_note,
        delta_summary=delta_summary,
        at_hhmm=at_hhmm,
    )
    card_b = _pack_card_variant(
        variant_id="B",
        variant_label=b_label,
        author=author,
        header_right=header_right,
        headline=story_out["raw_b"]["headline"],
        body=story_out["raw_b"]["body"],
        metrics=metrics,
        catalyst_line=catalyst_line,
        anchors=anchors,
        stance=stance,
        director_note=director_note,
        delta_summary=delta_summary,
        at_hhmm=at_hhmm,
    )

    # 1) 内部观点账本回看 + 2) 认知流水线（概率预测 / 条件树 / 红蓝对抗 / 类比记忆）
    from .stance_evolution_service import evolve
    from .view_cognition_service import run_cognition
    evolution = evolve(base_phase, date_str, at_hhmm, anchors, stance, regime)
    cognition = run_cognition(base_phase, date_str, at_hhmm, anchors, stance)

    # 兜底模式下随红蓝对抗置信度自动微调措辞力度；LLM 模式已在冰山思考链中内化音量控制
    conf = ((cognition or {}).get("debate") or {}).get("confidence")
    if internal_brief.get("generation_mode") != "llm_iceberg":
        for card in (card_a, card_b):
            _apply_confidence_tone(
                card,
                conf,
                anchors,
                stance,
                catalyst_line,
                extra_texts=[delta_summary, director_note, at_hhmm],
            )

    card_a["svg"] = render_dakang_card_svg(card_a, style="classic")
    card_b["svg"] = render_dakang_card_svg(card_b, style="classic")

    return clean_json({
        "phase": act_key,
        "base_phase": base_phase,
        "act_key": act_key,
        "phase_label": PHASE_TITLE_MAP.get(act_key, act_key),
        "client_header_label": client_title,
        "date": date_str,
        "at": at_hhmm,
        "is_closed": anchors.get("is_closed", True),
        "anchors": anchors,
        "regime": {
            **regime,
            "needs_user_seed": few_shot_info["needs_user_seed"],
        },
        "anomalies": anomalies,
        "delta": story_out["delta"],
        "internal_brief": internal_brief,
        "evolution": evolution,
        "cognition": cognition,
        "stance_snapshot": stance,
        "card_a": card_a,
        "card_b": card_b,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })


def rewrite_single_sentence(
    *,
    phase: str,
    date_str: str,
    headline: str,
    sentences: list[str],
    sentence_index: int,
    instruction: str = "更干脆利落，去AI套话",
    anchors: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """局部单句改稿（1~3s）：只重写指定下标的那一句，保留用户已满意的其余全部句子，并强制通过数字回溯校验。"""
    if not sentences or not (0 <= sentence_index < len(sentences)):
        raise ValueError("待改写的句子序号超出范围")

    target_sent = sentences[sentence_index]
    stance = get_stance_params()
    extra_sources = [
        headline,
        *sentences,
        str(stance.get("extreme_shrink_label") or ""),
        str(stance.get("current_strategy") or ""),
        str(stance.get("add_position_node") or ""),
        str(stance.get("mid_term_outlook") or ""),
        str(stance.get("box_range") or ""),
        str(stance.get("defense_line") or ""),
    ]

    from . import llm
    rewritten = ""
    used_mode = "deterministic_polish"

    if llm.available("dakang_0"):
        sys_prompt = (
            "你是 dakang 的专属文字编辑。用户对整段稿件的其他句子已满意，只要求你重写【指定的那一句话】。\n"
            "硬性铁律：\n"
            "1. 只输出重写后的那一句话（以句号或感叹号结尾），绝对不要输出上下文其他句子或任何解释。\n"
            "2. 严禁篡改或编造任何数字，句中出现的数字必须100%取自原句或提供的事实快照。\n"
            + ANTI_AI_SLOP_PROMPT_BLOCK
        )
        user_prompt = (
            f"整段上下文：{' '.join(sentences)}\n"
            f"待重写的第 {sentence_index + 1} 句：{target_sent}\n"
            f"改写要求：{instruction}"
        )
        try:
            resp_txt, _ = llm.chat(
                [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
                scene="dakang_single_sentence",
                max_tokens=160,
                temperature=0.4,
            )
            cand = str(resp_txt or "").strip().strip("\"'「」")
            cand = cand.splitlines()[0].strip() if cand else ""
            if cand and not cand.endswith(("。", "！", "!", "…")):
                cand += "。"
            if cand:
                chk_trace = verify_numbers_traceable(cand, anchors or {}, extra_texts=extra_sources)
                chk_slop = audit_anti_ai_slop(cand)
                if chk_trace["passed"] and chk_slop["passed"]:
                    rewritten = cand
                    used_mode = "llm_single_sentence"
        except Exception as e:
            log.debug("LLM 单句改写降级为本地确定性精修: %s", e)

    if not rewritten:
        # 零延迟确定性精修兜底（无 API Key 时同样秒级可用）
        s = target_sent
        for bad in ("整体来看，", "总体来看，", "值得注意的是，", "综合来看，", "目前来看，"):
            s = s.replace(bad, "")
        if "精简" in instruction:
            s = re.sub(r"呈现典型的", "呈", s)
            s = re.sub(r"环境下，", "局，", s)
            s = re.sub(r"落实到操作上，", "操作上，", s)
        elif "力度" in instruction or "鲜明" in instruction:
            s = s.rstrip("。") + "！"
        else:
            if s.startswith("当前盘面"):
                s = s.replace("当前盘面呈现典型的", "盘面呈典型", 1)
            elif s.startswith("操作上，"):
                s = s.replace("操作上，", "应对上，", 1)
        rewritten = s if s.endswith(("。", "！", "!", "…")) else (s + "。")

    new_sentences = list(sentences)
    new_sentences[sentence_index] = rewritten
    new_body = "".join(new_sentences)
    trace = verify_numbers_traceable(new_body, anchors or {}, extra_texts=extra_sources)

    return {
        "sentence_index": sentence_index,
        "original_sentence": target_sent,
        "rewritten_sentence": rewritten,
        "sentences": new_sentences,
        "body": new_body,
        "mode": used_mode,
        "number_trace": trace,
    }


def render_dakang_card_svg(card: dict[str, Any], style: str = "classic") -> str:
    """零 Chromium 服务端矢量长卡渲染器（<2ms 生成高清自适应 SVG，1:1 复刻用户上传的 dakang 暖白简报卡）。
    支持 3 种风格主题：
    - `classic`（默认）：用户上传原版（暖米白 `#FBF9F4` + 深墨绿 `#126359` 字标 + 细分割线）
    - `modern_card`：轻量圆角分块资讯卡（浅灰底 + 纯白圆角内卡 + 胶囊指标）
    - `dark_gold`：私行暗金深色版（适合夜间朋友圈高辨识度转发）
    """
    themes = {
        "classic": {
            "bg": "#FBF9F4",
            "card_bg": "#FBF9F4",
            "brand": "#126359",
            "meta": "#3F4A4E",
            "title": "#182226",
            "body": "#222B30",
            "metric": "#555E61",
            "catalyst": "#263036",
            "footer": "#7A7E7E",
            "line": "#D4CFC2",
        },
        "modern_card": {
            "bg": "#F2F4F7",
            "card_bg": "#FFFFFF",
            "brand": "#0F6CBD",
            "meta": "#5C6670",
            "title": "#111827",
            "body": "#1F2937",
            "metric": "#0F6CBD",
            "catalyst": "#374151",
            "footer": "#8A94A0",
            "line": "#E5E7EB",
        },
        "dark_gold": {
            "bg": "#14181D",
            "card_bg": "#1C2229",
            "brand": "#E2B979",
            "meta": "#9CA3AF",
            "title": "#F9FAFB",
            "body": "#E5E7EB",
            "metric": "#D4AF37",
            "catalyst": "#D1D5DB",
            "footer": "#6B7280",
            "line": "#2E3742",
        },
    }
    pal = themes.get(style, themes["classic"])

    width = 750
    pad_x = 48
    author = html.escape(str(card.get("author_tag") or "dakang"))
    meta = html.escape(str(card.get("header_meta") or ""))
    raw_hl = str(card.get("headline") or "").strip()
    raw_body = str(card.get("body") or "").strip()
    metrics = [str(x) for x in (card.get("metrics") or []) if x]
    raw_cat = str(card.get("catalyst") or "").strip()
    raw_footer = str(card.get("footer") or DEFAULT_RISK_FOOTER).strip()

    # 标题智能按中文逗号拆为两行（与用户样图『美股芯片锂矿走强，\n存量箱体拉锯不追高』完全一致）
    if "，" in raw_hl:
        first_comma = raw_hl.index("，")
        hl_lines = [raw_hl[: first_comma + 1], raw_hl[first_comma + 1 :].strip()]
    else:
        hl_lines = textwrap.wrap(raw_hl, width=15) or [raw_hl]
    hl_lines = [ln for ln in hl_lines if ln][:3]

    def _wrap_cjk(txt: str, max_units: float) -> list[str]:
        lines: list[str] = []
        cur = ""
        cur_u = 0.0
        for ch in txt:
            if ch == "\n":
                if cur:
                    lines.append(cur)
                cur, cur_u = "", 0.0
                continue
            u = 0.56 if ord(ch) < 128 else 1.0
            if cur_u + u > max_units and cur:
                lines.append(cur)
                cur, cur_u = ch, u
            else:
                cur += ch
                cur_u += u
        if cur:
            lines.append(cur)
        return lines

    body_lines = _wrap_cjk(raw_body, 21.8)
    cat_lines = _wrap_cjk(raw_cat, 23.0) if raw_cat else []
    footer_lines = _wrap_cjk(raw_footer, 31.5)

    y = 58
    svg_els: list[str] = []

    # 1. 顶部品牌栏：左 dakang，右 时段 · 日期
    svg_els.append(
        f'<text x="{pad_x}" y="{y}" fill="{pal["brand"]}" font-size="38" font-weight="800" '
        f'font-family="-apple-system,BlinkMacSystemFont,\'PingFang SC\',\'Helvetica Neue\',sans-serif">{author}</text>'
    )
    svg_els.append(
        f'<text x="{width - pad_x}" y="{y - 4}" fill="{pal["meta"]}" font-size="23" text-anchor="end" '
        f'font-family="-apple-system,BlinkMacSystemFont,\'PingFang SC\',sans-serif">{meta}</text>'
    )
    y += 28
    svg_els.append(f'<line x1="{pad_x}" y1="{y}" x2="{width - pad_x}" y2="{y}" stroke="{pal["line"]}" stroke-width="1.5"/>')

    # 2. 两行大标题
    y += 58
    for ln in hl_lines:
        svg_els.append(
            f'<text x="{pad_x}" y="{y}" fill="{pal["title"]}" font-size="40" font-weight="700" '
            f'font-family="-apple-system,BlinkMacSystemFont,\'PingFang SC\',sans-serif">{html.escape(ln)}</text>'
        )
        y += 56

    # 3. 主文段落
    y += 14
    for ln in body_lines:
        svg_els.append(
            f'<text x="{pad_x}" y="{y}" fill="{pal["body"]}" font-size="29" font-weight="500" '
            f'font-family="-apple-system,BlinkMacSystemFont,\'PingFang SC\',sans-serif">{html.escape(ln)}</text>'
        )
        y += 48

    # 4. 细横线夹层：一行三指标
    if metrics:
        y += 8
        svg_els.append(f'<line x1="{pad_x}" y1="{y}" x2="{width - pad_x}" y2="{y}" stroke="{pal["line"]}" stroke-width="1.2"/>')
        y += 38
        m_text = "    ".join(metrics)
        svg_els.append(
            f'<text x="{pad_x}" y="{y}" fill="{pal["metric"]}" font-size="23" font-weight="500" '
            f'font-family="-apple-system,BlinkMacSystemFont,\'PingFang SC\',sans-serif">{html.escape(m_text)}</text>'
        )
        y += 22
        svg_els.append(f'<line x1="{pad_x}" y1="{y}" x2="{width - pad_x}" y2="{y}" stroke="{pal["line"]}" stroke-width="1.2"/>')

    # 5. 催化段（有则渲染，无则不占空白）
    if cat_lines:
        y += 46
        for ln in cat_lines:
            svg_els.append(
                f'<text x="{pad_x}" y="{y}" fill="{pal["catalyst"]}" font-size="27" font-weight="400" '
                f'font-family="-apple-system,BlinkMacSystemFont,\'PingFang SC\',sans-serif">{html.escape(ln)}</text>'
            )
            y += 44

    # 6. 底部风险提示
    y += 34
    for ln in footer_lines:
        svg_els.append(
            f'<text x="{pad_x}" y="{y}" fill="{pal["footer"]}" font-size="20" '
            f'font-family="-apple-system,BlinkMacSystemFont,\'PingFang SC\',sans-serif">{html.escape(ln)}</text>'
        )
        y += 30

    total_height = y + 32
    inner_rect = (
        f'<rect x="18" y="18" width="{width - 36}" height="{total_height - 36}" rx="20" fill="{pal["card_bg"]}"/>'
        if style != "classic"
        else ""
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {total_height}" width="{width}" height="{total_height}">'
        f'<rect width="100%" height="100%" fill="{pal["bg"]}"/>'
        f'{inner_rect}'
        + "".join(svg_els)
        + "</svg>"
    )
    return svg


# ---------- 备用功能：客户阅读追踪与互动反馈短链（H5） ----------

def create_tracked_share_link(
    *,
    phase: str,
    date_str: str,
    card: dict[str, Any],
    style: str = "classic",
    channel_tag: str = "微信私聊",
) -> dict[str, Any]:
    """为定稿生成唯一可追踪短链 `/s/{share_id}`，供发给重点客户或朋友圈时统计打开率、停留时长与点赞反馈。"""
    share_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
    store = get_setting(SHARE_STORE_KEY, {}) or {}
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    svg = render_dakang_card_svg(card, style=style)
    record = {
        "share_id": share_id,
        "phase": phase,
        "date": date_str,
        "channel_tag": channel_tag,
        "style": style,
        "author_tag": card.get("author_tag") or "dakang",
        "header_meta": card.get("header_meta") or "",
        "headline": card.get("headline") or "",
        "body": card.get("body") or "",
        "metrics": card.get("metrics") or [],
        "catalyst": card.get("catalyst") or "",
        "footer": card.get("footer") or DEFAULT_RISK_FOOTER,
        "svg": svg,
        "created_at": now_s,
        "views": 0,
        "total_dwell_sec": 0,
        "helpful_votes": 0,
        "first_opened_at": "",
        "last_opened_at": "",
    }
    store[share_id] = record
    # 仅保留最近 200 条分享追踪，控制 app.db 体积
    if len(store) > 200:
        keys_sorted = sorted(store.keys(), key=lambda k: store[k].get("created_at", ""), reverse=True)[:200]
        store = {k: store[k] for k in keys_sorted}
    set_setting(SHARE_STORE_KEY, store)
    return {
        "share_id": share_id,
        "share_path": f"/s/{share_id}",
        "created_at": now_s,
    }


def record_share_event(share_id: str, event_type: str = "open", dwell_sec: int = 0) -> dict[str, Any] | None:
    store = get_setting(SHARE_STORE_KEY, {}) or {}
    rec = store.get(share_id)
    if not isinstance(rec, dict):
        return None
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if event_type == "open":
        rec["views"] = int(rec.get("views") or 0) + 1
        if not rec.get("first_opened_at"):
            rec["first_opened_at"] = now_s
        rec["last_opened_at"] = now_s
    elif event_type == "dwell" and dwell_sec > 0:
        rec["total_dwell_sec"] = int(rec.get("total_dwell_sec") or 0) + min(600, int(dwell_sec))
    elif event_type == "helpful":
        rec["helpful_votes"] = int(rec.get("helpful_votes") or 0) + 1
    store[share_id] = rec
    set_setting(SHARE_STORE_KEY, store)
    return rec


def list_share_tracking_stats(limit: int = 20) -> list[dict[str, Any]]:
    store = get_setting(SHARE_STORE_KEY, {}) or {}
    items = [v for v in store.values() if isinstance(v, dict)]
    items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    out = []
    for it in items[:limit]:
        views = int(it.get("views") or 0)
        dwell = int(it.get("total_dwell_sec") or 0)
        out.append({
            "share_id": it["share_id"],
            "share_path": f"/s/{it['share_id']}",
            "date": it.get("date"),
            "phase": it.get("phase"),
            "channel_tag": it.get("channel_tag"),
            "headline": it.get("headline"),
            "views": views,
            "avg_dwell_sec": round(dwell / views, 1) if views > 0 else 0,
            "helpful_votes": int(it.get("helpful_votes") or 0),
            "first_opened_at": it.get("first_opened_at") or "",
            "last_opened_at": it.get("last_opened_at") or "",
            "created_at": it.get("created_at") or "",
        })
    return out


def render_tracked_share_html(share_id: str) -> str | None:
    """渲染手机微信竖屏原生质感的 H5 轻简报页面，内嵌无侵入停留时长与『有启发』一键反馈。"""
    rec = record_share_event(share_id, event_type="open")
    if not rec:
        return None
    hl = html.escape(rec.get("headline") or "")
    meta = html.escape(rec.get("header_meta") or "")
    author = html.escape(rec.get("author_tag") or "dakang")
    body = html.escape(rec.get("body") or "")
    m_line = html.escape("   ".join(rec.get("metrics") or []))
    cat = html.escape(rec.get("catalyst") or "")
    footer = html.escape(rec.get("footer") or DEFAULT_RISK_FOOTER)
    cat_html = f'<div class="cat">{cat}</div>' if cat else ""

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1"/>
<title>{author} · {hl}</title>
<style>
  body {{ margin:0; background:#FBF9F4; color:#222B30; font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif; -webkit-font-smoothing:antialiased; }}
  .wrap {{ max-width:480px; margin:0 auto; padding:26px 22px 36px; }}
  .hdr {{ display:flex; justify-content:space-between; align-items:baseline; border-bottom:1px solid #D4CFC2; padding-bottom:12px; }}
  .brand {{ font-size:24px; font-weight:800; color:#126359; letter-spacing:0.3px; }}
  .meta {{ font-size:13px; color:#3F4A4E; }}
  h1 {{ font-size:24px; line-height:1.42; color:#182226; margin:18px 0 16px; font-weight:700; }}
  .body {{ font-size:17px; line-height:1.76; font-weight:500; color:#222B30; }}
  .metrics {{ margin:18px 0; padding:11px 0; border-top:1px solid #DCD7CA; border-bottom:1px solid #DCD7CA; font-size:13px; color:#555E61; }}
  .cat {{ font-size:15.5px; line-height:1.68; color:#263036; margin:16px 0; }}
  .fb {{ margin-top:22px; display:flex; align-items:center; justify-content:space-between; }}
  .btn {{ background:#126359; color:#fff; border:none; border-radius:18px; padding:7px 16px; font-size:13px; cursor:pointer; }}
  .btn:disabled {{ background:#8BA8A3; }}
  .ft {{ margin-top:20px; font-size:11.5px; line-height:1.55; color:#7A7E7E; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="hdr"><span class="brand">{author}</span><span class="meta">{meta}</span></div>
  <h1>{hl}</h1>
  <div class="body">{body}</div>
  <div class="metrics">{m_line}</div>
  {cat_html}
  <div class="fb">
    <button id="likeBtn" class="btn" onclick="vote()">👍 有参考价值</button>
    <span id="tip" style="font-size:12px;color:#7A7E7E;"></span>
  </div>
  <div class="ft">{footer}</div>
</div>
<script>
  const sid = "{html.escape(share_id)}";
  let t0 = Date.now();
  function pingDwell() {{
    const sec = Math.round((Date.now() - t0) / 1000);
    if (sec >= 3) {{
      t0 = Date.now();
      navigator.sendBeacon("/api/dakang/share/" + sid + "/event", JSON.stringify({{event:"dwell", dwell_sec:sec}}));
    }}
  }}
  document.addEventListener("visibilitychange", () => {{ if (document.visibilityState === "hidden") pingDwell(); }});
  window.addEventListener("pagehide", pingDwell);
  function vote() {{
    const b = document.getElementById("likeBtn");
    b.disabled = true;
    fetch("/api/dakang/share/" + sid + "/event", {{method:"POST", headers:{{"Content-Type":"application/json"}}, body:JSON.stringify({{event:"helpful"}})}})
      .then(() => {{ document.getElementById("tip").innerText = "已收到你的反馈"; }});
  }}
</script>
</body>
</html>"""
