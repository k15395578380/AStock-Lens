"""数据源抽象。上层服务只依赖这些方法，以后可无缝扩展 Tushare 或银河星耀数智网关。"""
from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class DataSource(ABC):
    name = "base"

    # ---- 基础与日历 ----
    @abstractmethod
    def trade_dates(self) -> list[str]: ...

    @abstractmethod
    def stock_list(self) -> pd.DataFrame: ...

    # ---- 行情 ----
    @abstractmethod
    def spot_all(self) -> pd.DataFrame: ...

    @abstractmethod
    def spot_quotes(self, codes: list[str]) -> pd.DataFrame: ...

    @abstractmethod
    def index_spot(self) -> pd.DataFrame: ...

    @abstractmethod
    def daily_bars(self, code: str, start: str, end: str, adjust: str = "qfq") -> pd.DataFrame: ...

    @abstractmethod
    def minute_bars(self, code: str, period: str = "5") -> pd.DataFrame: ...

    # ---- 板块与短线情绪 ----
    @abstractmethod
    def industry_boards(self) -> pd.DataFrame: ...

    @abstractmethod
    def concept_boards(self) -> pd.DataFrame: ...

    @abstractmethod
    def limit_up_pool(self, date: str) -> pd.DataFrame: ...

    @abstractmethod
    def limit_down_pool(self, date: str) -> pd.DataFrame: ...

    @abstractmethod
    def broken_pool(self, date: str) -> pd.DataFrame: ...

    @abstractmethod
    def prev_limit_up_pool(self, date: str) -> pd.DataFrame: ...
