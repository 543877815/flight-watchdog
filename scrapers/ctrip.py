"""携程 (flights.ctrip.com) 机票爬虫。"""

import json
from datetime import datetime

from .base import BaseScraper, RouteConfig, FlightResult


class CtripScraper(BaseScraper):
    platform = "ctrip"

    def build_search_url(self, route: RouteConfig) -> str:
        """构建携程搜索 URL。"""
        travel_date = route.travel_date or datetime.now().strftime("%Y-%m-%d")

        if route.type == "domestic":
            base = "https://flights.ctrip.com/international/search/domestic"
        else:
            base = "https://flights.ctrip.com/international/search"

        return (
            f"{base}?"
            f"dcity={route.depart_code}"
            f"&acity={route.arrive_code}"
            f"&ddate={travel_date}"
            f"&adult=1&child=0&infant=0"
        )

    def extract_flights_js(self) -> str:
        """返回携程搜索结果提取 JS。"""
        return r"""
(function() {
  // 策略1: 精确选择器
  const selectors = [
    ".flight-item",
    ".airline-item",
    "[class*=flightCard]",
    "[class*=flight-box]",
    ".list-box > div",
    "[class*=searchResult] .item",
    "[class*=result-item]",
  ];

  let cards = [];
  for (const sel of selectors) {
    try {
      const found = Array.from(document.querySelectorAll(sel));
      if (found.length >= 2) { cards = found; break; }
    } catch(e) {}
  }

  // 策略2: 宽松匹配
  if (cards.length === 0) {
    cards = Array.from(document.querySelectorAll("div"))
      .filter(d => {
        const t = (d.innerText || "").replace(/\s+/g, " ");
        return t.match(/¥\d{3,}/) && t.match(/\d{2}:\d{2}/)
          && t.length > 60 && t.length < 600
          && d.children.length >= 3;
      });
  }

  if (cards.length === 0) {
    return JSON.stringify([]);
  }

  return JSON.stringify(extractCtripFlights(cards));
})();

function extractCtripFlights(cards) {
  return cards.slice(0, 30).map(el => {
    const t = (el.innerText || "").replace(/\s+/g, " ");

    // 先清理：移除千位分隔数字和评论数，防止渗入价格匹配
    const cleaned = t
      .replace(/\d{1,3}(?:,\d{3})+/g, "")   // "1,234"
      .replace(/\d+条[点评]/g, "")
      .replace(/\d+人[员]/g, "");

    // 航班号: MU5101 / CA1831 / 3U8812
    const flightNoMatch = t.match(/([A-Z]{2}\d{3,4}[A-Z]?)|(\d[A-Z]\d{3,4})/);
    const flightNo = flightNoMatch ? flightNoMatch[0] : "";

    // 航空公司
    let airline = "";
    if (flightNo) {
      const idx = t.indexOf(flightNo);
      const before = t.substring(Math.max(0, idx - 25), idx).trim();
      const airlineMatch = before.match(
        /([一-龥]{2,8}(?:航空|航|线)|(?:China|Air|Eastern|Southern|Spring|Hainan|Shenzhen|Xiamen)[A-Za-z ]{2,20})/
      );
      airline = airlineMatch ? airlineMatch[1] : before.split(/[\s,，]+/).pop() || "";
    }

    // 时间: 支持 "08:30" 和 "8:30" 格式，取前两个
    const times = t.match(/(\d{1,2}:\d{2})/g) || [];
    const departTime = times[0] || "";
    const arriveTime = times.length >= 2 ? times[times.length - 1] : "";

    // 价格（在清理后的文本中匹配）
    const priceMatches = (cleaned.match(/¥\s*(\d{3,}(?:,\d{3})*)/g) || [])
      .map(s => parseInt(s.replace(/[^\d]/g, ""), 10))
      .filter(n => n > 10 && n < 999999);
    // 取最小的合理价格作为票价
    const price = priceMatches.length > 0 ? Math.min(...priceMatches) : 0;
    // 总价通常是卡中最显眼的价格（最大的 ¥数字）
    const totalPrice = priceMatches.length > 0
      ? priceMatches.reduce((a, b) => a > b ? a : b, 0)
      : 0;

    // 税费
    const taxMatch = t.match(/(?:机建[燃油]*|税费?)[：:]*\s*[¥￥]\s*(\d+)/);
    const tax = taxMatch ? parseInt(taxMatch[1], 10) : (
      totalPrice > price ? totalPrice - price : null
    );

    // 经停
    const stopsMatch = t.match(/(经停|中转|转机)(\d+)?/);
    const stops = stopsMatch ? (parseInt(stopsMatch[2] || "1", 10)) : 0;

    // 经停城市
    const stopCities = [];
    const stopCityRegex = /(?:经停|中转|转机)([一-龥]{2,6}(?:[，,][一-龥]{2,6})*)/g;
    let sm;
    while ((sm = stopCityRegex.exec(t)) !== null) {
      stopCities.push(...sm[1].split(/[，,]/));
    }

    // 行李额
    const baggagePatterns = [
      /(?:免费|含)(?:托运)?行李[：:]?\s*(\d+kg(?:\s*×\s*\d+)?)/,
      /行李额[：:]?\s*(\d+kg(?:\s*[×xX]\s*\d+)?)/,
      /(无免费(?:托运行李|行李额))/,
      /(\d+kg)\s*(?:免费)?/,
    ];

    let freeBaggage = false;
    let baggageWeight = "";
    let baggageDetail = "";

    for (const pattern of baggagePatterns) {
      const match = t.match(pattern);
      if (match) {
        if (match[0].includes("无免费")) {
          freeBaggage = false;
          baggageDetail = match[0];
        } else {
          freeBaggage = true;
          baggageWeight = match[1] || "";
          baggageDetail = match[0];
        }
        break;
      }
    }

    // 行李图标检测（有些网站用 CSS class 表示）
    const baggageIcon = el.querySelector("[class*=baggage], [class*=luggage], [class*=行李]");
    if (!baggageDetail && baggageIcon) {
      const iconText = baggageIcon.innerText || "";
      if (!/无/.test(iconText)) {
        freeBaggage = true;
        baggageDetail = iconText.trim();
        const kgMatch = iconText.match(/(\d+kg(?:\s*×\s*\d+)?)/);
        if (kgMatch) baggageWeight = kgMatch[1];
      }
    }

    // 舱位
    const cabinMatch = t.match(/(经济舱|商务舱|头等舱|公务舱|超经|超级经济舱|明珠经济舱)/);
    const cabinClass = cabinMatch ? cabinMatch[1] : "经济舱";

    // 预订链接
    let bookingUrl = "";
    // 优先查找卡片内的链接
    const link = el.querySelector("a[href*='booking'], a[href*='flight']");
    if (link) {
      bookingUrl = link.href;
    } else {
      // 最近的父级链接
      const parentLink = el.closest("a[href]");
      if (parentLink) bookingUrl = parentLink.href;
    }

    // 直飞判断
    const isDirect = /直飞/.test(t) || (stops === 0 && !/经停|中转|转机/.test(t));

    return {
      airline: airline.trim(),
      flight_no: flightNo,
      depart_time: departTime,
      arrive_time: arriveTime,
      price: price || totalPrice,
      tax: tax,
      total_price: totalPrice || price,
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
