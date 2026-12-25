"""Read-side projection for both live and immutable reports. Never mutate the archive."""
import re
from ..db import get_setting
from .tiger_memory import previous
from .tiger_research import research
from .scenario_tracker_service import get_saved_review_scenarios


def quick_points(d):
    b=d.get("breadth") or {}
    diff=d.get("turnover_diff_yi")
    points=[]
    def add(tag,title):
        if title:
            points.append(dict(tag=tag,title=title))
    add("大盘","、".join(f"{x['name']}{x['pct']:+g}%" for x in d.get("indices",[])[:4]
                         if x.get("pct") is not None and ("上证" in x["name"] or "创业" in x["name"])))
    if d.get("total_turnover_yi"):
        change="" if diff is None else ("，与昨日相当" if not diff else f"，{'放量' if diff>0 else '缩量'}{abs(diff):g}亿")
        add("交投",f"成交{d['total_turnover_yi']:g}亿{change}")
    for tag,fields in [("涨跌", [("up","家涨"),("down","家跌")]),("涨跌停",[("limit_up","家涨停"),("limit_down","家跌停")])]:
        add(tag,"、".join(f"{b[k]}{unit}" for k,unit in fields if b.get(k) is not None))
    for key,label in [("industry_top","领涨"),("industry_bottom","领跌")]:
        add(label,"、".join(x["name"] for x in (d.get(key) or [])[:3] if (x.get("pct") or 0)*(1 if label=="领涨" else -1)>0))
    red=b.get("prev_zt_red_rate_pct")
    if red is not None:
        add("短线",f"昨涨停股{red:g}%收红，"+("多数未延续涨势" if red<50 else "过半延续上涨" if red>50 else "涨与未涨各半"))
    elif b.get("broken") is not None:
        add("短线",f"{b['broken']}家触板后未封住")
    news=d.get("news_catalysts") or []
    add("消息",news[0]["title"] if news else ("归因核对中" if d.get("ai_pending") else "暂无可核实的直接催化"))
    return points


def present(data):
    if not data.get("client_card") or not data.get("date"):
        return data
    day=data["date"]
    card=dict(data["client_card"])
    saved=get_saved_review_scenarios(day) or {}
    from .dakang import approved
    d=dict(data,client_card=card,previous_views=approved(day,"review") or previous(day,"review"),research=research(data))
    if saved.get("source_mode") in ("custom","ai"):
        for key in ("headline","stage_verdict","key_variables","watch_signals"):
            if key in saved and (saved[key] or key!="headline"):
                card[key]=saved[key]
        if saved["source_mode"]=="custom":
            card.update(counter_thesis="",falsify_line="")
    from .tiger_checks import checks
    d["verified_signals"]=checks(d["previous_views"],d)
    if not data.get("sector_vane"):
        from .review_service import _compute_sector_vane_and_extremes
        extra=_compute_sector_vane_and_extremes(data.get("indices") or [], data.get("total_turnover_yi"),
            data.get("industry_top"),data.get("industry_bottom"),data.get("ladder"),
            (data.get("breadth") or {}).get("limit_up"),data.get("limit_down_stocks"),data.get("broken_stocks"))
        d.update(extra)
        if not data.get("limit_down_stocks") and not data.get("broken_stocks"):
            d["smash_sector_top"]=[s for s in extra["smash_sector_top"] if (s.get("pct") or 0)<0]
    if not data.get("limit_down_stocks") and not data.get("broken_stocks") and not data.get("smash_sector_top"):
        card["smash_sector_top"]=d.get("smash_sector_top",[])
    from .review_catalyst_service import is_poisoned_catalyst_result
    current=get_setting(f"review_catalysts_last:{day}",{}) or {}
    if is_poisoned_catalyst_result(current):
        current={}
    catalysts=current.get("catalysts",d.get("news_catalysts") or [])
    d["news_catalysts"]=[]
    for n in catalysts:
        t=str(n.get("pub_time") or "")
        if t[:10]>day or (t[:10]==day and t[11:16]>"15:00"):
            continue
        reason=n.get("reason_hint") or ""
        if re.search("点燃|直接|引爆|导致|引发|刺激.*拉升",reason):
            reason=""
        d["news_catalysts"].append(dict(n,reason_hint=reason,alignment=n.get("alignment") or "相关背景"))
        if len(d["news_catalysts"])==3:
            break
    if saved.get("source_mode")!="custom" or not card.get("headline"):
        from .tiger_memory import journal
        recent=[x["title"] for x in journal(day) if x["part"]=="review"][:4]
        card["headline"]=choose_headline(d, (card.get("headline") or "") if saved.get("source_mode")=="ai" else "", recent)
        temp=(d.get("sentiment") or {}).get("temperature")
        if temp is not None and saved.get("source_mode")!="custom":
            for k in ("stage_verdict","key_variables"):
                card[k]=re.sub(r"情绪温度(?:仅|为)?\d+℃?",f"情绪温度{temp}℃",card.get(k) or "")
    points=card["key_points"]=quick_points(d)
    card["header_summary_line"]=" · ".join(p["title"] for p in points if p["tag"] in ("涨跌停","短线"))
    lines=[f"【盘后大盘复盘｜{day}】{card.get('headline','')}",
           "当前盘面定调："+card.get("stage_verdict",""),"核心变量："+card.get("key_variables","")]
    lines.extend(d["verified_signals"])
    lines.extend(p["tag"]+"｜"+p["title"] for p in points)
    lines.extend(f"{n}日模拟持有盈利占比 {v['win']}%（{v['count']}只）" for n,v in d["research"]["earning"].items() if n.isdigit())
    for key,label,metric in (("zt_sector_top","涨停集中","zt_count"),("smash_sector_top","跌停集中","dt_count")):
        names=[f"{s['name']}{s[metric]}家" for s in (d.get(key) or [])[:3] if s.get(metric)]
        if names:
            lines.append(label+"｜"+"、".join(names))
    lines.extend(f"{t['streak']}板 {t['total_count']}家" for t in d.get("ladder",[]) if "total_count" in t)
    lines.extend(["次日关键观察与应对路标：",*(f"   • {s}" for s in card.get("watch_signals",[])),card.get("compliance_footer") or ""])
    card["wechat_text"]="\n".join(lines)
    return d


def choose_headline(d, preferred="", recent=()):
    """Rank independently generated candidates by the most informative observable contrast."""
    b=d.get("breadth") or {}
    sh=next((x.get("pct") for x in d.get("indices",[]) if "上证" in x.get("name","")),None)
    red=b.get("prev_zt_red_rate_pct")
    up,down=b.get("up"),b.get("down")
    diff=d.get("turnover_diff_yi")
    titles=[]
    if 12<=len(preferred)<=35 and re.search("[，,]",preferred) and not re.search("我|咱|接飞刀|伸手|千万|管住手|情绪温度",preferred):
        titles.append(preferred)
    if sh is not None and up and down:
        if sh>=0 and down>up*1.25:
            titles.append(f"沪指收红却有{down}家下跌，指数掩盖个股压力" if sh>0 else f"沪指平收却有{down}家下跌，个股压力更大")
        if sh<0 and up>down*1.25:
            titles.append(f"沪指收跌却有{up}家上涨，个股强于指数")
    if red is not None and red<45 and b.get("limit_up"):
        titles.append(f"今天{b['limit_up']}家涨停，昨日强势股接力偏弱")
    if diff and sh is not None and diff<0 and abs(sh)<.3:
        titles.append(f"缩量{abs(diff):.0f}亿沪指横盘，先看抛压有没有减轻")
    if up and down and up>down*2:
        titles.append(f"{up}家上涨，普涨之后要看强势股能否接力")
    if red is not None and red!=50:
        titles.append(f"昨涨停股{red:g}%收红，"+("追涨难度仍大" if red<50 else "多数强势股延续上涨"))
    if diff:
        titles.append(f"{'放量' if diff>0 else '缩量'}{abs(diff):.0f}亿，"+("资金持续性是关键" if diff>0 else "普涨需要更多买盘"))
    if sh is not None and not titles:
        titles.append(f"沪指{sh:+g}%，先看个股能否跟上")
    if up and down:
        titles.append(f"{max(up,down)}家{'上涨' if up>down else '下跌'}，先看强弱能否延续")
    if not titles:
        return "市场数据待补齐，暂缓判断"
    used={re.sub(r"[0-9.]+","#",x) for x in recent if x}
    return next((t for t in titles if re.sub(r"[0-9.]+","#",t) not in used),titles[0])


def close_read(d, info):
    """Fallback: rank contradictions before the closing direction; never infer investor identities."""
    b=d.get("breadth") or {}
    up,down=b.get("up"),b.get("down")
    sh=next((x.get("pct") for x in d.get("indices",[]) if "上证" in x.get("name","")),None)
    delta=d.get("turnover_diff_yi")
    red=b.get("prev_zt_red_rate_pct")
    pos=info.get("position") or {}
    if up is None or down is None or not up+down or sh is None:
        return "指数和个股涨跌还未核齐，暂缓判断。","先核对收盘广度，再评估参与难度。",[]
    ratio=up/(up+down)
    if sh>=0 and ratio<.4:
        view=f"沪指没跌，{down}家个股却在下跌。指数稳住了，多数持股人的压力还在。"
    elif sh<=0 and ratio>.6:
        view=f"沪指没有上涨，但有{up}家个股收红。今天判断强弱，个股的修复比指数更有参考价值。"
    elif ratio>.65:
        view=f"{up}家上涨，今天的机会覆盖面比较广。"+("成交同步增加，接下来更值得看回落时的承接。" if delta and delta>0 else "一次普涨还不能说明后进场的人也能赚钱。")
    elif ratio<.35:
        view=f"{down}家下跌，压力已经扩散到多数个股。下一步先看这批股票里有多少能收复今天的跌幅。"
    elif delta and delta<0 and abs(sh)<.4:
        view=f"成交减少{abs(delta):g}亿，沪指只变动了{abs(sh):g}%。判断是卖盘减轻还是买盘不足，还要看前期支撑和个股表现。"
    else:
        view=f"沪指{sh:+g}%，涨跌个股中有{ratio:.0%}收红。今天先从个股表现看行情的参与难度。"
    if red is not None:
        view+=f"昨天涨停的股票，今天有{red:g}%收红。"
    mid=(pos.get("expansion") or {}).get("close_mid")
    if mid:
        price=next((x.get("price") for x in d["indices"] if "上证" in x.get("name","")),None)
        if price:
            view+=f"沪指收盘{'守住' if price>=mid else '跌破'}了前次放量上涨前后的收盘中点{mid:g}点。"
    outlook=("先看持有者的收益能维持多久，避免把一天的涨幅当成趋势。" if ratio>.65
             else "短线接力的把握偏低，先等强势股连续两天给出正反馈。" if red is not None and red<45
             else "先把一天的反弹和持续走强分开看，重点跟踪回落后仍能收复失地的方向。")
    watch=[]
    if d.get("industry_top"):
        top=d["industry_top"][0]
        watch.append(f"跟踪{top['name']}"+(f"和{top['leader']}" if top.get("leader") else "")+"，对照早盘高点与收盘位置，区分持续买入和冲高回吐。")
    if b.get("limit_down"):
        watch.append(f"今天有{b['limit_down']}家跌停，次日对照跌停数量和前期强势股的修复情况。")
    if not watch:
        watch.append(f"对照今天{up}家上涨的水平，检查指数与个股是否同步改善。")
    return view,outlook,watch
