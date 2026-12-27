"""Local subscription policy and task routing. Explicit API calls retain their provider."""
import hashlib
import json
import re
import threading
import time
from concurrent.futures import Future
from contextvars import ContextVar

override=ContextVar("manual_subscription",default="")

from ..db import get_setting, set_setting
from ..tenant import is_multi_tenant_enabled
from . import agy_provider as agy, magpie_provider as mp
from .dakang import ACTIONS

KEY="lens_router_v1"
LIGHT="gemini-4-hydrogen-low"
MID="gemini-4-carbon-medium"
HEAVY="gemini-4-neon-high"
SECOND="claude-sonnet-5-5-medium"
MODES=("smart","api","subscription","api_first","subscription_first")
CORE=("morning_client_brief","intraday_instant_brief","market_review")
cache={}
guard=threading.Lock()
inflight={}


def defaults():
    from . import llm
    tasks={}
    api_cfg=llm.get_llm_config()
    for name in sorted(set(llm.SCENE_TO_GROUP)|{"stock_research_digest","general"}|
                       {f"dakang_{i}" for i in range(len(ACTIONS))}):
        priority=name in CORE
        model=MID
        channel="subscription"
        if name in ("general","review_catalyst","morning_news_editor","intraday_catalyst_editor","ipo_radar_digest","dakang_0","dakang_5"):
            channel="api"
        if name.startswith("periodic") or name in ("market_review","policy_digest","stock_research_digest","stock_deep_digest","dakang_2"):
            model=HEAVY
        if name in ("morning_news_search_polish","morning_sentiment_calibrate","dakang_3"):
            model=LIGHT
        if name=="dakang_4":
            model=SECOND
        # Keep saved per-task choices. For new personal defaults, keep scripted
        # workloads off a subscription relay that routes them to a batch pool.
        key=llm.resolve_provider_for_scene(api_cfg,scene=name)
        if (channel=="api" and name!="general" and not is_multi_tenant_enabled()
                and llm.is_monk(api_cfg["providers"].get(key))):
            channel,model="subscription",LIGHT
        tasks[name]=dict(channel=channel,model=model,backup="",depth="auto" if priority else "single",
                         timeout=25 if name.startswith("intraday") else 45 if name in ("review_catalyst","morning_news_editor") else 120)
    return dict(mode="smart",tasks=tasks,reserve=10,reviewer=SECOND)


def config():
    base=defaults()
    cfg=get_setting(KEY,{}) or {}
    if isinstance(cfg,dict):
        base.update({k:cfg[k] for k in ("mode","reserve","reviewer") if k in cfg})
        for name,item in cfg.get("tasks",{}).items():
            if name in base["tasks"]:
                base["tasks"][name].update(item)
    if is_multi_tenant_enabled():
        base["mode"]="api"
    return base


def save(cfg):
    from . import llm
    if cfg["mode"] not in MODES or not 0<=cfg["reserve"]<=90:
        raise ValueError("调用模式或预留比例无效")
    providers=llm.get_llm_config()["providers"]
    if set(cfg["tasks"])!=set(defaults()["tasks"]):
        raise ValueError("请刷新任务列表")
    for item in cfg["tasks"].values():
        if item.get("magpie") and not mp.allowed(item["magpie"]):
            raise ValueError("仅支持已确认的直连订阅渠道")
        if (item["channel"] not in ("api","subscription","api_first") or item["depth"] not in ("auto","single","double")
                or not 10<=item["timeout"]<=600 or item["backup"] and item["backup"] not in providers):
            raise ValueError("任务规则无效")
    set_setting(KEY,cfg)
    with guard:
        cache.clear()
    return config()


def policy(scene):
    cfg=config()
    rule=dict(cfg["tasks"].get(scene,cfg["tasks"]["general"]))
    mode=cfg["mode"]
    if rule.get("gemini_only") and not is_multi_tenant_enabled():
        from .llm import LLMError
        if mode=="api":
            raise LLMError("对客写作限定 Gemini 订阅，请恢复智能模式")
        model=override.get() or rule["model"]
        if not model.startswith(("gemini-","magpie/gemini-web/gemini-")):
            raise LLMError("对客写作仅支持 Gemini")
        if override.get():
            rule.pop("magpie",None)
            rule["depth"]="single"
        if rule.get("magpie") and not rule["magpie"].startswith("gemini-web/gemini-"):
            raise LLMError("对客写作仅支持 Gemini Web")
        rule.update(channel="subscription",model=model,backup="",reserve=cfg["reserve"],
                    reviewer=MID if model==HEAVY else HEAVY)
        return rule
    if mode!="smart":
        rule["channel"]="subscription" if mode=="subscription_first" else mode
    if override.get() and mode!="api":
        rule.pop("magpie",None)
        rule.update(model=override.get(),channel="subscription",backup="",depth="single")
    if mode=="subscription":
        rule["backup"]=""
    return dict(rule,reserve=cfg["reserve"],reviewer=cfg["reviewer"])


def major(messages):
    # Restrict automatic triggers to numeric market fields, never headline keywords.
    for msg in messages[::-1]:
        if msg.get("role")!="user":
            continue
        body=msg.get("content","")
        for key,n in re.findall(r'"(limit_down(?:_count)?|limit_up(?:_count)?)"\s*:\s*(\d+)',body):
            if int(n)>=(100 if key.startswith("limit_down") else 200):
                return True
        for block in re.findall(r'\{[^{}]{1,1200}\}',body):
            if re.search(r'"(?:name|symbol)"\s*:\s*"(?:上证指数|上证综指|沪指|sh000001|创业板指|深证成指)"',block):
                pct=re.search(r'"pct"\s*:\s*(-?[\d.]+)',block)
                if pct and abs(float(pct[1]))>=3:
                    return True
    return False


def choose(info,model,reserve,core):
    family="claude" if model.startswith("claude") else "gemini"
    buckets=info["pools"].get(family,[])
    if not buckets or model not in info["models"]:
        raise agy.Offline("模型或额度不可用，请刷新模型列表")
    left=min(b["left"] for b in buckets)
    if left<=reserve or (left<30 and not core):
        raise agy.Offline("已进入额度保护区，未继续消耗")
    return model


def subscription(messages,scene,rule,structured,bypass=False):
    digest=hashlib.sha256(json.dumps([messages,scene,rule,structured],ensure_ascii=False).encode()).digest()
    with guard:
        now=time.monotonic()
        for k in [k for k,v in cache.items() if v[0]<now]:
            cache.pop(k,None)
        if not bypass and digest in cache:
            return cache[digest][1]
        owner=digest not in inflight
        task=inflight.setdefault(digest,Future())
    if not owner:
        return task.result(timeout=4*rule["timeout"]+70)
    try:
        result=research(messages,scene,rule,structured,digest)
        task.set_result(result)
        return result
    except Exception as exc:
        task.set_exception(exc)
        raise
    finally:
        with guard:
            inflight.pop(digest,None)


def research(messages,scene,rule,structured,digest):
    from . import llm
    model=rule["model"]
    local=model.startswith(mp.PREFIX)
    info={} if local else agy.status()
    if not local:
        choose(info,model,rule["reserve"],scene in CORE)
    def invoke(candidate,material):
        eff_timeout=min(int(rule["timeout"]), 28) if scene in ("intraday_catalyst_editor","review_catalyst","morning_news_editor") else int(rule["timeout"])
        if candidate.startswith(mp.PREFIX):
            return mp.generate(candidate[len(mp.PREFIX):],material,eff_timeout,scene)
        choose(agy.status(),candidate,rule["reserve"],True)
        return agy.generate(candidate,material,eff_timeout,scene)
    dual=rule["depth"]=="double" or (rule["depth"]=="auto" and major(messages))
    if not dual and scene not in CORE and model.startswith("gemini-") and LIGHT in info["models"]:
        if min(b["left"] for b in info["pools"]["gemini"])<60 and scene in ("morning_news_editor","dakang_3","morning_sentiment_calibrate","dakang_5"):
            model=LIGHT
    request=list(messages)
    if structured:
        request.append(dict(role="user",content="按原要求只输出合法 JSON，不要代码围栏。"))
    tag=model if local else "agy/"+model
    if dual:
        secondary=rule["reviewer"] if local or model.startswith("gemini") else HEAVY
        choose(agy.status(),secondary,rule["reserve"],True)
        if secondary==model:
            raise agy.Offline("独立研究需要不同模型")
        notes=[]
        for candidate in (model,secondary):
            answer=invoke(candidate,[*messages,dict(role="user",content="独立研究，仅给出关键事实、反证和改变判断的条件，限300字。")])
            notes.append(answer[:1200])
        request.append(dict(role="user",content="两份独立意见仅作参考，以原始数据为准。核对分歧后按最初指定格式输出最终结论。"+json.dumps(notes,ensure_ascii=False)))
        tag+=" + "+secondary
    answer=invoke(model,request)
    if structured:
        try:
            parsed=llm.extract_json_safely(answer)
            if not isinstance(parsed,(list,dict)):
                raise ValueError()
            answer=json.dumps(parsed,ensure_ascii=False)
        except Exception as exc:
            raise agy.Offline("订阅输出未通过 JSON 校验") from exc
    with guard:
        if len(cache)>=64:
            cache.pop(next(iter(cache)))
        cache[digest]=(time.monotonic()+90,(answer,tag))
    return answer,tag


def dispatch(args,api):
    from . import llm
    scene=args["scene"]
    if scene=="connectivity_test":
        return api(**args)
    rule=policy(scene)
    if args["provider"] is not None and not rule.get("gemini_only"):
        return api(**args)
    if rule["channel"]=="api":
        return api(**args)
    if rule["channel"]=="api_first":
        try:
            return api(**args)
        except llm.LLMError:
            pass
    if rule.get("magpie"):
        preferred=dict(rule,model=mp.PREFIX+rule["magpie"])
        try:
            return subscription(args["messages"],scene,preferred,bool(args.get("response_format")),args.get("bypass_cache"))
        except agy.Offline:
            # Only the task's existing subscription can take over before an explicitly configured API.
            pass
    try:
        return subscription(args["messages"],scene,rule,bool(args.get("response_format")),args.get("bypass_cache"))
    except Exception as exc:
        if rule["channel"]=="subscription" and rule["backup"]:
            result,tag=api(**dict(args,provider=rule["backup"]))
            return result,"备用 API · "+tag
        msg=str(exc) if isinstance(exc,agy.Offline) else "订阅状态异常，请在设置中刷新"
        raise llm.LLMError(msg+"。未切换付费 API。") from exc
