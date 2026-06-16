"""携程 (flights.ctrip.com) 机票采集器。

URL pattern (user-verified):
  oneway:  …/online/list/oneway-sha-can?depdate=2026-06-18&cabin=y_s_c_f&adult=1&child=0&infant=0
  round:   …/online/list/round-sha-can?depdate=2026-06-18_2026-06-21&cabin=y_s_c_f&adult=1&child=0&infant=0
"""

from datetime import datetime

from .base import BaseCollector
from data.models import RouteConfig


class CtripCollector(BaseCollector):
    platform = "ctrip"

    def build_search_url(self, route: RouteConfig) -> str:
        """构建携程搜索 URL。"""
        travel_date = route.travel_date or datetime.now().strftime("%Y-%m-%d")
        dep_iata = route.depart_code.lower()
        arr_iata = route.arrive_code.lower()

        if route.is_round_trip and route.return_date:
            trip_type = "round"
            depdate = f"{travel_date}_{route.return_date}"
        else:
            trip_type = "oneway"
            depdate = travel_date

        return (
            f"https://flights.ctrip.com/online/list/"
            f"{trip_type}-{dep_iata}-{arr_iata}"
            f"?depdate={depdate}"
            f"&cabin=y_s_c_f&adult=1&child=0&infant=0"
        )

    def extract_flights_js(self) -> str:
        """返回携程搜索结果提取 JS。

        Ctrip uses React; DOM selectors may vary. Use multi-strategy detection.
        """
        return r"""
(function() {
  // ---- Strategy 1: try known Ctrip selectors ----
  var selectors = [
    "[class*=flight-item]", "[class*=FlightItem]",
    "[class*=flight-box]", "[class*=FlightBox]",
    "[class*=airline-item]", "[class*=AirlineItem]",
    "[class*=list-item]", "[class*=ListItem]",
    "[class*=card]", "[class*=Card]",
    "[class*=product]", "[class*=Product]",
  ];

  var cards = [];
  for (var s = 0; s < selectors.length; s++) {
    var els = document.querySelectorAll(selectors[s]);
    if (els.length >= 5) {
      cards = Array.from(els);
      break;
    }
  }

  // ---- Strategy 2: text-based fallback ----
  if (cards.length < 5) {
    var allDivs = document.querySelectorAll("div");
    var seen = [];
    for (var i = 0; i < allDivs.length; i++) {
      var t = (allDivs[i].textContent || "").replace(/\s+/g, " ");
      if (t.match(/[¥￥]\s*\d{3,}/) && t.match(/\d{2}:\d{2}/) && t.length > 60 && t.length < 800) {
        // Avoid nested: skip if parent is already in the list
        var parent = allDivs[i].parentElement;
        var skip = false;
        while (parent) {
          if (seen.indexOf(parent) >= 0) { skip = true; break; }
          parent = parent.parentElement;
        }
        if (!skip) {
          seen.push(allDivs[i]);
          cards.push(allDivs[i]);
        }
      }
    }
    cards = cards.slice(0, 60);
  }

  var results = [];
  var seenKeys = {};

  cards.forEach(function(card) {
    var text = (card.textContent || card.innerText || "").replace(/\s+/g, " ");
    if (text.length < 40) return;

    // ---- price ----
    var priceMatches = (text.match(/[¥￥]\s*(\d{3,}(?:,\d{3})*)/g) || [])
      .map(function(s) { return parseInt(s.replace(/[^\d]/g, ""), 10); })
      .filter(function(n) { return n > 10; });
    var price = priceMatches[0] || 0;
    if (!price || price < 10) return;

    // ---- flight number ----
    var allFlightNos = [];
    var fnRegex = /([A-Z]{2}\d{3,4}[A-Z]?)|(\d[A-Z]\d{3,4})/g;
    var fnm;
    while ((fnm = fnRegex.exec(text)) !== null) {
      var c = fnm[0];
      if (/^\d{2}:\d{2}$/.test(c)) continue;
      if (/^\d{4,}$/.test(c)) continue;
      allFlightNos.push(c);
    }
    var flightNo = allFlightNos[0] || "";

    // Dedup
    var dedupKey = flightNo || (price + "_" + text.substring(0, 40));
    if (seenKeys[dedupKey]) return;
    seenKeys[dedupKey] = true;

    // ---- airline ----
    var airline = "";
    if (flightNo) {
      var idx = text.indexOf(flightNo);
      if (idx > 0) {
        var before = text.substring(Math.max(0, idx - 25), idx);
        var m = before.match(/([一-鿿]{2,8}(?:航空|航)(?:[｜|][一-鿿]{2,8}(?:航空|航))?)/);
        if (m) airline = m[1];
        if (!airline) {
          var m2 = before.match(/([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})\s*$/);
          if (m2) airline = m2[1];
        }
      }
    }
    if (!airline) {
      var airMatch = text.match(/([一-鿿]{2,8}(?:航空|航))/);
      if (airMatch) airline = airMatch[1];
    }

    // ---- times ----
    var timeRegex = /(\d{2}:\d{2})/g;
    var allTimes = [];
    var tm;
    while ((tm = timeRegex.exec(text)) !== null) {
      allTimes.push(tm[1]);
    }
    var departTime = allTimes[0] || "";
    var arriveTime = allTimes.length >= 2 ? allTimes[allTimes.length - 1] : "";

    // ---- duration ----
    var duration = "";
    var durationMinutes = 0;
    var durMatch = text.match(/(\d+)h(\d+)m?/i);
    if (!durMatch) durMatch = text.match(/(\d+)时(\d+)?分?/);
    if (durMatch) {
      var dh = parseInt(durMatch[1], 10) || 0;
      var dm = parseInt(durMatch[2], 10) || 0;
      durationMinutes = dh * 60 + dm;
      duration = dh + "h" + (dm > 0 ? dm + "m" : "");
    }

    // ---- day offset: +N天 ----
    var dayOffset = 0;
    var ndMatches = text.match(/\+(\d+)天/g);
    if (ndMatches) {
      for (var nd = 0; nd < ndMatches.length; nd++) {
        var d = parseInt(ndMatches[nd].match(/\d+/)[0], 10);
        if (d > dayOffset) dayOffset = d;
      }
    }

    // ---- stops ----
    var stops = 0;
    if (text.indexOf("中转") >= 0 || text.indexOf("经停") >= 0 || text.indexOf("转机") >= 0) {
      stops = 1;
      var stopsMatch = text.match(/(\d)程/);
      if (stopsMatch) stops = parseInt(stopsMatch[1], 10) - 1;
    }

    // ---- baggage ----
    var freeBaggage = false;
    var baggageWeight = "";
    var baggageDetail = "";
    if (/免费托运行李/.test(text) || /含\d+kg/.test(text) || /免费行李/.test(text)) {
      freeBaggage = true;
      var kgMatch = text.match(/(\d+)kg/i);
      if (kgMatch) baggageWeight = kgMatch[1] + "kg";
      baggageDetail = "含托运行李";
    } else if (/无免费行李|无免费托运|不含托运|无行李/.test(text)) {
      freeBaggage = false;
      baggageDetail = "无免费行李";
    } else if (flightNo) {
      var budgetCodes = ['9C','PN','GS','8L','G5','KN','EU','AQ','DR','NS'];
      var code = flightNo.substring(0,2).toUpperCase();
      if (budgetCodes.indexOf(code) >= 0) {
        freeBaggage = false;
        baggageDetail = code + " inferred: budget";
      } else if (/^[A-Z]{2}$/.test(code)) {
        freeBaggage = true;
        baggageDetail = code + " inferred: full-service";
      }
    }

    // ---- cabin ----
    var cabinMatch = text.match(/(经济舱|商务舱|头等舱|公务舱|超经|超级经济舱)/);
    var cabinClass = cabinMatch ? cabinMatch[1] : "经济舱";

    // ---- booking link ----
    var bookingUrl = "";
    var links = card.querySelectorAll("a");
    for (var k = 0; k < links.length; k++) {
      var href = links[k].href || "";
      if (href.indexOf("ctrip.com") >= 0 && href.length > 60) {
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
      stops: stops,
      duration: duration,
      duration_minutes: durationMinutes,
      day_offset: dayOffset,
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
