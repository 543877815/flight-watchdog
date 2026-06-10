"""飞猪 (sjipiao.fliggy.com) 机票采集器。

实测验证:
- 国内: /flight_search_result.htm + flight-item 选择器 (2026-06-10, 122条)
- 国际: /flight_search_result.htm + J_FlightItem 选择器 (2026-06-10, HKG-MEL 97条)
- **不要**使用 /ie/ 路径——会返回 404
- 直接 URL 导航即可，无需登录、无需表单交互
"""

from datetime import datetime
from urllib.parse import quote

from .base import BaseCollector
from data.models import RouteConfig
from data.cities import get_city_name


class FliggyCollector(BaseCollector):
    platform = "fliggy"

    def build_search_url(self, route: RouteConfig) -> str:
        """构建飞猪直搜 URL。

        国内+国际统一使用 /flight_search_result.htm（/ie/ 会导致 CDP 环境 404）。
        国际航线额外带 depCityName/arrCityName 用于页面标题展示。
        """
        travel_date = route.travel_date or datetime.now().strftime("%Y-%m-%d")
        trip_type = 1 if route.is_round_trip else 0

        base = "https://sjipiao.fliggy.com/flight_search_result.htm"
        params = (
            f"?tripType={trip_type}"
            f"&depCity={route.depart_code}"
            f"&arrCity={route.arrive_code}"
            f"&depDate={travel_date}"
        )
        if route.is_round_trip and route.return_date:
            params += f"&arrDate={route.return_date}"
        if route.type == "international":
            dep_name = get_city_name(route.depart_code, lang="zh")
            arr_name = get_city_name(route.arrive_code, lang="zh")
            params += f"&depCityName={quote(dep_name)}&arrCityName={quote(arr_name)}"

        return base + params

    def extract_flights_js(self) -> str:
        """返回飞猪搜索结果提取 JS。

        支持国内 (flight-item 短横线) 和国际 (J_FlightItem 驼峰) 两种 DOM 布局。
        所有中文字符使用 unicode escape 保证 browser-harness stdin pipe 兼容。
        """
        return r"""
(function() {
  // ---- selector detection ----
  var cards = document.querySelectorAll("[class*=J_FlightItem]:not([class*=Container])");
  if (cards.length < 5) {
    cards = document.querySelectorAll("[class*=flightItem]:not([class*=Container])");
  }
  if (cards.length < 5) {
    cards = document.querySelectorAll("[class*=flight-item]");
  }

  // ---- fallback: text-based card detection ----
  if (cards.length < 5) {
    var allDivs = document.querySelectorAll("div");
    var candidates = [];
    for (var i = 0; i < allDivs.length; i++) {
      var t = (allDivs[i].innerText || "").replace(/\s+/g, " ");
      if (t.match(/\d{2}:\d{2}/) && t.match(/[¥￥含税]\s*\d{3,}/) && t.length > 50 && t.length < 600) {
        candidates.push(allDivs[i]);
      }
    }
    cards = candidates;
  }

  var results = [];
  var seenFlightNos = {};
  var cardArray = [];
  for (var i = 0; i < cards.length; i++) { cardArray.push(cards[i]); }
  cardArray = cardArray.slice(0, 80);

  cardArray.forEach(function(card) {
    var text = (card.innerText || "").replace(/\s+/g, " ");
    if (text.length < 40) return;

    // ---- flight number ----
    var fnMatch = text.match(/([A-Z0-9]{2}\d{3,4}[A-Z]?)/);
    var flightNo = fnMatch ? fnMatch[1] : "";

    // Dedup: skip duplicate flight numbers within same batch
    if (flightNo && seenFlightNos[flightNo]) return;
    if (flightNo) seenFlightNos[flightNo] = true;

    // ---- airline ----
    var airline = "";
    if (flightNo) {
      var idx = text.indexOf(flightNo);
      var before = text.substring(Math.max(0, idx - 15), idx);
      var m = before.match(/([一-鿿]{2,8}(?:航空|航)?)/);
      airline = m ? m[1] : "";
      if (!airline) {
        var m2 = before.match(/([A-Za-z ]{3,20})\s*$/);
        airline = m2 ? m2[1].trim() : "";
      }
    }

    // ---- times ----
    var times = text.match(/\d{2}:\d{2}/g) || [];
    var departTime = times[0] || "";
    var arriveTime = times.length >= 2 ? times[times.length - 1] : "";

    // ---- price: domestic "¥580" or international "含税￥4664" ----
    var priceMatch = text.match(/含税[¥￥](\d{3,})/);
    if (!priceMatch) {
      priceMatch = text.match(/[¥￥]\s*(\d{3,})/);
    }
    var price = priceMatch ? parseInt(priceMatch[1], 10) : 0;

    // ---- discount (domestic only) ----
    var discountMatch = text.match(/(\d+\.?\d*折)/);
    var discount = discountMatch ? discountMatch[1] : "";

    // ---- aircraft ----
    var acMatch = text.match(/([大中小]型机)\s*(\d{3})?/);
    var aircraft = acMatch ? acMatch[0] : "";

    // ---- duration ----
    var durMatch = text.match(/(约?\d+小时\d{0,2}分?)/);
    var duration = durMatch ? durMatch[1] : "";

    // ---- airports ----
    var apPattern = /([一-鿿]{2,6}国际机场T?\d?)/g;
    var airports = [];
    var ap;
    while ((ap = apPattern.exec(text)) !== null) {
      airports.push(ap[1]);
    }
    var depAirport = airports[0] || "";
    var arrAirport = airports[1] || "";

    // ---- punctuality (domestic) ----
    var punctMatch = text.match(/(\d+\.?\d*%)\s*准点?/);
    var punctuality = punctMatch ? punctMatch[1] : "";

    // ---- stops ----
    var stops = 0;
    var stopMatch1 = text.match(/[经停]|[中转](?!型)/);
    var stopMatch2 = text.match(/(\d+)程航班/);
    if (stopMatch2) {
      var n = parseInt(stopMatch2[1], 10);
      stops = n > 0 ? n - 1 : 1;
    } else if (stopMatch1) {
      stops = 1;
    }

    // ---- baggage ----
    var freeBaggage = false;
    var baggageWeight = "";
    var baggageDetail = "";
    var bgPatterns = [
      /(免费托运行李[^\s]{0,10})/,
      /(含\d+kg行李)/i,
      /(无免费行李)/,
      /(行李额[^\s]{0,10})/,
    ];
    for (var j = 0; j < bgPatterns.length; j++) {
      var bm = text.match(bgPatterns[j]);
      if (bm) {
        baggageDetail = bm[1];
        freeBaggage = !/[无免费]/.test(baggageDetail);
        var kgMatch = baggageDetail.match(/(\d+kg)/i);
        if (kgMatch) baggageWeight = kgMatch[1];
        break;
      }
    }

    // ---- cabin class ----
    var cabinMatch = text.match(/(经济舱|商务舱|头等舱|公务舱)/);
    var cabinClass = cabinMatch ? cabinMatch[1] : "经济舱";

    // ---- booking link ----
    var bookingUrl = "";
    var links = card.querySelectorAll("a");
    for (var k = 0; k < links.length; k++) {
      var href = links[k].href || "";
      var linkText = (links[k].innerText || "").trim();
      if (linkText === "订票" || linkText === "预订" ||
          href.indexOf("order") >= 0 || href.indexOf("booking") >= 0 ||
          href.indexOf("ticket") >= 0) {
        bookingUrl = href;
        break;
      }
    }

    results.push({
      airline: airline,
      flight_no: flightNo,
      depart_time: departTime,
      arrive_time: arriveTime,
      price: price,
      total_price: price,
      discount: discount,
      aircraft: aircraft,
      duration: duration,
      dep_airport: depAirport,
      arr_airport: arrAirport,
      punctuality: punctuality,
      stops: stops,
      free_baggage: freeBaggage,
      baggage_weight: baggageWeight,
      baggage_detail: baggageDetail,
      cabin_class: cabinClass,
      booking_url: bookingUrl,
    });
  });

  return JSON.stringify(results);
})();
"""
