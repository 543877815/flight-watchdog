"""航班查询工具 — 为"下单"场景优化。

提供面向用户的查询接口：按航线、价格、行李额等条件筛选，
输出格式化文本，方便直接用于下单决策。
"""

import sys
from pathlib import Path

# 确保项目根目录在 path 中
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from data.storage import query_latest, query_flights_for_booking, get_cheapest_with_baggage
from backend.analyzers.scorer import effective_price, format_flight_for_order, top_picks


def query_flights(
    route_key: str,
    min_baggage: bool = True,
    max_price: float | None = None,
    max_stops: int = 1,
    sort_by: str = "effective_price",
    limit: int = 10,
) -> list[dict]:
    """查询航班（为下单场景优化）。

    Args:
        route_key: 航线代码，如 "SHA-BJS"
        min_baggage: True 时优先有行李额的航班
        max_price: 最高价格过滤（None=不过滤）
        max_stops: 最大经停次数
        sort_by: 排序字段
        limit: 返回条数上限
    """
    flights = query_flights_for_booking(
        route_key,
        min_baggage=min_baggage,
        max_stops=max_stops,
        sort_by="total_price",
    )

    if max_price is not None:
        flights = [f for f in flights if f["total_price"] <= max_price]

    # 按行李额真实价格排序
    if sort_by == "effective_price":
        flights.sort(key=lambda f: effective_price(f))

    return flights[:limit]


def query_cheapest_with_baggage(route_key: str) -> dict | None:
    """查某航线有免费行李额的最低价航班。"""
    return get_cheapest_with_baggage(route_key)


def format_query_result(flights: list[dict], show_booking: bool = True) -> str:
    """格式化查询结果为可读文本。

    Args:
        flights: 航班列表
        show_booking: 是否显示预订链接（终端中不可点击，但仍列出来）
    """
    if not flights:
        return "暂无符合条件的航班。"

    lines = []
    for i, f in enumerate(flights):
        lines.append(f"\n{'─'*50}")
        lines.append(f"  {i+1}. {f.get('airline', '')} {f.get('flight_no', '')}")
        lines.append(f"     🛫 {f.get('depart_time', '')} → 🛬 {f.get('arrive_time', '')}")

        price = f.get("total_price", 0)
        eff = effective_price(f)
        if eff != price:
            lines.append(f"     💰 票价 ¥{price:,.0f} / 含行李实价 ¥{eff:,.0f}")
        else:
            lines.append(f"     💰 ¥{price:,.0f}（含行李）")

        bg = f.get("free_baggage", False)
        bg_detail = f.get("baggage_detail", "") or f.get("baggage_weight", "")
        lines.append(f"     🛄 {'✅ ' + bg_detail if bg else '❌ 无免费行李额'}")

        cabin = f.get("cabin_class", "经济舱")
        stops = f.get("stops", 0)
        lines.append(f"     🪑 {cabin} | {'直飞' if stops == 0 else f'经停{stops}次'}")

        platform = f.get("platform", "")
        booking_url = f.get("booking_url", "")
        if show_booking and booking_url:
            lines.append(f"     🔗 {platform} → {booking_url}")
        elif show_booking:
            lines.append(f"     🔗 {platform} (无直链)")

    return "\n".join(lines)


# 交互式快捷查询
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="航班查询工具")
    parser.add_argument("route_key", help="航线代码，如 SHA-BJS")
    parser.add_argument("--no-baggage", action="store_true", help="不要求行李额")
    parser.add_argument("--max-price", type=float, help="最高价格")
    parser.add_argument("--limit", type=int, default=10, help="返回条数")
    args = parser.parse_args()

    flights = query_flights(
        args.route_key,
        min_baggage=not args.no_baggage,
        max_price=args.max_price,
        limit=args.limit,
    )
    print(format_query_result(flights))
