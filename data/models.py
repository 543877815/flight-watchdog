"""统一数据模型 — FlightResult, RouteConfig, AppConfig 等。

所有 dataclass 集中在此，作为 data/ 层的基础，不依赖项目中其他模块。
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional


@dataclass
class RouteConfig:
    """航线配置。

    用于 config.yaml 和内部流转。depart/arrive 接受城市名或 IATA 码，
    加载时由 ConfigManager 解析为 depart_code/arrive_code。
    """
    depart: str                          # 城市名（"香港"）或 IATA 码（"HKG"）
    arrive: str                          # 城市名（"墨尔本"）或 IATA 码（"MEL"）
    depart_code: str = ""                # 解析后的 IATA 码（自动填充）
    arrive_code: str = ""                # 解析后的 IATA 码（自动填充）
    type: str = ""                       # "domestic" | "international"（自动推断）
    travel_date: Optional[str] = None    # 出发日期 YYYY-MM-DD
    return_date: Optional[str] = None    # 返程日期（往返时使用，可选）

    @property
    def route_key(self) -> str:
        return f"{self.depart_code}-{self.arrive_code}"

    @property
    def is_round_trip(self) -> bool:
        return bool(self.return_date)


@dataclass
class FlightResult:
    """标准化航班结果 — 包含下单所需全部信息。"""
    platform: str                        # "fliggy" | "qunar" | "ctrip" | "tongcheng"
    airline: str                         # 航空公司
    flight_no: str                       # 航班号
    depart_city: str                     # 出发城市代码
    arrive_city: str                     # 到达城市代码
    depart_time: str                     # "08:30" 或 "2026-06-15 08:30"
    arrive_time: str                     # 到达时间
    price: float                         # 票价（元）
    tax: Optional[float] = None          # 机建燃油
    total_price: float = 0.0             # 含税总价
    stops: int = 0                       # 经停次数
    stop_cities: list[str] = field(default_factory=list)
    free_baggage: bool = False           # 是否有免费托运行李额
    baggage_weight: str = ""             # "20kg" / "23kg×2"
    baggage_detail: str = ""             # 行李额原始文本
    cabin_class: str = "经济舱"
    booking_url: str = ""                # 下单链接
    fetched_at: str = field(default_factory=lambda: datetime.now().isoformat())

    @property
    def route_key(self) -> str:
        return f"{self.depart_city}-{self.arrive_city}"

    def to_dict(self) -> dict:
        return asdict(self)

    def effective_price(self, baggage_cost_estimate: float = 300) -> float:
        """计算含行李真实总价。无行李额的航班真实成本 = 票价 + 行李购买费用。"""
        if self.free_baggage:
            return self.total_price
        return self.total_price + baggage_cost_estimate


@dataclass
class NotificationConfig:
    """推送配置。"""
    serverchan_key: str = ""
    pushplus_token: str = ""
    only_show_best: int = 10
    fallback: bool = True


@dataclass
class PriceAlert:
    """降价提醒配置。"""
    route_key: str                       # "SHA-BJS"
    target_price: float                  # 目标价
    drop_threshold_pct: float = 10.0     # 降幅阈值 (%)


@dataclass
class BrowserConfig:
    """浏览器配置。"""
    bu_name: str = "default"
    wait_timeout: int = 30
    page_load_wait: int = 8


@dataclass
class BaggageConfig:
    """行李额评估配置。"""
    checked_baggage_cost_estimate: float = 300


@dataclass
class PreferencesConfig:
    """航班偏好配置。"""
    avoid_red_eye: bool = True
    max_stops: int = 1
    max_duration_hours: int = 24


@dataclass
class AppConfig:
    """应用总配置。"""
    routes: list[RouteConfig] = field(default_factory=list)
    platforms: list[str] = field(default_factory=list)
    notification: NotificationConfig = field(default_factory=NotificationConfig)
    price_alerts: list[PriceAlert] = field(default_factory=list)
    browser: BrowserConfig = field(default_factory=BrowserConfig)
    baggage: BaggageConfig = field(default_factory=BaggageConfig)
    preferences: PreferencesConfig = field(default_factory=PreferencesConfig)
    date_range: dict = field(default_factory=dict)
