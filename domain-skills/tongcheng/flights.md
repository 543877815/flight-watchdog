# 同程 (Ly.com / `www.ly.com`) — 机票搜索

Explored 2026-06-16 against `www.ly.com` PC web (CDP via browser-harness).

---

## TL;DR

**Nuxt.js SSR + client-side hydration.** Direct URL navigation works. Initial page
contains 1 preview flight in `window.__NUXT__`. Full flight list loads via client-side
API call which may be blocked by anti-bot (jy.17u.cn recaptcha).

- URL: `https://www.ly.com/flights/itinerary/oneway/{DEP}-{ARR}?date={YYYY-MM-DD}`
- Data: `window.__NUXT__.state.book1.flightLists[]` (SSR) + DOM `.flight-item` (fallback)
- Anti-bot: `jy.17u.cn/recaptcha/api.js` may block client-side API calls in CDP context

---

## URL patterns

```
国内单程:
  https://www.ly.com/flights/itinerary/oneway/SHA-BJS?date=2026-06-16&from=上海&to=北京

城市代码使用 IATA 三字码或 ly.com 内部城市码:
| 城市 | IATA | ly.com内部 |
|------|------|-----------|
| 上海 | SHA  | SHA       |
| 北京 | BJS  | BJS       |
| 广州 | CAN  | CAN       |
| 深圳 | SZX  | SZX       |

`from` 和 `to` 参数为中文城市名（可选，用于页面展示）。
```

---

## 数据源

### 主力：Nuxt SSR State (`window.__NUXT__`)

Nuxt.js 服务端渲染，初始状态在 `window.__NUXT__.state.book1.flightLists[]`。

**book1 顶层结构：**
```json
{
  "flightLists": [/* 航班数组 */],
  "date": "",
  "Departure": "SHA",
  "Arrival": "BJS",
  "DepartureDate": "2026-06-16",
  "hasReturn": false,
  "FlyOffCity": "上海",
  "ArriveCity": "北京",
  "title": "同程机票预订",
  "dataflag": "all"
}
```

**单个航班对象字段（flightLists[i]）：**

| 字段 | 类型 | 说明 | 示例 |
|------|------|------|------|
| `flightNo` | str | 航班号 | `"CZ8890"` |
| `airCompanyName` | str | 航司名 | `"南方航空"` |
| `airCompanyCode` | str | 航司二字码 | `"CZ"` |
| `flyOffOnlyTime` | str | 出发时刻 | `"23:35"` |
| `arrivalOnlyTime` | str | 到达时刻 | `"01:55"` |
| `flyOffTime` | str | 出发完整时间 | `"2026-06-16 23:35"` |
| `arrivalTime` | str | 到达完整时间 | `"2026-06-17 01:55"` |
| `originAirportCode` | str | 出发机场码 | `"PVG"` |
| `arriveAirportCode` | str | 到达机场码 | `"PKX"` |
| `originAirportShortName` | str | 出发机场全名 | `"上海浦东国际机场"` |
| `arriveAirportShortName` | str | 到达机场全名 | `"北京大兴国际机场"` |
| `otsn` | str | 出发机场简称 | `"浦东机场"` |
| `atsn` | str | 到达机场简称 | `"大兴机场"` |
| `departureCityCode` | str | 出发城市IATA | `"SHA"` |
| `arrivalCityCode` | str | 到达城市IATA | `"BJS"` |
| `lcp` | int | 最低价 | `690` |
| `lccp` | str | 最低舱位价 | `"690"` |
| `lcbp` | str | 机建燃油 | `"160"` |
| `lcd` | str | 折扣+舱位 | `"4.3折经济舱"` |
| `flightPrice` | int | 航班最低价 | `690` |
| `spantime` | str | 飞行时长 | `"2小时20分钟"` |
| `stopNum` | int | 经停次数 | `0` |
| `equipmentName` | str | 机型 | `"空客320(中)"` |
| `fRate` | str | 准点率 | `"90.00"` |
| `mfgd` | str | 餐食 | `"茶点"` |
| `cfts` | array | 舱位价格列表 | `[{cp, bp, rd, ap, iv, pt, ...}]` |
| `sts` | object | 航班统计 | `{fRate, fYear, mfg, bridge, adl, clp}` |
| `am` | object | 机型详情 | `{n: "空客320", t: "中"}` |
| `fid` | str | 航班唯一ID | `"451fdd8e..."` |

**cfts（舱位价格）子字段：**
| 字段 | 说明 | 示例 |
|------|------|------|
| `cp` | 当前价 | `"690"` |
| `bp` | 机建燃油 | `"160"` |
| `rd` | 舱位描述 | `"4.3折经济舱"` |
| `ap` | 原价 | `"690"` |
| `iv` | 舱位代码 | `"A"` |
| `pt` | 乘客类型 | `1` (成人) |

---

## DOM 结构

每个航班卡片使用 `.flight-item` 选择器（Vue scoped `data-v-0b63ee32`）。

```
.flight-lists-container
  └── .flight-item
        └── .flight-item-head
              ├── .head-item-info
              │     └── .flight-name-new
              │           ├── .logo-item.g-air-company-logo  (航司logo)
              │           └── .sec-part
              │                 ├── .flight-item-name  "南方航空CZ8890"
              │                 └── .flight-item-type  "空客320(中)"
              ├── .head-times-info
              │     ├── .f-startTime.f-times-con
              │     │     ├── strong  "23:35"
              │     │     └── em      "浦东机场T2"
              │     ├── .f-line-to
              │     │     └── i  "2h20m"
              │     └── .f-endTime.f-times-con
              │           ├── strong  "01:55"
              │           ├── em.high-light  "大兴机场"
              │           └── b.addDays  "+1天"  (跨日标记)
              ├── .red-labels
              │     └── .label-tip  "点心"  (餐食)
              ├── .head-prices
              │     ├── strong > em  "¥690"
              │     ├── b  "起"
              │     └── i.gray-style  "4.3折经济舱"
              └── .buy-btn
                    └── .btn-select  "选择"
```

---

## 反爬与陷阱

- **jy.17u.cn recaptcha**: `https://jy.17u.cn//recaptcha/api.js?project_id=flight.node.pc`
  - 检测 CDP/自动化环境，阻止 client-side API 调用
  - 在 CDP 模式下，SSR 仍可工作，但完整航班列表 API 被拦截
  - 普通浏览器中正常加载完整列表

- **Nuxt SSR vs CSR**: 
  - 首次访问含 1 条预览航班（SSR 渲染）
  - Client-side hydration 后调用 API 获取完整列表
  - `goto_url` 导航不会触发 SSR（只有 new_tab 直接URL 才有 SSR 数据）

- **axios base**: `/flights/api` — API 请求格式：
  ```json
  {
    "travelType": "OW",
    "departureCityCode": "SHA",
    "arrivalCityCode": "BJS",
    "departureDate": "2026-06-16",
    "cabinType": "Y|S|C|F",
    "adultNum": 1,
    "childNum": 0,
    "babyNum": 0
  }
  ```

---

## 预订链接

从 `fid` 构造：`https://www.ly.com/flights/booking?fid={fid}&flightNo={flightNo}`

---

## 测试结果

| Route | Date | 数据来源 | 提取条数 |
|-------|------|---------|---------|
| SHA→BJS | 2026-06-16 | Nuxt SSR | 1 |
| SHA→BJS | 2026-06-16 | DOM fallback | 0 (client API blocked) |
