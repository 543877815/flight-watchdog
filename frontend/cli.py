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
from core.orchestrator import run_pipeline
from core.notifiers.channels import send_notification
from core.notifiers.templates import build_daily_report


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
    from core.analyzers.scorer import format_flight_for_order, top_picks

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


def cmd_quick(depart: str, arrive: str, dep_date: str, ret_date: str = None, platform: str = "fliggy"):
    """快速查询：指定城市+日期，直接调用飞猪采集器并在终端展示结果。

    用法: python main.py --quick HKG MEL 2026-09-25 [--return 2026-09-28]
    """
    from data.cities import resolve_city, get_city_name
    from data.models import RouteConfig
    from core.collectors import get_collector

    dep_code = resolve_city(depart)
    arr_code = resolve_city(arrive)
    dep_name = get_city_name(dep_code)
    arr_name = get_city_name(arr_code)

    from data.cities import is_domestic_route
    route_type = "domestic" if is_domestic_route(dep_code, arr_code) else "international"

    route = RouteConfig(
        depart=dep_name, arrive=arr_name,
        depart_code=dep_code, arrive_code=arr_code,
        type=route_type, travel_date=dep_date, return_date=ret_date,
    )

    collector = get_collector(platform, {})
    if collector is None:
        print(f"[quick] Unknown platform: {platform}")
        from core.collectors import COLLECTOR_REGISTRY
        print(f"[quick] Available: {list(COLLECTOR_REGISTRY.keys())}")
        return

    url = collector.build_search_url(route)
    extract_js = collector.extract_flights_js()
    print(f"[quick] {dep_name}({dep_code}) -> {arr_name}({arr_code})  {dep_date}")
    print(f"[quick]   platform: {platform}")
    if ret_date:
        print(f"[quick]   round-trip, return: {ret_date}")
    print(f"[quick]   type: {route_type}")
    print(f"[quick]   URL: {url}")

    print("\n[quick] Launching browser-harness...\n")
    _run_quick_harness(url, extract_js, dep_code, arr_code, route.route_key, dep_date, platform)


def _run_quick_harness(url: str, extract_js: str = "", dep_code: str = "",
                       arr_code: str = "", route_key: str = "", dep_date: str = "",
                       platform: str = "fliggy"):
    """Execute a single browser-harness query, store in DB, and display results."""
    import json, subprocess, sys
    from pathlib import Path
    from datetime import datetime as dt
    import re

    project_root = Path(__file__).resolve().parent.parent

    # If no extract_js provided, fall back to Fliggy
    if not extract_js:
        from core.collectors import get_collector
        collector = get_collector("fliggy", {})
        extract_js = collector.extract_flights_js() if collector else ""

    # Build harness script with pagination support
    # CRITICAL: all non-ASCII must go through json.dumps() or browser-harness stdin pipe breaks
    _u = json.dumps(url)
    _e = json.dumps(extract_js)
    _flight_detail = json.dumps("航班详情")
    _next_page = json.dumps("下一页")
    _is_fliggy = "True" if platform == "fliggy" else "False"
    # Ctrip/Tongcheng use infinite scroll; others use click-next-page
    _is_ctrip = "True" if platform == "ctrip" else "False"
    _is_tongcheng = "True" if platform == "tongcheng" else "False"
    harness = (
"""search_url = %(url)s
extract_js = %(extract)s
_flight_detail = %(fd)s
_next_page = %(np)s

tid = new_tab(search_url)
try:
    wait_for_load(timeout=30)
    import time
    # Ctrip needs extra time for async rendering
    if %(is_ctrip)s:
        time.sleep(18)
    else:
        time.sleep(10)

    # Phase 1: expand detail panels (Fliggy only)
    if %(is_fliggy)s:
        js('(function(fd){'
          'var btns=document.querySelectorAll("[class*=J_Btn_FlightDetail]");'
          'for(var i=0;i<btns.length;i++){try{btns[i].click()}catch(e){}}'
          'var spans=document.querySelectorAll("span");'
          'for(var j=0;j<spans.length;j++){'
          'if((spans[j].textContent||"").trim()===fd){'
          'try{spans[j].click()}catch(e){}}}'
          'return btns.length;'
          '})(%(fd)s)')
        time.sleep(4)

    # Phase 1b: scroll to load more (Ctrip/Tongcheng infinite scroll)
    if %(is_ctrip)s or %(is_tongcheng)s:
        for _ in range(10):
            js('window.scrollTo(0, document.body.scrollHeight);'
               'var el=document.querySelector("[class*=scroll]")||document.querySelector("[class*=list]");'
               'if(el)el.scrollTop=el.scrollHeight')
            time.sleep(2)

    import json as _json
    all_flights = []
    seen_keys = set()
    max_pages = 5
    page = 0

    while page < max_pages:
        page += 1
        time.sleep(2)

        # Phase 2: extract current page
        result = js(extract_js)
        if isinstance(result, str):
            flights = _json.loads(result)
        else:
            flights = result if isinstance(result, list) else []

        # Dedup across pages
        new_count = 0
        for f in flights:
            key = f.get("flight_no") or (str(f.get("price",0)) + "_" + str(f.get("depart_time",""))[:5])
            if key not in seen_keys:
                seen_keys.add(key)
                all_flights.append(f)
                new_count += 1
        print("PAGE:" + str(page) + " raw:" + str(len(flights)) + " new:" + str(new_count))

        if len(flights) < 10:
            break

        # Phase 3a: Ctrip/Tongcheng - scroll more
        if %(is_ctrip)s or %(is_tongcheng)s:
            for _ in range(3):
                js('window.scrollTo(0, document.body.scrollHeight);'
                   'var el=document.querySelector("[class*=scroll]")||document.querySelector("[class*=list]");'
                   'if(el)el.scrollTop=el.scrollHeight')
                time.sleep(2)
            continue

        # Phase 3b: Others - click next page
        clicked = js('(function(np){'
          'var links = document.querySelectorAll(".page-link");'
          'for (var i=0; i<links.length; i++) {'
            'if ((links[i].textContent||"").indexOf(np) >= 0) {'
              'links[i].click(); return true;'
            '}'
          '}'
          'var nb = document.querySelector(".next:not(.disabled)");'
          'if (nb) { nb.click(); return true; }'
          'var all = document.querySelectorAll("*");'
          'for (var j=0; j<all.length; j++) {'
            'if ((all[j].textContent||"").indexOf(np) >= 0 && all[j].children.length === 0) {'
              'all[j].parentElement.click(); return true;'
            '}'
          '}'
          'return false;'
        '})(' + json.dumps(_next_page) + ')')
        if not clicked:
            break
        time.sleep(5)

    print("FLIGHTS_COUNT:" + str(len(all_flights)))
    print(_json.dumps(all_flights, ensure_ascii=False))
finally:
    cdp("Target.closeTarget", targetId=tid)
""" % {"url": _u, "extract": _e, "is_fliggy": _is_fliggy, "is_ctrip": _is_ctrip,
       "is_tongcheng": _is_tongcheng, "fd": _flight_detail, "np": _next_page})

    # Find browser-harness
    import shutil
    bh = shutil.which("browser-harness")
    if not bh:
        for p in [r"D:\jupyter_notebook\browser-harness\src\browser_harness\run.py"]:
            if __import__('os').path.exists(p):
                bh = p; break
    if not bh:
        bh = "browser-harness"

    try:
        result = subprocess.run(
            [sys.executable, bh] if bh.endswith(".py") else [bh],
            input=harness, capture_output=True, text=True, timeout=90,
            encoding="utf-8",
        )
        stdout = result.stdout
        if result.stderr:
            stderr_tail = result.stderr[-500:] if result.stderr else ""
            if stderr_tail.strip():
                print(f"[quick stderr] {stderr_tail}")

        # Parse flights from output
        flights = []
        count = 0
        for line in stdout.split("\n"):
            if line.startswith("FLIGHTS_COUNT:"):
                count = int(line.split(":")[1])
                print(f"[quick] Extracted {count} flights")

        # Find JSON array in output
        json_start = stdout.rfind("[")
        json_end = stdout.rfind("]")
        if json_start >= 0 and json_end > json_start:
            try:
                flights = json.loads(stdout[json_start:json_end + 1])
            except json.JSONDecodeError:
                pass

        if flights and route_key and dep_date:
            # Store in database with datetime resolution
            now = dt.now().isoformat()
            from data.storage import insert_flights

            for f in flights:
                f.setdefault("platform", platform)
                f.setdefault("depart_city", dep_code)
                f.setdefault("arrive_city", arr_code)
                f.setdefault("route_key", route_key)
                f.setdefault("fetched_at", now)
                f.setdefault("airline", ""); f.setdefault("flight_no", "")
                f.setdefault("depart_time", ""); f.setdefault("arrive_time", "")
                f.setdefault("price", 0); f.setdefault("total_price", f.get("price", 0))
                f.setdefault("stops", 0); f.setdefault("free_baggage", False)
                f.setdefault("cabin_class", "经济舱"); f.setdefault("booking_url", "")
                # Resolve full datetimes (same logic as server/api_scrape)
                dep_raw = f.get("depart_time", "")
                arr_raw = f.get("arrive_time", "")
                dur_min = f.get("duration_minutes", 0)
                day_off = f.get("day_offset", 0)
                # Departure: don't pass duration/offset — it stays on search date
                f["depart_time"] = _resolve_datetime(dep_raw, dep_date)
                # Arrival: use duration + day_offset to compute correct date
                f["arrive_time"] = _resolve_datetime(arr_raw, dep_date, dep_raw,
                                                      duration_minutes=dur_min,
                                                      explicit_day_offset=day_off)
                # Final correction: if arrive <= depart (using actual resolved values),
                # keep adding days. Handles cases where departure itself is next-day.
                if f["arrive_time"] and f["depart_time"]:
                    try:
                        dep_dt_actual = dt.strptime(f["depart_time"], "%Y-%m-%d %H:%M")
                        arr_dt_actual = dt.strptime(f["arrive_time"], "%Y-%m-%d %H:%M")
                        while arr_dt_actual <= dep_dt_actual:
                            arr_dt_actual = arr_dt_actual + __import__('datetime').timedelta(days=1)
                        f["arrive_time"] = arr_dt_actual.strftime("%Y-%m-%d %H:%M")
                    except ValueError:
                        pass

            inserted = insert_flights(flights)
            print(f"[quick] Stored {inserted} new records in database")
        else:
            inserted = 0

        if flights:
            _print_quick_table(flights)
        elif count == 0:
            print("[quick] No flights found. Check URL or page structure.")

    except subprocess.TimeoutExpired:
        print("[quick] browser-harness timed out")
    except Exception as e:
        print(f"[quick] Error: {e}")
        import traceback
        traceback.print_exc()


def _resolve_datetime(time_str, dep_date, ref_time_str="",
                      duration_minutes=0, explicit_day_offset=0):
    """Convert 'HH:MM' to 'YYYY-MM-DD HH:MM' using departure date + duration."""
    import re
    if not time_str:
        return ""
    m = re.match(r"(\d{2}:\d{2})(?:\+(\d+)天)?", time_str)
    if not m:
        return time_str
    hhmm = m.group(1)
    offset = int(m.group(2)) if m.group(2) else 0

    if explicit_day_offset > 0:
        offset = explicit_day_offset
    elif duration_minutes > 0 and ref_time_str:
        ref_m = re.match(r"(\d{2}:\d{2})", ref_time_str)
        if ref_m:
            dep_h = int(ref_m.group(1)[:2])
            dep_m = int(ref_m.group(1)[3:])
            dep_total = dep_h * 60 + dep_m
            arr_total = dep_total + duration_minutes
            offset = arr_total // (24 * 60)
    elif offset == 0 and ref_time_str:
        ref_m = re.match(r"(\d{2}:\d{2})", ref_time_str)
        if ref_m:
            dep_mins = int(ref_m.group(1)[:2]) * 60 + int(ref_m.group(1)[3:])
            arr_mins = int(hhmm[:2]) * 60 + int(hhmm[3:])
            diff = (arr_mins - dep_mins) % (24 * 60)
            if diff > 0 and arr_mins < dep_mins:
                offset = 1

    try:
        from datetime import datetime as _dt, timedelta
        base = _dt.strptime(dep_date, "%Y-%m-%d")
        actual = base + timedelta(days=offset)
        return actual.strftime("%Y-%m-%d") + " " + hhmm
    except ValueError:
        return dep_date + " " + hhmm


def _print_quick_table(flights: list):
    """Print a formatted table of flights to terminal."""
    direct = [f for f in flights if f.get("stops", 0) == 0 and f.get("flight_no")]
    connecting = [f for f in flights if f.get("stops", 0) > 0]

    direct.sort(key=lambda x: x.get("price", 0))
    connecting.sort(key=lambda x: x.get("price", 0))

    if direct:
        print(f"\n  [Direct flights: {len(direct)}]")
        print(f"  {'Airline':<14} {'Flight':<8} {'Depart':<8} {'Arrive':<8} {'Aircraft':<12} {'Price':>8}")
        print(f"  {'-'*60}")
        for f in direct[:15]:
            print(f"  {f.get('airline','')[:14]:<14} {f.get('flight_no','')[:8]:<8} "
                  f"{f.get('depart_time',''):<8} {f.get('arrive_time',''):<8} "
                  f"{f.get('aircraft','')[:12]:<12} {f.get('price',0):>8,}")

    if connecting:
        print(f"\n  [Connecting flights: {len(connecting)}] TOP 10:")
        print(f"  {'Depart':<8} {'Arrive':<8} {'Price':>8}")
        print(f"  {'-'*26}")
        for f in connecting[:10]:
            print(f"  {f.get('depart_time',''):<8} {f.get('arrive_time',''):<8} {f.get('price',0):>8,}")

    prices = [f["price"] for f in flights if f.get("price")]
    if prices:
        print(f"\n  Price range: {min(prices):,} - {max(prices):,}  (avg {sum(prices)//len(prices):,})")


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
        description="Flight Price Monitor - ticket_watchdog",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python main.py --run               # 执行一次全量抓取 + 推送
  python main.py --run --no-push     # 仅抓取，不推送
  python main.py --quick HKG MEL 2026-09-25           # 快速查询飞猪
  python main.py --quick HKG MEL 2026-09-25 --return 2026-09-28  # 往返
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
    parser.add_argument("--quick", nargs=3, metavar=("DEP", "ARR", "DATE"),
                        help="快速查询航班，如：--quick HKG MEL 2026-09-25")
    parser.add_argument("--return", dest="ret_date", type=str, metavar="DATE",
                        help="返程日期（配合 --quick 使用）")
    parser.add_argument("--platform", dest="platform", type=str, default="fliggy",
                        help="平台选择 (fliggy/qunar/ctrip，默认 fliggy)")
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

    if args.quick:
        depart, arrive, dep_date = args.quick
        cmd_quick(depart, arrive, dep_date, args.ret_date, args.platform)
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
