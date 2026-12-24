"""飞书机器人 + 邮件双通道分级提醒服务：
- 支持飞书自定义机器人富文本交互卡片（兼容无签名与 HMAC-SHA256 签名校验）
- 支持标准 SMTP SSL/STARTTLS 邮件推送（QQ邮箱、163邮箱、企业邮箱等）
- 支持免打扰时段（如 22:30 - 08:00，支持跨午夜判断）与 P1 紧急穿透开关
- 敏感密钥返回前端自动脱敏，所有发送结果写入 NotificationLog
"""
from __future__ import annotations

from .fact_guard import require_numeric_grounding

import base64
import hashlib
import hmac
import logging
import re
import smtplib
import time
from datetime import datetime
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Any

from .http_pool import get_http_client
from sqlalchemy import desc, select

from ..db import NotificationLog, SessionLocal, get_setting, set_setting

log = logging.getLogger(__name__)

LEVEL_META: dict[str, dict[str, str]] = {
    "P1": {"label": "P1 紧急预警", "feishu_color": "red", "hex": "#cf1322"},
    "P2": {"label": "P2 重要关注", "feishu_color": "orange", "hex": "#fa8c16"},
    "P3": {"label": "P3 常规提示", "feishu_color": "blue", "hex": "#1677ff"},
}

DEFAULT_NOTIFY_CONFIG: dict[str, Any] = {
    "dnd": {
        "enabled": True,
        "start": "22:30",
        "end": "08:00",
        "allow_p1_bypass": False,
    },
    "feishu": {
        "enabled": False,
        "webhook_url": "",
        "secret": "",
        "keyword_prefix": "【投研提醒】",
    },
    "email": {
        "enabled": False,
        "smtp_host": "smtp.qq.com",
        "smtp_port": 465,
        "use_ssl": True,
        "sender": "",
        "password": "",
        "receivers": "",
    },
}


def _mask_secret(val: str, keep_head: int = 12, keep_tail: int = 4) -> str:
    s = (val or "").strip()
    if not s:
        return ""
    if len(s) <= keep_head + keep_tail:
        return "****" + s[-2:]
    return f"{s[:keep_head]}****{s[-keep_tail:]}"


def get_notify_config(masked: bool = False) -> dict[str, Any]:
    saved = get_setting("notify", {}) or {}
    cfg = {
        "dnd": {**DEFAULT_NOTIFY_CONFIG["dnd"], **(saved.get("dnd") or {})},
        "feishu": {**DEFAULT_NOTIFY_CONFIG["feishu"], **(saved.get("feishu") or {})},
        "email": {**DEFAULT_NOTIFY_CONFIG["email"], **(saved.get("email") or {})},
    }
    cfg["feishu"]["has_webhook"] = bool(cfg["feishu"].get("webhook_url"))
    cfg["feishu"]["has_secret"] = bool(cfg["feishu"].get("secret"))
    cfg["email"]["has_password"] = bool(cfg["email"].get("password"))
    if masked:
        cfg["feishu"]["webhook_url"] = _mask_secret(cfg["feishu"].get("webhook_url", ""), 28, 6)
        cfg["feishu"]["secret"] = _mask_secret(cfg["feishu"].get("secret", ""), 3, 3)
        cfg["email"]["password"] = _mask_secret(cfg["email"].get("password", ""), 2, 2)
    return cfg


def save_notify_config(payload: dict[str, Any]) -> dict[str, Any]:
    cur = get_notify_config(masked=False)
    inc_dnd = payload.get("dnd") or {}
    inc_fs = payload.get("feishu") or {}
    inc_em = payload.get("email") or {}

    new_fs = {k: v for k, v in cur["feishu"].items() if not k.startswith("has_")}
    for f in ("enabled", "keyword_prefix"):
        if f in inc_fs and inc_fs[f] is not None:
            new_fs[f] = inc_fs[f]
    for sec_field in ("webhook_url", "secret"):
        if sec_field in inc_fs:
            v = str(inc_fs[sec_field] or "").strip()
            if "****" not in v:
                new_fs[sec_field] = v

    new_em = {k: v for k, v in cur["email"].items() if not k.startswith("has_")}
    for f in ("enabled", "smtp_host", "smtp_port", "use_ssl", "sender", "receivers"):
        if f in inc_em and inc_em[f] is not None:
            new_em[f] = inc_em[f]
    if "password" in inc_em:
        v = str(inc_em["password"] or "").strip()
        if "****" not in v:
            new_em["password"] = v

    new_dnd = {**cur["dnd"]}
    for f in ("enabled", "start", "end", "allow_p1_bypass"):
        if f in inc_dnd and inc_dnd[f] is not None:
            new_dnd[f] = inc_dnd[f]

    set_setting("notify", {"dnd": new_dnd, "feishu": new_fs, "email": new_em})
    return get_notify_config(masked=True)


def is_in_dnd(now: datetime | None = None, dnd_cfg: dict[str, Any] | None = None) -> bool:
    cfg = dnd_cfg or get_notify_config(masked=False)["dnd"]
    if not cfg.get("enabled"):
        return False
    now = now or datetime.now()
    cur_hm = now.strftime("%H:%M")
    start = str(cfg.get("start") or "22:30")
    end = str(cfg.get("end") or "08:00")
    if start <= end:
        return start <= cur_hm <= end
    # 跨午夜时段（如 22:30 -> 次日 08:00）
    return cur_hm >= start or cur_hm <= end


def _feishu_sign(timestamp: int, secret: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    return base64.b64encode(hmac_code).decode("utf-8")


def send_feishu(title: str, markdown_body: str, level: str = "P2", cfg: dict[str, Any] | None = None, *, facts: Any = None) -> None:
    require_numeric_grounding({"title": title, "body": markdown_body}, facts)
    fs = cfg or get_notify_config(masked=False)["feishu"]
    webhook = str(fs.get("webhook_url") or "").strip()
    if not webhook:
        raise ValueError("尚未填写飞书机器人 Webhook 地址")

    meta = LEVEL_META.get(level, LEVEL_META["P2"])
    prefix = str(fs.get("keyword_prefix") or "").strip()
    full_title = f"{prefix} {title}".strip()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    card_payload: dict[str, Any] = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "template": meta["feishu_color"],
                "title": {"tag": "plain_text", "content": f"[{meta['label']}] {full_title}"},
            },
            "elements": [
                {"tag": "markdown", "content": markdown_body},
                {
                    "tag": "note",
                    "elements": [
                        {
                            "tag": "plain_text",
                            "content": f"推送时间：{now_str} · AStock Lens 投研助手（仅供投研参考）",
                        }
                    ],
                },
            ],
        },
    }

    secret = str(fs.get("secret") or "").strip()
    if secret:
        ts = int(time.time())
        card_payload["timestamp"] = str(ts)
        card_payload["sign"] = _feishu_sign(ts, secret)

    resp = get_http_client().post(webhook, json=card_payload, timeout=12.0)
    resp.raise_for_status()
    data = resp.json()
    if data.get("code", 0) != 0:
        raise ValueError(f"飞书返回错误({data.get('code')}): {data.get('msg')}")


def send_email(title: str, markdown_body: str, level: str = "P2", cfg: dict[str, Any] | None = None, *, facts: Any = None) -> None:
    require_numeric_grounding({"title": title, "body": markdown_body}, facts)
    em = cfg or get_notify_config(masked=False)["email"]
    host = str(em.get("smtp_host") or "").strip()
    port = int(em.get("smtp_port") or 465)
    sender = str(em.get("sender") or "").strip()
    password = str(em.get("password") or "").strip()
    receivers_raw = str(em.get("receivers") or "").strip()

    if not (host and sender and password and receivers_raw):
        raise ValueError("邮件 SMTP 服务器、发件邮箱、授权码或收件邮箱尚未填写完整")

    to_list = [r.strip() for r in receivers_raw.replace(";", ",").split(",") if r.strip()]
    meta = LEVEL_META.get(level, LEVEL_META["P2"])

    html_lines = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", markdown_body).replace("\n", "<br/>")
    subj_prefix = "" if title.startswith("[P") else f"[{meta['label']}] "
    html_content = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', sans-serif; max-width: 640px; border: 1px solid #e2e8f0; border-radius: 10px; overflow: hidden;">
      <div style="background: {meta['hex']}; color: #fff; padding: 12px 18px; font-weight: 700; font-size: 15px;">
        {subj_prefix}{title}
      </div>
      <div style="padding: 16px 18px; line-height: 1.75; color: #1e293b; font-size: 14px;">
        {html_lines}
      </div>
      <div style="background: #f8fafc; padding: 10px 18px; color: #94a3b8; font-size: 12px;">
        发送时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} · AStock Lens 智能投研提醒（仅供个人参考，不构成投资建议）
      </div>
    </div>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(f"{subj_prefix}{title}", "utf-8")
    msg["From"] = formataddr((str(Header("AStock Lens 投研助手", "utf-8")), sender))
    msg["To"] = ", ".join(to_list)
    msg.attach(MIMEText(markdown_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    if em.get("use_ssl", True):
        with smtplib.SMTP_SSL(host, port, timeout=15) as server:
            server.login(sender, password)
            server.sendmail(sender, to_list, msg.as_string())
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls()
            server.login(sender, password)
            server.sendmail(sender, to_list, msg.as_string())


def _record_log(level: str, channel: str, title: str, content: str, status: str, error: str = "") -> None:
    try:
        with SessionLocal() as s:
            s.add(
                NotificationLog(
                    level=level,
                    channel=channel,
                    title=title[:195],
                    content=content[:2000],
                    status=status,
                    error=error[:500],
                )
            )
            s.commit()
    except Exception:
        pass


def dispatch_notification(
    title: str,
    body: str,
    level: str = "P2",
    channels: str = "feishu",
    bypass_dnd: bool = False,
    facts: Any = None,
) -> dict[str, Any]:
    """统一执行免打扰检查与多通道推送。返回推送状态字典。"""
    require_numeric_grounding({"title": title, "body": body}, facts)
    cfg = get_notify_config(masked=False)
    dnd_cfg = cfg["dnd"]

    if not bypass_dnd and is_in_dnd(dnd_cfg=dnd_cfg):
        if not (level == "P1" and dnd_cfg.get("allow_p1_bypass")):
            _record_log(level, "dnd_muted", title, body, "muted", "处于免打扰时段，已静默归档")
            return {"sent": False, "muted": True, "results": {}}

    wanted = {c.strip() for c in (channels or "").split(",") if c.strip()}
    # 智能通道自动投递：凡是 P1 重大消息（只要不是显式设为 web_only），自动投递到用户当前已开启的所有活跃通道！
    if (level == "P1" and "web_only" not in wanted) or "auto" in wanted:
        if cfg["email"].get("enabled"):
            wanted.add("email")
        if cfg["feishu"].get("enabled"):
            wanted.add("feishu")

    results: dict[str, str] = {}

    if "feishu" in wanted and cfg["feishu"].get("enabled"):
        try:
            send_feishu(title, body, level=level, cfg=cfg["feishu"], facts=facts)
            _record_log(level, "feishu", title, body, "sent")
            results["feishu"] = "sent"
        except Exception as e:  # noqa: BLE001
            _record_log(level, "feishu", title, body, "failed", str(e))
            results["feishu"] = f"failed: {e}"

    if "email" in wanted and cfg["email"].get("enabled"):
        try:
            send_email(title, body, level=level, cfg=cfg["email"], facts=facts)
            _record_log(level, "email", title, body, "sent")
            results["email"] = "sent"
        except Exception as e:  # noqa: BLE001
            _record_log(level, "email", title, body, "failed", str(e))
            results["email"] = f"failed: {e}"

    return {"sent": any(v == "sent" for v in results.values()), "muted": False, "results": results}


def test_channel(channel: str) -> str:
    cfg = get_notify_config(masked=False)
    title = "通道连通性测试通知"
    body = (
        "**恭喜！你的 AStock Lens 投研提醒通道已配置成功。**\n"
        "- 当前级别示例：`P2 重要关注`\n"
        "- 覆盖场景：自选股急涨急跌异动、巨潮重大公告、重点行业政策电报\n"
        "- 免打扰状态：" + ("当前处于免打扰时段（手动测试不受限）" if is_in_dnd(dnd_cfg=cfg["dnd"]) else "当前处于正常推送时段")
    )
    if channel == "feishu":
        send_feishu(title, body, level="P2", cfg=cfg["feishu"])
        _record_log("P2", "feishu", title, body, "sent")
        return "飞书机器人测试卡片已成功送达，请查看飞书群！"
    if channel == "email":
        send_email(title, body, level="P2", cfg=cfg["email"])
        _record_log("P2", "email", title, body, "sent")
        return "测试邮件已成功发出，请查收收件箱（或垃圾箱）！"
    raise ValueError(f"未知的通知通道：{channel}")


def list_notification_logs(limit: int = 40) -> list[dict[str, Any]]:
    with SessionLocal() as s:
        rows = s.execute(select(NotificationLog).order_by(desc(NotificationLog.id)).limit(limit)).scalars().all()
        return [
            {
                "id": r.id,
                "ts": r.ts.strftime("%Y-%m-%d %H:%M:%S") if r.ts else "",
                "level": r.level,
                "channel": r.channel,
                "title": r.title,
                "content": r.content,
                "status": r.status,
                "error": r.error or "",
            }
            for r in rows
        ]
