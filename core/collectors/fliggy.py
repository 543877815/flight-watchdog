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
    // ---- use textContent for hidden text, innerText for visible markers (+1天 etc) ----
    var text = (card.textContent || card.innerText || "").replace(/\s+/g, " ");
    var visibleText = (card.innerText || "").replace(/\s+/g, " ");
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

    // ---- flight number(s) from innerHTML for hidden elements ----
    if (allFlightNos.length === 0) {
      var html = card.innerHTML || '';
      // Find flight numbers in text nodes only (rough filter: not inside < >)
      var textParts = html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
      var hfm;
      var htmlRegex = /([A-Z]{2}\d{3,4}[A-Z]?)/g;
      while ((hfm = htmlRegex.exec(textParts)) !== null) {
        var c = hfm[1];
        if (/^\d{2}:\d{2}$/.test(c)) continue;
        if (c.match(/^(19|20)\d{2}$/)) continue;
        if (allFlightNos.indexOf(c) === -1) allFlightNos.push(c);
      }
    }

    var flightNo = allFlightNos[0] || "";

    // Dedup: skip duplicates
    var dedupKey = (flightNo || price + "_" + text.substring(0,30));
    if (seenKeys[dedupKey]) return;
    seenKeys[dedupKey] = true;

    // ---- airline: reliable strategies only ----
    var airline = "";
    var airlineBlacklist = /^(税费|机建|燃油|含税|最低价|选择航班|少量|仅剩|旗舰店|过境签|行李|直挂|搜索|我的|退出|单程|往返|多程|出发|到达)$/;

    // Strategy 1: "XX航空 等X家航司" for connecting flights (MOST RELIABLE)
    var connMatch = text.match(/([一-鿿]{2,8}(?:航空|航)?)\s*等\d+家航司/);
    if (connMatch && !airlineBlacklist.test(connMatch[1])) {
      airline = connMatch[1] + "(中转)";
    }

    // Strategy 2: airline immediately before flight number (for direct flights)
    if (!airline && flightNo) {
      var idx = text.indexOf(flightNo);
      if (idx > 0) {
        var before = text.substring(Math.max(0, idx - 20), idx);
        // Look for "XX航空" or "XX航" pattern before the flight number
        var m = before.match(/([一-鿿]{2,8}(?:航空|航))/);
        if (m && !airlineBlacklist.test(m[1])) {
          airline = m[1];
        }
        if (!airline) {
          var m2 = before.match(/([A-Za-z]{3,20})\s*$/);
          if (m2) airline = m2[1].trim();
        }
      }
    }

    // Strategy 3: first airline-name in card text (but only if it ends with 航空/航)
    if (!airline) {
      var airMatch = text.match(/([一-鿿]{2,8}(?:航空|航))\s/);
      if (airMatch && !airlineBlacklist.test(airMatch[1])) {
        airline = airMatch[1];
      }
    }

    // ---- times with day offset: use textContent FIRST (preserves +N天),
    //    fall back to visibleText if textContent yields fewer matches ----
    var timeRegex = /(\d{2}:\d{2})(\s*\+\d+天)?/g;
    var timeMatchesAll = [];
    var tm;
    // Primary: textContent (preserves hidden +N天 markers after detail panel expands)
    while ((tm = timeRegex.exec(text)) !== null) {
      var t = tm[1];
      if (tm[2]) t += tm[2].replace(/\s+/g, '');
      timeMatchesAll.push(t);
    }
    // Also try visibleText — prefer whichever has more +N天 markers
    var vtMatches = [];
    while ((tm = timeRegex.exec(visibleText)) !== null) {
      var vt = tm[1];
      if (tm[2]) vt += tm[2].replace(/\s+/g, '');
      vtMatches.push(vt);
    }
    // Choose the extraction with more explicit day offsets
    var countDayOffsets = function(arr) {
      var n = 0; for (var a = 0; a < arr.length; a++) { if (arr[a].indexOf('+') >= 0) n++; } return n;
    };
    var tcOffsets = countDayOffsets(timeMatchesAll);
    var vtOffsets = countDayOffsets(vtMatches);
    var timeMatches = (vtOffsets > tcOffsets) ? vtMatches : timeMatchesAll;

    // For multi-leg (connecting) flights: last time is arrival, which may
    // have its own +N天 in the text nearby. Scan for standalone +N天 markers.
    var extraDayOffsets = [];
    var ndRegex = /(\+(\d+)天)/g;
    var ndm;
    while ((ndm = ndRegex.exec(text)) !== null) {
      extraDayOffsets.push({pos: ndm.index, days: parseInt(ndm[2], 10)});
    }

    var departTime = timeMatches[0] || "";
    var arriveTime = timeMatches.length >= 2 ? timeMatches[timeMatches.length - 1] : "";

    // If arriveTime lacks +N天, try to find the nearest +N天 marker in the text
    if (arriveTime && arriveTime.indexOf('+') < 0 && extraDayOffsets.length > 0) {
      // Use the last (latest) +N天 as the arrival offset (connecting flights:
      // the final leg's +N天 is what we need)
      var lastOffset = extraDayOffsets[extraDayOffsets.length - 1];
      arriveTime = arriveTime + '+' + lastOffset.days + '天';
    }

    // Last resort: plain HH:MM from textContent
    if (!departTime) {
      var times = text.match(/\d{2}:\d{2}/g) || [];
      departTime = times[0] || "";
      arriveTime = times.length >= 2 ? times[times.length - 1] : "";
      // Apply last +N天 if available
      if (arriveTime && extraDayOffsets.length > 0) {
        var lo = extraDayOffsets[extraDayOffsets.length - 1];
        arriveTime = arriveTime + '+' + lo.days + '天';
      }
    }

    // ---- discount ----
    var discountMatch = text.match(/(\d+\.?\d*折)/);
    var discount = discountMatch ? discountMatch[1] : "";

    // ---- aircraft ----
    var acMatch = text.match(/([大中小]型机)\s*(\d{3})?/);
    var aircraft = acMatch ? acMatch[0] : "";

    // ---- duration (in minutes, for accurate date computation) ----
    var duration = "";
    var durationMinutes = 0;
    // Try aria-label first
    var durEl = card.querySelector('[aria-label*="飞行时间"]');
    if (durEl) {
      var durLabel = durEl.getAttribute("aria-label") || "";
      var durMatch = durLabel.match(/(\d+)时(\d+)?分?/);
      if (durMatch) {
        var h = parseInt(durMatch[1], 10) || 0;
        var m = parseInt(durMatch[2], 10) || 0;
        durationMinutes = h * 60 + m;
        duration = h + "h" + (m > 0 ? m + "m" : "");
      }
    }
    // Fallback to text regex (expanded patterns)
    if (!duration) {
      var durPatterns = [
        /(约?\d+小时\d{1,2}分?)/,
        /(\d+时\d{1,2}分?)/,
        /(\d+h\d{1,2}m?)/i,
      ];
      for (var dp = 0; dp < durPatterns.length; dp++) {
        var durMatch = text.match(durPatterns[dp]);
        if (durMatch) {
          duration = durMatch[1];
          var dm2 = durMatch[1].match(/(\d+)[小h时]+(\d+)?[分m]?/i);
          if (dm2) {
            durationMinutes = (parseInt(dm2[1],10)||0) * 60 + (parseInt(dm2[2],10)||0);
          }
          break;
        }
      }
    }

    // ---- day offset: combine multiple sources ----
    // Source 1: data-testid="next-day-tip" elements
    var dayOffset = 0;
    var nextDayEls = card.querySelectorAll('[data-testid="next-day-tip"]');
    for (var nd = 0; nd < nextDayEls.length; nd++) {
      var ndText = (nextDayEls[nd].textContent || "").trim();
      var ndMatch = ndText.match(/\+(\d+)天/);
      if (ndMatch) {
        var d = parseInt(ndMatch[1], 10);
        if (d > dayOffset) dayOffset = d;  // take largest
      }
    }
    // Source 2: standalone +N天 markers in text (computed in time section above)
    if (dayOffset === 0 && typeof extraDayOffsets !== 'undefined' && extraDayOffsets.length > 0) {
      dayOffset = extraDayOffsets[extraDayOffsets.length - 1].days;
    }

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
    // ONLY use "N程航班" pattern — it's the only reliable stop indicator
    var stops = 0;
    var stopMatch2 = text.match(/(\d+)程航班/);
    if (stopMatch2) {
      var legCount = parseInt(stopMatch2[1], 10);
      stops = legCount > 0 ? legCount - 1 : 0;
    }
    // If flight number found and direct (1程 or no 程航班), stops = 0
    if (flightNo && !stopMatch2) {
      stops = 0;
    }

    // ---- baggage ----
    // Try text patterns first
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

    // If no explicit baggage text found, infer from airline code
    // Full-service carriers (typically include free checked bag on intl routes):
    // CX=Cathay, QF=Qantas, HX=HK Airlines, CX=Cathay, HU=Hainan,
    // CA=Air China, MU=China Eastern, CZ=China Southern, NH=ANA, JL=JAL,
    // SQ=Singapore, EK=Emirates, QR=Qatar, EY=Etihad, TG=Thai, MH=Malaysia,
    // VN=Vietnam (intl), PR=Philippine (intl), GA=Garuda, KE=Korean, OZ=Asiana
    var fullServiceCodes = [
      'CX','QF','HX','HU','CA','MU','CZ','3U','ZH','MF','FM','HO',
      'NH','JL','SQ','EK','QR','EY','TG','MH','GA','KE','OZ','BR','CI','VN','PR',
      'TK','LX','OS','SK','AY','LO','BA','AF','LH','KL','VS','UA','DL','AA','AC','NZ'
    ];
    if (!baggageDetail && flightNo) {
      var code = flightNo.substring(0,2).toUpperCase();
      if (fullServiceCodes.indexOf(code) >= 0) {
        freeBaggage = true;
        baggageDetail = code + ' inferred: full-service carrier';
      } else {
        // Budget carriers: UO, 5J, TR, AK, FD, Z2, etc.
        freeBaggage = false;
        baggageDetail = code + ' inferred: budget/low-cost carrier';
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
    });
  });

  return JSON.stringify(results);
})();
"""
