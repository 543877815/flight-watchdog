"""采集器插件自动发现机制。

导入本包时自动扫描所有 .py 模块，找到 BaseCollector 的子类，
注册到 COLLECTOR_REGISTRY。

用法:
    from backend.collectors import COLLECTOR_REGISTRY
    collector_cls = COLLECTOR_REGISTRY["fliggy"]
"""

import importlib
import inspect
import pkgutil
from pathlib import Path

from .base import BaseCollector

COLLECTOR_REGISTRY: dict[str, type[BaseCollector]] = {}


def _discover():
    """自动扫描本包下所有模块，注册 BaseCollector 子类。"""
    if COLLECTOR_REGISTRY:
        return  # 已发现，避免重复

    package_dir = Path(__file__).parent
    for _, name, _ in pkgutil.iter_modules([str(package_dir)]):
        if name in ("base",):
            continue
        try:
            module = importlib.import_module(f"backend.collectors.{name}")
            for _, cls in inspect.getmembers(module, inspect.isclass):
                if (
                    issubclass(cls, BaseCollector)
                    and cls is not BaseCollector
                    and getattr(cls, "platform", "base") != "base"
                ):
                    COLLECTOR_REGISTRY[cls.platform] = cls
        except Exception as e:
            print(f"[collectors] 跳过模块 '{name}': {e}")


_discover()


def get_collector(platform: str, config: dict | None = None) -> BaseCollector | None:
    """根据平台名获取采集器实例。"""
    cls = COLLECTOR_REGISTRY.get(platform)
    if cls is None:
        print(f"[collectors] 未找到平台 '{platform}' 的采集器，可用: {list(COLLECTOR_REGISTRY.keys())}")
        return None
    return cls(config)
