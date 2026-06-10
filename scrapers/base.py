"""Scraper 抽象基类与数据模型。"""

import os
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional


# 将 browser-harness 加入 Python path
BH_PATH = os.environ.get(
    "BROWSER_HARNESS_PATH",
    r"D:\jupyter_notebook\browser-harness\src",
)
if BH_PATH not in sys.path:
    sys.path.insert(0, BH_PATH)


@dataclass
class RouteConfig:
    """航线配置。"""
    depart: str
    arrive: str
    depart_code: str
    arrive_code: str
    type: str = "domestic"
    travel_date: Optional[str] = None  # YYYY-MM-DD

    @property
    def route_key(self) -> str:
        return f"{self.depart_code}-{self.arrive_code}"


@dataclass
class FlightResult:
    """标准化航班结果 — 包含下单所需全部信息。"""
    platform: str
    airline: str
    flight_no: str
    depart_city: str
    arrive_city: str
    depart_time: str          # "08:30" 或 "2026-06-15 08:30"
    arrive_time: str
    price: float              # 票价（元）
    tax: Optional[float] = None
    total_price: float = 0.0
    stops: int = 0
    stop_cities: list[str] = field(default_factory=list)
    free_baggage: bool = False
    baggage_weight: str = ""
    baggage_detail: str = ""
    cabin_class: str = "经济舱"
    booking_url: str = ""
    fetched_at: str = field(default_factory=lambda: datetime.now().isoformat())

    @property
    def route_key(self) -> str:
        return f"{self.depart_city}-{self.arrive_city}"

    def to_dict(self) -> dict:
        return asdict(self)

    def effective_price(self, baggage_cost_estimate: float = 300) -> float:
        """计算含行李真实总价。"""
        if self.free_baggage:
            return self.total_price
        return self.total_price + baggage_cost_estimate


class BaseScraper(ABC):
    """browser-harness 封装基类。

    子类只需实现：
    - build_search_url(route) → str
    - extract_flights_js() → str (返回 JS 代码字符串，在浏览器中执行)
    """

    platform: str = "base"

    def __init__(self, config: dict):
        self.config = config
        self.browser_config = config.get("browser", {})
        self.wait_timeout = self.browser_config.get("wait_timeout", 30)
        self.page_load_wait = self.browser_config.get("page_load_wait", 8)

    @abstractmethod
    def build_search_url(self, route: RouteConfig) -> str:
        """构建航班搜索 URL，供 main.py 调用。"""
        ...

    @abstractmethod
    def extract_flights_js(self) -> str:
        """返回在浏览器中执行的 JS 代码（字符串）。

        代码应返回 JSON 数组，每个元素包含 FlightResult 字段，
        不需要 platform/depart_city/arrive_city/route_key/fetched_at
        （这些由 main.py 统一补充）。

        示例返回值:
            return JSON.stringify([{
                airline: "东航", flight_no: "MU5101",
                depart_time: "08:30", arrive_time: "10:45",
                price: 580, total_price: 680,
                free_baggage: true, baggage_weight: "20kg",
                ...
            }]);
        """
        ...

    @staticmethod
    def safe_parse_float(text: str, default: float = 0.0) -> float:
        """安全解析价格文本。"""
        if not text:
            return default
        try:
            return float(str(text).replace(",", "").replace("¥", "").replace("￥", "").strip())
        except (ValueError, TypeError):
            return default
