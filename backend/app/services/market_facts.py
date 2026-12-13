"""行情事实共享。按接口、参数和采集时段隔离，各消费者独立限制数据年龄。"""
from __future__ import annotations

import hashlib
import threading
import time
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from ..datasource.akshare_source import source
from ..datasource.inflight import FrameReads
from . import cache

_reads = FrameReads()
_copy_lock = threading.Lock()


def session_key() -> str:
    # 这里只切断跨时段复用，不推断交易日。带日期的接口另用调用方提供的交易日。
    now = datetime.now()
    boundary = bisect_right((915, 925, 930, 1131, 1300, 1501, 1505), now.hour * 100 + now.minute)
    return f"{now:%Y%m%d}:{boundary}"


@dataclass(frozen=True)
class Fact:
    method: str
    args: tuple = ()
    session: str = field(default_factory=lambda: session_key())

    @property
    def key(self) -> str:
        return f"market:v1:{self.session}:{self.method}:{':'.join(self.args)}"

    def live(self) -> pd.DataFrame:
        """实时消费者只合并在途请求，不读旧值。"""
        return _reads.read((source, self.key), lambda: getattr(source, self.method)(*self.args))

    def read(self, ttl: float, force: bool = False, *, stale_on_error: bool = True) -> pd.DataFrame:
        def load():
            frame = self.live()
            if frame is not None:
                frame.attrs["collected_at"] = time.time()
            return frame

        def valid(frame):
            if not isinstance(frame, pd.DataFrame) or frame.attrs.get("fallback"):
                return False
            if not self.args and frame.empty:
                return False
            age = time.time() - frame.attrs.get("collected_at", 0)
            return 0 <= age < ttl

        frame = cache.cached(self.key, ttl=1800, fn=load, force_refresh=force,
                             stale_on_error=stale_on_error, valid=valid)
        if frame is None:
            return None
        # 不让下游对列、排序或索引的原地修改污染共享快照。
        with _copy_lock:
            result = frame.copy(deep=True)
        if not 0 <= time.time() - result.attrs.get("collected_at", 0) < ttl:
            result.attrs["stale"] = True
        return result


def snapshot_facts(date: str) -> dict[str, Fact]:
    session = session_key()
    return {
        "idx": Fact("index_spot", session=session),
        "ind": Fact("industry_boards", session=session),
        "con": Fact("concept_boards", session=session),
        "zt": Fact("limit_up_pool", (date,), session),
        "dt": Fact("limit_down_pool", (date,), session),
        "zb": Fact("broken_pool", (date,), session),
        "pzt": Fact("prev_limit_up_pool", (date,), session),
    }


def basket(codes: list[str], ttl: float, force: bool = False) -> pd.DataFrame:
    normalized = tuple(dict.fromkeys(str(c).zfill(6) for c in codes if c))
    digest = hashlib.blake2b(",".join(normalized).encode(), digest_size=16).hexdigest()
    key = f"market:v1:{session_key()}:tx_spot:{digest}"
    frame = cache.cached(key, ttl=ttl, fn=lambda: source.spot_quotes(list(normalized)), force_refresh=force)
    with _copy_lock:
        return frame.copy(deep=True) if frame is not None else None
