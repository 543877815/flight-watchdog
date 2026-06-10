"""去哪儿 (flight.qunar.com) 机票爬虫。"""

import json
from datetime import datetime

from .base import BaseScraper, RouteConfig, FlightResult


class QunarScraper(BaseScraper):
    platform = "qunar"

    def build_search_url(self, route: RouteConfig) -> str:
        """构建去哪儿搜索 URL。

        国内: fromDeparture / toDeparture 参数
        国际: 通过首页导航
        """
        travel_date = route.travel_date or datetime.now().strftime("%Y-%m-%d")

        if route.type == "domestic":
            return (
                f"https://flight.qunar.com/site/oneway_list.htm?"
                f"fromDeparture={route.depart_code}"
                f"&toDeparture={route.arrive_code}"
                f"&fromDate={travel_date}"
                f"&from=fi_home_search"
            )
        else:
            # 国际航班：使用不同的参数名
            return (
                f"https://flight.qunar.com/site/oneway_list.htm?"
                f"from={route.depart_code}"
                f"&to={route.arrive_code}"
                f"&fromDate={travel_date}"
                f"&type=international"
            )

    def extract_flights_js(self) -> str:
        """返回 Qunar 搜索结果提取 JS。

        在页面 DOM 中查找航班卡片并提取标准化数据。
        """
        return r"""
(function() {
  // 策略1: 查找标准航班列表项
  const cards = Array.from(
    document.querySelectorAll(
      ".air, .flight-item, .list-item, [class*=flightCard], [class*=flight-item], " +
      "[class*=air-list] > div, [class*=flightlist] > div"
    )
  ).filter(el => {
    const t = el.innerText || "";
    return t.match(/¥\d{3,}/) && t.length > 40;
  });

  if (cards.length === 0) {
    // 策略2: 更宽松的匹配
    const allDivs = Array.from(document.querySelectorAll("div"))
      .filter(d => {
        const t = (d.innerText || "").replace(/\s+/g, " ");
        return t.match(/¥\d{3,}/) && t.length > 50 && t.length < 500
          && t.match(/\d{2}:\d{2}/);
      });
    return JSON.stringify(extractFromCards(allDivs));
  }

  return JSON.stringify(extractFromCards(cards));
})();

function extractFromCards(cards) {
  return cards.slice(0, 30).map(el => {
    const t = (el.innerText || "").replace(/\s+/g, " ");

    // 航空公司名 + 航班号
    // 常见格式: "东方航空 MU5101" / "春秋航空 9C8812"
    const flightNoMatch = t.match(/([A-Z]{2}\d{3,4}[A-Z]?)|(\d[A-Z]\d{3,4})/);
    const flightNo = flightNoMatch ? flightNoMatch[0] : "";

    // 航空公司 — 取航班号前的文字
    let airline = "";
    if (flightNo) {
      const idx = t.indexOf(flightNo);
      const before = t.substring(Math.max(0, idx - 20), idx).trim();
      // 提取中文或英文航空名
      const airlineMatch = before.match(
        /([一-龥]{2,8}(?:航空|航)|(?:Air|China|Eastern|Southern|Spring)[A-Za-z ]{2,20})/
      );
      airline = airlineMatch ? airlineMatch[1] : before.split(" ").pop() || "";
    }

    // 时间
    const times = t.match(/(\d{2}:\d{2})/g) || [];
    const departTime = times[0] || "";
    const arriveTime = times.length >= 2 ? times[times.length - 1] : "";

    // 价格 — 取第一个 ¥数字
    const priceMatches = (t.match(/¥\s*(\d{3,}(?:,\d{3})*)/g) || [])
      .map(s => parseInt(s.replace(/[^\d]/g, ""), 10))
      .filter(n => n > 10);
    const price = priceMatches[0] || 0;
    const taxMatch = t.match(/(?:机建|燃油|税费?)\s*[¥￥]\s*(\d+)/);
    const tax = taxMatch ? parseInt(taxMatch[1], 10) : null;
    const totalPrice = tax ? price + tax : price;

    // 经停
    const stopsMatch = t.match(/(经停|中转)(\d+)?/);
    const stops = stopsMatch ? (parseInt(stopsMatch[2] || "1", 10)) : 0;
    const stopCities = [];
    const stopCityMatch = t.match(/(?:经停|中转)([一-龥]{2,4})/);
    if (stopCityMatch) stopCities.push(stopCityMatch[1]);

    // 行李额 — 关键字段
    const baggageMatch = t.match(
      /(?:免费|含)?(?:托运行李|行李)[：:]?\s*(\d+kg(?:\s*×\s*\d+)?)|(无免费(?:托运行李|行李额))|(\d+kg)/
    );
    let freeBaggage = false;
    let baggageWeight = "";
    let baggageDetail = "";

    if (baggageMatch) {
      if (baggageMatch[2]) {
        // "无免费托运行李"
        freeBaggage = false;
        baggageDetail = baggageMatch[2];
      } else {
        freeBaggage = true;
        baggageWeight = baggageMatch[1] || baggageMatch[3] || "";
        baggageDetail = baggageMatch[0];
      }
    }

    // 也检查更宽松的行李标记
    if (!baggageDetail) {
      const bgTag = t.match(/行李额[：:]?\s*([^¥\s]{2,15})/);
      if (bgTag) {
        baggageDetail = bgTag[1];
        freeBaggage = !/无/.test(baggageDetail);
        const kgMatch = baggageDetail.match(/(\d+kg(?:\s*×\s*\d+)?)/);
        if (kgMatch) baggageWeight = kgMatch[1];
      }
    }

    // 舱位
    const cabinMatch = t.match(/(经济舱|商务舱|头等舱|公务舱|超经)/);
    const cabinClass = cabinMatch ? cabinMatch[1] : "经济舱";

    // 预订链接
    const link = el.querySelector("a[href]");
    const bookingUrl = link ? link.href : (el.closest("a") ? el.closest("a").href : "");

    // 直飞检测
    const isDirect = /直飞/.test(t) || (stops === 0 && !/经停|中转/.test(t));

    return {
      airline: airline.trim(),
      flight_no: flightNo,
      depart_time: departTime,
      arrive_time: arriveTime,
      price: price,
      tax: tax,
      total_price: totalPrice,
      stops: stops,
      stop_cities: stopCities,
      free_baggage: freeBaggage,
      baggage_weight: baggageWeight,
      baggage_detail: baggageDetail,
      cabin_class: cabinClass,
      booking_url: bookingUrl,
    };
  });
}
"""
