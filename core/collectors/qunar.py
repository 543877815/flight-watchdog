"""去哪儿 (flight.qunar.com) 机票采集器。

URL pattern (user-verified):
  domestic:   …/oneway_list.htm?searchDepartureAirport=上海&searchArrivalAirport=深圳
              &searchDepartureTime=2026-06-15&searchArrivalTime=2026-06-18
              &nextNDays=0&startSearch=true&fromCode=SHA&toCode=SZX
              &from=flight_dom_search&lowestPrice=null
  international: expected similar but with different `from=` value
"""

from datetime import datetime
from urllib.parse import quote

from .base import BaseCollector
from data.models import RouteConfig
from data.cities import get_city_name


class QunarCollector(BaseCollector):
    platform = "qunar"

    def build_search_url(self, route: RouteConfig) -> str:
        """构建去哪儿搜索 URL。"""
        travel_date = route.travel_date or datetime.now().strftime("%Y-%m-%d")
        depart_name = get_city_name(route.depart_code, lang="zh")
        arrive_name = get_city_name(route.arrive_code, lang="zh")

        # Default arrival time = departure + 3 days (Qunar requires it even for one-way)
        from datetime import timedelta
        arr_date = route.return_date or (
            datetime.strptime(travel_date, "%Y-%m-%d") + timedelta(days=3)
        ).strftime("%Y-%m-%d")

        if route.type == "domestic":
            page = "oneway_list.htm"
        else:
            page = "oneway_list_inter.htm"

        params = (
            f"?searchDepartureAirport={quote(depart_name)}"
            f"&searchArrivalAirport={quote(arrive_name)}"
            f"&searchDepartureTime={travel_date}"
            f"&searchArrivalTime={arr_date}"
            f"&nextNDays=0"
            f"&startSearch=true"
            f"&fromCode={route.depart_code}"
            f"&toCode={route.arrive_code}"
            f"&from=flight_dom_search"
            f"&lowestPrice=null"
        )
        return f"https://flight.qunar.com/site/{page}" + params

    def extract_flights_js(self) -> str:
        """返回 Qunar 搜索结果提取 JS。

        实测 DOM (2026-06): 航班卡片 = DIV.b-airfly
        innerText 用换行分隔: "春秋航空\n9C8955空客321(中)\n21:40\n\n虹桥机场T1\n\n2h35m\n+1天\n00:15\n\n宝安机场T3\n\n¥\n852"
        """
        return r"""
(function() {
  var cards = document.querySelectorAll(".b-airfly");
  if (cards.length < 5) {
    cards = document.querySelectorAll("[class*=airfly]");
  }

  var results = [];
  var seenKeys = {};

  Array.from(cards).slice(0, 80).forEach(function(card) {
    // innerText preserves newline structure but excludes hidden elements
    var rawText = (card.innerText || "").replace(/\s+/g, " ");
    if (rawText.length < 30) return;

    // ---- price: ¥ may be on a different line than digits ----
    var priceMatches = (rawText.match(/[¥￥]\s*(\d{3,}(?:,\d{3})*)/g) || [])
      .map(function(s) { return parseInt(s.replace(/[^\d]/g, ""), 10); })
      .filter(function(n) { return n > 10; });
    // Take max price (first match may be promo/trial price)
    var price = priceMatches.length > 0 ? Math.max.apply(null, priceMatches) : 0;
    if (!price || price < 200) return;  // skip promo/trial prices below CNY 200

    // ---- airline + flight_no ----
    // After join: "春秋航空 9C8955空客321(中) 21:40 ..."
    var airline = "";
    var flightNo = "";
    var airFnMatch = rawText.match(
      /([一-鿿]{2,8}(?:航空|航)(?:[｜|][一-鿿]{2,8}(?:航空|航))?)\s*([A-Za-z0-9]{4,6})/
    );
    if (airFnMatch) {
      airline = airFnMatch[1];
      flightNo = airFnMatch[2];
    }
    // Fallback: generic flight number regex
    if (!flightNo) {
      var fnRegex = /([A-Z]{2}\d{3,4}[A-Z]?)|(\d[A-Z]\d{3,4})/g;
      var fnm, fns = [];
      while ((fnm = fnRegex.exec(rawText)) !== null) {
        var c = fnm[0];
        if (/^\d{2}:\d{2}$/.test(c)) continue;
        fns.push(c);
      }
      flightNo = fns[0] || "";
      if (!airline && flightNo) {
        var idx = rawText.indexOf(flightNo);
        if (idx > 0) {
          var before = rawText.substring(Math.max(0, idx - 25), idx);
          var m = before.match(/([一-鿿]{2,8}(?:航空|航)(?:[｜|][一-鿿]{2,8}(?:航空|航))?)/);
          if (m) airline = m[1];
        }
      }
    }

    // Dedup
    var dedupKey = flightNo || (price + "_" + rawText.substring(0, 40));
    if (seenKeys[dedupKey]) return;
    seenKeys[dedupKey] = true;

    // ---- times ----
    var timeRegex = /(\d{2}:\d{2})/g;
    var allTimes = [];
    var tm;
    while ((tm = timeRegex.exec(rawText)) !== null) {
      allTimes.push(tm[1]);
    }
    var departTime = allTimes[0] || "";
    var arriveTime = allTimes.length >= 2 ? allTimes[allTimes.length - 1] : "";

    // ---- duration: "2h35m" format ----
    var duration = "";
    var durationMinutes = 0;
    var durMatch = rawText.match(/(\d+)h(\d+)m?/);
    if (durMatch) {
      var dh = parseInt(durMatch[1], 10) || 0;
      var dm = parseInt(durMatch[2], 10) || 0;
      durationMinutes = dh * 60 + dm;
      duration = dh + "h" + (dm > 0 ? dm + "m" : "");
    }

    // ---- day offset: +N天 ----
    var dayOffset = 0;
    var ndMatches = rawText.match(/\+(\d+)天/g);
    if (ndMatches) {
      for (var nd = 0; nd < ndMatches.length; nd++) {
        var d = parseInt(ndMatches[nd].match(/\d+/)[0], 10);
        if (d > dayOffset) dayOffset = d;
      }
    }

    // ---- aircraft ----
    var acMatch = rawText.match(/(?:空客|波音)?\d{3,4}(?:-[^\s]{0,10})?/);
    if (!acMatch) acMatch = rawText.match(/(空客\d{3}[^\s]{0,8})/);
    var aircraft = acMatch ? acMatch[0] : "";

    // ---- stops (multiple detection strategies) ----
    var stops = 0;
    // Strategy 1: explicit "中转/经停" text
    if (rawText.indexOf("中转") >= 0 || rawText.indexOf("经停") >= 0) {
      stops = 1;
      var stopsMatch = rawText.match(/(\d)程/);
      if (stopsMatch) stops = parseInt(stopsMatch[1], 10) - 1;
    }
    // Strategy 2: multiple flight numbers in text = connecting flight
    if (stops === 0) {
      var allFNs = rawText.match(/([A-Z]{2}\d{3,4}[A-Z]?)|(\d[A-Z]\d{3,4})/g) || [];
      if (allFNs.length >= 2) stops = 1;
    }
    // Strategy 3: duration > 6h for domestic short-haul = likely connecting
    if (stops === 0 && durationMinutes > 360) {
      stops = 1;
    }

    // ---- baggage ----
    var freeBaggage = false;
    var baggageWeight = "";
    var baggageDetail = "";
    if (/免费托运行李/.test(rawText) || /含\d+kg/.test(rawText)) {
      freeBaggage = true;
      var kgMatch = rawText.match(/(\d+)kg/);
      if (kgMatch) baggageWeight = kgMatch[1] + "kg";
      baggageDetail = "含托运行李";
    } else if (/无免费行李|无免费托运|不含托运/.test(rawText)) {
      freeBaggage = false;
      baggageDetail = "无免费行李";
    } else {
      // Infer from airline code
      var budgetCodes = ['9C','PN','GS','8L','G5','KN','EU','AQ','DR','NS'];
      if (flightNo) {
        var code = flightNo.substring(0,2).toUpperCase();
        if (budgetCodes.indexOf(code) >= 0) {
          freeBaggage = false;
          baggageDetail = code + " inferred: budget";
        } else if (/^[A-Z]{2}$/.test(code)) {
          freeBaggage = true;
          baggageDetail = code + " inferred: full-service";
        }
      }
    }

    // ---- cabin ----
    var cabinMatch = rawText.match(/(经济舱|商务舱|头等舱|公务舱)/);
    var cabinClass = cabinMatch ? cabinMatch[1] : "经济舱";

    // ---- booking link: Qunar cards have no <a> tags, use search page URL ----
    var bookingUrl = window.location.href;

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
      aircraft: aircraft,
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
