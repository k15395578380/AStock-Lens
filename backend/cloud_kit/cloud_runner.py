"""AStock Lens 云端独立巡检与复盘推送执行器（运行于用户私有 GitHub Actions）。
特点：
1. 针对海外云节点优化：核心指数与自选股实时报价采用腾讯财经极速源（全球直连稳定不封IP），公告与快讯均带超时降级。
2. 严格遵循中国 A 股交易日历：法定节假日与周末自动秒退，零打扰零浪费。
3. 四种模式自适应（基于北京时间）：
   - test：手动连通性实测，立即推送一封带当前实时自选股快照的确认邮件/飞书卡片
   - intraday（09:30~15:05）：扫描自选股涨跌幅/量比/目标价异动与重点快讯，仅命中规则且当日未推过时才发信
   - review（15:10~18:30）：自动汇总全天大盘指数、领涨板块与全部自选股收盘成绩单 + 调用大模型生成精炼复盘发往邮箱
   - evening_ann（18:31~23:30）：扫描自选股当日新登出的巨潮正式公告，有新公告汇总推送
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import smtplib
import time
from datetime import datetime, timedelta
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path
from typing import Any

import akshare as ak
import httpx

if __package__:
    from .numeric_guard import require_numeric_grounding
else:
    from numeric_guard import require_numeric_grounding

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "cloud_config.json"
STATE_DIR = ROOT / "state"
STATE_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = STATE_DIR / "pushed_state.json"


def _num(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip().replace(",", "").replace("%", "")
    if s in ("", "--", "-", "nan", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def market_prefix(code: str) -> str:
    c = str(code).zfill(6)
    if c.startswith(("6", "9")) and not c.startswith("92"):
        return "sh"
    if c.startswith(("4", "8", "92")):
        return "bj"
    return "sz"


def load_config() -> dict[str, Any]:
    if not CONFIG_FILE.exists():
        return {"watchlist": [], "rules": [], "dnd": {"enabled": True, "start": "22:30", "end": "08:00"}, "push_daily_review": True}
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def load_state(today: str) -> dict[str, Any]:
    if STATE_FILE.exists():
        try:
            st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if st.get("date") == today:
                return st
        except Exception:
            pass
    return {"date": today, "pushed_keys": [], "review_sent": False}


def save_state(st: dict[str, Any]) -> None:
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def is_a_share_trade_day(today_str: str) -> bool:
    try:
        df = ak.tool_trade_date_hist_sina()
        dates = {d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)[:10] for d in df["trade_date"]}
        return today_str in dates
    except Exception:
        return datetime.now().weekday() < 5


def is_in_dnd(dnd: dict[str, Any], level: str = "P2") -> bool:
    if not dnd.get("enabled"):
        return False
    if level == "P1" and dnd.get("allow_p1_bypass"):
        return False
    hm = datetime.now().strftime("%H:%M")
    start = str(dnd.get("start") or "22:30")
    end = str(dnd.get("end") or "08:00")
    if start <= end:
        return start <= hm <= end
    return hm >= start or hm <= end


def fetch_tx_quotes(symbols_or_codes: list[str], is_index: bool = False) -> list[dict[str, Any]]:
    if not symbols_or_codes:
        return []
    syms = symbols_or_codes if is_index else [f"{market_prefix(c)}{str(c).zfill(6)}" for c in symbols_or_codes]
    rows: list[dict[str, Any]] = []
    with httpx.Client(timeout=12.0) as client:
        for i in range(0, len(syms), 55):
            q = ",".join(syms[i: i + 55])
            r = client.get(f"https://qt.gtimg.cn/q={q}", headers={"User-Agent": "Mozilla/5.0"})
            text = r.content.decode("gbk", errors="ignore")
            for line in text.strip().split(";"):
                if "~" not in line:
                    continue
                p = line.split("~")
                if len(p) < 46:
                    continue
                amt_wan = _num(p[37])
                rows.append({
                    "code": str(p[2]).zfill(6),
                    "name": p[1].replace(" ", ""),
                    "price": _num(p[3]),
                    "chg": _num(p[31]),
                    "pct": _num(p[32]),
                    "turnover": _num(p[38]),
                    "pe": _num(p[39]),
                    "pb": _num(p[46]),
                    "vol_ratio": _num(p[49]) if len(p) > 49 else None,
                    "amount_yi": round(amt_wan / 1e4, 1) if amt_wan else None,
                })
    return rows


def fetch_watch_announcements_today(watch_items: list[dict[str, Any]], target_date: str) -> list[dict[str, str]]:
    """查询巨潮资讯网今日新披露的自选股公告。"""
    found: list[dict[str, str]] = []
    start_d = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
    end_d = (datetime.now() + timedelta(days=1)).strftime("%Y%m%d")
    for w in watch_items[:30]:
        code = str(w["code"]).zfill(6)
        try:
            df = ak.stock_zh_a_disclosure_report_cninfo(symbol=code, market="沪深京", start_date=start_d, end_date=end_d)
            if df is None or df.empty:
                continue
            for _, r in df.head(5).iterrows():
                pub_t = str(r.get("公告时间") or "")[:19]
                if pub_t[:10] >= target_date:
                    title = re.sub(r"<[^>]+>", "", str(r.get("公告标题") or "")).strip()
                    found.append({
                        "code": code,
                        "name": str(w.get("name") or code),
                        "title": title,
                        "time": pub_t,
                        "url": str(r.get("公告链接") or ""),
                    })
        except Exception:
            continue
    return found


def call_llm(system_prompt: str, user_prompt: str) -> str:
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    base_url = (os.environ.get("LLM_BASE_URL") or "https://api.deepseek.com/v1").rstrip("/")
    model = (os.environ.get("LLM_MODEL") or "deepseek-flash").strip()
    if not api_key:
        return ""
    url = base_url + "/chat/completions" if not base_url.endswith("/chat/completions") else base_url
    try:
        with httpx.Client(timeout=180.0) as client:
            r = client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.3,
                },
            )
            if r.status_code == 200:
                data = r.json()
                return ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    except Exception as e:
        print("LLM 调用跳过:", e)
    return ""


def _md_to_simple_html(md_text: str) -> str:
    html = md_text
    html = re.sub(r"^### (.+)$", r"<h4 style='margin:12px 0 6px;color:#0f172a;'>\1</h4>", html, flags=re.M)
    html = re.sub(r"^## (.+)$", r"<h3 style='margin:14px 0 8px;color:#0f172a;border-left:4px solid #1677ff;padding-left:8px;'>\1</h3>", html, flags=re.M)
    html = re.sub(r"^# (.+)$", r"<h2 style='margin:14px 0 8px;color:#0f172a;'>\1</h2>", html, flags=re.M)
    html = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", html)
    html = html.replace("\n", "<br/>")
    return html


def send_notifications(title: str, md_body: str, level: str = "P2", *, facts: Any = None) -> bool:
    require_numeric_grounding({"title": title, "body": md_body}, facts)
    sent_any = False
    color_hex = "#cf1322" if level == "P1" else ("#fa8c16" if level == "P2" else "#1677ff")
    lvl_tag = "P1 紧急" if level == "P1" else ("P2 重要" if level == "P2" else "P3 播报")

    # 1. 邮件发送
    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_port = int(os.environ.get("SMTP_PORT") or "465")
    smtp_ssl = (os.environ.get("SMTP_SSL") or "true").lower() != "false"
    sender = os.environ.get("SMTP_SENDER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    receivers_raw = os.environ.get("SMTP_RECEIVERS", "").strip()

    if smtp_host and sender and password and receivers_raw:
        to_list = [x.strip() for x in receivers_raw.replace(";", ",").split(",") if x.strip()]
        html_body = f"""
        <div style="font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif;max-width:680px;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;">
          <div style="background:{color_hex};color:#fff;padding:12px 18px;font-weight:700;font-size:15px;">
            [{lvl_tag}] {title}
          </div>
          <div style="padding:16px 18px;line-height:1.75;color:#1e293b;font-size:14px;">
            {_md_to_simple_html(md_body)}
          </div>
          <div style="background:#f8fafc;padding:10px 18px;color:#94a3b8;font-size:12px;">
            北京时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} · AStock Lens 云端离机守护（仅供投研参考）
          </div>
        </div>
        """
        msg = MIMEMultipart("alternative")
        msg["Subject"] = Header(f"[{lvl_tag}] {title}", "utf-8")
        msg["From"] = formataddr((str(Header("AStock Lens 云端助手", "utf-8")), sender))
        msg["To"] = ", ".join(to_list)
        msg.attach(MIMEText(md_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))
        try:
            if smtp_ssl:
                with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=20) as srv:
                    srv.login(sender, password)
                    srv.sendmail(sender, to_list, msg.as_string())
            else:
                with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as srv:
                    srv.starttls()
                    srv.login(sender, password)
                    srv.sendmail(sender, to_list, msg.as_string())
            print("邮件发送成功 ->", to_list)
            sent_any = True
        except Exception as e:
            print("邮件发送失败:", e)

    # 2. 飞书发送（若配置）
    webhook = os.environ.get("FEISHU_WEBHOOK", "").strip()
    if webhook:
        card: dict[str, Any] = {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "template": "red" if level == "P1" else ("orange" if level == "P2" else "blue"),
                    "title": {"tag": "plain_text", "content": f"【投研提醒】[{lvl_tag}] {title}"},
                },
                "elements": [{"tag": "markdown", "content": md_body[:3800]}],
            },
        }
        secret = os.environ.get("FEISHU_SECRET", "").strip()
        if secret:
            ts = int(time.time())
            sign_str = f"{ts}\n{secret}".encode("utf-8")
            card["timestamp"] = str(ts)
            card["sign"] = base64.b64encode(hmac.new(sign_str, digestmod=hashlib.sha256).digest()).decode("utf-8")
        try:
            with httpx.Client(timeout=12.0) as client:
                client.post(webhook, json=card)
            sent_any = True
        except Exception as e:
            print("飞书发送失败:", e)

    return sent_any


def run_test_mode(cfg: dict[str, Any]) -> None:
    watch = cfg.get("watchlist", [])
    codes = [w["code"] for w in watch]
    quotes = fetch_tx_quotes(codes)
    lines = [
        "**🎉 你的 AStock Lens GitHub 云端离机推送已连通成功！**",
        "今后即使你的 Mac 合盖放在包里或完全关机，云端也会在每个交易日按时为你巡检异动、公告并推送盘后复盘。\n",
        "**当前同步到云端的自选股实时快照：**",
    ]
    for q in quotes[:12]:
        pct_s = f"{q['pct']:+.2f}%" if q.get("pct") is not None else "--"
        lines.append(f"- **{q['name']}（{q['code']}）**：现价 {q.get('price') or '--'} 元（{pct_s}）")
    send_notifications("云端离机自动盯盘连通成功！", "\n".join(lines), level="P2", facts=quotes)


def run_intraday_mode(cfg: dict[str, Any], st: dict[str, Any], today: str) -> None:
    if is_in_dnd(cfg.get("dnd", {})):
        print("当前处于免打扰时段，跳过盘中推送")
        return
    watch = cfg.get("watchlist", [])
    rules = [r for r in cfg.get("rules", []) if r.get("enabled", True)]
    if not watch or not rules:
        return

    quotes = {q["code"]: q for q in fetch_tx_quotes([w["code"] for w in watch])}
    group_by_code = {str(w["code"]).zfill(6): w.get("group_name", "") for w in watch}
    pushed_keys = set(st.get("pushed_keys", []))

    triggered_msgs: list[str] = []
    news_facts = []
    highest_lvl = "P3"

    for code, q in quotes.items():
        pct = q.get("pct")
        px = q.get("price")
        vr = q.get("vol_ratio")
        gname = group_by_code.get(code, "")
        for r in rules:
            if r.get("scope") == "group" and r.get("target") and r.get("target") != gname:
                continue
            if r.get("scope") == "stock" and r.get("target") and str(r.get("target")).zfill(6) != code:
                continue
            rt = r.get("rule_type")
            th = float(r.get("threshold") or 0.0)
            hit_desc = None
            if rt == "pct_up" and pct is not None and pct >= th:
                hit_desc = f"涨幅达 **{pct:+.2f}%**（阈值 ≥{th}%）"
            elif rt == "pct_down" and pct is not None and pct <= -abs(th):
                hit_desc = f"跌幅达 **{pct:+.2f}%**（风控线 ≤-{abs(th)}%）"
            elif rt == "price_above" and px is not None and th > 0 and px >= th:
                hit_desc = f"现价 **{px}** 元上破目标位 {th} 元"
            elif rt == "price_below" and px is not None and th > 0 and px <= th:
                hit_desc = f"现价 **{px}** 元回落触及观察位 {th} 元"
            elif rt == "vol_ratio" and vr is not None and vr >= th:
                hit_desc = f"量比放大至 **{vr}** 倍"

            if hit_desc:
                ukey = f"{today}:{code}:{rt}:{th}"
                if ukey in pushed_keys:
                    continue
                pushed_keys.add(ukey)
                lvl = r.get("level", "P2")
                if lvl < highest_lvl:
                    highest_lvl = lvl
                triggered_msgs.append(
                    f"- [{lvl}] **{q['name']}（{code} · {gname}）**：现价 {px} 元（{pct:+.2f}%）| {hit_desc}"
                )

    # 补充巡检最新 7x24 财联社电报中的真 P1 重磅（剔除每日逆回购与无关国际政坛噪音）
    watch_names = {str(w["code"]).zfill(6): str(w.get("name") or "") for w in watch}
    p1_heavy_phrases = ("全面降准", "下调存款准备金率", "LPR下调", "下调LPR", "央行宣布降息", "政治局会议", "平准基金", "汇金增持", "下调证券交易印花税")
    try:
        tel_df = ak.stock_info_global_cls(symbol="全部")
        if tel_df is not None and not tel_df.empty:
            for _, tr in tel_df.head(35).iterrows():
                t_title = str(tr.get("标题") or "").strip()
                t_cont = str(tr.get("内容") or "").strip()
                blob = f"{t_title} {t_cont}"
                if "逆回购操作" in blob or "新闻精选" in t_title or "中间价报" in blob:
                    continue
                reason = ""
                for wc, wn in watch_names.items():
                    if wn and len(wn) >= 2 and wn in blob[:160]:
                        reason = f"P1·自选点名({wn})"
                        break
                if not reason and any(p in blob for p in p1_heavy_phrases):
                    reason = "P1·宏观政策重磅"
                if not reason and any(d in blob for d in ("半导体", "芯片", "光刻机", "大基金", "长江电力", "水电")) and any(
                    im in blob for im in ("千亿", "百亿", "出口管制", "实体清单", "重大突破", "电价上调", "超百亿加仓")
                ):
                    reason = "P1·核心赛道重磅"
                if reason:
                    nkey = "tel:" + hashlib.md5((t_title + t_cont[:50]).encode("utf-8")).hexdigest()[:16]
                    if nkey not in pushed_keys:
                        pushed_keys.add(nkey)
                        highest_lvl = "P1"
                        news_facts.append(blob)
                        triggered_msgs.append(f"- [{reason}] **{t_title or t_cont[:42]}**\n  > {t_cont[:180]}")
    except Exception:
        pass

    if triggered_msgs:
        title = f"[P1/盘中预警] 捕获 {len(triggered_msgs)} 项自选异动或重磅快讯" if highest_lvl == "P1" else f"盘中自选股异动提醒（共 {len(triggered_msgs)} 项）"
        body = "**云端盘中巡检捕获以下自选股触发设定规则：**\n\n" + "\n".join(triggered_msgs)
        if send_notifications(title, body, level=highest_lvl, facts=[quotes, news_facts]):
            st["pushed_keys"] = list(pushed_keys)
            save_state(st)
    else:
        print("本次盘中巡检未触发新的异动提醒。")


def run_review_mode(cfg: dict[str, Any], st: dict[str, Any], today: str) -> None:
    if not cfg.get("push_daily_review", True):
        print("用户已关闭盘后复盘邮件推送")
        return
    if st.get("review_sent"):
        print("今日盘后复盘已推送过，跳过重复发送")
        return

    idx_syms = ["sh000001", "sz399001", "sz399006", "sh000688", "sh000300"]
    indices = fetch_tx_quotes(idx_syms, is_index=True)
    watch = cfg.get("watchlist", [])
    w_quotes = fetch_tx_quotes([w["code"] for w in watch])
    w_sorted = sorted(w_quotes, key=lambda x: x.get("pct") if x.get("pct") is not None else -999, reverse=True)

    sh_amt = next((x.get("amount_yi") or 0 for x in indices if "上证" in x["name"]), 0)
    sz_amt = next((x.get("amount_yi") or 0 for x in indices if "深证" in x["name"]), 0)
    total_yi = round(sh_amt + sz_amt, 1) if sh_amt and sz_amt else None

    top_ind = []
    try:
        ind_df = ak.stock_board_industry_summary_ths()
        if ind_df is not None and not ind_df.empty:
            for _, r in ind_df.head(5).iterrows():
                top_ind.append(f"{r.get('板块')}({r.get('涨跌幅')}%)")
    except Exception:
        pass

    idx_md = "\n".join(
        f"- **{i['name']}**：{i['price']}（**{i['pct']:+.2f}%**）" for i in indices if i.get("pct") is not None
    )
    wl_md = "\n".join(
        f"- **{q['name']}（{q['code']}）**：收盘 {q['price']} 元（**{q['pct']:+.2f}%**）| 换手 {q.get('turnover') or '--'}% | PE {q.get('pe') or '--'} / PB {q.get('pb') or '--'}"
        for q in w_sorted
    )

    ai_summary = call_llm(
        "你是一位实战派 A 股买方投研顾问。请根据提供的当日收盘指数、两市成交额、领涨行业与用户自选股成绩单，写一段 350~550 字精炼干货的收盘点评（含市场定性、红利与半导体/题材风格观察、明日看盘要点）。",
        f"日期：{today}\n两市成交额：{total_yi if total_yi is not None else '--'}亿\n指数：{indices}\n领涨行业：{top_ind}\n自选股收盘：{w_sorted}",
    )

    full_md = (
        f"## 一、{today} 核心指数收盘（两市成交约 {total_yi if total_yi is not None else '--'} 亿元）\n{idx_md}\n\n"
        + (f"**领涨行业前排**：{'、'.join(top_ind)}\n\n" if top_ind else "")
        + f"## 二、你的自选股今日成绩单\n{wl_md}\n\n"
        + (f"## 三、AI 盘后复盘核心策略\n{ai_summary}" if ai_summary else "")
    )
    facts = {"indices": indices, "watch": w_sorted, "industries": top_ind}
    if sh_amt and sz_amt:
        facts["total_yi"] = total_yi
    if send_notifications(f"{today} A股盘后复盘与自选股日报", full_md, level="P2", facts=facts):
        st["review_sent"] = True
        save_state(st)


def run_evening_ann_mode(cfg: dict[str, Any], st: dict[str, Any], today: str) -> None:
    watch = cfg.get("watchlist", [])
    anns = fetch_watch_announcements_today(watch, today)
    pushed_keys = set(st.get("pushed_keys", []))
    new_anns = []
    for a in anns:
        ukey = f"ann:{a['code']}:{a['title'][:30]}"
        if ukey not in pushed_keys:
            pushed_keys.add(ukey)
            new_anns.append(a)

    if not new_anns:
        print("晚间巡检暂无新自选股巨潮公告")
        return

    lines = ["**今晚你的自选股在巨潮资讯网披露了以下最新正式公告：**\n"]
    for a in new_anns:
        lines.append(f"- **{a['name']}（{a['code']}）**：《{a['title']}》（{a['time']}）")
    if send_notifications(f"晚间自选股新披露公告（{len(new_anns)}份）", "\n".join(lines), level="P1", facts=new_anns):
        st["pushed_keys"] = list(pushed_keys)
        save_state(st)


def main() -> None:
    mode = (os.environ.get("RUN_MODE") or "auto").strip().lower()
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    cfg = load_config()

    if mode == "test":
        run_test_mode(cfg)
        return

    if not is_a_share_trade_day(today):
        print(f"{today} 为非交易日（周末或法定节假日），云端巡检自动跳过。")
        return

    st = load_state(today)
    hm = now.hour * 100 + now.minute

    if mode == "auto":
        if hm <= 1505:
            mode = "intraday"
        elif hm <= 1830:
            mode = "review"
        else:
            mode = "evening_ann"

    print(f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] 执行云端模式: {mode}")
    if mode == "intraday":
        run_intraday_mode(cfg, st, today)
    elif mode == "review":
        run_review_mode(cfg, st, today)
    elif mode == "evening_ann":
        run_evening_ann_mode(cfg, st, today)


if __name__ == "__main__":
    main()
