"""行李额智能评分 + 综合推荐引擎。"""

from data.storage import query_latest


def score_baggage_value(flight: dict, baggage_cost: float = 300) -> dict:
    """行李额价值评分。

    返回增强的 flight dict，附加字段:
    - baggage_score: "excellent" | "good" | "warning" | "bad"
    - effective_price: 含行李真实价
    - baggage_tip: 建议说明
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


def effective_price(flight: dict, baggage_cost: float = 300) -> float:
    """计算含行李真实总价。"""
    if flight.get("free_baggage", False):
        return flight["total_price"]
    return flight["total_price"] + baggage_cost


def score_flight(flight: dict, baggage_cost: float = 300) -> dict:
    """综合评分：价格(60%) + 行李(25%) + 经停(15%)。

    返回增强的 flight dict，附加 composite_score 字段。
    """
    result = score_baggage_value(flight, baggage_cost)
    eff_price = result["effective_price"]
    stops = flight.get("stops", 0)

    # 经停惩罚：每次经停 ≈ ¥200 时间成本
    stop_penalty = stops * 200
    composite = eff_price + stop_penalty

    # 红眼航班惩罚
    depart = flight.get("depart_time", "")
    hour = 0
    time_match = __import__("re").match(r"(\d{2}):", depart)
    if time_match:
        hour = int(time_match.group(1))
    if 0 <= hour < 6:
        composite += 500  # 红眼惩罚

    result["composite_score"] = composite
    return result


def top_picks(
    route_key: str,
    limit: int = 5,
    baggage_cost: float = 300,
) -> list[dict]:
    """智能推荐：综合价格、行李额、经停数、时刻的最优选择。"""
    flights = query_latest(route_key, limit=50)
    if not flights:
        return []

    scored = [score_flight(f, baggage_cost) for f in flights]
    scored.sort(key=lambda s: s["composite_score"])
    return scored[:limit]


def format_flight_for_order(flight: dict) -> str:
    """格式化单个航班的下单参考信息（Markdown / 纯文本）。"""
    platform = flight.get("platform", "")
    bag_tip = flight.get("baggage_tip", flight.get("baggage_detail", "")) or "无行李信息"

    lines = [
        f"**{flight.get('airline', '')} {flight.get('flight_no', '')}**",
        f"- 🛫 {flight.get('depart_time', '')} → 🛬 {flight.get('arrive_time', '')}",
        f"- 💰 ¥{flight.get('price', 0):,.0f}"
        f" + ¥{flight.get('tax', 0) or 0:,.0f}（税）"
        f" = **¥{flight.get('total_price', 0):,.0f}**",
        f"- 🛄 {bag_tip}",
        f"- 🪑 {flight.get('cabin_class', '经济舱')}"
        f" | 经停 {flight.get('stops', 0)} 次",
    ]
    booking_url = flight.get("booking_url", "")
    if booking_url:
        lines.append(f"- 🔗 [去{platform}下单]({booking_url})")
    return "\n".join(lines)
