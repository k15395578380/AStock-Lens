"""只合并进行中的相同请求，不缓存已经完成的结果。"""
from concurrent.futures import Future
from threading import Lock
from typing import Callable

import pandas as pd


class _Read:
    def __init__(self) -> None:
        self.future = Future()
        self.copy_lock = Lock()
        self.shared = False

    def result(self) -> pd.DataFrame:
        frame = self.future.result()
        if frame is None or not self.shared:
            return frame
        # pandas 的并发 copy 需要互斥。三个接入点都只返回标量列。
        with self.copy_lock:
            return frame.copy(deep=True)


class FrameReads:
    def __init__(self) -> None:
        self._lock = Lock()
        self._pending: dict[tuple, _Read] = {}

    def read(self, key: tuple, fetch: Callable[[], pd.DataFrame]) -> pd.DataFrame:
        with self._lock:
            request = self._pending.get(key)
            leader = request is None
            if leader:
                request = self._pending[key] = _Read()
            else:
                request.shared = True
        if leader:
            try:
                frame = fetch()
            except BaseException as exc:
                with self._lock:
                    del self._pending[key]
                request.future.set_exception(exc)
                raise
            with self._lock:
                del self._pending[key]
            request.future.set_result(frame)
        return request.result()
