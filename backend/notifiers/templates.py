"""推送消息模板 + Markdown 渲染。

分离数据与展示：analyzers 负责计算，templates 负责排版。
"""

import re
from datetime import datetime

from data.storage import query_latest, get_previous_price, get_stats
from backend.analyzers.scorer import effective_price


def build_daily_report(routes: list, config: dict) -> tuple[str, str]:
    """生成每日推送报告的标题和正文。

    routes: 可以是 dict 列表或 RouteConfig 对象列表
    返回 (title, content)。
    """
    now = datetime.now()
    hour = now.hour
    if hour < 11:
        period = "早上"
    elif hour < 17:
        period = "中午"
    else:
        period = "晚上"

    title = f"✈️ 机票价格日报 | {now.strftime('%m/%d')} {period}"

    notif_config = config.get("notification", {})
    baggage_cost = config.get("baggage", {}).get("checked_baggage_cost_estimate", 300)
    alert_config = config.get("price_alert", {})
    drop_threshold = alert_config.get("drop_threshold_pct", 10)
    target_prices = alert_config.get("target_prices", {})

    sections = [f"## {title}\n"]

    for route in routes:
        route_key = _get_attr(route, "route_key", "")
        depart = _get_attr(route, "depart") or ""
        arrive = _get_attr(route, "arrive") or ""
        travel_date = _get_attr(route, "travel_date") or _get_attr(route, "travel_date", "待定")

        sections.append(f"### {depart} → {arrive} ({travel_date})\n")

        flights = query_latest(route_key, limit=30)
        if not flights:
            sections.append("> ⚠️ 暂无数据\n")
            continue

        sections.append(build_flight_table(flights, baggage_cost))
        sections.append(build_booking_links(flights))
        sections.append("")

        # 降价检测
        alerts = _build_alerts(flights, route_key, drop_threshold, target_prices)
        if alerts:
            for a in alerts:
                sections.append(a)
            sections.append("")

        # 统计摘要
        stats = get_stats(route_key, days=7)
        if stats.get("count", 0) > 0:
            sections.append(
                f"> 📊 近7天最低 ¥{stats['min_price']:,.0f} | "
                f"平均 ¥{stats['avg_price']:,.0f} | "
                f"含行李 {stats.get('with_baggage', 0)} 班 | "
                f"无行李 {stats.get('without_baggage', 0)} 班\n"
            )

    sections.append(
        f"---\n"
        f"⏰ 更新时间：{now.strftime('%Y-%m-%d %H:%M')} | "
        f"[Server酱](https://sct.ftqq.com) · [PushPlus](https://www.pushplus.plus)"
    )

    content = "\n".join(sections)
    return title, content


def build_flight_table(flights: list[dict], baggage_cost: float = 300) -> str:
    """构建航班比价 Markdown 表格 — 按 effective_price 排序。"""
    if not flights:
        return "> 暂无数据\n"

    # 按 effective_price (含行李真实价) 排序
    sorted_flights = sorted(flights, key=lambda f: effective_price(f, baggage_cost))

    lines = [
        "| 排名 | 平台 | 航司 | 航班 | 时间 | 经停 | 票价 | 含行李实价 | 行李额 |",
        "|------|------|------|------|------|------|------|------------|--------|",
    ]

    medals = ["🥇", "🥈", "🥉"]
    for i, f in enumerate(sorted_flights[:15]):
        rank = medals[i] if i < 3 else str(i + 1)
        platform = f.get("platform", "")
        airline = f.get("airline", "")
        flight_no = f.get("flight_no", "")
        time_str = f"{f.get('depart_time', '')} - {f.get('arrive_time', '')}"
        time_match = re.findall(r"(\d{2}:\d{2})", time_str)
        if len(time_match) >= 2:
            time_str = f"{time_match[0]}-{time_match[-1]}"
        stops = "直飞" if f.get("stops", 0) == 0 else f"经停{f.get('stops', '')}"

        price = f.get("total_price", f.get("price", 0))
        eff_price = effective_price(f, baggage_cost)

        # 如果含行李实价 ≠ 票价，用 ⚠️ 标注
        if eff_price != price:
            price_str = f"¥{price:,.0f}"
            eff_str = f"⚠️ **¥{eff_price:,.0f}**"
        else:
            price_str = f"¥{price:,.0f}"
            eff_str = f"¥{eff_price:,.0f}"

        free_bg = f.get("free_baggage", False)
        bg_weight = f.get("baggage_weight", "")
        if free_bg:
            baggage = f"✅ {bg_weight}" if bg_weight else "✅ 免费"
        else:
            baggage = f"❌ +¥{baggage_cost:,.0f}"

        lines.append(
            f"| {rank} | {platform} | {airline} | {flight_no} "
            f"| {time_str} | {stops} | {price_str} | {eff_str} | {baggage} |"
        )

    return "\n".join(lines)


def build_booking_links(flights: list[dict], limit: int = 5) -> str:
    """生成 Top 航班预订链接列表。"""
    sorted_flights = sorted(flights, key=lambda f: f.get("total_price", 99999))
    lines = ["\n**🔗 快速下单链接：**\n"]
    for i, f in enumerate(sorted_flights[:limit]):
        platform = f.get("platform", "")
        airline = f.get("airline", "")
        flight_no = f.get("flight_no", "")
        price = f.get("total_price", 0)
        booking_url = f.get("booking_url", "")
        free_bg = f.get("free_baggage", False)
        baggage = "✅ 含行李" if free_bg else "❌ 需另买行李"

        if booking_url:
            lines.append(
                f"{i+1}. [{platform}] {airline}{flight_no} "
                f"¥{price:,.0f} {baggage} → [🏷️ 预订]({booking_url})"
            )
        else:
            lines.append(
                f"{i+1}. [{platform}] {airline}{flight_no} "
                f"¥{price:,.0f} {baggage} (无直链)"
            )
    return "\n".join(lines)


def _build_alerts(
    flights: list[dict],
    route_key: str,
    drop_threshold: float,
    target_prices: dict,
) -> list[str]:
    """生成降价提醒 + 目标价达成的 Push 文案。"""
    alerts = []
    seen = set()
    for f in flights:
        key = (f["flight_no"], f.get("platform", ""))
        if key in seen:
            continue
        seen.add(key)
        prev_price = get_previous_price(
            f["flight_no"], route_key, f.get("platform", "")
        )
        if prev_price and prev_price > 0:
            drop_pct = (prev_price - f["total_price"]) / prev_price * 100
            if drop_pct >= drop_threshold:
                alerts.append(
                    f"  📉 **{f.get('airline', '')}{f['flight_no']}** "
                    f"较上次 ↓{drop_pct:.0f}% "
                    f"(¥{prev_price:,.0f} → ¥{f['total_price']:,.0f})"
                )

    target = target_prices.get(route_key)
    if target:
        below_target = [f for f in flights if f["total_price"] <= target]
        if below_target:
            cheapest = below_target[0]
            alerts.append(
                f"  🎯 **目标价达成！** {cheapest.get('airline', '')}"
                f"{cheapest['flight_no']} ¥{cheapest['total_price']:,.0f} "
                f"≤ 目标 ¥{target}"
            )

    return alerts


def _get_attr(obj, attr: str, default: str = ""):
    """兼容 dict 和 dataclass 对象的属性获取。"""
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)
