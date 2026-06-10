"""CLI 命令行入口 — 将所有的命令行逻辑从前端层暴露给 main.py。

用法:
    python main.py --run          # 立即执行一次全量抓取+推送
    python main.py --run --no-push # 执行但不推送
    python main.py --report        # 仅用已有数据生成报告并推送
    python main.py --query <条件>  # 查询航班（用于下单）
    python main.py --schedule      # 启动 APScheduler 定时任务
    python main.py --test-push     # 测试微信推送通道
    python main.py --route <航线>  # 查询指定航线最新数据（下单参考）
"""

import argparse
import sys
import traceback
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from data.config import ConfigManager
from data.storage import init_db
from backend.orchestrator import run_pipeline
from backend.notifiers.channels import send_notification
from backend.notifiers.templates import build_daily_report


def cmd_run(config: dict, push: bool = True):
    """执行一次全量抓取流水线。"""
    run_pipeline(config, push=push)


def cmd_report(config: dict):
    """仅用已有数据生成并推送报告。"""
    routes = config.get("routes", [])
    print("📊 基于已有数据生成报告...")
    title, content = build_daily_report(routes, config)

    notif_config = config.get("notification", {})
    ok = send_notification(
        title, content,
        serverchan_key=notif_config.get("serverchan_key", ""),
        pushplus_token=notif_config.get("pushplus_token", ""),
        fallback=notif_config.get("fallback", True),
    )
    if ok:
        print("✅ 推送成功")
    else:
        print("⚠️  推送失败")
        print(content[:800])


def cmd_test_push(config: dict):
    """测试微信推送通道是否连通。"""
    notif_config = config.get("notification", {})
    serverchan_key = notif_config.get("serverchan_key", "")
    pushplus_token = notif_config.get("pushplus_token", "")

    if not serverchan_key and not pushplus_token:
        print("❌ 未配置任何推送通道！")
        print("   请设置环境变量：")
        print("     $env:SERVERCHAN_KEY = 'your_key'    # Server酱 send key")
        print("     $env:PUSHPLUS_TOKEN = 'your_token'  # PushPlus token")
        print("   或在 config.yaml 中直接填入值（不推荐，会泄露到 git）")
        return

    print("🧪 测试推送通道...")
    if serverchan_key:
        print(f"   Server酱 key: {serverchan_key[:6]}...")
    if pushplus_token:
        print(f"   PushPlus token: {pushplus_token[:6]}...")

    ok = send_notification(
        "✈️ 机票监控 - 测试消息",
        f"推送通道测试成功！\n\n"
        f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"服务已就绪，将监控以下航线：\n"
        + "\n".join(
            f"- {r['depart'] if isinstance(r, dict) else r.depart}"
            f" → {r['arrive'] if isinstance(r, dict) else r.arrive}"
            for r in config.get("routes", [])
        ),
        serverchan_key=serverchan_key,
        pushplus_token=pushplus_token,
        fallback=config.get("notification", {}).get("fallback", True),
    )
    if ok:
        print("✅ 推送测试通过！请检查微信是否收到消息")
    else:
        print("❌ 所有通道均失败，请检查配置")


def cmd_query_route(route_key: str, config: dict):
    """查询指定航线最新数据（用于下单决策参考）。"""
    from data.storage import query_flights_for_booking
    from backend.analyzers.scorer import format_flight_for_order, top_picks

    flights = query_flights_for_booking(route_key, min_baggage=True)
    if not flights:
        print(f"❌ 航线 '{route_key}' 暂无数据")
        print("   请先运行 python main.py --run 抓取数据")
        return

    print(f"\n{'='*60}")
    print(f"🔍 {route_key} — 最新航班推荐（含行李真实价排序）")
    print(f"{'='*60}")

    baggage_cost = config.get("baggage", {}).get("checked_baggage_cost_estimate", 300)

    for i, f in enumerate(flights[:10]):
        print(f"\n── 第 {i+1} 名 ──")
        print(format_flight_for_order({**f, "stops": f.get("stops", 0)}))
        if f.get("booking_url"):
            print(f"   🔗 链接: {f['booking_url']}")

    print(f"\n{'='*60}")
    print("💡 智能推荐（综合价格+行李+经停）")
    print(f"{'='*60}")
    picks = top_picks(route_key, limit=3, baggage_cost=baggage_cost)
    for i, p in enumerate(picks):
        print(f"\n🏅 推荐 {i+1}: {p.get('airline','')}{p.get('flight_no','')} "
              f"¥{p.get('total_price',0):,.0f} "
              f"{p.get('baggage_tip','')}")


def cmd_schedule(config: dict):
    """启动定时调度（APScheduler 守护进程）。"""
    try:
        from apscheduler.schedulers.blocking import BlockingScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        print("❌ 需要安装 apscheduler: pip install apscheduler>=3.10")
        print()
        print("替代方案（更简单，推荐）：使用 Windows Task Scheduler")
        print("  1. 打开 '任务计划程序'")
        print("  2. 创建基本任务，触发器设为每天 8:00/13:00/20:00")
        print(f"  3. 操作: 启动程序 '{sys.executable}'")
        print(f"     参数: '{PROJECT_ROOT / 'main.py'} --run'")
        print(f"     起始于: '{PROJECT_ROOT}'")
        return

    scheduler = BlockingScheduler()

    def job():
        print(f"\n{'='*60}")
        print(f"⏰ 定时任务触发：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"{'='*60}")
        try:
            run_pipeline(config, push=True)
        except Exception as e:
            print(f"❌ 定时任务失败: {e}")
            traceback.print_exc()

    scheduler.add_job(job, CronTrigger(hour=8, minute=7))
    scheduler.add_job(job, CronTrigger(hour=13, minute=7))
    scheduler.add_job(job, CronTrigger(hour=20, minute=7))

    print("⏳ 定时调度已启动")
    print("   触发时间：每天 8:07 / 13:07 / 20:07")
    print("   按 Ctrl+C 停止")

    try:
        scheduler.start()
    except KeyboardInterrupt:
        print("\n👋 调度已停止")


def build_parser() -> argparse.ArgumentParser:
    """构建 CLI 参数解析器。"""
    parser = argparse.ArgumentParser(
        description="✈️  机票价格监控服务",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python main.py --run               # 执行一次全量抓取 + 推送
  python main.py --run --no-push     # 仅抓取，不推送
  python main.py --schedule          # 启动定时调度
  python main.py --report            # 用已有数据生成报告并推送
  python main.py --test-push         # 测试推送通道
  python main.py --route SHA-BJS     # 查询航线数据（下单参考）
        """,
    )
    parser.add_argument("--run", action="store_true",
                        help="执行一次全量抓取")
    parser.add_argument("--schedule", action="store_true",
                        help="启动定时调度（需 apscheduler）")
    parser.add_argument("--report", action="store_true",
                        help="仅用已有数据生成报告并推送")
    parser.add_argument("--test-push", action="store_true",
                        help="测试推送通道是否连通")
    parser.add_argument("--route", type=str, metavar="KEY",
                        help="查询航线数据，如 SHA-BJS")
    parser.add_argument("--no-push", action="store_true",
                        help="不推送（配合 --run 使用）")
    parser.add_argument("--debug", action="store_true",
                        help="调试模式")
    return parser


def main():
    """CLI 主入口 — 由 main.py 调用。"""
    parser = build_parser()
    args = parser.parse_args()

    # 初始化数据库
    try:
        init_db()
        print("✅ 数据库已就绪")
    except Exception as e:
        print(f"❌ 数据库初始化失败: {e}")
        sys.exit(1)

    # 加载配置
    config_mgr = ConfigManager()
    config = config_mgr.load()

    if args.debug:
        import logging
        logging.basicConfig(level=logging.DEBUG)
        print("🐛 调试模式")

    # 路由分发
    if args.schedule:
        cmd_schedule(config.__dict__ if hasattr(config, '__dict__') else config)
        return

    if args.run:
        config_dict = _appconfig_to_dict(config)
        cmd_run(config_dict, push=not args.no_push)
        return

    if args.report:
        config_dict = _appconfig_to_dict(config)
        cmd_report(config_dict)
        return

    if args.test_push:
        config_dict = _appconfig_to_dict(config)
        cmd_test_push(config_dict)
        return

    if args.route:
        config_dict = _appconfig_to_dict(config)
        cmd_query_route(args.route, config_dict)
        return

    # 无参数：显示帮助
    parser.print_help()
    print()
    print("💡 快速开始:")
    print("   1. 设置推送密钥: $env:SERVERCHAN_KEY = 'your_key'")
    print("   2. 测试推送:      python main.py --test-push")
    print("   3. 执行抓取:      python main.py --run")


def _appconfig_to_dict(config) -> dict:
    """将 AppConfig dataclass 转为兼容的 dict（过渡期）。"""
    if isinstance(config, dict):
        return config
    from dataclasses import asdict
    return asdict(config)


if __name__ == "__main__":
    main()
