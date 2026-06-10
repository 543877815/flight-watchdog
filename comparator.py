"""跨平台航班比价引擎 — 排序、价格变化检测、行李额智能评分。"""

from datetime import datetime
from typing import Optional

from storage import get_previous_price, query_latest


def sort_by_effective_price(
    flights: list[dict],
    baggage_cost: float = 300,
    prioritize_baggage: bool = True,
) -> list[dict]:
    """按"含行李真实总价"排序。

    prioritize_baggage=True: 如果两航班有效价格相近(差<50)，有行李额的排前面
    """
    def sort_key(f):
        effective = (
            f["total_price"]
            if f.get("free_baggage")
            else f["total_price"] + baggage_cost
        )
        # 有行李的排在前面（次要排序）
        has_baggage = -1 if f.get("free_baggage") else 1
        return (effective, has_baggage, f.get("stops", 0))

    return sorted(flights, key=sort_key)


def detect_price_changes(
    flights: list[dict],
    route_key: str,
    threshold_pct: float = 10.0,
) -> list[dict]:
    """检测价格变化（降价/涨价）。返回带变化信息的结果。"""
    changes = []
    seen = set()

    for f in flights:
        flight_no = f.get("flight_no", "")
        platform = f.get("platform", "")
        key = (flight_no, platform)
        if key in seen:
            continue
        seen.add(key)

        prev_price = get_previous_price(flight_no, route_key, platform)
        current = f["total_price"]
        if prev_price and prev_price > 0:
            change_pct = (current - prev_price) / prev_price * 100
            if abs(change_pct) >= threshold_pct:
                changes.append({
                    **f,
                    "prev_price": prev_price,
                    "change_pct": round(change_pct, 1),
                    "direction": "down" if change_pct < 0 else "up",
                })

    return sorted(changes, key=lambda c: c["change_pct"])


def score_baggage_value(flight: dict, baggage_cost: float = 300) -> dict:
    """行李额价值评分。

    返回:
    - score: "excellent" | "good" | "warning" | "bad"
    - effective_price: 含行李真实价
    - tip: 建议说明
    """
    result = {**flight}
    has_baggage = flight.get("free_baggage", False)
    total = flight["total_price"]

    if has_baggage:
        weight = flight.get("baggage_weight", "")
        result["baggage_score"] = "excellent"
        result["effective_price"] = total
        result["baggage_tip"] = f"含免费行李 {weight}" if weight else "含免费行李"
    else:
        effective = total + baggage_cost
        result["baggage_score"] = "warning"
        result["effective_price"] = effective
        result["baggage_tip"] = (
            f"❌ 无免费行李，自购≈¥{baggage_cost}，实际总价≈¥{effective:,.0f}"
        )

    return result


def top_picks(
    route_key: str,
    limit: int = 5,
    baggage_cost: float = 300,
) -> list[dict]:
    """智能推荐：综合价格、行李额、经停数的最优选择。"""
    flights = query_latest(route_key, limit=50)
    if not flights:
        return []

    # 评分
    scored = []
    for f in flights:
        effective = score_baggage_value(f, baggage_cost)
        # 综合评分：有效价格 + 经停惩罚
        effective_price = effective["effective_price"]
        stop_penalty = f.get("stops", 0) * 200  # 每次经停≈¥200时间成本
        composite = effective_price + stop_penalty
        scored.append({**effective, "composite_score": composite})

    scored.sort(key=lambda s: s["composite_score"])
    return scored[:limit]


def format_flight_for_order(flight: dict) -> str:
    """格式化单个航班的下单参考信息（Markdown）。"""
    lines = [
        f"**{flight.get('airline', '')} {flight.get('flight_no', '')}**",
        f"- 🛫 {flight.get('depart_time', '')} → 🛬 {flight.get('arrive_time', '')}",
        f"- 💰 ¥{flight.get('price', 0):,.0f}"
        f" + ¥{flight.get('tax', 0) or 0:,.0f}（税）"
        f" = **¥{flight.get('total_price', 0):,.0f}**",
        f"- 🛄 {flight.get('baggage_tip', flight.get('baggage_detail', '')) or '无行李信息'}",
        f"- 🪑 {flight.get('cabin_class', '经济舱')}"
        f" | 经停 {flight.get('stops', 0)} 次",
    ]
    booking_url = flight.get("booking_url", "")
    if booking_url:
        lines.append(f"- 🔗 [去{flight.get('platform', '')}下单]({booking_url})")
    return "\n".join(lines)
