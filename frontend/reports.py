"""日报/周报 Markdown 生成。

面向终端输出（非推送），可独立使用或作为推送前预览。
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from data.storage import query_latest, get_stats
from backend.notifiers.templates import build_flight_table, build_booking_links
from backend.analyzers.scorer import top_picks, effective_price


def show_daily_report(route_key: str):
    """在终端中预览某航线的日报（Markdown 格式）。"""
    flights = query_latest(route_key, limit=30)
    if not flights:
        print(f"航线 '{route_key}' 暂无数据。")
        return

    print(f"# 机票日报 — {route_key}")
    print(f"更新时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print()

    # 比价表格
    print(build_flight_table(flights))
    print()

    # 预订链接
    print(build_booking_links(flights))
    print()

    # 智能推荐
    print("## 💡 智能推荐（综合评分 Top 3）\n")
    picks = top_picks(route_key, limit=3)
    for i, p in enumerate(picks):
        medals = ["🥇", "🥈", "🥉"]
        print(f"{medals[i]} **{p.get('airline', '')}{p.get('flight_no', '')}** "
              f"¥{p.get('total_price', 0):,.0f}")
        print(f"   {p.get('baggage_tip', '')}")
        if p.get("booking_url"):
            print(f"   🔗 {p['booking_url']}")
        print()

    # 统计
    stats = get_stats(route_key, days=7)
    if stats.get("count", 0) > 0:
        print("## 📊 近7天统计\n")
        print(f"- 总记录: {stats['count']} 条")
        print(f"- 最低价: ¥{stats['min_price']:,.0f}")
        print(f"- 最高价: ¥{stats['max_price']:,.0f}")
        print(f"- 均价: ¥{stats['avg_price']:,.0f}")
        print(f"- 含行李: {stats.get('with_baggage', 0)} 班")
        print(f"- 无行李: {stats.get('without_baggage', 0)} 班")


def show_weekly_summary(route_key: str):
    """终端预览周报。"""
    stats = get_stats(route_key, days=7)
    if stats.get("count", 0) == 0:
        print(f"航线 '{route_key}' 近7天暂无数据。")
        return

    print(f"# 周报 — {route_key}")
    print(f"周期：{(datetime.now() - timedelta(days=7)).strftime('%m/%d')} → {datetime.now().strftime('%m/%d')}")
    print()

    print("## 📊 统计数据\n")
    print(f"| 指标 | 数值 |")
    print(f"|------|------|")
    print(f"| 抓取次数 | {stats['count']} |")
    print(f"| 最低价 | ¥{stats['min_price']:,.0f} |")
    print(f"| 最高价 | ¥{stats['max_price']:,.0f} |")
    print(f"| 均价 | ¥{stats['avg_price']:,.0f} |")
    print(f"| 含行李航班 | {stats.get('with_baggage', 0)} |")
    print(f"| 无行李航班 | {stats.get('without_baggage', 0)} |")
    print()

    # 当前 Top 3
    print("## 🏆 当前最优推荐\n")
    picks = top_picks(route_key, limit=3)
    for i, p in enumerate(picks):
        medals = ["🥇", "🥈", "🥉"]
        print(f"{medals[i]} {p.get('airline', '')}{p.get('flight_no', '')} "
              f"— ¥{p.get('total_price', 0):,.0f} "
              f"({p.get('platform', '')})")
        print(f"   {p.get('baggage_tip', '')}")
        print()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="报告预览工具")
    parser.add_argument("route_key", help="航线代码，如 SHA-BJS")
    parser.add_argument("--weekly", action="store_true", help="显示周报而非日报")
    args = parser.parse_args()

    if args.weekly:
        show_weekly_summary(args.route_key)
    else:
        show_daily_report(args.route_key)
