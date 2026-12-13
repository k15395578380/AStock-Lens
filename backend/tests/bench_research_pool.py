"""离线对照 F10 任务编排。固定 25ms 传输，--throttle 使用项目 _call 的真实域名限速。"""
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from threading import Lock
from time import perf_counter, sleep
from unittest.mock import patch
import argparse

import pandas as pd

from app.datasource.akshare_source import _call
from app.services import stock_deep_fundamentals as deep, stock_research_service as research


class LocalSource:
    def __init__(self, throttle):
        self.throttle = throttle
        self.lock = Lock()
        self.calls = self.active = self.peak = 0
        self.eps = pd.DataFrame({"年度": ["2027", "2028"], "均值": [2., 3.]})

    def __getattr__(self, name):
        domain = {"business_breakdown": "东财", "restricted_releases": "新浪",
                  "top10_free_holders": "其他"}.get(name, "同花顺")

        def transport():
            with self.lock:
                self.active += 1
                self.calls += 1
                self.peak = max(self.active, self.peak)
            sleep(.025)
            with self.lock:
                self.active -= 1
            return {"main_business": {}, "top10_free_holders": ("", pd.DataFrame()),
                    "consensus_eps_forecast": self.eps}.get(name, pd.DataFrame())

        def fetch(code):
            return _call(domain, transport) if self.throttle else transport()

        return fetch


def run(shared, throttle):
    source = LocalSource(throttle)
    start = perf_counter()
    with (
        patch.object(deep, "source", source),
        ThreadPoolExecutor(research._source_workers(8)) as leaves,
        ThreadPoolExecutor(8) as outer,
    ):
        def stock(i):
            eps = source.consensus_eps_forecast(str(i))
            result = deep._fetch_raw_deep_bundle(
                str(i), False, source_pool=leaves if shared else None,
                fresh_eps=eps if shared else None,
            )
            result.pop("fetched_at")
            return result
        results = list(outer.map(stock, range(8)))
    return source.calls, source.peak, (perf_counter() - start) * 1000, results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--throttle", action="store_true")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    times = [[], []]
    for _ in range(args.runs):
        old, new = (run(shared, args.throttle) for shared in (False, True))
        assert old[3] == new[3]
        assert (old[0], new[0]) == (72, 64)
        for idx, row in enumerate((old, new)):
            times[idx].append(row[2])
            print(("per-stock", "shared")[idx], "calls", row[0], "peak", row[1], "ms", round(row[2], 1))
    print("median ms", [round(median(group), 1) for group in times])
