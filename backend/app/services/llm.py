"""统一多模型 AI 网关：
- 默认 DeepSeek（deepseek-chat），支持一键切换 Claude / OpenAI / Gemini / 自定义中转。
- 原生兼容 OpenAI (/chat/completions) 与 Anthropic Claude (/v1/messages) 双协议。
- API Key 返回前端时自动脱敏（sk-****abcd），保存时若未修改脱敏串自动保留原密钥。
- 内置人民币月度预算硬顶保护（默认 150 元/月）与逐笔 Token 计费审计。
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import desc, func, select

from ..db import AIUsage, SessionLocal, get_setting, set_setting

log = logging.getLogger(__name__)

# 参考单价：人民币 元 / 百万 Tokens（用户可在网页自由修改）
DEFAULT_PROVIDERS: dict[str, dict[str, Any]] = {
    "deepseek": {
        "label": "DeepSeek（默认推荐）",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-flash",
        "api_key": "",
        "price_in": 2.1,
        "price_out": 8.5,
    },
    "claude": {
        "label": "Anthropic Claude",
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-4-5",
        "api_key": "",
        "price_in": 21.6,
        "price_out": 108.0,
    },
    "openai": {
        "label": "OpenAI GPT",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "api_key": "",
        "price_in": 1.1,
        "price_out": 4.4,
    },
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-4-neon",
        "api_key": "",
        "price_in": 2.2,
        "price_out": 18.0,
    },
    "custom": {
        "label": "自定义（OpenAI 兼容网关）",
        "base_url": "",
        "model": "",
        "api_key": "",
        "price_in": 2.1,
        "price_out": 8.5,
    },
}

DEEPSEEK_MODEL_ALIASES: dict[str, str] = {
    "deepseek": "deepseek-flash",
    "deepseek-chat": "deepseek-flash",
    "deepseek-v3": "deepseek-flash",
    "deepseek-reasoner": "deepseek-v4-pro",
    "deepseek-r1": "deepseek-v4-pro",
}

SCENES = {
    "market_review": "每日盘后复盘报告",
    "stock_analysis": "个股五维综合简报",
    "policy_digest": "行业政策新闻摘要",
    "macro_analysis": "宏观流动性与风格配置",
    "research_qa": "投研AI自由问答",
}


class LLMError(Exception):
    pass


def mask_key(key: str) -> str:
    if not key:
        return ""
    k = key.strip()
    if len(k) <= 8:
        return "****" + k[-2:]
    return f"{k[:4]}****{k[-4:]}"


def get_llm_config(masked: bool = False) -> dict[str, Any]:
    saved = get_setting("llm", {}) or {}
    providers: dict[str, dict[str, Any]] = {}
    for k, v in DEFAULT_PROVIDERS.items():
        p = dict(v)
        saved_p = (saved.get("providers", {}) or {}).get(k, {}) or {}
        for kk, vv in saved_p.items():
            if vv is not None:
                p[kk] = vv
        raw_key = str(p.get("api_key") or "")
        p["has_key"] = bool(raw_key)
        if masked:
            p["api_key"] = mask_key(raw_key)
        providers[k] = p
    return {
        "providers": providers,
        "default_provider": saved.get("default_provider", "deepseek"),
        "scene_models": saved.get("scene_models", {}),
        "monthly_budget": float(saved.get("monthly_budget", 150.0)),
        "auto_review_ai": bool(saved.get("auto_review_ai", True)),
        "proxy": saved.get("proxy", ""),
        "scenes": SCENES,
    }


def save_llm_config(payload: dict[str, Any]) -> dict[str, Any]:
    current = get_llm_config(masked=False)
    incoming_providers = payload.get("providers") or {}
    merged_providers: dict[str, dict[str, Any]] = {}

    for k, cur_p in current["providers"].items():
        inc_p = incoming_providers.get(k) or {}
        new_p = dict(cur_p)
        new_p.pop("has_key", None)
        for field in ("base_url", "model", "price_in", "price_out", "label"):
            if field in inc_p and inc_p[field] is not None:
                new_p[field] = inc_p[field]
        if "api_key" in inc_p:
            new_key = str(inc_p["api_key"] or "").strip()
            # 如果包含脱敏星号，说明用户未改动已有密钥，保留数据库原值
            if "****" in new_key:
                new_p["api_key"] = cur_p.get("api_key", "")
            else:
                new_p["api_key"] = new_key
        merged_providers[k] = new_p

    to_save = {
        "providers": merged_providers,
        "default_provider": payload.get("default_provider", current["default_provider"]),
        "scene_models": payload.get("scene_models", current["scene_models"]),
        "monthly_budget": float(payload.get("monthly_budget", current["monthly_budget"])),
        "auto_review_ai": bool(payload.get("auto_review_ai", current.get("auto_review_ai", True))),
        "proxy": str(payload.get("proxy", current["proxy"]) or "").strip(),
    }
    set_setting("llm", to_save)
    return get_llm_config(masked=True)


def month_cost() -> float:
    start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    with SessionLocal() as s:
        v = s.execute(select(func.coalesce(func.sum(AIUsage.cost_cny), 0.0)).where(AIUsage.ts >= start)).scalar()
    return round(float(v or 0.0), 4)


def get_usage_summary(limit: int = 30) -> dict[str, Any]:
    start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    cfg = get_llm_config(masked=True)
    with SessionLocal() as s:
        total_cost = float(
            s.execute(select(func.coalesce(func.sum(AIUsage.cost_cny), 0.0)).where(AIUsage.ts >= start)).scalar() or 0.0
        )
        total_calls = int(
            s.execute(select(func.count(AIUsage.id)).where(AIUsage.ts >= start)).scalar() or 0
        )
        ok_calls = int(
            s.execute(select(func.count(AIUsage.id)).where(AIUsage.ts >= start, AIUsage.ok == 1)).scalar() or 0
        )
        rows = s.execute(select(AIUsage).order_by(desc(AIUsage.id)).limit(limit)).scalars().all()
        logs = [
            {
                "id": r.id,
                "ts": r.ts.strftime("%Y-%m-%d %H:%M:%S") if r.ts else "",
                "scene": SCENES.get(r.scene, r.scene),
                "provider": r.provider,
                "model": r.model,
                "prompt_tokens": r.prompt_tokens,
                "completion_tokens": r.completion_tokens,
                "cost_cny": round(r.cost_cny or 0.0, 4),
                "ok": bool(r.ok),
                "error": r.error or "",
            }
            for r in rows
        ]
    budget = cfg["monthly_budget"]
    return {
        "month": start.strftime("%Y-%m"),
        "month_cost_cny": round(total_cost, 3),
        "monthly_budget_cny": budget,
        "budget_used_pct": round((total_cost / budget * 100) if budget > 0 else 0, 1),
        "month_calls": total_calls,
        "month_ok_calls": ok_calls,
        "recent_logs": logs,
    }


def available(scene: str | None = None) -> bool:
    cfg = get_llm_config(masked=False)
    prov_key = (cfg["scene_models"].get(scene) if scene else None) or cfg["default_provider"]
    p = cfg["providers"].get(prov_key, {})
    return bool(p.get("api_key")) and month_cost() < cfg["monthly_budget"]


def chat(
    messages: list[dict[str, str]],
    scene: str = "general",
    provider: str | None = None,
    temperature: float = 0.3,
    max_tokens: int | None = None,
) -> tuple[str, str]:
    """调用大模型并返回 (回复文本, 模型展示名)。
    对 DeepSeek V4 等默认开启思维链（reasoning_content）的模型，不强行压低 max_tokens，
    防止内部思考消耗完配额导致正文 content 返回空字符串。
    """
    cfg = get_llm_config(masked=False)
    provider_key = provider or cfg["scene_models"].get(scene) or cfg["default_provider"]
    p = cfg["providers"].get(provider_key)
    if not p or not p.get("api_key"):
        label = p["label"] if p else provider_key
        raise LLMError(f"尚未配置 {label} 的 API Key，请前往「系统设置 -> AI 模型配置」填写后使用。")
    if not p.get("base_url") or not p.get("model"):
        raise LLMError(f"{p['label']} 的接口地址或模型名称为空，请前往「系统设置」完善。")

    cur_cost = month_cost()
    if cur_cost >= cfg["monthly_budget"]:
        raise LLMError(f"本月 AI 累计费用（¥{cur_cost:.2f}）已达预算上限（¥{cfg['monthly_budget']:.2f}），已自动熔断保护。")

    base_url = str(p["base_url"]).rstrip("/")
    model_id = str(p["model"]).strip()
    if provider_key == "deepseek" or "deepseek.com" in base_url:
        model_id = DEEPSEEK_MODEL_ALIASES.get(model_id.lower(), model_id)
    is_native_anthropic = provider_key == "claude" and "anthropic.com" in base_url
    usage = AIUsage(scene=scene, provider=provider_key, model=model_id)

    try:
        with httpx.Client(timeout=240.0, proxy=cfg["proxy"] or None) as client:
            if is_native_anthropic:
                url = base_url + "/messages" if not base_url.endswith("/messages") else base_url
                sys_parts = [m["content"] for m in messages if m.get("role") == "system"]
                user_msgs = [
                    {"role": ("assistant" if m.get("role") == "assistant" else "user"), "content": m["content"]}
                    for m in messages
                    if m.get("role") != "system"
                ]
                headers = {
                    "x-api-key": p["api_key"],
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                }
                body: dict[str, Any] = {
                    "model": model_id,
                    "max_tokens": max_tokens or 8192,
                    "temperature": temperature,
                    "messages": user_msgs or [{"role": "user", "content": "你好"}],
                }
                if sys_parts:
                    body["system"] = "\n\n".join(sys_parts)
                r = client.post(url, headers=headers, json=body)
                if r.status_code != 200:
                    raise LLMError(f"{p['label']} 返回错误 ({r.status_code}): {r.text[:280]}")
                data = r.json()
                blocks = data.get("content") or []
                content = "".join(b.get("text", "") for b in blocks if isinstance(b, dict))
                u = data.get("usage") or {}
                usage.prompt_tokens = int(u.get("input_tokens", 0))
                usage.completion_tokens = int(u.get("output_tokens", 0))
            else:
                url = base_url + "/chat/completions" if not base_url.endswith("/chat/completions") else base_url
                headers = {
                    "Authorization": f"Bearer {p['api_key']}",
                    "Content-Type": "application/json",
                }
                body = {
                    "model": model_id,
                    "messages": messages,
                    "temperature": temperature,
                }
                if max_tokens is not None:
                    body["max_tokens"] = max_tokens
                r = client.post(url, headers=headers, json=body)
                if r.status_code != 200:
                    raise LLMError(f"{p['label']} 返回错误 ({r.status_code}): {r.text[:280]}")
                data = r.json()
                choice0 = (data.get("choices") or [{}])[0]
                msg_obj = choice0.get("message") or {}
                content = (msg_obj.get("content") or "").strip()
                u = data.get("usage") or {}
                usage.prompt_tokens = int(u.get("prompt_tokens", 0))
                usage.completion_tokens = int(u.get("completion_tokens", 0))
                if not content:
                    finish_reason = choice0.get("finish_reason")
                    raise LLMError(f"模型未返回有效正文（finish_reason={finish_reason}），请重试。")

        usage.cost_cny = (
            usage.prompt_tokens * float(p.get("price_in", 0.0))
            + usage.completion_tokens * float(p.get("price_out", 0.0))
        ) / 1e6
        return content, f"{p['label'].split('（')[0]}/{model_id}"
    except LLMError as e:
        usage.ok, usage.error = 0, str(e)[:500]
        raise
    except Exception as e:  # noqa: BLE001
        usage.ok, usage.error = 0, str(e)[:500]
        raise LLMError(f"调用 {p['label']} 网络异常：{e}") from e
    finally:
        with SessionLocal() as s:
            s.add(usage)
            s.commit()


def test_provider(provider: str) -> str:
    content, model_tag = chat(
        [{"role": "user", "content": "无需长篇解释，请直接回复四个字：连接成功"}],
        scene="connectivity_test",
        provider=provider,
        max_tokens=512,
    )
    return f"{model_tag} -> {content.strip()[:40]}"
