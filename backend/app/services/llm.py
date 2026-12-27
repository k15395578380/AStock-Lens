"""统一多模型 AI 网关（P0 极速抗震版）：
- 默认 DeepSeek（deepseek-flash），支持一键切换 Claude / OpenAI / Gemini / 自定义中转。
- 通道级网络代理分流（proxy_mode: direct / auto / system / custom_proxy）：
  * DeepSeek 默认强制直连（trust_env=False），彻底根除系统代理隧道导致的 503 与 [Errno 54]；
  * 自定义中转默认 auto（优先直连，若建连超时/拒绝自动尝试系统代理，兼顾国内外中转）；
  * 遇半闭僵尸连接（RemoteProtocolError / Errno 54）自动切换一次性短命套接字干净重试。
- 通道级熔断器（Circuit Breaker）：连续失败 2 次自动进入 60 秒冷却，冷却期内 0ms 瞬切备用通道。
- 自定义网关底层默认 SSE 流式拼装（prefer_stream=True），识别 :free / monk-batch 降级自动兜底。
- 费用审计改用 SQL GROUP BY 原生聚合，毫秒级返回月度四模块统计。
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import threading
import time
from datetime import datetime
from typing import Any, Callable, Iterator

import httpx
from sqlalchemy import desc, func, select

from ..db import AIUsage, SessionLocal, get_setting, set_setting
from . import cache
from .http_pool import create_ephemeral_http_client, get_http_client
from .utils import extract_json_safely

log = logging.getLogger(__name__)

# Phase 1 通道级分级熔断器（线程安全）：
# - 连续 2 次瞬断/繁忙 -> 熔断 5 分钟（300s）
# - 连续 3+ 次失败或触发 :free 静默降级 -> 熔断 30 分钟（1800s），彻底杜绝向劣化中转站空转烧钱
CIRCUIT_FAILURE_THRESHOLD = 2
CIRCUIT_COOLDOWN_SEC = 300.0
CIRCUIT_LONG_COOLDOWN_SEC = 1800.0
_CIRCUIT_LOCK = threading.Lock()
_CIRCUIT_STATE: dict[str, dict[str, Any]] = {}

# Phase 2: 热路径配置与月度花费内存短缓存 + 确定性 Prompt 本地缓存 + 并发 Single-Flight 去重
_RUNTIME_CACHE_LOCK = threading.Lock()
_CFG_MEM_CACHE: dict[str, Any] = {"ts": 0.0, "val": None}
_MONTH_COST_MEM_CACHE: dict[str, Any] = {"ts": 0.0, "month": "", "val": 0.0}
_CFG_MEM_TTL = 5.0
_MONTH_COST_MEM_TTL = 15.0

_LLM_CACHE_PREFIX = "llm:resp_v1:"
_LLM_DEFAULT_JSON_CACHE_TTL = 1800.0
_LLM_INFLIGHT_LOCK = threading.Lock()
_LLM_INFLIGHT: dict[str, dict[str, Any]] = {}
_LLM_CACHE_STATS_LOCK = threading.Lock()
_LLM_CACHE_STATS: dict[str, Any] = {
    "cache_hits": 0,
    "singleflight_hits": 0,
    "saved_prompt_tokens": 0,
    "saved_completion_tokens": 0,
    "saved_cost_cny": 0.0,
}


def invalidate_llm_runtime_caches() -> None:
    """立即清空配置与月度花费内存短缓存（配置变更或测试切库时调用）。"""
    with _RUNTIME_CACHE_LOCK:
        _CFG_MEM_CACHE["ts"] = 0.0
        _CFG_MEM_CACHE["val"] = None
        _MONTH_COST_MEM_CACHE["ts"] = 0.0
        _MONTH_COST_MEM_CACHE["month"] = ""
        _MONTH_COST_MEM_CACHE["val"] = 0.0


def invalidate_llm_prompt_cache() -> int:
    """清空本地 LLM Prompt 响应缓存。"""
    return cache.invalidate_prefix(_LLM_CACHE_PREFIX)


def get_llm_cache_stats() -> dict[str, Any]:
    with _LLM_CACHE_STATS_LOCK:
        return {
            "cache_hits": int(_LLM_CACHE_STATS["cache_hits"]),
            "singleflight_hits": int(_LLM_CACHE_STATS["singleflight_hits"]),
            "saved_calls": int(_LLM_CACHE_STATS["cache_hits"]) + int(_LLM_CACHE_STATS["singleflight_hits"]),
            "saved_prompt_tokens": int(_LLM_CACHE_STATS["saved_prompt_tokens"]),
            "saved_completion_tokens": int(_LLM_CACHE_STATS["saved_completion_tokens"]),
            "saved_cost_cny": round(float(_LLM_CACHE_STATS["saved_cost_cny"]), 4),
        }


def _record_llm_cache_hit(kind: str, entry: dict[str, Any]) -> None:
    with _LLM_CACHE_STATS_LOCK:
        if kind == "singleflight":
            _LLM_CACHE_STATS["singleflight_hits"] += 1
        else:
            _LLM_CACHE_STATS["cache_hits"] += 1
        _LLM_CACHE_STATS["saved_prompt_tokens"] += int(entry.get("prompt_tokens") or 0)
        _LLM_CACHE_STATS["saved_completion_tokens"] += int(entry.get("completion_tokens") or 0)
        _LLM_CACHE_STATS["saved_cost_cny"] = float(_LLM_CACHE_STATS["saved_cost_cny"]) + float(entry.get("cost_cny") or 0.0)

# 场景级每日自动调用配额（防止异常轮询/休市日空转烧钱；人工点击 force/manual 不受此限制）
SCENE_DAILY_AUTO_LIMITS: dict[str, int] = {
    "intraday_catalyst_editor": 24,
    "review_catalyst": 4,
    "morning_news_editor": 4,
    "morning_client_brief": 4,
    "intraday_instant_brief": 16,
    "policy_digest": 6,
}
_QUOTA_LOCK = threading.Lock()
_SCENE_DAILY_COUNTER: dict[str, dict[str, Any]] = {}


def check_scene_daily_quota(scene: str, is_manual: bool = False, consume: bool = True) -> bool:
    """检查并可选消耗场景当日自动调用配额。人工手动触发（is_manual=True）直接放行。"""
    if is_manual:
        return True
    limit = SCENE_DAILY_AUTO_LIMITS.get(scene)
    if limit is None:
        return True
    today = datetime.now().strftime("%Y-%m-%d")
    with _QUOTA_LOCK:
        st = _SCENE_DAILY_COUNTER.get(scene)
        if not st or st.get("day") != today:
            st = {"day": today, "count": 0}
            _SCENE_DAILY_COUNTER[scene] = st
        if int(st["count"]) >= limit:
            return False
        if consume:
            st["count"] = int(st["count"]) + 1
        return True


def get_scene_daily_quota_snapshot() -> dict[str, dict[str, Any]]:
    today = datetime.now().strftime("%Y-%m-%d")
    out: dict[str, dict[str, Any]] = {}
    with _QUOTA_LOCK:
        for sc, lim in SCENE_DAILY_AUTO_LIMITS.items():
            st = _SCENE_DAILY_COUNTER.get(sc) or {}
            used = int(st.get("count", 0)) if st.get("day") == today else 0
            out[sc] = {"used": used, "limit": lim, "remaining": max(0, lim - used)}
    return out


_CAP_LOCK = threading.Lock()
_UNSUPPORTED_PARAMS: set[tuple[str, str, str]] = set()


def is_monk(provider: dict | None) -> bool:
    return str((provider or {}).get("model", "")).lower().startswith("monk-")


def _circuit_remaining_sec(prov_key: str, lane: str = "default") -> float:
    if lane != "default":
        prov_key = f"{prov_key}:{lane}"
    with _CIRCUIT_LOCK:
        st = _CIRCUIT_STATE.get(prov_key)
        if not st:
            return 0.0
        rem = float(st.get("open_until", 0.0)) - time.monotonic()
        return rem if rem > 0.0 else 0.0


def _record_circuit_success(prov_key: str, lane: str = "default") -> None:
    if lane != "default":
        prov_key = f"{prov_key}:{lane}"
    with _CIRCUIT_LOCK:
        if prov_key in _CIRCUIT_STATE:
            _CIRCUIT_STATE.pop(prov_key, None)


def _record_circuit_failure(prov_key: str, reason: str, severe: bool = False, lane: str = "default") -> None:
    if lane != "default":
        prov_key = f"{prov_key}:{lane}"
    now = time.monotonic()
    with _CIRCUIT_LOCK:
        st = _CIRCUIT_STATE.setdefault(prov_key, {"fails": 0, "open_until": 0.0, "reason": ""})
        st["fails"] = int(st.get("fails", 0)) + (2 if severe else 1)
        st["reason"] = reason[:120]
        if st["fails"] >= CIRCUIT_FAILURE_THRESHOLD:
            cooldown = CIRCUIT_LONG_COOLDOWN_SEC if (severe or lane == "fast_json" or st["fails"] >= 3) else CIRCUIT_COOLDOWN_SEC
            st["open_until"] = now + cooldown
            log.warning(
                "通道 %s 累计异常权重 %d，已触发熔断冷却 %.0fs（冷却期内将 0ms 直切备用通道）: %s",
                prov_key,
                st["fails"],
                cooldown,
                st["reason"],
            )


def get_circuit_breakers_snapshot() -> dict[str, dict[str, Any]]:
    now = time.monotonic()
    out: dict[str, dict[str, Any]] = {}
    with _CIRCUIT_LOCK:
        for k, st in _CIRCUIT_STATE.items():
            rem = float(st.get("open_until", 0.0)) - now
            if rem > 0:
                out[k] = {
                    "remaining_sec": round(rem, 1),
                    "fails": int(st.get("fails", 0)),
                    "reason": str(st.get("reason") or ""),
                }
    return out


# 参考单价：人民币 元 / 百万 Tokens（用户可在网页自由修改）
DEFAULT_PROVIDERS: dict[str, dict[str, Any]] = {
    "deepseek": {
        "label": "DeepSeek（默认推荐）",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-flash",
        "api_key": "",
        "price_in": 2.1,
        "price_out": 8.5,
        "prefer_stream": False,
        "proxy_mode": "direct",
    },
    "claude": {
        "label": "Anthropic Claude",
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-4-5",
        "api_key": "",
        "price_in": 21.6,
        "price_out": 108.0,
        "prefer_stream": False,
        "proxy_mode": "system",
    },
    "openai": {
        "label": "OpenAI GPT",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "api_key": "",
        "price_in": 1.1,
        "price_out": 4.4,
        "prefer_stream": False,
        "proxy_mode": "system",
    },
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-4-neon",
        "api_key": "",
        "price_in": 2.2,
        "price_out": 18.0,
        "prefer_stream": False,
        "proxy_mode": "system",
    },
    "custom": {
        "label": "自定义（OpenAI 兼容网关）",
        "base_url": "",
        "model": "",
        "api_key": "",
        "price_in": 2.1,
        "price_out": 8.5,
        "prefer_stream": True,
        "proxy_mode": "auto",
    },
}

VALID_PROXY_MODES = {"direct", "auto", "system", "custom_proxy"}

DEEPSEEK_MODEL_ALIASES: dict[str, str] = {
    "deepseek": "deepseek-flash",
    "deepseek-chat": "deepseek-flash",
    "deepseek-v3": "deepseek-flash",
    "deepseek-reasoner": "deepseek-v4-pro",
    "deepseek-r1": "deepseek-v4-pro",
}

# 与左侧四大工作台导航一一对应的专用模型路由组
SCENES: dict[str, str] = {
    "morning_brief": "盘前速递",
    "intraday_cockpit": "盘中看盘",
    "market_review": "盘后复盘与催化",
    "sector_lens": "行业与主题透视",
}

# 所有业务子场景 -> 四大模块路由组映射（确保设置模块专用模型后，该模块下全部子场景统一生效）
SCENE_TO_GROUP: dict[str, str] = {
    # 1. 盘前速递
    "morning_brief": "morning_brief",
    "morning_client_brief": "morning_brief",
    "morning_news_editor": "morning_brief",
    "morning_sentiment_calibrate": "morning_brief",
    "morning_news_search_polish": "morning_brief",
    # 2. 盘中看盘
    "intraday_cockpit": "intraday_cockpit",
    "intraday_instant_brief": "intraday_cockpit",
    "intraday_catalyst_editor": "intraday_cockpit",
    "intraday_catalyst_risk_officer": "intraday_cockpit",
    "intraday_catalyst_final_approver": "intraday_cockpit",
    # 3. 盘后复盘与催化
    "market_review": "market_review",
    "review_catalyst": "market_review",
    "policy_digest": "market_review",
    "periodic_weekly_report": "market_review",
    "periodic_monthly_report": "market_review",
    "periodic_annual_report": "market_review",
    "client_multi_channel": "market_review",
    # 4. 行业与主题透视
    "sector_lens": "sector_lens",
    "sector_lens_insight": "sector_lens",
    "stock_deep_digest": "sector_lens",
    "ipo_radar_digest": "morning_brief",
}

# AI 费用审计明细展示名
SCENE_DISPLAY_NAMES: dict[str, str] = {
    **SCENES,
    "morning_client_brief": "盘前速递 · 对客话术",
    "morning_news_editor": "盘前速递 · 资讯精选",
    "morning_sentiment_calibrate": "盘前速递 · 情绪校准",
    "morning_news_search_polish": "盘前速递 · 联网搜新闻",
    "intraday_instant_brief": "盘中看盘 · 实时简评",
    "intraday_catalyst_editor": "盘中看盘 · 催化精选",
    "review_catalyst": "盘后复盘 · 盘面催化归因",
    "policy_digest": "盘后复盘 · 政策资讯摘要",
    "periodic_weekly_report": "周期研报 · 周报",
    "periodic_monthly_report": "周期研报 · 月报",
    "periodic_annual_report": "周期研报 · 年报",
    "client_multi_channel": "对客写作 · 三渠道改写",
    "sector_lens_insight": "行业与主题透视 · 对比提炼",
    "stock_deep_digest": "个股研究 · 护城河与对客底稿",
    "ipo_radar_digest": "打新雷达 · 周报提醒",
    "connectivity_test": "连通性测试",
}

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504, 529}
RETRYABLE_BODY_KEYWORDS = (
    "upstream_busy",
    "rate_limit",
    "rate limit",
    "too many requests",
    "overloaded",
    "temporarily unavailable",
    "please retry",
    "service unavailable",
    "bad gateway",
    "gateway timeout",
    "server_error",
    "try again",
)
FALLBACK_PRIORITY_ORDER = ("deepseek", "openai", "gemini", "claude", "custom")

# 中转站批量线/免费降级模型特征（命中后可触发审计告警与自动切备用通道）
DOWNGRADED_FREE_MARKERS = (
    ":free",
    "monk-batch",
    "muse-ember",
    "beam-contributor",
    "subq-savant",
)


class LLMError(Exception):
    pass


class _RetryableProviderError(LLMError):
    def __init__(self, message: str, headers: Any = None, body_text: str = "") -> None:
        super().__init__(message)
        self.headers = headers
        self.body_text = body_text


class _DowngradedFreeModelError(LLMError):
    def __init__(self, actual_model: str) -> None:
        super().__init__(f"检测到中转站静默降级至免费/批量模型（{actual_model}）")
        self.actual_model = actual_model


class _StreamOptionsUnsupported(Exception):
    pass


def is_downgraded_free_model(model_name: str | None) -> bool:
    low = str(model_name or "").strip().lower()
    if not low:
        return False
    return any(marker in low for marker in DOWNGRADED_FREE_MARKERS)


def mask_key(key: str) -> str:
    if not key:
        return ""
    k = key.strip()
    if len(k) <= 8:
        return "****" + k[-2:]
    return f"{k[:4]}****{k[-4:]}"


def _provider_is_ready(p: dict[str, Any] | None) -> bool:
    if not isinstance(p, dict):
        return False
    return bool(str(p.get("api_key") or "").strip() and str(p.get("base_url") or "").strip() and str(p.get("model") or "").strip())


def _resolve_proxy_params(prov_key: str, p: dict[str, Any], global_proxy: str, force_system_proxy: bool = False) -> tuple[str | None, bool]:
    """根据通道 proxy_mode 计算 `(proxy_url, trust_env)`：
    - direct: 强制直连（trust_env=False），不受 macOS 系统代理干扰
    - custom_proxy: 使用全局自定义代理地址（若为空则退回直连）
    - system: 优先用全局自定义代理，否则跟随系统代理（trust_env=True）
    - auto: 若填了全局自定义代理则走它；否则先直连，仅当 force_system_proxy=True 时切系统代理
    """
    if force_system_proxy:
        return (global_proxy or None), (not bool(global_proxy))

    mode = str(p.get("proxy_mode") or DEFAULT_PROVIDERS.get(prov_key, {}).get("proxy_mode", "auto")).strip()
    if mode not in VALID_PROXY_MODES:
        mode = "direct" if prov_key == "deepseek" else "auto"

    if mode == "direct":
        return None, False
    if mode == "custom_proxy":
        return (global_proxy or None), False
    if mode == "system":
        if global_proxy:
            return global_proxy, False
        return None, True
    # auto
    if global_proxy:
        return global_proxy, False
    return None, False


def resolve_provider_for_scene(
    cfg: dict[str, Any],
    scene: str | None = None,
    explicit_provider: str | None = None,
) -> str:
    """解析最终路由通道：显式指定 > 精确子场景 > 所属四大模块组 > 全局默认。"""
    if explicit_provider:
        return explicit_provider
    scene_models = cfg.get("scene_models") or {}
    if scene:
        direct = str(scene_models.get(scene) or "").strip()
        if direct:
            return direct
        group_key = SCENE_TO_GROUP.get(scene)
        if group_key:
            grouped = str(scene_models.get(group_key) or "").strip()
            if grouped:
                return grouped
    return str(cfg.get("default_provider") or "deepseek")


def resolve_fallback_providers(cfg: dict[str, Any], primary_key: str) -> list[str]:
    """根据 fallback_provider 配置返回可用于兜底切换的已配密钥备用通道列表。
    若用户将备用通道误配成与当前主通道相同，自动退化为 auto 模式以防兜底失效。
    """
    fb = str(cfg.get("fallback_provider") or "auto").strip()
    if fb == "none":
        return []
    providers = cfg.get("providers") or {}
    if fb and fb != "auto":
        if fb != primary_key and _provider_is_ready(providers.get(fb)):
            return [fb]
        if fb != primary_key:
            return []
    out: list[str] = []
    for k in FALLBACK_PRIORITY_ORDER:
        if k != primary_key and _provider_is_ready(providers.get(k)):
            out.append(k)
    for k in providers:
        if k != primary_key and k not in out and _provider_is_ready(providers.get(k)):
            out.append(k)
    return out


def _is_retryable_http_error(status_code: int, body_text: str) -> bool:
    if status_code in RETRYABLE_STATUS_CODES:
        return True
    low = (body_text or "").lower()
    return any(kw in low for kw in RETRYABLE_BODY_KEYWORDS)


def _compute_retry_wait(headers: Any, body_text: str, attempt: int) -> float:
    try:
        ra = headers.get("retry-after") if headers is not None else None
        if ra is not None:
            sec = float(str(ra).strip())
            return max(0.5, min(3.0, sec))
    except Exception:
        pass
    m = re.search(r"retry\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*s", body_text or "", flags=re.IGNORECASE)
    if m:
        try:
            sec = float(m.group(1))
            return max(0.5, min(3.0, sec))
        except Exception:
            pass
    return min(2.0, 0.7 * (attempt + 1))


def get_llm_config(masked: bool = False) -> dict[str, Any]:
    now = time.monotonic()
    base_cfg: dict[str, Any] | None = None
    with _RUNTIME_CACHE_LOCK:
        if _CFG_MEM_CACHE["val"] is not None and (now - float(_CFG_MEM_CACHE["ts"])) < _CFG_MEM_TTL:
            base_cfg = _CFG_MEM_CACHE["val"]

    if base_cfg is None:
        saved = get_setting("llm", {}) or {}
        providers: dict[str, dict[str, Any]] = {}
        for k, v in DEFAULT_PROVIDERS.items():
            p = dict(v)
            saved_p = (saved.get("providers", {}) or {}).get(k, {}) or {}
            for kk, vv in saved_p.items():
                if vv is not None:
                    p[kk] = vv
            p["prefer_stream"] = bool(p.get("prefer_stream", k == "custom"))
            pm = str(p.get("proxy_mode") or v.get("proxy_mode", "auto")).strip()
            p["proxy_mode"] = pm if pm in VALID_PROXY_MODES else str(v.get("proxy_mode", "auto"))
            raw_key = str(p.get("api_key") or "")
            p["has_key"] = bool(raw_key.strip())
            p["ready"] = _provider_is_ready(p)
            providers[k] = p

        raw_scenes = dict(saved.get("scene_models") or {})
        raw_scenes.pop("stock_analysis", None)
        clean_scenes: dict[str, str] = {}
        for sk in SCENES:
            val = str(raw_scenes.get(sk) or "").strip()
            if val:
                clean_scenes[sk] = val

        base_cfg = {
            "providers": providers,
            "default_provider": saved.get("default_provider", "deepseek"),
            "fallback_provider": saved.get("fallback_provider", "auto"),
            "auto_fallback_on_free": bool(saved.get("auto_fallback_on_free", True)),
            "scene_models": clean_scenes,
            "monthly_budget": float(saved.get("monthly_budget", 150.0)),
            "auto_review_ai": bool(saved.get("auto_review_ai", True)),
            "proxy": saved.get("proxy", ""),
            "scenes": SCENES,
        }
        with _RUNTIME_CACHE_LOCK:
            _CFG_MEM_CACHE["val"] = base_cfg
            _CFG_MEM_CACHE["ts"] = now

    out = copy.deepcopy(base_cfg)
    if masked:
        for p in out["providers"].values():
            p["api_key"] = mask_key(str(p.get("api_key") or ""))
    return out


def save_llm_config(payload: dict[str, Any]) -> dict[str, Any]:
    current = get_llm_config(masked=False)
    incoming_providers = payload.get("providers") or {}
    merged_providers: dict[str, dict[str, Any]] = {}

    for k, cur_p in current["providers"].items():
        inc_p = incoming_providers.get(k) or {}
        new_p = dict(cur_p)
        new_p.pop("has_key", None)
        new_p.pop("ready", None)
        for field in ("base_url", "model", "price_in", "price_out", "label"):
            if field in inc_p and inc_p[field] is not None:
                new_p[field] = inc_p[field]
        if "prefer_stream" in inc_p and inc_p["prefer_stream"] is not None:
            new_p["prefer_stream"] = bool(inc_p["prefer_stream"])
        if "proxy_mode" in inc_p and inc_p["proxy_mode"] in VALID_PROXY_MODES:
            new_p["proxy_mode"] = str(inc_p["proxy_mode"])
        if "api_key" in inc_p:
            new_key = str(inc_p["api_key"] or "").strip()
            if "****" in new_key:
                new_p["api_key"] = cur_p.get("api_key", "")
            else:
                new_p["api_key"] = new_key
        merged_providers[k] = new_p

    inc_scenes = payload.get("scene_models", current["scene_models"]) or {}
    clean_scenes: dict[str, str] = {}
    for sk in SCENES:
        val = str(inc_scenes.get(sk) or "").strip()
        if val:
            clean_scenes[sk] = val

    fb_val = payload.get("fallback_provider", current.get("fallback_provider", "auto"))
    fb_str = str(fb_val if fb_val is not None else "auto").strip() or "auto"

    to_save = {
        "providers": merged_providers,
        "default_provider": payload.get("default_provider", current["default_provider"]),
        "fallback_provider": fb_str,
        "auto_fallback_on_free": bool(payload.get("auto_fallback_on_free", current.get("auto_fallback_on_free", True))),
        "scene_models": clean_scenes,
        "monthly_budget": float(payload.get("monthly_budget", current["monthly_budget"])),
        "auto_review_ai": bool(payload.get("auto_review_ai", current.get("auto_review_ai", True))),
        "proxy": str(payload.get("proxy", current["proxy"]) or "").strip(),
    }
    set_setting("llm", to_save)
    invalidate_llm_runtime_caches()
    # 保存配置后重置熔断器，让新配置立即可用
    with _CIRCUIT_LOCK:
        _CIRCUIT_STATE.clear()
    return get_llm_config(masked=True)


def month_cost() -> float:
    now_dt = datetime.now()
    month_key = now_dt.strftime("%Y-%m")
    now_mono = time.monotonic()
    with _RUNTIME_CACHE_LOCK:
        if (
            _MONTH_COST_MEM_CACHE["month"] == month_key
            and (now_mono - float(_MONTH_COST_MEM_CACHE["ts"])) < _MONTH_COST_MEM_TTL
        ):
            return round(float(_MONTH_COST_MEM_CACHE["val"]), 4)
    start = now_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    with SessionLocal() as s:
        v = s.execute(select(func.coalesce(func.sum(AIUsage.cost_cny), 0.0)).where(AIUsage.ts >= start)).scalar()
    cost = round(float(v or 0.0), 4)
    with _RUNTIME_CACHE_LOCK:
        _MONTH_COST_MEM_CACHE["month"] = month_key
        _MONTH_COST_MEM_CACHE["val"] = cost
        _MONTH_COST_MEM_CACHE["ts"] = now_mono
    return cost


def get_usage_summary(limit: int = 30) -> dict[str, Any]:
    """使用 SQL GROUP BY 原生聚合本月四模块调用与花费，避免全月明细拉入 Python 循环。"""
    start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    cfg = get_llm_config(masked=True)
    with SessionLocal() as s:
        agg_rows = s.execute(
            select(
                AIUsage.scene,
                AIUsage.model,
                AIUsage.ok,
                func.count(AIUsage.id),
                func.coalesce(func.sum(AIUsage.cost_cny), 0.0),
            )
            .where(AIUsage.ts >= start)
            .group_by(AIUsage.scene, AIUsage.model, AIUsage.ok)
        ).all()
        rows = s.execute(select(AIUsage).order_by(desc(AIUsage.id)).limit(limit)).scalars().all()

    total_cost = 0.0
    total_calls = 0
    ok_calls = 0
    month_downgraded_calls = 0

    mod_stats: dict[str, dict[str, Any]] = {
        k: {"module": k, "label": v, "calls": 0, "ok_calls": 0, "cost_cny": 0.0, "downgraded_calls": 0}
        for k, v in SCENES.items()
    }
    mod_stats["other"] = {
        "module": "other",
        "label": "测试与其他",
        "calls": 0,
        "ok_calls": 0,
        "cost_cny": 0.0,
        "downgraded_calls": 0,
    }

    for sc, mdl, ok, cnt, cost in agg_rows:
        n = int(cnt or 0)
        c = float(cost or 0.0)
        is_ok = bool(ok)
        dg = is_downgraded_free_model(mdl)

        total_calls += n
        total_cost += c
        if is_ok:
            ok_calls += n
        if dg:
            month_downgraded_calls += n

        grp = SCENE_TO_GROUP.get(str(sc or ""), "other")
        bucket = mod_stats.get(grp) or mod_stats["other"]
        bucket["calls"] += n
        if is_ok:
            bucket["ok_calls"] += n
        bucket["cost_cny"] += c
        if dg:
            bucket["downgraded_calls"] += n

    by_module: list[dict[str, Any]] = []
    for k in (*SCENES.keys(), "other"):
        b = mod_stats[k]
        if k == "other" and b["calls"] == 0:
            continue
        b["cost_cny"] = round(b["cost_cny"], 3)
        by_module.append(b)

    logs = [
        {
            "id": r.id,
            "ts": r.ts.strftime("%Y-%m-%d %H:%M:%S") if r.ts else "",
            "scene": SCENE_DISPLAY_NAMES.get(r.scene, SCENES.get(r.scene, r.scene)),
            "provider": r.provider,
            "model": r.model,
            "is_downgraded": is_downgraded_free_model(r.model),
            "elapsed_ms": r.elapsed_ms,
            "first_delta_ms": r.first_delta_ms,
            "attempts": r.attempts,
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
        "month_downgraded_calls": month_downgraded_calls,
        "circuit_breakers": get_circuit_breakers_snapshot(),
        "prompt_cache": get_llm_cache_stats(),
        "by_module": by_module,
        "recent_logs": logs,
    }


def available(scene: str | None = None) -> bool:
    cfg = get_llm_config(masked=False)
    if month_cost() >= cfg["monthly_budget"]:
        return False
    prov_key = resolve_provider_for_scene(cfg, scene=scene)
    if _provider_is_ready(cfg["providers"].get(prov_key)):
        return True
    return bool(resolve_fallback_providers(cfg, prov_key))


def _start_usage(scene, provider, model, messages, temperature, max_tokens, output) -> AIUsage:
    # 仅用于度量同一通道的重复输入，不作为复用结果的授权或缓存键。
    payload = json.dumps(
        [scene, provider, model, messages, temperature, max_tokens, output],
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    usage = AIUsage(scene=scene, provider=provider, model=model,
                    input_digest=hashlib.blake2b(payload.encode(), digest_size=16).hexdigest())
    usage._started_ns = time.monotonic_ns()
    return usage


def _elapsed_ms(usage: AIUsage) -> int:
    return (time.monotonic_ns() - usage._started_ns) // 1_000_000


def _record_usage(usage: AIUsage) -> None:
    try:
        cost_val = float(usage.cost_cny or 0.0)
        with SessionLocal() as s:
            usage.elapsed_ms = _elapsed_ms(usage)
            s.add(usage)
            s.commit()
        if cost_val > 0:
            month_key = datetime.now().strftime("%Y-%m")
            with _RUNTIME_CACHE_LOCK:
                if _MONTH_COST_MEM_CACHE["month"] == month_key:
                    _MONTH_COST_MEM_CACHE["val"] = float(_MONTH_COST_MEM_CACHE["val"]) + cost_val
    except Exception as e:
        log.debug("写入 AIUsage 审计记录失败: %s", e)


def _resolve_model_id(provider_key: str, p: dict[str, Any]) -> tuple[str, str, bool]:
    base_url = str(p.get("base_url") or "").rstrip("/")
    model_id = str(p.get("model") or "").strip()
    if provider_key == "deepseek" or "deepseek.com" in base_url:
        model_id = DEEPSEEK_MODEL_ALIASES.get(model_id.lower(), model_id)
    is_native_anthropic = provider_key == "claude" and "anthropic.com" in base_url
    return base_url, model_id, is_native_anthropic


class _ReasoningRunawayError(LLMError):
    pass


def _invoke_openai_via_stream(
    client: httpx.Client,
    url: str,
    headers: dict[str, str],
    p: dict[str, Any],
    model_id: str,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int | None,
    response_format: dict[str, str] | None = None,
    abort_on_free: bool = False,
    read_timeout: float = 90.0,
    fast_lane: bool = False,
    provider_key: str = "",
    base_url: str = "",
) -> tuple[str, int, int, str]:
    """底层走 SSE stream=True 并拼装完整文本：
    - 规避中转站将非流式请求判为 batch 批量线；
    - 首包命中 :free / monk-batch / muse-ember 时 0 Token 秒断，彻底消除跑完数千 Token 再丢弃的浪费；
    - 启用 connect=6s + read=read_timeout 快速熔断，防止单次慢节点阻塞链路。
    """
    body: dict[str, Any] = {
        "model": model_id,
        "messages": messages,
        "temperature": temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if response_format is not None:
        body["response_format"] = response_format

    req_timeout = httpx.Timeout(connect=6.0, read=read_timeout, write=15.0, pool=10.0)

    def _run(req_body: dict[str, Any]) -> tuple[str, int, int, str]:
        reasoning_chars = 0
        chunks: list[str] = []
        actual_model = model_id
        in_tok = 0
        out_tok = 0
        with client.stream("POST", url, headers=headers, json=req_body, timeout=req_timeout) as r:
            if r.status_code == 400 and "stream_options" in req_body:
                req_body.pop("stream_options", None)
                raise _StreamOptionsUnsupported()
            if r.status_code == 400 and "response_format" in req_body:
                req_body.pop("response_format", None)
                raise _StreamOptionsUnsupported()
            if r.status_code != 200:
                err_txt = r.read().decode("utf-8", errors="ignore")[:280]
                err_msg = f"{p['label']} 返回错误 ({r.status_code}): {err_txt}"
                if _is_retryable_http_error(r.status_code, err_txt):
                    raise _RetryableProviderError(err_msg, headers=r.headers, body_text=err_txt)
                raise LLMError(err_msg)
            for line in r.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                raw_d = line[5:].strip()
                if not raw_d or raw_d == "[DONE]":
                    continue
                try:
                    ev = json.loads(raw_d)
                except Exception:
                    continue
                ev_model = str(ev.get("model") or "").strip()
                if ev_model:
                    actual_model = ev_model
                    if abort_on_free and is_downgraded_free_model(actual_model):
                        # 首包即截断：立刻关闭流式连接，0 输出 Token 浪费
                        raise _DowngradedFreeModelError(actual_model)
                u = ev.get("usage")
                if isinstance(u, dict):
                    if u.get("prompt_tokens"):
                        in_tok = int(u["prompt_tokens"])
                    if u.get("completion_tokens"):
                        out_tok = int(u["completion_tokens"])
                choices = ev.get("choices") or []
                if choices:
                    delta_obj = choices[0].get("delta") or {}
                    delta = delta_obj.get("content") or ""
                    if fast_lane and not chunks and not delta:
                        reasoning_chars += len(delta_obj.get("reasoning_content") or "")
                        if reasoning_chars > 2400:
                            raise _ReasoningRunawayError("快速通道思考过长且未返回正文")
                    if delta:
                        chunks.append(delta)

        content = "".join(chunks).strip()
        if not content:
            raise LLMError("流式拼装未返回有效正文，请重试。")
        if in_tok == 0:
            prompt_chars = sum(len(m.get("content") or "") for m in messages)
            in_tok = max(1, int(prompt_chars * 0.65))
        if out_tok == 0:
            out_tok = max(1, int(len(content) * 0.65))
        return content, in_tok, out_tok, actual_model

    try:
        return _run(body)
    except _StreamOptionsUnsupported:
        return _run(body)


def _invoke_provider_once(
    client: httpx.Client,
    provider_key: str,
    p: dict[str, Any],
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int | None,
    response_format: dict[str, str] | None = None,
    abort_on_free: bool = False,
    read_timeout: float = 90.0,
    fast_lane: bool = False,
) -> tuple[str, int, int, str]:
    """对单一通道发起一次请求，返回 (content, prompt_tokens, completion_tokens, actual_model)。"""
    base_url, model_id, is_native_anthropic = _resolve_model_id(provider_key, p)
    req_timeout = httpx.Timeout(connect=6.0, read=read_timeout, write=15.0, pool=10.0)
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
        r = client.post(url, headers=headers, json=body, timeout=req_timeout)
        if r.status_code != 200:
            err_msg = f"{p['label']} 返回错误 ({r.status_code}): {r.text[:280]}"
            if _is_retryable_http_error(r.status_code, r.text):
                raise _RetryableProviderError(err_msg, headers=r.headers, body_text=r.text)
            raise LLMError(err_msg)
        data = r.json()
        blocks = data.get("content") or []
        content = "".join(b.get("text", "") for b in blocks if isinstance(b, dict)).strip()
        u = data.get("usage") or {}
        actual_model = str(data.get("model") or model_id).strip() or model_id
        if not content:
            raise LLMError("模型未返回有效正文，请重试。")
        return content, int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0)), actual_model

    url = base_url + "/chat/completions" if not base_url.endswith("/chat/completions") else base_url
    headers = {
        "Authorization": f"Bearer {p['api_key']}",
        "Content-Type": "application/json",
    }

    if is_monk(p) or p.get("prefer_stream", provider_key == "custom"):
        return _invoke_openai_via_stream(
            client=client,
            url=url,
            headers=headers,
            p=p,
            model_id=model_id,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
            abort_on_free=abort_on_free,
            fast_lane=fast_lane,
            provider_key=provider_key,
            base_url=base_url,
            read_timeout=read_timeout,
        )

    body = {
        "model": model_id,
        "messages": messages,
        "temperature": temperature,
    }
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if response_format is not None:
        body["response_format"] = response_format
    capability = (provider_key, base_url, model_id)
    with _CAP_LOCK:
        if fast_lane and provider_key == "deepseek" and capability not in _UNSUPPORTED_PARAMS:
            body["thinking"] = {"type": "disabled"}
    r = client.post(url, headers=headers, json=body, timeout=req_timeout)
    if r.status_code == 400 and "thinking" in body and "thinking" in r.text.lower():
        with _CAP_LOCK:
            _UNSUPPORTED_PARAMS.add(capability)
        body.pop("thinking")
        r = client.post(url, headers=headers, json=body, timeout=req_timeout)
    if r.status_code == 400 and "response_format" in body:
        body.pop("response_format", None)
        r = client.post(url, headers=headers, json=body, timeout=req_timeout)
    if r.status_code != 200:
        err_msg = f"{p['label']} 返回错误 ({r.status_code}): {r.text[:280]}"
        if _is_retryable_http_error(r.status_code, r.text):
            raise _RetryableProviderError(err_msg, headers=r.headers, body_text=r.text)
        raise LLMError(err_msg)
    data = r.json()
    choice0 = (data.get("choices") or [{}])[0]
    msg_obj = choice0.get("message") or {}
    content = (msg_obj.get("content") or "").strip()
    u = data.get("usage") or {}
    actual_model = str(data.get("model") or model_id).strip() or model_id
    if not content:
        finish_reason = choice0.get("finish_reason")
        raise LLMError(f"模型未返回有效正文（finish_reason={finish_reason}），请重试。")
    return content, int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0)), actual_model


def _make_prompt_digest(
    scene: str,
    provider_key: str,
    model_id: str,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int | None,
    response_format: dict[str, str] | None,
) -> str:
    payload = json.dumps(
        [scene, provider_key, model_id, messages, round(float(temperature), 3), max_tokens, response_format],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.blake2b(payload.encode("utf-8"), digest_size=16).hexdigest()


def chat(
    messages: list[dict[str, str]],
    scene: str = "general",
    provider: str | None = None,
    temperature: float = 0.3,
    max_tokens: int | None = None,
    response_format: dict[str, str] | None = None,
    read_timeout: float = 90.0,
    cache_ttl: float = 0.0,
    bypass_cache: bool = False,
) -> tuple[str, str]:
    from . import ai_router

    return ai_router.dispatch(dict(
        messages=messages, scene=scene, provider=provider, temperature=temperature,
        max_tokens=max_tokens, response_format=response_format, read_timeout=read_timeout,
        cache_ttl=cache_ttl, bypass_cache=bypass_cache,
    ), _api_chat)


def _api_chat(
    messages: list[dict[str, str]],
    scene: str = "general",
    provider: str | None = None,
    temperature: float = 0.3,
    max_tokens: int | None = None,
    response_format: dict[str, str] | None = None,
    read_timeout: float = 90.0,
    cache_ttl: float = 0.0,
    bypass_cache: bool = False,
) -> tuple[str, str]:
    """调用大模型并返回 (回复文本, 模型展示名)。
    - 通道级代理分流 + 短保活抗僵尸连接；
    - 熔断冷却期内 0ms 瞬切备用通道；
    - 遇连接重置/代理瞬断自动切换一次性新套接字快速重试；
    - 首包识别 :free / monk-batch / muse-ember 降级 0 Token 秒断并熔断 30 分钟；
    - Phase 2：支持确定性本地 Prompt 缓存（cache_ttl > 0）、并发 Single-Flight 去重与 finish_reason=length 自动扩容恢复。
    """
    cfg = get_llm_config(masked=False)
    cur_cost = month_cost()
    if cur_cost >= cfg["monthly_budget"]:
        raise LLMError(f"本月 AI 累计费用（¥{cur_cost:.2f}）已达预算上限（¥{cfg['monthly_budget']:.2f}），已自动熔断保护。")

    primary_key = resolve_provider_for_scene(cfg, scene=scene, explicit_provider=provider)
    fallbacks = [] if provider is not None else resolve_fallback_providers(cfg, primary_key)
    candidates: list[str] = []

    p_primary = cfg["providers"].get(primary_key)
    from . import magpie_provider

    model = (p_primary or {}).get("model", "")
    if model.startswith("workbuddy/") and magpie_provider.allowed(model):
        try:
            content = magpie_provider.generate(model, messages, read_timeout, scene,
                                               max_tokens=max_tokens, response_format=response_format,
                                               temperature=temperature)
        except magpie_provider.Offline as exc:
            raise LLMError(str(exc)) from exc
        return content, magpie_provider.PREFIX + model
    lane = "fast_json" if response_format else "default"
    if _provider_is_ready(p_primary):
        candidates.append(primary_key)
    elif provider is not None or not fallbacks:
        if not p_primary or not str(p_primary.get("api_key") or "").strip():
            label = p_primary["label"] if p_primary else primary_key
            raise LLMError(f"尚未配置 {label} 的 API Key，请前往「系统设置 -> AI 模型配置」填写后使用。")
        raise LLMError(f"{p_primary['label']} 的接口地址或模型名称为空，请前往「系统设置」完善。")
    else:
        log.warning("主通道 %s 未配置完整密钥/地址，自动切换至备用通道 %s", primary_key, fallbacks[0])

    for fb_k in fallbacks:
        if fb_k not in candidates:
            candidates.append(fb_k)

    # 计算本次请求的首选指纹，用于本地 Prompt 缓存与并发 Single-Flight 去重
    first_prov = candidates[0]
    _, first_model_id, _ = _resolve_model_id(first_prov, cfg["providers"][first_prov])
    req_digest = _make_prompt_digest(scene, first_prov, first_model_id, messages, temperature, max_tokens, response_format)
    cache_key = f"{_LLM_CACHE_PREFIX}{req_digest}"
    use_prompt_cache = bool(cache_ttl > 0 and not bypass_cache and scene != "connectivity_test")

    if use_prompt_cache:
        hit = cache.get(cache_key)
        if isinstance(hit, dict) and hit.get("content") and hit.get("tag"):
            _record_llm_cache_hit("cache", hit)
            return str(hit["content"]), str(hit["tag"])

    # 并发 Single-Flight：同一输入正在上游请求时，后续线程直接等待首个结果，避免重复计费
    flight_entry: dict[str, Any] | None = None
    is_flight_owner = False
    if scene != "connectivity_test":
        with _LLM_INFLIGHT_LOCK:
            existing = _LLM_INFLIGHT.get(req_digest)
            if existing is not None:
                flight_entry = existing
            else:
                flight_entry = {"event": threading.Event(), "result": None, "error": None, "meta": {}}
                _LLM_INFLIGHT[req_digest] = flight_entry
                is_flight_owner = True

    if flight_entry is not None and not is_flight_owner:
        flight_entry["event"].wait(timeout=max(read_timeout + 10.0, 30.0))
        if flight_entry.get("result") is not None:
            _record_llm_cache_hit("singleflight", flight_entry.get("meta") or {})
            return flight_entry["result"]
        if flight_entry.get("error") is not None:
            raise flight_entry["error"]

    auto_fb_on_free = bool(cfg.get("auto_fallback_on_free", True))
    global_proxy = str(cfg.get("proxy") or "").strip()
    errors: list[str] = []

    try:
        for idx, prov_key in enumerate(candidates):
            p = cfg["providers"][prov_key]
            _, model_id, _ = _resolve_model_id(prov_key, p)
            has_next = idx < len(candidates) - 1

            if scene != "connectivity_test" and _circuit_remaining_sec(prov_key, lane):
                errors.append(f"通道 {prov_key} 正在熔断冷却")
                continue

            max_attempts = 2 if has_next else 3
            usage = _start_usage(scene, prov_key, model_id, messages, temperature, max_tokens, response_format)
            use_ephemeral = (prov_key == "custom")
            force_sys_proxy = False
            should_abort_free = is_monk(p) or (auto_fb_on_free and has_next)
            cur_max_tokens = max_tokens
            bumped_for_length = False

            for attempt in range(max_attempts):
                usage.attempts = attempt + 1
                proxy_url, trust_env = _resolve_proxy_params(prov_key, p, global_proxy, force_system_proxy=force_sys_proxy)
                ephemeral_cli: httpx.Client | None = None
                try:
                    if use_ephemeral:
                        ephemeral_cli = create_ephemeral_http_client(proxy=proxy_url, trust_env=trust_env, timeout=read_timeout)
                        req_client = ephemeral_cli
                    else:
                        req_client = get_http_client(proxy=proxy_url, trust_env=trust_env)

                    content, in_tok, out_tok, actual_model = _invoke_provider_once(
                        client=req_client,
                        provider_key=prov_key,
                        p=p,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=cur_max_tokens,
                        response_format=response_format,
                        abort_on_free=should_abort_free,
                        fast_lane=lane == "fast_json",
                        read_timeout=read_timeout,
                    )
                    usage.model = actual_model
                    usage.prompt_tokens = in_tok
                    usage.completion_tokens = out_tok
                    cost_cny = (
                        in_tok * float(p.get("price_in", 0.0))
                        + out_tok * float(p.get("price_out", 0.0))
                    ) / 1e6
                    usage.cost_cny = cost_cny

                    if should_abort_free and is_downgraded_free_model(actual_model):
                        err_msg = f"通道 {prov_key} 被静默降级至免费模型 {actual_model}，已熔断 30 分钟并切换备用通道 {candidates[idx + 1]}"
                        _record_circuit_failure(prov_key, err_msg, severe=True, lane=lane)
                        usage.ok = 0
                        usage.error = err_msg[:500]
                        _record_usage(usage)
                        errors.append(err_msg)
                        log.warning(err_msg)
                        break

                    _record_circuit_success(prov_key, lane)
                    usage.ok = 1
                    _record_usage(usage)
                    tag = f"{p['label'].split('（')[0]}/{actual_model}"
                    if idx > 0:
                        log.info("场景 %s 已成功通过备用通道 %s 完成兜底", scene, tag)
                    cache_meta = {
                        "content": content,
                        "tag": tag,
                        "prompt_tokens": in_tok,
                        "completion_tokens": out_tok,
                        "cost_cny": cost_cny,
                    }
                    if use_prompt_cache and not is_downgraded_free_model(actual_model):
                        cache.set(cache_key, cache_meta, ttl=float(cache_ttl))
                    if is_flight_owner and flight_entry is not None:
                        flight_entry["result"] = (content, tag)
                        flight_entry["meta"] = cache_meta
                    return content, tag
                except _DowngradedFreeModelError as e:
                    err_msg = f"通道 {prov_key} 首包命中降级模型 {e.actual_model}，已 0 Token 秒断并熔断 30 分钟"
                    _record_circuit_failure(prov_key, err_msg, severe=True, lane=lane)
                    usage.model = e.actual_model
                    usage.prompt_tokens = 0
                    usage.completion_tokens = 0
                    usage.cost_cny = 0.0
                    usage.ok = 0
                    usage.error = err_msg[:500]
                    _record_usage(usage)
                    errors.append(err_msg)
                    log.warning(err_msg)
                    break
                except _RetryableProviderError as e:
                    if attempt + 1 < max_attempts:
                        wait_sec = _compute_retry_wait(e.headers, e.body_text, attempt)
                        log.warning("通道 %s 瞬时繁忙/限流（第 %d/%d 次），%.1fs 后重试: %s", prov_key, attempt + 1, max_attempts, wait_sec, e)
                        time.sleep(wait_sec)
                        continue
                    _record_circuit_failure(prov_key, str(e), lane=lane)
                    usage.ok, usage.error = 0, str(e)[:500]
                    _record_usage(usage)
                    errors.append(str(e))
                    if has_next:
                        log.warning("通道 %s 重试后仍繁忙，自动切换备用通道 %s", prov_key, candidates[idx + 1])
                    break
                except httpx.HTTPError as e:
                    err_msg = f"调用 {p['label']} 网络/代理异常：{e}"
                    if (
                        p.get("proxy_mode") == "auto"
                        and not global_proxy
                        and not force_sys_proxy
                        and isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout))
                    ):
                        force_sys_proxy = True
                    use_ephemeral = True
                    if attempt + 1 < max_attempts:
                        wait_sec = _compute_retry_wait(None, str(e), attempt)
                        log.warning("通道 %s 网络/代理瞬断（第 %d/%d 次），%.1fs 后换新连接重试: %s", prov_key, attempt + 1, max_attempts, wait_sec, e)
                        time.sleep(wait_sec)
                        continue
                    _record_circuit_failure(prov_key, err_msg, lane=lane)
                    usage.ok, usage.error = 0, err_msg[:500]
                    _record_usage(usage)
                    errors.append(err_msg)
                    if has_next:
                        log.warning("通道 %s 网络/代理异常，自动切换备用通道 %s", prov_key, candidates[idx + 1])
                    break
                except LLMError as e:
                    # 生产高频故障自愈：推理模型因 max_tokens 不足导致 finish_reason=length 空正文时，自动扩容重试 1 次
                    if (
                        "finish_reason=length" in str(e)
                        and not bumped_for_length
                        and attempt + 1 < max_attempts
                    ):
                        bumped_for_length = True
                        base_tok = cur_max_tokens or 1200
                        cur_max_tokens = min(max(int(base_tok * 1.6), 2048), 4096)
                        log.warning("通道 %s 触发 finish_reason=length 空正文，自动扩容 max_tokens=%d 重试", prov_key, cur_max_tokens)
                        continue
                    usage.ok, usage.error = 0, str(e)[:500]
                    _record_usage(usage)
                    errors.append(str(e))
                    if has_next:
                        log.warning("通道 %s 调用失败，自动切换备用通道 %s: %s", prov_key, candidates[idx + 1], e)
                    break
                except Exception as e:  # noqa: BLE001
                    err_msg = f"调用 {p['label']} 异常：{e}"
                    _record_circuit_failure(prov_key, err_msg, lane=lane)
                    usage.ok, usage.error = 0, err_msg[:500]
                    _record_usage(usage)
                    errors.append(err_msg)
                    if has_next:
                        log.warning("通道 %s 异常，自动切换备用通道 %s: %s", prov_key, candidates[idx + 1], e)
                    break
                finally:
                    if ephemeral_cli is not None:
                        try:
                            ephemeral_cli.close()
                        except Exception:
                            pass

        final_err = LLMError("；".join(errors) if errors else "AI 模型调用失败，请检查系统设置。")
        if is_flight_owner and flight_entry is not None:
            flight_entry["error"] = final_err
        raise final_err
    finally:
        if is_flight_owner and flight_entry is not None:
            with _LLM_INFLIGHT_LOCK:
                _LLM_INFLIGHT.pop(req_digest, None)
            flight_entry["event"].set()


def chat_json(
    messages: list[dict[str, str]],
    scene: str = "general",
    provider: str | None = None,
    temperature: float = 0.1,
    max_tokens: int | None = None,
    expected_type: type[dict] | type[list] = dict,
    read_timeout: float = 45.0,
    cache_ttl: float | None = None,
    bypass_cache: bool = False,
) -> tuple[dict[str, Any] | list[Any], str]:
    """结构化 JSON 调用封装：自动启用 json_object 约束（仅 dict）、确定性本地 Prompt 缓存、extract_json_safely 容错及有界重试。"""
    resp_fmt = {"type": "json_object"} if expected_type is dict else None
    eff_cache_ttl = (
        float(cache_ttl)
        if cache_ttl is not None
        else (_LLM_DEFAULT_JSON_CACHE_TTL if (temperature <= 0.2 and scene != "connectivity_test") else 0.0)
    )
    last_err: Exception | None = None

    for attempt in range(2):
        cur_temp = temperature if attempt == 0 else min(temperature, 0.05)
        if attempt == 0:
            cur_max_tok = max_tokens
        else:
            base_tok = max_tokens or 1800
            cur_max_tok = min(max(int(base_tok * 1.4), 2000), 3600)
        try:
            raw_text, model_tag = chat(
                messages=messages,
                scene=scene,
                provider=provider,
                temperature=cur_temp,
                max_tokens=cur_max_tok,
                response_format=resp_fmt,
                read_timeout=read_timeout,
                cache_ttl=eff_cache_ttl if attempt == 0 else 0.0,
                bypass_cache=bypass_cache or (attempt > 0),
            )
            parsed = extract_json_safely(raw_text)
            if isinstance(parsed, expected_type):
                return parsed, model_tag
            last_err = LLMError(f"模型返回非预期 JSON 类型（期望 {expected_type.__name__}）")
        except LLMError as e:
            last_err = e
            msg = str(e)
            if attempt == 0 and ("finish_reason=length" in msg or "有效正文" in msg or "非预期 JSON" in msg):
                log.warning("场景 %s 结构化调用首次异常（%s），自动适度提高预算重试", scene, msg[:80])
                continue
            raise

    if last_err is not None:
        raise last_err
    raise LLMError("结构化 JSON 解析失败，请重试。")


def test_provider(provider: str) -> str:
    content, model_tag = chat(
        [{"role": "user", "content": "无需长篇解释，请直接回复四个字：连接成功"}],
        scene="connectivity_test",
        provider=provider,
        max_tokens=512,
    )
    warn = "（注意：返回为免费/批量降级模型）" if is_downgraded_free_model(model_tag) else ""
    return f"{model_tag} -> {content.strip()[:40]}{warn}"


def chat_stream(
    messages: list[dict[str, str]],
    scene: str = "general",
    provider: str | None = None,
    temperature: float = 0.3,
    max_tokens: int | None = None,
    on_complete: Callable[[str, str], None] | None = None,
    response_format: dict[str, str] | None = None,
    read_timeout: float = 120.0,
) -> Iterator[str]:
    """以 SSE (text/event-stream) 格式流式输出大模型增量文本，支持通道级代理分流、熔断器快速跳过与降级自动兜底。"""
    def _sse(payload: dict[str, Any]) -> str:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    from . import ai_router

    cfg = get_llm_config(masked=False)
    key = resolve_provider_for_scene(cfg, scene=scene, explicit_provider=provider)
    model = cfg["providers"].get(key, {}).get("model", "")
    rule = ai_router.policy(scene)
    if (rule.get("gemini_only") or model.startswith("workbuddy/")
            or (provider is None and rule["channel"] != "api")):
        text, tag = chat(messages, scene, provider, temperature, max_tokens, response_format, read_timeout)
        yield _sse({"type": "meta", "model": tag})
        yield _sse({"type": "delta", "text": text})
        if on_complete:
            on_complete(text, tag)
        yield _sse({"type": "done", "model": tag})
        return
    cur_cost = month_cost()
    if cur_cost >= cfg["monthly_budget"]:
        raise LLMError(f"本月 AI 累计费用（¥{cur_cost:.2f}）已达预算上限（¥{cfg['monthly_budget']:.2f}），已自动熔断保护。")

    primary_key = resolve_provider_for_scene(cfg, scene=scene, explicit_provider=provider)
    fallbacks = [] if provider is not None else resolve_fallback_providers(cfg, primary_key)
    candidates: list[str] = []

    p_primary = cfg["providers"].get(primary_key)
    if _provider_is_ready(p_primary):
        candidates.append(primary_key)
    elif provider is not None or not fallbacks:
        if not p_primary or not str(p_primary.get("api_key") or "").strip():
            label = p_primary["label"] if p_primary else primary_key
            raise LLMError(f"尚未配置 {label} 的 API Key，请前往「系统设置 -> AI 模型配置」填写后使用。")
        raise LLMError(f"{p_primary['label']} 的接口地址或模型名称为空，请前往「系统设置」完善。")

    for fb_k in fallbacks:
        if fb_k not in candidates:
            candidates.append(fb_k)

    auto_fb_on_free = bool(cfg.get("auto_fallback_on_free", True))
    global_proxy = str(cfg.get("proxy") or "").strip()
    req_timeout = httpx.Timeout(connect=6.0, read=read_timeout, write=15.0, pool=10.0)



    def _gen() -> Iterator[str]:
        prompt_chars = sum(len(m.get("content") or "") for m in messages)
        last_err = "AI 流式调用失败，请重试。"

        for idx, prov_key in enumerate(candidates):
            p = cfg["providers"][prov_key]
            base_url, model_id, is_native_anthropic = _resolve_model_id(prov_key, p)
            label_short = p["label"].split("（")[0]
            has_next = idx < len(candidates) - 1

            if provider is None and has_next:
                rem_cd = _circuit_remaining_sec(prov_key)
                if rem_cd > 0:
                    log.info("流式通道 %s 处于熔断冷却期（剩余 %.0fs），0ms 直切备用通道 %s", prov_key, rem_cd, candidates[idx + 1])
                    continue

            max_attempts = 2 if has_next else 3
            use_ephemeral = False
            force_sys_proxy = False

            usage = _start_usage(scene, prov_key, model_id, messages, temperature, max_tokens, "stream")
            for attempt in range(max_attempts):
                usage.attempts = attempt + 1
                usage.model = model_id
                usage.prompt_tokens = usage.completion_tokens = 0
                actual_model = model_id
                chunks: list[str] = []
                yielded_any = False
                meta_sent = False
                proxy_url, trust_env = _resolve_proxy_params(prov_key, p, global_proxy, force_system_proxy=force_sys_proxy)
                ephemeral_cli: httpx.Client | None = None
                try:
                    if use_ephemeral:
                        ephemeral_cli = create_ephemeral_http_client(proxy=proxy_url, trust_env=trust_env, timeout=read_timeout)
                        client = ephemeral_cli
                    else:
                        client = get_http_client(proxy=proxy_url, trust_env=trust_env)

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
                            "stream": True,
                            "messages": user_msgs or [{"role": "user", "content": "你好"}],
                        }
                        if sys_parts:
                            body["system"] = "\n\n".join(sys_parts)
                        with client.stream("POST", url, headers=headers, json=body, timeout=req_timeout) as r:
                            if r.status_code != 200:
                                err_txt = r.read().decode("utf-8", errors="ignore")[:280]
                                err_msg = f"{p['label']} 返回错误 ({r.status_code}): {err_txt}"
                                if _is_retryable_http_error(r.status_code, err_txt):
                                    raise _RetryableProviderError(err_msg, headers=r.headers, body_text=err_txt)
                                raise LLMError(err_msg)
                            for line in r.iter_lines():
                                if not line or not line.startswith("data:"):
                                    continue
                                raw_d = line[5:].strip()
                                if not raw_d or raw_d == "[DONE]":
                                    continue
                                try:
                                    ev = json.loads(raw_d)
                                except Exception:
                                    continue
                                ev_type = ev.get("type")
                                if ev_type == "message_start":
                                    msg_meta = ev.get("message") or {}
                                    if msg_meta.get("model"):
                                        actual_model = str(msg_meta["model"]).strip()
                                        usage.model = actual_model
                                    u = msg_meta.get("usage") or {}
                                    if u.get("input_tokens"):
                                        usage.prompt_tokens = int(u["input_tokens"])
                                elif ev_type == "content_block_delta":
                                    delta = (ev.get("delta") or {}).get("text") or ""
                                    if delta:
                                        if not meta_sent:
                                            yield _sse({"type": "meta", "model": f"{label_short}/{actual_model}"})
                                            meta_sent = True
                                        if not yielded_any:
                                            usage.first_delta_ms = _elapsed_ms(usage)
                                        yielded_any = True
                                        chunks.append(delta)
                                        yield _sse({"type": "delta", "text": delta})
                                elif ev_type == "message_delta":
                                    u = ev.get("usage") or {}
                                    if u.get("output_tokens"):
                                        usage.completion_tokens = int(u["output_tokens"])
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
                            "stream": True,
                            "stream_options": {"include_usage": True},
                        }
                        if max_tokens is not None:
                            body["max_tokens"] = max_tokens
                        if response_format is not None:
                            body["response_format"] = response_format

                        def _consume_openai_stream(req_body: dict[str, Any]) -> Iterator[str]:
                            nonlocal yielded_any, actual_model, meta_sent
                            with client.stream("POST", url, headers=headers, json=req_body, timeout=req_timeout) as r:
                                if r.status_code == 400 and "stream_options" in req_body:
                                    req_body.pop("stream_options", None)
                                    raise _StreamOptionsUnsupported()
                                if r.status_code == 400 and "response_format" in req_body:
                                    req_body.pop("response_format", None)
                                    raise _StreamOptionsUnsupported()
                                if r.status_code != 200:
                                    err_txt = r.read().decode("utf-8", errors="ignore")[:280]
                                    err_msg = f"{p['label']} 返回错误 ({r.status_code}): {err_txt}"
                                    if _is_retryable_http_error(r.status_code, err_txt):
                                        raise _RetryableProviderError(err_msg, headers=r.headers, body_text=err_txt)
                                    raise LLMError(err_msg)
                                for line in r.iter_lines():
                                    if not line or not line.startswith("data:"):
                                        continue
                                    raw_d = line[5:].strip()
                                    if not raw_d or raw_d == "[DONE]":
                                        continue
                                    try:
                                        ev = json.loads(raw_d)
                                    except Exception:
                                        continue
                                    ev_model = str(ev.get("model") or "").strip()
                                    if ev_model:
                                        actual_model = ev_model
                                        usage.model = actual_model
                                        if auto_fb_on_free and has_next and not yielded_any and is_downgraded_free_model(actual_model):
                                            raise _DowngradedFreeModelError(actual_model)
                                    u = ev.get("usage")
                                    if isinstance(u, dict):
                                        if u.get("prompt_tokens"):
                                            usage.prompt_tokens = int(u["prompt_tokens"])
                                        if u.get("completion_tokens"):
                                            usage.completion_tokens = int(u["completion_tokens"])
                                    choices = ev.get("choices") or []
                                    if choices:
                                        delta_obj = choices[0].get("delta") or {}
                                        delta = delta_obj.get("content") or ""
                                        if delta:
                                            if not meta_sent:
                                                yield _sse({"type": "meta", "model": f"{label_short}/{actual_model}"})
                                                meta_sent = True
                                            if not yielded_any:
                                                usage.first_delta_ms = _elapsed_ms(usage)
                                            yielded_any = True
                                            chunks.append(delta)
                                            yield _sse({"type": "delta", "text": delta})

                        for _retry_opt in range(3):
                            try:
                                yield from _consume_openai_stream(body)
                                break
                            except _StreamOptionsUnsupported:
                                continue

                    full_text = "".join(chunks).strip()
                    if not full_text:
                        raise LLMError("流式返回正文为空，请重试或切换模型。")

                    _record_circuit_success(prov_key)
                    model_tag = f"{label_short}/{actual_model}"
                    if usage.prompt_tokens == 0:
                        usage.prompt_tokens = max(1, int(prompt_chars * 0.65))
                    if usage.completion_tokens == 0:
                        usage.completion_tokens = max(1, int(len(full_text) * 0.65))
                    usage.cost_cny = (
                        usage.prompt_tokens * float(p.get("price_in", 0.0))
                        + usage.completion_tokens * float(p.get("price_out", 0.0))
                    ) / 1e6
                    usage.ok = 1
                    _record_usage(usage)

                    if on_complete:
                        try:
                            on_complete(full_text, model_tag)
                        except Exception as cb_err:
                            log.warning("流式完成回调保存异常: %s", cb_err)

                    yield _sse({
                        "type": "done",
                        "model": model_tag,
                        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    })
                    return
                except _DowngradedFreeModelError as e:
                    last_err = str(e)
                    _record_circuit_failure(prov_key, last_err, severe=True)
                    usage.model = e.actual_model
                    usage.ok, usage.error = 0, f"{last_err}，已熔断 30 分钟并切换备用通道"[:500]
                    _record_usage(usage)
                    if not yielded_any and has_next:
                        log.warning("流式通道 %s 被降级至 %s，已熔断 30 分钟并自动切换备用通道 %s", prov_key, e.actual_model, candidates[idx + 1])
                        break
                    yield _sse({"type": "error", "message": last_err})
                    return
                except _RetryableProviderError as e:
                    last_err = str(e)
                    if not yielded_any and attempt + 1 < max_attempts:
                        wait_sec = _compute_retry_wait(e.headers, e.body_text, attempt)
                        log.warning("流式通道 %s 瞬时繁忙（第 %d/%d 次），%.1fs 后重试: %s", prov_key, attempt + 1, max_attempts, wait_sec, e)
                        time.sleep(wait_sec)
                        continue
                    _record_circuit_failure(prov_key, last_err)
                    usage.ok, usage.error = 0, last_err[:500]
                    _record_usage(usage)
                    if not yielded_any and has_next:
                        log.warning("流式通道 %s 繁忙，切换备用通道 %s", prov_key, candidates[idx + 1])
                        break
                    yield _sse({"type": "error", "message": last_err})
                    return
                except httpx.HTTPError as e:
                    last_err = f"调用 {p['label']} 流式网络/代理异常：{e}"
                    if (
                        p.get("proxy_mode") == "auto"
                        and not global_proxy
                        and not force_sys_proxy
                        and isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout))
                    ):
                        force_sys_proxy = True
                    use_ephemeral = True
                    if not yielded_any and attempt + 1 < max_attempts:
                        wait_sec = _compute_retry_wait(None, str(e), attempt)
                        log.warning("流式通道 %s 网络/代理瞬断（第 %d/%d 次），%.1fs 后换新连接重试: %s", prov_key, attempt + 1, max_attempts, wait_sec, e)
                        time.sleep(wait_sec)
                        continue
                    _record_circuit_failure(prov_key, last_err)
                    usage.ok, usage.error = 0, last_err[:500]
                    _record_usage(usage)
                    if not yielded_any and has_next:
                        break
                    yield _sse({"type": "error", "message": last_err})
                    return
                except LLMError as e:
                    last_err = str(e)
                    usage.ok, usage.error = 0, last_err[:500]
                    _record_usage(usage)
                    if not yielded_any and has_next:
                        break
                    yield _sse({"type": "error", "message": last_err})
                    return
                except Exception as e:  # noqa: BLE001
                    last_err = f"调用 {p['label']} 流式异常：{e}"
                    _record_circuit_failure(prov_key, last_err)
                    usage.ok, usage.error = 0, last_err[:500]
                    _record_usage(usage)
                    if not yielded_any and has_next:
                        break
                    yield _sse({"type": "error", "message": last_err})
                    return
                finally:
                    if ephemeral_cli is not None:
                        try:
                            ephemeral_cli.close()
                        except Exception:
                            pass

        yield _sse({"type": "error", "message": last_err})

    yield from _gen()
