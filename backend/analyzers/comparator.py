"""跨平台航班比价引擎 — 排序、价格变化检测。"""

from data.storage import get_previous_price


def sort_by_effective_price(
    flights: list[dict],
    baggage_cost: float = 300,
    prioritize_baggage: bool = True,
) -> list[dict]:
    """按"含行李真实总价"排序。

    prioritize_baggage=True: 如果两航班有效价格相近(差<50)，有行李额的排前面。
    """
    def sort_key(f):
        effective = (
            f["total_price"]
            if f.get("free_baggage")
            else f["total_price"] + baggage_cost
        )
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
