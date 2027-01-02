#!/usr/bin/env python3
"""将 AStock Lens 最新公开硬数据同步至 site/data/latest.json，可选直接提交并推送到 GitHub 触发 Cloudflare Pages 更新。

物理隔离原则：
- 仅同步公开市场客观数据（指数、打新日历、宽基 ETF 份额与收盘估算），绝不导出个人持仓、备注或 AI 主观文案。
- 保留 2027 逆回购官方节点表、北交所新规预警、国家队 2025 年报实名基准与数学下限核验结构。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.ipo_radar_service import get_today_ipo_banner  # noqa: E402
from app.services.market_calendar import latest_trade_date  # noqa: E402
from app.services.review_service import build_market_review_data  # noqa: E402


def _load_existing(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def build_site_payload(existing: dict) -> dict:
    td = latest_trade_date(require_closed=False)
    rev = {}
    try:
        rev = build_market_review_data(td, force=False) or {}
    except Exception:
        rev = {}

    ipo = {}
    try:
        ipo = get_today_ipo_banner() or {}
    except Exception:
        ipo = {}

    indices = [
        {
            "name": str(x.get("name") or ""),
            "price": x.get("price"),
            "pct": x.get("pct"),
        }
        for x in (rev.get("indices") or [])[:6]
        if x.get("name")
    ]

    ipo_items = []
    for it in (ipo.get("items") or [])[:12]:
        if not it.get("name"):
            continue
        tag = str(it.get("tag") or "打新")
        category = "cb" if ("转债" in tag or "债" in str(it.get("name"))) else (
            "bse" if ("北交" in tag or "北证" in tag or str(it.get("code") or "").startswith(("8", "9", "4"))) else "ashare"
        )
        ipo_items.append({
            "category": category,
            "time_window": str(it.get("time_window") or "今日"),
            "tag": tag,
            "code": str(it.get("code") or ""),
            "name": str(it.get("name") or ""),
            "detail": str(it.get("detail") or ""),
        })

    payload = dict(existing) if existing else {}
    payload["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    if rev.get("date") or td:
        payload["trade_date"] = str(rev.get("date") or td)

    if indices:
        payload["data_note"] = f"已同步 {payload['trade_date']} 公开市场收盘数据；宽基 ETF 份额按交易所 T+1 披露口径更新"
        payload["market_snapshot"] = {
            "turnover_yi": rev.get("total_turnover_yi"),
            "turnover_diff_yi": rev.get("turnover_diff_yi"),
            "indices": indices,
        }

    ipo_cal = dict(payload.get("ipo_calendar") or {})
    ipo_cal["items"] = ipo_items
    payload["ipo_calendar"] = ipo_cal
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="导出 AStock Lens 公开硬数据到高净值工具站")
    parser.add_argument("--push", action="store_true", help="自动 git commit 并 push 触发 Cloudflare Pages 更新")
    parser.add_argument("--branch", default="feat/dakang-freeform-card", help="推送目标远程分支")
    args = parser.parse_args()

    out_path = ROOT / "site" / "data" / "latest.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    existing = _load_existing(out_path)
    payload = build_site_payload(existing)

    raw_json = json.dumps(payload, ensure_ascii=False, indent=2)
    out_path.write_text(raw_json + "\n", encoding="utf-8")
    (out_path.parent / "latest.js").write_text(f"window.__SITE_DATA__ = {raw_json};\n", encoding="utf-8")
    ipo_cnt = len((payload.get("ipo_calendar") or {}).get("items") or [])
    etf_cnt = len((payload.get("etf_national_team") or {}).get("items") or [])
    print(f"已更新 {out_path}（交易日：{payload.get('trade_date')}，打新节点 {ipo_cnt} 项，宽基 ETF {etf_cnt} 只）")

    if args.push:
        subprocess.run(["git", "add", "site/data/latest.json", "site/data/latest.js"], cwd=ROOT, check=True)
        diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
        if diff.returncode == 0:
            print("site/data/latest.json 无变化，无需推送。")
            return 0
        msg = f"data(site): 更新 {payload.get('trade_date')} 客观数据与打新节点"
        subprocess.run(["git", "commit", "-m", msg], cwd=ROOT, check=True)
        subprocess.run(["git", "push", "origin", f"HEAD:refs/heads/{args.branch}"], cwd=ROOT, check=True)
        print(f"已推送到 origin/{args.branch}，Cloudflare Pages 将自动更新。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
