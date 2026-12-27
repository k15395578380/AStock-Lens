"""Bounded SQLite readers shared across short-lived worker threads."""
from contextlib import contextmanager
from queue import Empty, LifoQueue
from threading import BoundedSemaphore


class ReadPool:
    def __init__(self, connect, maxsize=8):
        self.maxsize = maxsize
        self._connect = connect
        self._slots = BoundedSemaphore(maxsize)
        self._idle = LifoQueue(maxsize)

    def qsize(self):
        return self._idle.qsize()

    @contextmanager
    def connection(self):
        with self._slots:
            try:
                con = self._idle.get_nowait()
            except Empty:
                con = self._connect()
            try:
                yield con
            finally:
                self._idle.put_nowait(con)

    def close(self):
        while True:
            try:
                self._idle.get_nowait().close()
            except Empty:
                return
