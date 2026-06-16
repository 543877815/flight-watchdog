"""同程 (ly.com) 机票采集器。

URL pattern: /flights/itinerary/oneway/{DEP}-{ARR}?date={YYYY-MM-DD}
Nuxt.js SSR — primary data in window.__NUXT__.state.book1.flightLists.
DOM also populated for direct flights with .flight-item cards.

Explored & verified: 2026-06-16, SHA-PEK route.
"""

from datetime import datetime
from urllib.parse import quote

from .base import BaseCollector
from data.models import RouteConfig
from data.cities import get_city_name


class TongchengCollector(BaseCollector):
    platform = "tongcheng"

    def build_search_url(self, route: RouteConfig) -> str:
        """构建同程搜索 URL。

        国内: /flights/itinerary/oneway/{DEP}-{ARR}?date=... (Nuxt SSR)
        国际: /iflight/book1.html?para=DEP*ARR*DATE**OW*1_0_0*Y|S|C|F
        """
        from data.cities import get_platform_code
        travel_date = route.travel_date or datetime.now().strftime("%Y-%m-%d")
        dep_code = get_platform_code("tongcheng", route.depart_code)
        arr_code = get_platform_code("tongcheng", route.arrive_code)
        dep_name = get_city_name(dep_code, lang="zh")
        arr_name = get_city_name(arr_code, lang="zh")

        if route.type == "domestic":
            url = (
                f"https://www.ly.com/flights/itinerary/oneway/"
                f"{dep_code}-{arr_code}"
                f"?date={travel_date}"
            )
            if dep_name:
                url += f"&from={quote(dep_name)}"
            if arr_name:
                url += f"&to={quote(arr_name)}"
        else:
            trip_type = "RT" if route.is_round_trip else "OW"
            ret_date = route.return_date or ""
            url = (
                f"https://www.ly.com/iflight/book1.html"
                f"?para={dep_code}*{arr_code}*{travel_date}*{ret_date}*{trip_type}*1_0_0*Y|S|C|F"
                f"&departAirportCode=&arriveAirportCode=&advanced=false"
            )

        return url

    def extract_flights_js(self) -> str:
        """返回同程搜索结果提取 JS。

        三层策略：
        1. Nuxt SSR: window.__NUXT__.state.book1.flightLists（国内）
        2. 国际 DOM: .flight-item 卡片文本提取
        3. 通用 DOM fallback

        所有中文字符使用 unicode escape 保证 browser-harness stdin pipe 兼容。
        """
        return r"""
(function() {
  var results = [];
  var seenKeys = {};
  var nuxtFlights = [];

  // ============================================================
  // Strategy 1: Extract from Nuxt SSR state (domestic only)
  // ============================================================
  try {
    if (window.__NUXT__ && window.__NUXT__.state && window.__NUXT__.state.book1) {
      var book1 = window.__NUXT__.state.book1;
      var flightLists = book1.flightLists || [];
      var departDate = book1.DepartureDate || "";

      for (var i = 0; i < flightLists.length; i++) {
        var f = flightLists[i];
        if (!f || !f.flightNo) continue;

        // ---- price ----
        var price = f.lcp || f.flightPrice || 0;
        var tax = parseInt(f.lcbp, 10) || 0;
        var totalPrice = parseInt(f.lccp, 10) || price;
        if (!price || price < 10) continue;

        // ---- flight number ----
        var flightNo = f.flightNo || "";

        // Dedup
        var dedupKey = flightNo || (price + "_" + (f.flyOffOnlyTime || ""));
        if (seenKeys[dedupKey]) continue;
        seenKeys[dedupKey] = true;

        // ---- airline (try both domestic and international field names) ----
        var airline = f.airCompanyName || f.airlineName || f.carrier || f.airline || "";

        // ---- times (try multiple formats) ----
        var departTime = f.flyOffOnlyTime || f.departTime || f.depTime || "";
        var arriveTime = f.arrivalOnlyTime || f.arriveTime || f.arrTime || "";
        var fullDepart = f.flyOffTime || f.departDateTime || "";
        var fullArrive = f.arrivalTime || f.arriveDateTime || "";

        // ---- day offset from full datetime ----
        var dayOffset = 0;
        if (fullDepart && fullArrive) {
          try {
            var dd = fullDepart.substring(0, 10);
            var ad = fullArrive.substring(0, 10);
            if (dd && ad && dd !== ad) {
              var d1 = new Date(dd);
              var d2 = new Date(ad);
              dayOffset = Math.round((d2 - d1) / 86400000);
            }
          } catch(e) {}
        }
        // Also check for +N天 in DOM later

        // ---- duration ----
        var duration = f.spantime || "";
        var durationMinutes = 0;
        if (duration) {
          var durMatch = duration.match(/(\d+)小时(\d+)?分?/);  // X小时Y分
          if (durMatch) {
            durationMinutes = (parseInt(durMatch[1], 10) || 0) * 60 + (parseInt(durMatch[2], 10) || 0);
          }
        }

        // ---- stops ----
        var stops = f.stopNum || f.stops || f.transferCount || 0;

        // ---- cabin class ----
        var cabinClass = "经济舱";  // default: economy
        var discount = f.lcd || f.lecd || f.discount || "";
        if (discount) {
          if (discount.indexOf("公务舱") >= 0 || discount.indexOf("商务舱") >= 0) {
            cabinClass = "商务舱";
          } else if (discount.indexOf("头等舱") >= 0) {
            cabinClass = "头等舱";
          }
        }

        // ---- airports ----
        var depAirport = f.originAirportShortName || f.otsn || f.depAirport || "";
        var arrAirport = f.arriveAirportShortName || f.atsn || f.arrAirport || "";

        // ---- aircraft ----
        var aircraft = f.equipmentName || f.aircraft || f.planeType || "";
        if (!aircraft && f.am) {
          aircraft = (f.am.n || "") + (f.am.t ? "(" + f.am.t + ")" : "");
        }

        // ---- punctuality ----
        var punctuality = f.fRate || f.punctuality || "";
        if (punctuality && punctuality.indexOf("%") < 0 && !isNaN(parseFloat(punctuality))) {
          punctuality = punctuality + "%";
        }

        // ---- baggage: infer from airline code ----
        var freeBaggage = false;
        var baggageWeight = "";
        var baggageDetail = "";
        var code = flightNo.substring(0, 2).toUpperCase();
        var fullServiceCodes = [
          "CX","QF","HX","HU","CA","MU","CZ","3U","ZH","MF","FM","HO",
          "NH","JL","SQ","EK","QR","EY","TG","MH","GA","KE","OZ","BR","CI","VN","PR",
          "TK","LX","OS","SK","AY","LO","BA","AF","LH","KL","VS","UA","DL","AA","AC","NZ"
        ];
        var budgetCodes = ["9C","PN","GS","8L","G5","KN","EU","AQ","DR","NS","UO","5J","TR","AK","FD","Z2"];
        if (fullServiceCodes.indexOf(code) >= 0) {
          freeBaggage = true;
          baggageDetail = code + " inferred: full-service";
        } else if (budgetCodes.indexOf(code) >= 0) {
          freeBaggage = false;
          baggageDetail = code + " inferred: budget";
        }

        // ---- booking URL ----
        var bookingUrl = "";
        // Construct booking link from flight data
        if (f.fid) {
          bookingUrl = "https://www.ly.com/flights/booking?fid=" + f.fid + "&flightNo=" + flightNo;
        }

        // ---- meal ----
        var meal = f.mfgd || "";

        nuxtFlights.push({
          airline: airline,
          flight_no: flightNo,
          depart_time: departTime,
          arrive_time: arriveTime,
          full_depart: fullDepart,
          full_arrive: fullArrive,
          price: price,
          tax: tax,
          total_price: totalPrice,
          discount: discount,
          aircraft: aircraft,
          duration: duration,
          duration_minutes: durationMinutes,
          day_offset: dayOffset,
          dep_airport: depAirport,
          arr_airport: arrAirport,
          punctuality: punctuality,
          stops: stops,
          free_baggage: freeBaggage,
          baggage_weight: baggageWeight,
          baggage_detail: baggageDetail,
          cabin_class: cabinClass,
          booking_url: bookingUrl,
          meal: meal,
        });
      }
    }
  } catch(e) {
    // Nuxt extraction failed silently
  }

  // If Nuxt gave us flights, use those
  if (nuxtFlights.length > 0) {
    return JSON.stringify(nuxtFlights);
  }

  // ============================================================
  // Strategy 2: DOM extraction (international + fallback)
  // Uses generic text-based extraction from .flight-item cards
  // ============================================================
  var cards = document.querySelectorAll(".flight-item");
  if (cards.length < 5) {
    cards = document.querySelectorAll("[class*=flight-item]");
  }
  if (cards.length < 5) {
    // Text-based fallback
    var allDivs = document.querySelectorAll("div");
    var candidates = [];
    for (var ci = 0; ci < allDivs.length; ci++) {
      var t = (allDivs[ci].textContent || "").replace(/\s+/g, " ");
      if (t.match(/[¥￥]\s*\d{3,}/) && t.match(/\d{2}:\d{2}/) && t.length > 50 && t.length < 800) {
        candidates.push(allDivs[ci]);
      }
    }
    cards = candidates;
  }

  var cardArray = [];
  for (var ci2 = 0; ci2 < cards.length; ci2++) { cardArray.push(cards[ci2]); }
  cardArray = cardArray.slice(0, 100);

  cardArray.forEach(function(card) {
    var text = (card.textContent || card.innerText || "").replace(/\s+/g, " ");
    if (text.length < 40) return;

    // ---- price ----
    var priceMatches = (text.match(/[¥￥]\s*(\d{3,}(?:,\d{3})*)/g) || [])
      .map(function(s) { return parseInt(s.replace(/[^\d]/g, ""), 10); })
      .filter(function(n) { return n > 10; });
    var price = priceMatches.length > 0 ? Math.max.apply(null, priceMatches) : 0;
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
        var before = text.substring(Math.max(0, idx - 30), idx);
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
    var tm2;
    while ((tm2 = timeRegex.exec(text)) !== null) {
      allTimes.push(tm2[1]);
    }
    var departTime = allTimes[0] || "";
    var arriveTime = allTimes.length >= 2 ? allTimes[allTimes.length - 1] : "";

    // ---- duration ----
    var duration = "";
    var durationMinutes = 0;
    var durMatch = text.match(/(\d+)h(\d+)m?/i);
    if (!durMatch) durMatch = text.match(/(\d+)时(\d+)?分?/);
    if (durMatch) {
      durationMinutes = (parseInt(durMatch[1], 10) || 0) * 60 + (parseInt(durMatch[2], 10) || 0);
      duration = durMatch[0];
    }

    // ---- day offset ----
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
    if (text.indexOf("中转") >= 0 || text.indexOf("经停") >= 0) {
      stops = 1;
      var stopsMatch = text.match(/(\d)程/);
      if (stopsMatch) stops = parseInt(stopsMatch[1], 10) - 1;
    }

    // ---- baggage ----
    var freeBaggage = false;
    var baggageWeight = "";
    var baggageDetail = "";
    if (/免费托运|含\d+kg|免费行李/.test(text)) {
      freeBaggage = true;
      var kgMatch = text.match(/(\d+)kg/i);
      if (kgMatch) baggageWeight = kgMatch[1] + "kg";
      baggageDetail = "含托运行李";
    } else if (/无免费行李|无免费托运/.test(text)) {
      freeBaggage = false;
      baggageDetail = "无免费行李";
    } else if (flightNo) {
      var code = flightNo.substring(0, 2).toUpperCase();
      var fullServiceCodes = ["CX","QF","HX","HU","CA","MU","CZ","3U","ZH","MF","FM","HO","NH","JL","SQ","EK","QR","EY","TG","MH","GA","KE","OZ","BR","CI","VN","PR","TK","LX","OS","SK","AY","LO","BA","AF","LH","KL","VS","UA","DL","AA","AC","NZ"];
      var budgetCodes = ["9C","PN","GS","8L","G5","KN","EU","AQ","DR","NS","UO","5J","TR","AK","FD","Z2"];
      if (fullServiceCodes.indexOf(code) >= 0) {
        freeBaggage = true;
        baggageDetail = code + " inferred: full-service";
      } else if (budgetCodes.indexOf(code) >= 0) {
        freeBaggage = false;
        baggageDetail = code + " inferred: budget";
      }
    }

    // ---- cabin ----
    var cabinMatch = text.match(/(经济舱|商务舱|头等舱|公务舱)/);
    var cabinClass = cabinMatch ? cabinMatch[1] : "经济舱";

    // ---- booking link ----
    var bookingUrl = "";
    var links = card.querySelectorAll("a");
    for (var k = 0; k < links.length; k++) {
      var href = links[k].href || "";
      if (href.indexOf("ly.com") >= 0 && href.length > 50) {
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
