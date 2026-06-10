"""配置管理 — 从 config.yaml 加载，处理 ${ENV_VAR} 替换，返回类型化 AppConfig。"""

import os
import re
from pathlib import Path
from typing import Optional

from .models import (
    AppConfig, RouteConfig, NotificationConfig, PriceAlert,
    BrowserConfig, BaggageConfig, PreferencesConfig,
)
from .cities import resolve_route


# 默认配置路径
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"


class ConfigManager:
    """统一配置入口。

    用法:
        cfg = ConfigManager()
        config = cfg.load()
        print(config.routes[0].depart)
    """

    def __init__(self, config_path: Optional[Path] = None):
        self.config_path = config_path or DEFAULT_CONFIG_PATH
        self._cached: Optional[AppConfig] = None

    def _resolve_env_vars(self, content: str) -> str:
        """替换 ${ENV_VAR} 为环境变量值。"""
        def replacer(m):
            return os.environ.get(m.group(1), "")
        return re.sub(r"\$\{(\w+)\}", replacer, content)

    def load(self) -> AppConfig:
        """加载并解析 config.yaml，返回 AppConfig。"""
        import yaml

        if not self.config_path.exists():
            raise FileNotFoundError(f"配置文件不存在：{self.config_path}")

        with open(self.config_path, encoding="utf-8") as f:
            content = self._resolve_env_vars(f.read())

        raw = yaml.safe_load(content) or {}

        # 解析 routes — 支持城市名自动解析为 IATA 码
        routes = []
        for r in raw.get("routes", []):
            depart = r.get("depart", "")
            arrive = r.get("arrive", "")
            # 如果显式指定了 code 则用，否则从城市名解析
            if r.get("depart_code") and r.get("arrive_code"):
                dep_code = r["depart_code"]
                arr_code = r["arrive_code"]
                route_type = r.get("type", "domestic")
            else:
                try:
                    dep_code, arr_code, route_type = resolve_route(depart, arrive)
                except KeyError as e:
                    print(f"[config] 航线 '{depart}→{arrive}' 解析失败: {e}")
                    continue
            routes.append(RouteConfig(
                depart=depart,
                arrive=arrive,
                depart_code=dep_code,
                arrive_code=arr_code,
                type=route_type,
                travel_date=r.get("travel_date"),
                return_date=r.get("return_date"),
            ))

        # 解析 notification
        notif_raw = raw.get("notification", {})
        notification = NotificationConfig(
            serverchan_key=notif_raw.get("serverchan_key", ""),
            pushplus_token=notif_raw.get("pushplus_token", ""),
            only_show_best=notif_raw.get("only_show_best", 10),
            fallback=notif_raw.get("fallback", True),
        )

        # 解析 price_alert
        alert_raw = raw.get("price_alert", {})
        price_alerts = []
        if alert_raw.get("enabled", True):
            drop_threshold = alert_raw.get("drop_threshold_pct", 10)
            for route_key, target_price in alert_raw.get("target_prices", {}).items():
                price_alerts.append(PriceAlert(
                    route_key=route_key,
                    target_price=float(target_price),
                    drop_threshold_pct=float(drop_threshold),
                ))

        # 解析 browser
        browser_raw = raw.get("browser", {})
        browser = BrowserConfig(
            bu_name=browser_raw.get("bu_name", "default"),
            wait_timeout=browser_raw.get("wait_timeout", 30),
            page_load_wait=browser_raw.get("page_load_wait", 8),
        )

        # 解析 baggage
        baggage_raw = raw.get("baggage", {})
        baggage = BaggageConfig(
            checked_baggage_cost_estimate=baggage_raw.get("checked_baggage_cost_estimate", 300),
        )

        # 解析 preferences
        pref_raw = raw.get("preferences", {})
        preferences = PreferencesConfig(
            avoid_red_eye=pref_raw.get("avoid_red_eye", True),
            max_stops=pref_raw.get("max_stops", 1),
            max_duration_hours=pref_raw.get("max_duration_hours", 24),
        )

        config = AppConfig(
            routes=routes,
            platforms=raw.get("platforms", []),
            notification=notification,
            price_alerts=price_alerts,
            browser=browser,
            baggage=baggage,
            preferences=preferences,
            date_range=raw.get("date_range", {}),
        )

        self._cached = config
        return config

    def reload(self) -> AppConfig:
        """重新加载配置（用于长期运行时热更新）。"""
        self._cached = None
        return self.load()

    @property
    def cached(self) -> Optional[AppConfig]:
        return self._cached


# 便捷函数
def load_config(path: Optional[Path] = None) -> AppConfig:
    """快捷加载配置。"""
    return ConfigManager(path).load()
