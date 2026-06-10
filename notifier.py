"""微信推送模块 — Server酱 + PushPlus 双通道互备。"""

import json
import os
import re
import requests
from datetime import datetime
from typing import Optional

from storage import query_latest, get_previous_price, get_stats


SERVERCHAN_URL = "https://sctapi.ftqq.com/{send_key}.send"
PUSHPLUS_URL = "https://www.pushplus.plus/send"


def _resolve_value(value: str) -> str:
    """解析配置值，支持 ${ENV_VAR} 形式的环境变量引用。"""
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        env_key = value[2:-1]
        return os.environ.get(env_key, "")
    return value


def send_via_serverchan(send_key: str, title: str, content: str) -> bool:
    """通过 Server酱 发送微信推送。"""
    if not send_key:
        return False
    try:
        resp = requests.post(
            SERVERCHAN_URL.format(send_key=send_key),
            data={"title": title, "desp": content},
            timeout=15,
        )
        result = resp.json()
        if result.get("code") == 0:
            return True
        print(f"[Server酱] 发送失败: {result}")
        return False
    except Exception as e:
        print(f"[Server酱] 异常: {e}")
        return False


def send_via_pushplus(token: str, title: str, content: str, template: str = "markdown") -> bool:
    """通过 PushPlus 发送微信推送。"""
    if not token:
        return False
    try:
        resp = requests.post(
            PUSHPLUS_URL,
            json={
                "token": token,
                "title": title,
                "content": content,
                "template": template,
            },
            timeout=15,
        )
        result = resp.json()
        if result.get("code") == 200:
            return True
        print(f"[PushPlus] 发送失败: {result}")
        return False
    except Exception as e:
        print(f"[PushPlus] 异常: {e}")
        return False


def send_notification(
    title: str,
    content: str,
    serverchan_key: str,
    pushplus_token: str,
    fallback: bool = True,
) -> bool:
    """发送微信通知。主通道（Server酱）失败时自动切换备用（PushPlus）。"""
    # 主通道
    if serverchan_key:
        if send_via_serverchan(serverchan_key, title, content):
            print(f"[推送] Server酱 发送成功: {title}")
            return True

    # 备用通道
    if fallback and pushplus_token:
        if send_via_pushplus(pushplus_token, title, content):
            print(f"[推送] PushPlus 发送成功 (fallback): {title}")
            return True

    print(f"[推送] 所有通道均失败")
    return False


def build_booking_links(flights: list[dict]) -> str:
    """生成 Top 航班预订链接列表。"""
    sorted_flights = sorted(flights, key=lambda f: f.get("total_price", 99999))
    lines = ["\n**🔗 快速下单链接：**\n"]
    for i, f in enumerate(sorted_flights[:5]):
        platform = f.get("platform", "")
        airline = f.get("airline", "")
        flight_no = f.get("flight_no", "")
        price = f.get("total_price", 0)
        booking_url = f.get("booking_url", "")
        baggage = "✅" if f.get("free_baggage") else "❌需另买行李"

        if booking_url:
            lines.append(
                f"{i+1}. [{platform}] {airline}{flight_no} "
                f"¥{price:,.0f} {baggage} → [预订]({booking_url})"
            )
        else:
            lines.append(
                f"{i+1}. [{platform}] {airline}{flight_no} "
                f"¥{price:,.0f} {baggage} (无直链)"
            )
    return "\n".join(lines)


def build_flight_table(flights: list[dict], baggage_cost: float = 300) -> str:
    """构建航班比价 Markdown 表格。"""
    if not flights:
        return "> 暂无数据\n"

    # 按 total_price 排序
    sorted_flights = sorted(flights, key=lambda f: f.get("total_price", 99999))

    lines = [
        "| 排名 | 平台 | 航司 | 航班 | 时间 | 经停 | 价格 | 行李额 |",
        "|------|------|------|------|------|------|------|--------|",
    ]

    medals = ["🥇", "🥈", "🥉"]
    for i, f in enumerate(sorted_flights[:10]):
        rank = medals[i] if i < 3 else str(i + 1)
        platform = f.get("platform", "")
        airline = f.get("airline", "")
        flight_no = f.get("flight_no", "")
        time_str = f"{f.get('depart_time', '')} - {f.get('arrive_time', '')}"
        # 简化时间显示
        time_match = re.findall(r"(\d{2}:\d{2})", time_str)
        if len(time_match) >= 2:
            time_str = f"{time_match[0]}-{time_match[-1]}"
        stops = "直飞" if f.get("stops", 0) == 0 else f"经停{f.get('stops', '')}"

        price = f.get("total_price", f.get("price", 0))
        price_str = f"¥{price:,.0f}"

        free_bg = f.get("free_baggage", False)
        bg_weight = f.get("baggage_weight", "")
        if free_bg:
            baggage = f"✅ {bg_weight}" if bg_weight else "✅"
        else:
            effective = price + baggage_cost
            baggage = f"❌ 无 (+¥{baggage_cost}≈¥{effective:,.0f})"

        lines.append(
            f"| {rank} | {platform} | {airline} | {flight_no} "
            f"| {time_str} | {stops} | {price_str} | {baggage} |"
        )

    return "\n".join(lines)


def build_daily_report(routes: list[dict], config: dict) -> tuple[str, str]:
    """生成每日推送报告的标题和正文。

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
        route_key = route["route_key"] if isinstance(route, dict) else route.route_key
        depart = route.get("depart", "") if isinstance(route, dict) else route.depart
        arrive = route.get("arrive", "") if isinstance(route, dict) else route.arrive
        travel_date = route.get("travel_date", "待定") if isinstance(route, dict) else (route.travel_date or "待定")

        sections.append(f"### {depart} → {arrive} ({travel_date})\n")

        flights = query_latest(route_key, limit=30)
        if not flights:
            sections.append("> ⚠️ 暂无数据\n")
            continue

        sections.append(build_flight_table(flights, baggage_cost))
        sections.append(build_booking_links(flights))
        sections.append("")

        # 降价检测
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

        # 目标价检测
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
