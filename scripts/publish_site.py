#!/usr/bin/env python3
"""将 AStock Lens 最新客观硬数据同步导出至 site/data/latest.json，可选直接提交并推送到 GitHub 触发 Cloudflare Pages 更新。

物理隔离原则：仅导出公开市场客观指数、量能、涨跌广度、板块涨跌及打新日历节点，绝不导出个人持仓、备注或 AI 主观文案。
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


def build_site_payload() -> dict:
    td = latest_trade_date(require_closed=False)
    rev = build_market_review_data(td, force=False) or {}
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
    breadth_raw = rev.get("breadth") or {}
    breadth = {
        "up": breadth_raw.get("up"),
        "down": breadth_raw.get("down"),
        "limit_up": breadth_raw.get("limit_up"),
        "limit_down": breadth_raw.get("limit_down"),
        "median_pct": breadth_raw.get("median_pct"),
    }
    top_sectors = [
        {"name": str(x.get("name") or ""), "pct": x.get("pct")}
        for x in (rev.get("industry_top") or [])[:4]
        if x.get("name")
    ]
    bottom_sectors = [
        {"name": str(x.get("name") or ""), "pct": x.get("pct")}
        for x in (rev.get("industry_bottom") or [])[:4]
        if x.get("name")
    ]
    ipo_nodes = [
        {
            "time_window": str(it.get("time_window") or "今日"),
            "tag": str(it.get("tag") or "打新"),
            "title": f"{it.get('name') or ''}({it.get('code') or ''})" if it.get("code") else str(it.get("name") or ""),
            "detail": str(it.get("detail") or ""),
        }
        for it in (ipo.get("items") or [])[:6]
        if it.get("name")
    ]

    return {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "trade_date": str(rev.get("date") or td),
        "phase": "review",
        "phase_label": "最新收盘硬数据",
        "turnover_yi": rev.get("total_turnover_yi"),
        "turnover_diff_yi": rev.get("turnover_diff_yi"),
        "indices": indices,
        "breadth": breadth,
        "top_sectors": top_sectors,
        "bottom_sectors": bottom_sectors,
        "ipo_nodes": ipo_nodes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="导出 AStock Lens 客观硬数据到高净值静态站点")
    parser.add_argument("--push", action="store_true", help="自动 git commit 并 push 触发 Cloudflare Pages 更新")
    parser.add_argument("--branch", default="feat/dakang-freeform-card", help="推送目标远程分支")
    args = parser.parse_args()

    out_path = ROOT / "site" / "data" / "latest.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_site_payload()
    if not payload["indices"] and out_path.exists():
        print("未拉到有效指数数据，保留现有 site/data/latest.json 不覆盖。")
        return 1

    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已更新 {out_path}（交易日：{payload['trade_date']}，指数 {len(payload['indices'])} 项，打新节点 {len(payload['ipo_nodes'])} 项）")

    if args.push:
        subprocess.run(["git", "add", "site/data/latest.json"], cwd=ROOT, check=True)
        diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
        if diff.returncode == 0:
            print("site/data/latest.json 无变化，无需推送。")
            return 0
        msg = f"data(site): 更新 {payload['trade_date']} 盘面硬数据与资金节点"
        subprocess.run(["git", "commit", "-m", msg], cwd=ROOT, check=True)
        subprocess.run(["git", "push", "origin", f"HEAD:refs/heads/{args.branch}"], cwd=ROOT, check=True)
        print(f"已推送到 origin/{args.branch}，Cloudflare Pages 将自动更新。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
