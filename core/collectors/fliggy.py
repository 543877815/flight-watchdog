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
  // ---- step 0: expand all collapsed flight details ----
  // Click all "J_Btn_FlightDetail" buttons (Fliggy's detail expander)
  var detailBtns = document.querySelectorAll('[class*=J_Btn_FlightDetail], [class*=detail-btn], [class*=flight-detail]');
  for (var b = 0; b < detailBtns.length; b++) {
    try { detailBtns[b].click(); } catch(e) {}
  }
  // Also click plain elements whose text is exactly "航班详情"
  var allSpans = document.querySelectorAll('span, div');
  for (var e = 0; e < allSpans.length; e++) {
    var el = allSpans[e];
    var elText = (el.textContent || '').trim();
    if (elText === '航班详情') {
      try { el.click(); } catch(ex) {}
    }
  }

  // ---- selector detection ----
  var cards = document.querySelectorAll("[class*=J_FlightItem]:not([class*=Container])");
  if (cards.length < 5) {
    cards = document.querySelectorAll("[class*=flightItem]:not([class*=Container])");
  }
  if (cards.length < 5) {
    cards = document.querySelectorAll("[class*=flight-item]");
  }

  // ---- fallback: text-based card detection using textContent ----
  if (cards.length < 5) {
    var allDivs = document.querySelectorAll("div");
    var candidates = [];
    for (var i = 0; i < allDivs.length; i++) {
      var t = (allDivs[i].textContent || "").replace(/\s+/g, " ");
      if (t.match(/\d{2}:\d{2}/) && t.match(/[¥￥含税]\s*\d{3,}/) && t.length > 50 && t.length < 800) {
        candidates.push(allDivs[i]);
      }
    }
    cards = candidates;
  }

  var results = [];
  var seenKeys = {};
  var cardArray = [];
  for (var i = 0; i < cards.length; i++) { cardArray.push(cards[i]); }
  cardArray = cardArray.slice(0, 80);

  cardArray.forEach(function(card) {
    // ---- use textContent to include hidden/collapsed text ----
    var text = (card.textContent || card.innerText || "").replace(/\s+/g, " ");
    if (text.length < 40) return;

    // ---- price first (used as existence check) ----
    var priceMatch = text.match(/含税[¥￥](\d{3,})/) || text.match(/[¥￥]\s*(\d{3,})/);
    var price = priceMatch ? parseInt(priceMatch[1], 10) : 0;
    if (!price || price < 10) return;

    // ---- flight number(s) from text ----
    var allFlightNos = [];
    var fnRegex = /([A-Z]{2}\d{3,4}[A-Z]?)|(\d[A-Z]\d{3,4})/g;
    var fnm;
    while ((fnm = fnRegex.exec(text)) !== null) {
      var candidate = fnm[0];
      if (/^\d{2}:\d{2}$/.test(candidate)) continue;
      if (candidate.match(/^\d{4,}$/)) continue;
      allFlightNos.push(candidate);
    }

    // ---- flight number(s) from innerHTML (includes hidden/display:none elements) ----
    if (allFlightNos.length === 0) {
      var html = card.innerHTML || '';
      var htmlFnRegex = /([A-Z]{2}\d{3,4}[A-Z]?)/g;
      var hfm;
      while ((hfm = htmlFnRegex.exec(html)) !== null) {
        var candidate = hfm[1];
        // Exclude false positives: times, years, seat numbers
        if (/^\d{2}:\d{2}$/.test(candidate)) continue;
        if (/^(19|20)\d{2}$/.test(candidate)) continue; // year
        if (allFlightNos.indexOf(candidate) === -1) {
          allFlightNos.push(candidate);
        }
      }
    }

    // ---- flight number(s) from specific child elements ----
    if (allFlightNos.length === 0) {
      var fnEls = card.querySelectorAll('[class*=flight-no], [class*=flightNo], [class*=airline-no], [class*=fn]');
      for (var ei = 0; ei < fnEls.length; ei++) {
        var ft = (fnEls[ei].textContent || '').trim();
        var ftm = ft.match(/([A-Z]{2}\d{3,4}[A-Z]?)/);
        if (ftm && allFlightNos.indexOf(ftm[1]) === -1) {
          allFlightNos.push(ftm[1]);
        }
      }
    }

    var flightNo = allFlightNos[0] || "";

    // Dedup: skip duplicates
    var dedupKey = (flightNo || price + "_" + text.substring(0,30));
    if (seenKeys[dedupKey]) return;
    seenKeys[dedupKey] = true;

    // ---- airline: multiple strategies ----
    var airline = "";

    // Strategy 1: airline before flight number
    if (flightNo) {
      var idx = text.indexOf(flightNo);
      if (idx > 0) {
        var before = text.substring(Math.max(0, idx - 20), idx);
        var m = before.match(/([一-鿿]{2,8}(?:航空|航)?)/);
        airline = m ? m[1] : "";
        if (!airline) {
          var m2 = before.match(/([A-Za-z ]{3,20})\s*$/);
          airline = m2 ? m2[1].trim() : "";
        }
      }
    }

    // Strategy 2: "XX航空 等X家航司" pattern for connecting flights
    if (!airline) {
      var connMatch = text.match(/([一-鿿]{2,8}(?:航空|航)?)\s*等\d+家航司/);
      if (connMatch) {
        airline = connMatch[1] + "(中转)";
        // Try to find flight numbers in the expanded detail section
        if (!flightNo) {
          // The detail panel might have individual flight info after clicking
          var detailFlights = [];
          var detailFnRegex = /([A-Z]{2}\d{3,4}[A-Z]?)/g;
          var dfm;
          while ((dfm = detailFnRegex.exec(text)) !== null) {
            if (!/^\d{2}:\d{2}$/.test(dfm[1])) detailFlights.push(dfm[1]);
          }
          if (detailFlights.length > 0) {
            flightNo = detailFlights[0];
            allFlights = detailFlights.join(",");
          }
        }
      }
    }

    // Strategy 3: airline name standalone in text (for international airlines)
    if (!airline) {
      var airMatch = text.match(/([一-鿿]{2,8}(?:航空|航))\s/);
      airline = airMatch ? airMatch[1] : "";
    }
    if (!airline && flightNo) {
      // Look at the very beginning of the card text for airline name
      var first20 = text.substring(0, 40);
      var am = first20.match(/([一-鿿]{2,8}(?:航空|航)?)/);
      if (am && am[1].length >= 2 && !/[时分转机型]/.test(am[1])) {
        airline = am[1];
      }
    }

    // ---- times (first depart, last arrive) ----
    var times = text.match(/\d{2}:\d{2}/g) || [];
    var departTime = times[0] || "";
    var arriveTime = times.length >= 2 ? times[times.length - 1] : "";

    // ---- discount ----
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

    // ---- punctuality ----
    var punctMatch = text.match(/(\d+\.?\d*%)\s*准点?/);
    var punctuality = punctMatch ? punctMatch[1] : "";

    // ---- stops ----
    var stops = 0;
    var stopMatch2 = text.match(/(\d+)程航班/);
    if (stopMatch2) {
      stops = parseInt(stopMatch2[1], 10) - 1;
    } else if (text.match(/[经停]|[中转](?!型)/) || text.match(/转\s+[一-鿿]{2,4}/)) {
      stops = 1;
    }
    // If we have multiple flight numbers, that indicates stops
    if (allFlightNos.length > 1 && stops === 0) {
      stops = allFlightNos.length - 1;
    }

    // ---- baggage ----
    var freeBaggage = false;
    var baggageWeight = "";
    var baggageDetail = "";
    var bgPatterns = [
      /(免费托运行李[^\s]{0,20})/,
      /(含\d+kg行李)/i,
      /(无免费行李)/,
      /(行李额[^\s]{0,10})/,
      /(含托运行李[^\s]{0,20})/,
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
      var linkText = (links[k].textContent || links[k].innerText || "").trim();
      if (linkText === "订票" || linkText === "预订" || linkText === "选择航班" ||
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
