# 去哪儿 (Qunar / `flight.qunar.com`) — 机票搜索

Field-tested 2026-06-10 against `flight.qunar.com` PC web。

---

## TL;DR

**价格无需登录即可查看**。搜索页通过 URL 参数驱动，直接构造 URL 即可
绕过首页表单。搜索结果通过 XHR 加载，需等待 5-8 秒。

- 无需登录即可看到完整价格和航班信息
- URL 参数驱动：`from={cityCode}&to={cityCode}&fromDate={YYYY-MM-DD}`
- 国内/国际 tab 通过 URL hash 或 query 参数切换
- 行李额（"行李额"标签）通常在列表页可见，显示为 "20kg" / "无免费托运行李额"

---

## URL patterns

```
国内单程:
  https://flight.qunar.com/site/oneway_list.htm?
    fromDeparture={fromCityCode}
    &toDeparture={toCityCode}
    &fromDate={YYYY-MM-DD}
    &from=fi_home_search

国际单程（通过首页自动跳转）:
  https://flight.qunar.com/site/oneway_list.htm?
    from={fromCityCode}
    &to={toCityCode}
    &fromDate={YYYY-MM-DD}
    &type=international
```

**城市代码使用 IATA 三字码：**
| 城市 | IATA |
|------|------|
| 上海（所有机场）| SHA |
| 北京（所有机场）| BJS |
| 东京（所有机场）| TYO |
| 广州 | CAN |
| 深圳 | SZX |

也可以使用中文城市名，去哪儿会自动补全。

---

## 搜索结果页 — DOM 结构

每个航班卡片的结构（推测，需验证）：
```
<div class="flight-item"> 或 <div class="air">
  <div class="airline"> 航空公司名 + 航班号
  <div class="time"> 出发时间 - 到达时间
  <div class="price"> ¥<数字>
  <div class="baggage"> 行李额信息
```

### 提取 JS（需在实际页面验证和调整）

```js
return Array.from(document.querySelectorAll(".air, .flight-item, [class*=flight]"))
  .filter(el => el.innerText.match(/¥\d+/))
  .map(el => {
    const t = (el.innerText || "").replace(/\s+/g, " ");
    const flightNo = t.match(/([A-Z]{2}\d{3,4}[A-Z]?)/)?.[1] || "";
    const priceMatch = t.match(/¥\s*(\d{3,})/);
    const price = priceMatch ? parseInt(priceMatch[1].replace(/[,\s]/g, "")) : 0;
    // 时间格式: "08:30" - "10:45"
    const times = t.match(/(\d{2}:\d{2})/g) || [];
    // 行李额
    const baggageMatch = t.match(/(\d+kg|无免费)/i);
    const hasBaggage = !!(baggageMatch && !baggageMatch[0].includes("无"));
    return {
      airline: t.split(" ")[0] || "",
      flight_no: flightNo,
      depart_time: times[0] || "",
      arrive_time: times[1] || "",
      price: price,
      total_price: price,
      free_baggage: hasBaggage,
      baggage_weight: baggageMatch ? baggageMatch[0] : "",
      stops: t.includes("经停") ? 1 : 0,
    };
  });
```

---

## 反爬与陷阱

- **搜索频率过高**可能导致验证码。建议每次搜索间隔 >5 秒
- **直接 GET 简化 URL** 可能跳回首页。使用带有 `from=fi_home_search` 参数
- **国际航班**可能需要先设置 cookie 或通过首页导航一次
- 去哪儿页面有些是 SSR 有些是 SPA，取决于入口方式
- 价格可能显示为 "¥580起" 的 "起" 需注意

---

## 行李额

行李额通常在航班卡片中显示为标签：
- ✅ "20kg" / "23kg" / "23kg×2" — 有免费托运
- ❌ "无免费托运行李额" / 不显示 — 无免费托运
- 廉价航空（春秋、九元等）通常无免费行李额

国际航班行李额标准不同（通常 23kg×2），需确保正确提取。

---

## 预订链接

每个航班卡片通常包含预订 `<a>` 标签。提取 `el.querySelector("a")?.href`。
部分航班跳转到第三方（如航空公司官网），链接域名为 `qunar.com` 则为去哪儿自营。
