"""同程 (ly.com) 机票采集器 — 骨架，待开发。"""

from datetime import datetime

from .base import BaseCollector
from data.models import RouteConfig


class TongchengCollector(BaseCollector):
    platform = "tongcheng"

    def build_search_url(self, route: RouteConfig) -> str:
        travel_date = route.travel_date or datetime.now().strftime("%Y-%m-%d")
        # TODO: 确认 ly.com 机票搜索 URL 模式
        return (
            f"https://www.ly.com/flights/search?"
            f"fromCity={route.depart_code}"
            f"&toCity={route.arrive_code}"
            f"&fromDate={travel_date}"
        )

    def extract_flights_js(self) -> str:
        return r"""
(function() {
  // TODO: 实现同程机票提取逻辑
  // 同程 Nuxt.js 架构，数据可能在 window.__NUXT__ 中
  return JSON.stringify([]);
})();
"""
