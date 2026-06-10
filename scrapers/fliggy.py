"""飞猪 (sjipiao.fliggy.com) 机票爬虫。

验证通过 2026-06-10: 直接 URL 导航即可获取搜索结果，无需登录、无需表单交互。
"""

import json
from datetime import datetime

from .base import BaseScraper, RouteConfig, FlightResult


# IATA city codes for fliggy
CITY_CODES = {
    "SHA": "上海", "BJS": "北京", "PEK": "北京", "PKX": "北京",
    "CAN": "广州", "SZX": "深圳", "CTU": "成都",
    "TYO": "东京", "NRT": "东京", "HND": "东京",
    "OSA": "大阪", "ICN": "首尔", "BKK": "曼谷",
    "SIN": "新加坡", "HKG": "香港",
}


class FliggyScraper(BaseScraper):
    platform = "fliggy"

    def build_search_url(self, route: RouteConfig) -> str:
        """构建飞猪直搜 URL。

        URL 模式: https://sjipiao.fliggy.com/flight_search_result.htm
          ?tripType=0         (0=单程, 1=往返)
          &depCity={IATA}
          &arrCity={IATA}
          &depDate={YYYY-MM-DD}
        """
        travel_date = route.travel_date or datetime.now().strftime("%Y-%m-%d")
        return (
            f"https://sjipiao.fliggy.com/flight_search_result.htm"
            f"?tripType=0"
            f"&depCity={route.depart_code}"
            f"&arrCity={route.arrive_code}"
            f"&depDate={travel_date}"
        )

    def extract_flights_js(self) -> str:
        """返回飞猪搜索结果提取 JS（纯 ASCII unicode escape，无编码问题）。"""
        return r"""
(function() {
  var cards = document.querySelectorAll("[class*=flight-item]");
  var results = [];

  cards.forEach(function(card) {
    var text = (card.innerText || "").replace(/\s+/g, " ");
    if (!text.match(/\d{2}:\d{2}/)) return;
    if (text.length < 50) return;

    // Flight number: CZ8900, MU5101, 3U2096, 9C8812
    var flightNoMatch = text.match(/([A-Z0-9]{2}\d{3,4}[A-Z]?)/);
    var flightNo = flightNoMatch ? flightNoMatch[1] : "";

    // Airline: text immediately before flight number
    var airline = "";
    if (flightNo) {
      var idx = text.indexOf(flightNo);
      var before = text.substring(Math.max(0, idx - 12), idx);
      var m = before.match(/([A-Za-z一-龥]{2,8})\s*$/);
      airline = m ? m[1] : "";
      // Clean: remove non-airline text
      if (/[机型时分]/.test(airline)) airline = "";
    }

    // Times - first two HH:MM
    var times = text.match(/\d{2}:\d{2}/g) || [];
    var departTime = times[0] || "";
    var arriveTime = times[1] || "";

    // Price: currency symbol + digits
    var priceMatch = text.match(/[¥￥]\s*(\d{3,})/);
    var price = priceMatch ? parseInt(priceMatch[1], 10) : 0;

    // Discount: "2.8折" etc.
    var discountMatch = text.match(/(\d+\.?\d*折)/);
    var discount = discountMatch ? discountMatch[1] : "";

    // Aircraft: 大型机/中型机/小型机 + model
    var aircraftMatch = text.match(/([大中小]型机)\s*(\d{3})?/);
    var aircraft = aircraftMatch ? aircraftMatch[0] : "";

    // Duration
    var durationMatch = text.match(/(约?\d+小时\d{0,2}分?)/);
    var duration = durationMatch ? durationMatch[1] : "";

    // Airports - extract Chinese airport names
    var airportPattern = /([一-龥]{2,4}国际机场T?\d?)/g;
    var airports = [];
    var ap;
    while ((ap = airportPattern.exec(text)) !== null) {
      airports.push(ap[1]);
    }
    var depAirport = airports[0] || "";
    var arrAirport = airports[1] || "";

    // On-time rate
    var punctMatch = text.match(/(\d+\.?\d*%)\s*准点?/);
    var punctuality = punctMatch ? punctMatch[1] : "";

    // Stops: only match when explicitly stated (not false positive from 中型机)
    var stopMatch = text.match(/[经停]|[中转](?!型)/);
    var stops = stopMatch ? 1 : 0;

    // Baggage: search for free baggage indicators
    // Common phrases: 免费托运行李, 含行李额, 无免费行李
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

    // Cabin class
    var cabinMatch = text.match(/(经济舱|商务舱|头等舱|公务舱)/);
    var cabinClass = cabinMatch ? cabinMatch[1] : "经济舱";

    // Booking link: "订票" button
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
    // Fallback: last link in card
    if (!bookingUrl && links.length > 0) {
      bookingUrl = links[links.length - 1].href;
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
