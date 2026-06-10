"""插件式流水线编排器。

串联: 采集 → 分析 → 存储 → 推送。
通过 COLLECTOR_REGISTRY 自动发现采集器，config.yaml 的 platforms 列表决定启用哪些。
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from data.models import RouteConfig, AppConfig
from data.storage import init_db, insert_flights
from core.collectors import COLLECTOR_REGISTRY, get_collector
from core.analyzers.comparator import sort_by_effective_price, detect_price_changes
from core.notifiers.channels import send_notification
from core.notifiers.templates import build_daily_report


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _find_browser_harness() -> str:
    """查找 browser-harness CLI 路径。"""
    import shutil
    path = shutil.which("browser-harness")
    if path:
        return path

    known_paths = [
        r"D:\jupyter_notebook\browser-harness\src\browser_harness\run.py",
        r"D:\jupyter_notebook\browser-harness\run.py",
    ]
    for p in known_paths:
        if os.path.exists(p):
            return p

    try:
        result = subprocess.run(
            [sys.executable, "-c", "import browser_harness.run; print(browser_harness.run.__file__)"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass

    return "browser-harness"


def _build_harness_script(
    collector,
    route_obj: RouteConfig,
    platform: str,
    wait_timeout: int,
    page_load_wait: int,
) -> str:
    """构建 browser-harness 执行脚本。"""
    search_url = collector.build_search_url(route_obj)
    extract_js = collector.extract_flights_js()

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

    info = page_info()
    current_url = info.get("url", "")
    if "login" in current_url.lower() or "passport" in current_url.lower():
        import json as _json
        print(_json.dumps({{"error": "redirected_to_login", "url": current_url, "platform": platform}}))
        raise SystemExit(1)

    # Phase 1: expand all collapsed flight detail panels
    js('(function(){{var btns=document.querySelectorAll("[class*=J_Btn_FlightDetail]");for(var i=0;i<btns.length;i++){{try{{btns[i].click()}}catch(e){{}}}}var spans=document.querySelectorAll("span");for(var j=0;j<spans.length;j++){{if((spans[j].textContent||"").trim()==="\\u822a\\u73ed\\u8be6\\u60c5"){{try{{spans[j].click()}}catch(e){{}}}}}}return btns.length;}})()')
    time.sleep(4)

    # Phase 2: extract data (detail panels now populated)
    extract_js = {json.dumps(extract_js)}
    result = js(extract_js)

    import json as _json
    if isinstance(result, str):
        flights = _json.loads(result)
    else:
        flights = result if isinstance(result, list) else _json.loads(_json.dumps(result))

    from datetime import datetime as _dt
    now = _dt.now().isoformat()
    # Date resolver for time+offset → full datetime
    def _resolve(time_str, base_date):
        import re as _re
        if not time_str: return ""
        m = _re.match(r"(\d{2}:\d{2})(?:\+(\d+)天)?", time_str)
        if not m: return base_date + " " + time_str
        offset = int(m.group(2)) if m.group(2) else 0
        actual = _dt.strptime(base_date, "%Y-%m-%d") + __import__('datetime').timedelta(days=offset)
        return actual.strftime("%Y-%m-%d") + " " + m.group(1)

    for f in flights:
        f.setdefault("platform", platform)
        f.setdefault("depart_city", depart_code)
        f.setdefault("arrive_city", arrive_code)
        f.setdefault("route_key", route_key)
        f.setdefault("fetched_at", now)
        f.setdefault("airline", "")
        f.setdefault("flight_no", "")
        f.setdefault("depart_time", "")
        f.setdefault("arrive_time", "")
        f.setdefault("price", 0)
        # Resolve full datetimes
        raw_dep = f.get("depart_time", "")
        raw_arr = f.get("arrive_time", "")
        f["depart_time"] = _resolve(raw_dep, travel_date)
        f["arrive_time"] = _resolve(raw_arr, travel_date)
        f.setdefault("total_price", f.get("price", 0))
        f.setdefault("stops", 0)
        f.setdefault("free_baggage", False)
        f.setdefault("cabin_class", "经济舱")
        f.setdefault("booking_url", "")

    print(_json.dumps(flights, ensure_ascii=False))
finally:
    cdp("Target.closeTarget", targetId=tid)
"""


def _run_collector(platform: str, route: RouteConfig, config: dict) -> list[dict]:
    """通过 browser-harness 执行单个平台采集。"""
    collector = get_collector(platform, config)
    if collector is None:
        return []

    browser_config = config.get("browser", {})
    script = _build_harness_script(
        collector,
        route,
        platform,
        wait_timeout=browser_config.get("wait_timeout", 30),
        page_load_wait=browser_config.get("page_load_wait", 8),
    )

    bh_path = _find_browser_harness()
    print(f"🕷️  [{platform}] 开始抓取 {route.depart} → {route.arrive}")
    print(f"     browser-harness: {bh_path}")

    try:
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

        try:
            flights = json.loads(output)
        except json.JSONDecodeError:
            json_start = output.rfind("[")
            json_end = output.rfind("]")
            if json_start == -1 or json_end == -1:
                print(f"❌ [{platform}] 输出中未找到 JSON 数组")
                print(f"   输出预览: {output[:300]}")
                return []
            try:
                flights = json.loads(output[json_start: json_end + 1])
            except json.JSONDecodeError as e:
                print(f"❌ [{platform}] JSON 解析失败: {e}")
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


class Pipeline:
    """插件式流水线：对每条 route × 每个 platform 执行采集。"""

    def __init__(self, config: dict):
        self.config = config

    def run(self, push: bool = True) -> dict:
        """执行全流水线。返回 {route_key: [flights]}。"""
        platforms = self.config.get("platforms", [])
        routes = self.config.get("routes", [])
        start_offset = self.config.get("date_range", {}).get("start_offset", 3)

        travel_date = (datetime.now() + timedelta(days=start_offset)).strftime("%Y-%m-%d")

        all_results = {}
        total_inserted = 0

        for route_dict in routes:
            if isinstance(route_dict, RouteConfig):
                route = route_dict
            else:
                route = RouteConfig(
                    depart=route_dict.get("depart", ""),
                    arrive=route_dict.get("arrive", ""),
                    depart_code=route_dict.get("depart_code", ""),
                    arrive_code=route_dict.get("arrive_code", ""),
                    type=route_dict.get("type", "domestic"),
                    travel_date=route_dict.get("travel_date", travel_date),
                )
            if not route.travel_date:
                route.travel_date = travel_date
            route_key = route.route_key

            print(f"\n{'='*55}")
            print(f"🔍 {route.depart} → {route.arrive} ({route.travel_date})")
            print(f"{'='*55}")

            route_flights = []
            available = list(COLLECTOR_REGISTRY.keys())
            for platform in platforms:
                if platform not in available:
                    print(f"⚠️  [{platform}] 采集器未注册，跳过（可用: {available}）")
                    continue
                flights = _run_collector(platform, route, self.config)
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

        if push and total_inserted > 0:
            self._push_report(routes)

        return all_results

    def _push_report(self, routes: list):
        """生成并发送推送报告。"""
        print("\n📤 生成推送报告...")
        title, content = build_daily_report(routes, self.config)

        notif_config = self.config.get("notification", {})
        ok = send_notification(
            title, content,
            serverchan_key=notif_config.get("serverchan_key", ""),
            pushplus_token=notif_config.get("pushplus_token", ""),
            fallback=notif_config.get("fallback", True),
        )
        if ok:
            print("✅ 微信推送成功")
        else:
            print("⚠️  微信推送失败（请检查 Server酱 SEND_KEY / PushPlus TOKEN）")
            print(f"   报告内容预览:\n{content[:500]}...")


def run_pipeline(config: dict, push: bool = True) -> dict:
    """快捷函数：初始化 DB 并执行一次流水线。"""
    init_db()
    pipeline = Pipeline(config)
    return pipeline.run(push=push)
