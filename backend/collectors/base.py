"""采集器抽象基类。

子类只需实现:
- build_search_url(route) → str
- extract_flights_js() → str
"""

import os
import sys
from abc import ABC, abstractmethod
from pathlib import Path

from data.models import RouteConfig

# 将 browser-harness 加入 Python path
BH_PATH = os.environ.get(
    "BROWSER_HARNESS_PATH",
    r"D:\jupyter_notebook\browser-harness\src",
)
if BH_PATH not in sys.path:
    sys.path.insert(0, BH_PATH)


class BaseCollector(ABC):
    """browser-harness 采集器基类 — 插件式自动注册。

    每个子类必须设置类属性 `platform`（如 "fliggy", "qunar"），
    __init__.py 会自动扫描注册。
    """

    platform: str = "base"

    def __init__(self, config: dict | None = None):
        self.config = config or {}
        browser_cfg = self.config.get("browser", {})
        self.wait_timeout = browser_cfg.get("wait_timeout", 30)
        self.page_load_wait = browser_cfg.get("page_load_wait", 8)

    @abstractmethod
    def build_search_url(self, route: RouteConfig) -> str:
        """构建航班搜索 URL。"""
        ...

    @abstractmethod
    def extract_flights_js(self) -> str:
        """返回在浏览器中执行的 JS 代码字符串。

        代码应返回 JSON 数组，每个元素包含 FlightResult 字段
        （不含 platform/depart_city/arrive_city/route_key/fetched_at）。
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
