"""Loopback-only Magpie transport. No ambient proxy, redirects or imported keys."""
import json
import re
import time
from pathlib import Path
from threading import Lock, BoundedSemaphore

import httpx
from ..tenant import is_multi_tenant_enabled
from .agy_provider import Offline, clean

PREFIX="magpie/"
lock=Lock()
gate=BoundedSemaphore(2)
catalog={}
blocked={}


def endpoint():
    if is_multi_tenant_enabled():
        raise Offline("多租户禁止使用本机 Magpie")
    path=Path.home()/".config/magpie/gateway.json"
    try:
        addr=json.loads(path.read_text())["addr"]
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise Offline("未发现 Magpie，请检查本机服务") from exc
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}",addr):
        raise Offline("仅允许本机 Magpie")
    return f"http://{addr}/v1"


WORKBUDDY = frozenset("workbuddy/" + name for name in (
    "hy4std", "hy4flash", "minimax-m4", "minimax-m3.1-flash",
    "deepseek-v4.1-flash", "deepseek-v4-pro", "glm-5.4", "glm-5.3",
    "glm-5.3-flash", "glm-5.2", "space-bunny", "kimi-k3.1-pro",
    "kimi-k3-1", "kimi-k2.8-preview", "step-5", "mimo-v2.6-pro",
))


def allowed(model):
    if model in WORKBUDDY:
        return True
    return bool(re.fullmatch(r"(codex/gpt-[\w.-]+|gemini-web/gemini-[\w.-]+|monk/monk(?:-coding|-fast|-opus)?)",model))


def status(refresh=False):
    url=endpoint()
    with lock:
        if not refresh and catalog.get("url")==url and catalog.get("until",0)>time.monotonic():
            return catalog.copy()
        try:
            res=httpx.get(url+"/models",trust_env=False,timeout=4)
            res.raise_for_status()
            ids=sorted({i["id"] for i in res.json()["data"]})
        except Exception as exc:
            raise Offline("Magpie 模型发现失败，请检查本机服务和访问权限") from exc
        catalog.update(url=url,models=[m for m in ids if allowed(m)],count=len(ids),until=time.monotonic()+120)
        return catalog.copy()


def generate(model,messages,timeout,scene, *, max_tokens=None, response_format=None, temperature=None):
    from . import llm
    if not allowed(model) or model not in status()["models"]:
        raise Offline("Magpie 模型未授权或不可用")
    if blocked.get(model,0)>time.monotonic():
        raise Offline("Magpie 模型冷却中")
    if not gate.acquire(timeout=2):
        raise Offline("Magpie 忙")
    u=llm._start_usage(scene,"magpie",model,messages,0,None,None)
    u.attempts=1
    try:
        payload=dict(model=model,stream=True,messages=[dict(role=m["role"],content=clean(m["content"])) for m in messages])
        for key, value in (("max_tokens", max_tokens), ("response_format", response_format), ("temperature", temperature)):
            if value is not None:
                payload[key] = value
        json_object = (response_format or {}).get("type") == "json_object"
        if json_object:
            payload["messages"].append(dict(role="user", content="只输出合法 JSON 对象，严格遵循前文指定的字段。禁止 Markdown 和尖括号占位符。"))
        start=time.monotonic()
        parts=[]
        complete=False
        with httpx.stream("POST",endpoint()+"/chat/completions",json=payload,trust_env=False,timeout=timeout) as response:
            if response.status_code!=200:
                raise Offline(f"Magpie HTTP {response.status_code}")
            for line in response.iter_lines():
                if time.monotonic()-start>timeout:
                    raise Offline("Magpie 超时")
                if not line.startswith("data:"):
                    continue
                raw=line[5:].strip()
                if raw=="[DONE]":
                    complete=True
                    break
                if not raw:
                    continue
                item=json.loads(raw)
                if item.get("error"):
                    raise Offline("Magpie 返回上游错误")
                actual=item.get("model") or model
                if llm.is_downgraded_free_model(actual):
                    blocked[model]=time.monotonic()+1800
                    raise Offline("拒绝 Magpie 免费或批量降级结果")
                if actual not in (model,model.split("/",1)[1],PREFIX+model):
                    raise Offline("Magpie 返回其他模型，已停止")
                stats=item.get("usage") or {}
                if stats:
                    u.prompt_tokens=stats.get("prompt_tokens",0)
                    u.completion_tokens=stats.get("completion_tokens",0)
                for choice in item.get("choices") or []:
                    if choice.get("finish_reason") in ("length","content_filter"):
                        raise Offline("Magpie 输出被截断")
                    if choice.get("finish_reason")=="stop":
                        complete=True
                    parts.append((choice.get("delta") or {}).get("content") or "")
        result="".join(parts).strip()
        if not result or not complete:
            raise Offline("Magpie 无完整结果")
        if json_object:
            try:
                if not isinstance(json.loads(result), dict):
                    raise ValueError
            except ValueError as exc:
                raise Offline("WorkBuddy 返回非预期 JSON 格式") from exc
        u.ok=1
        return result
    except Exception as exc:
        msg=str(exc) if isinstance(exc,Offline) else "Magpie 请求或解析异常"
        if "非预期 JSON" not in msg:
            blocked[model]=max(blocked.get(model,0),time.monotonic()+90)
        u.ok,u.error=0,msg
        raise Offline(msg) from exc
    finally:
        gate.release()
        llm._record_usage(u)
