"""机票价格监控服务 — CLI 入口。

用法:
    python main.py --run          # 手动执行一次全量抓取+推送
    python main.py --schedule     # 启动 APScheduler 定时任务
    python main.py --report       # 仅生成并推送报告（使用已有数据）
    python main.py --test-push    # 测试微信推送通道
    python main.py --route SHA-BJS  # 查询指定航线最新数据（下单参考）
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timedelta
from pathlib import Path

# 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from storage import init_db, insert_flights
from notifier import (
    build_daily_report,
    send_notification,
)


def load_config() -> dict:
    """加载 config.yaml，自动替换 ${ENV_VAR}。"""
    import yaml
    import re

    config_path = PROJECT_ROOT / "config.yaml"
    if not config_path.exists():
        print(f"❌ 配置文件不存在：{config_path}")
        sys.exit(1)

    with open(config_path, encoding="utf-8") as f:
        content = f.read()

    def replacer(m):
        return os.environ.get(m.group(1), "")
    content = re.sub(r"\$\{(\w+)\}", replacer, content)
    return yaml.safe_load(content)


def _find_browser_harness() -> str:
    """查找 browser-harness CLI 路径。"""
    # 1. 检查 PATH
    import shutil
    path = shutil.which("browser-harness")
    if path:
        return path

    # 2. 检查已知位置
    known_paths = [
        r"D:\jupyter_notebook\browser-harness\src\browser_harness\run.py",
        r"D:\jupyter_notebook\browser-harness\run.py",
    ]
    for p in known_paths:
        if os.path.exists(p):
            return p

    # 3. 通过 Python 模块查找
    try:
        result = subprocess.run(
            [sys.executable, "-c", "import browser_harness.run; print(browser_harness.run.__file__)"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass

    return "browser-harness"  # fallback


def _build_harness_script(
    scraper,
    route_obj,
    platform: str,
    wait_timeout: int,
    page_load_wait: int,
) -> str:
    """构建 browser-harness 执行脚本。

    将搜索 URL 和提取 JS 嵌入一个独立的 Python 脚本，
    通过 browser-harness CLI 执行。
    """
    search_url = scraper.build_search_url(route_obj)
    extract_js = scraper.extract_flights_js()

    # 使用 heredoc 安全嵌入 JS 代码
    return f"""
search_url = {json.dumps(search_url)}
route_key = {json.dumps(route_obj.route_key)}
platform = {json.dumps(platform)}
depart_code = {json.dumps(route_obj.depart_code)}
arrive_code = {json.dumps(route_obj.arrive_code)}
wait_timeout = {wait_timeout}
page_load_wait = {page_load_wait}

tid = new_tab(search_url)
try:
    wait_for_load(timeout=wait_timeout)
    import time
    time.sleep(page_load_wait)

    # 检查登录重定向
    info = page_info()
    current_url = info.get("url", "")
    if "login" in current_url.lower() or "passport" in current_url.lower():
        import json as _json
        print(_json.dumps({{"error": "redirected_to_login", "url": current_url, "platform": platform}}))
        raise SystemExit(1)

    # 执行提取 JS
    extract_js = {json.dumps(extract_js)}
    result = js(extract_js)

    # 解析结果
    import json as _json
    if isinstance(result, str):
        flights = _json.loads(result)
    else:
        flights = result if isinstance(result, list) else _json.loads(_json.dumps(result))

    # 补充元数据字段
    from datetime import datetime as _dt
    now = _dt.now().isoformat()
    for f in flights:
        f.setdefault("platform", platform)
        f.setdefault("depart_city", depart_code)
        f.setdefault("arrive_city", arrive_code)
        f.setdefault("route_key", route_key)
        f.setdefault("fetched_at", now)
        # 确保必需字段有默认值
        f.setdefault("airline", "")
        f.setdefault("flight_no", "")
        f.setdefault("depart_time", "")
        f.setdefault("arrive_time", "")
        f.setdefault("price", 0)
        f.setdefault("total_price", f.get("price", 0))
        f.setdefault("stops", 0)
        f.setdefault("free_baggage", False)
        f.setdefault("cabin_class", "经济舱")
        f.setdefault("booking_url", "")

    print(_json.dumps(flights, ensure_ascii=False))
finally:
    cdp("Target.closeTarget", targetId=tid)
"""


def run_scraper(platform: str, route: dict, config: dict):
    """通过 browser-harness 执行单个平台抓取。"""
    from scrapers.base import RouteConfig

    route_obj = RouteConfig(
        depart=route["depart"],
        arrive=route["arrive"],
        depart_code=route["depart_code"],
        arrive_code=route["arrive_code"],
        type=route.get("type", "domestic"),
        travel_date=route.get("travel_date"),
    )

    # 动态导入对应 scraper
    module_name = f"scrapers.{platform}"
    class_name = f"{platform.capitalize()}Scraper"
    try:
        module = __import__(module_name, fromlist=[class_name])
        scraper_cls = getattr(module, class_name)
    except (ImportError, AttributeError) as e:
        print(f"⚠️ [{platform}] 爬虫模块不可用: {e}")
        return []

    scraper = scraper_cls(config)
    browser_config = config.get("browser", {})

    # 构建 browser-harness 脚本
    script = _build_harness_script(
        scraper,
        route_obj,
        platform,
        wait_timeout=browser_config.get("wait_timeout", 30),
        page_load_wait=browser_config.get("page_load_wait", 8),
    )

    bh_path = _find_browser_harness()
    print(f"🕷️  [{platform}] 开始抓取 {route['depart']} → {route['arrive']}")
    print(f"     browser-harness: {bh_path}")

    try:
        # 使用 pipe 方式传入脚本
        result = subprocess.run(
            [sys.executable, bh_path] if bh_path.endswith(".py") else [bh_path],
            input=script,
            capture_output=True,
            text=True,
            timeout=browser_config.get("wait_timeout", 30) + 20,
            cwd=str(PROJECT_ROOT),
            encoding="utf-8",
        )

        if result.returncode != 0:
            stderr_tail = result.stderr[-800:] if result.stderr else "(无输出)"
            print(f"❌ [{platform}] browser-harness 执行失败 (exit={result.returncode})")
            print(f"   stderr: {stderr_tail[:500]}")
            return []

        output = result.stdout.strip()
        if not output:
            print(f"❌ [{platform}] 无输出")
            return []

        # 查找最后一个完整 JSON 数组
        try:
            # 尝试整行解析
            flights = json.loads(output)
        except json.JSONDecodeError:
            # 查找 JSON 数组
            json_start = output.rfind("[")
            json_end = output.rfind("]")
            if json_start == -1 or json_end == -1:
                print(f"❌ [{platform}] 输出中未找到 JSON 数组")
                print(f"   输出预览: {output[:300]}")
                return []
            try:
                flights = json.loads(output[json_start : json_end + 1])
            except json.JSONDecodeError as e:
                print(f"❌ [{platform}] JSON 解析失败: {e}")
                print(f"   片段: {output[json_start:json_start+200]}")
                return []

        if isinstance(flights, dict) and "error" in flights:
            print(f"⚠️  [{platform}] 页面问题: {flights.get('error')}")
            return []

        print(f"✅ [{platform}] 获取到 {len(flights)} 个航班")
        return flights

    except subprocess.TimeoutExpired:
        print(f"⏰ [{platform}] 抓取超时")
        return []
    except Exception as e:
        print(f"❌ [{platform}] 抓取异常: {e}")
        return []


def run_all(config: dict, push: bool = True) -> dict:
    """执行所有平台 × 所有航线的抓取。"""
    platforms = config.get("platforms", [])
    routes = config.get("routes", [])
    start_offset = config.get("date_range", {}).get("start_offset", 3)

    # 计算出发日期
    travel_date = (datetime.now() + timedelta(days=start_offset)).strftime("%Y-%m-%d")

    all_results = {}
    total_inserted = 0

    for route in routes:
        route["travel_date"] = travel_date
        route_key = f"{route['depart_code']}-{route['arrive_code']}"

        print(f"\n{'='*55}")
        print(f"🔍 {route['depart']} → {route['arrive']} ({travel_date})")
        print(f"{'='*55}")

        route_flights = []
        for platform in platforms:
            flights = run_scraper(platform, route, config)
            route_flights.extend(flights)

        if route_flights:
            inserted = insert_flights(route_flights)
            total_inserted += inserted
            print(f"💾 [{route_key}] 新增 {inserted} 条（共 {len(route_flights)} 条）")
        else:
            print(f"⚠️  [{route_key}] 本轮无数据")

        all_results[route_key] = route_flights

    print(f"\n{'='*55}")
    print(f"🏁 本轮总计新增 {total_inserted} 条航班记录")
    print(f"{'='*55}")

    # 推送报告
    if push:
        if total_inserted > 0 or True:  # 即使无新数据也发报告（有历史数据）
            print("\n📤 生成推送报告...")
            title, content = build_daily_report(routes, config)

            notif_config = config.get("notification", {})
            serverchan_key = notif_config.get("serverchan_key", "")
            pushplus_token = notif_config.get("pushplus_token", "")

            ok = send_notification(
                title, content,
                serverchan_key=serverchan_key,
                pushplus_token=pushplus_token,
                fallback=notif_config.get("fallback", True),
            )
            if ok:
                print("✅ 微信推送成功")
            else:
                print("⚠️  微信推送失败（请检查 Server酱 SEND_KEY / PushPlus TOKEN）")
                print(f"   报告内容预览:\n{content[:500]}...")
    else:
        print("🔇 跳过推送（--no-push）")

    return all_results


def cmd_report(config: dict):
    """仅生成并推送报告（使用已有数据，不重新抓取）。"""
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
            f"- {r['depart']} → {r['arrive']} ({r['type']})"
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
    from storage import query_flights_for_booking
    from comparator import format_flight_for_order, top_picks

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

    # 也展示智能推荐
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
            run_all(config, push=True)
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


def main():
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

    args = parser.parse_args()

    # 初始化数据库
    try:
        init_db()
        print("✅ 数据库已就绪")
    except Exception as e:
        print(f"❌ 数据库初始化失败: {e}")
        sys.exit(1)

    # 加载配置
    config = load_config()

    if args.debug:
        import logging
        logging.basicConfig(level=logging.DEBUG)
        print("🐛 调试模式")

    if args.schedule:
        cmd_schedule(config)
    elif args.run:
        run_all(config, push=not args.no_push)
    elif args.report:
        cmd_report(config)
    elif args.test_push:
        cmd_test_push(config)
    elif args.route:
        cmd_query_route(args.route, config)
    else:
        parser.print_help()
        print()
        print("💡 快速开始:")
        print("   1. 设置推送密钥: $env:SERVERCHAN_KEY = 'your_key'")
        print("   2. 测试推送:      python main.py --test-push")
        print("   3. 执行抓取:      python main.py --run")


if __name__ == "__main__":
    main()
