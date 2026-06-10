# 携程 (Ctrip / `flights.ctrip.com`) — 机票搜索

Field-tested 2026-06-10 against `flights.ctrip.com` PC web。

**已知经验复用（来自 `ctrip/hotels.md`）：**
- 简化 URL 会被重定向到登录页，必须使用完整 URL schema
- 价格在未登录时可见，前提是 URL 参数完整
- 搜索按钮常为 `<div>` 非 `<button>`
- DOM 提取优先，`window` 全局变量通常为空
- 票价格式 `¥1,280`，需 strip `¥` 和 `,`

---

## URL patterns

```
国内单程:
  https://flights.ctrip.com/international/search/domestic?
    dcity={depCode}
    &acity={arrCode}
    &ddate={YYYY-MM-DD}

国际单程:
  https://flights.ctrip.com/international/search/?
    dcity={depCode}
    &acity={arrCode}
    &ddate={YYYY-MM-DD}

单程参数也可用:
  https://flights.ctrip.com/booking/<depCode>-<arrCode>/...
```

**城市代码使用 IATA 三字码：**
| 城市 | IATA |
|------|------|
| 上海 | SHA |
| 北京 | BJS |
| 东京 | TYO |
| 大阪 | OSA |

**注意：** 携程可能要求 URL 中包含 `adult=1&child=0&infant=0` 等参数才能正常显示。

---

## 搜索结果页 — DOM 结构

携程机票使用 React 渲染，结果通过 XHR 加载。

### 可能的选择器（需验证）
```
.flight-list .flight-item
.airline-item
[class*=flight-box]
.list-box > div
```

### 提取 JS（需在实际页面验证）

```js
return Array.from(document.querySelectorAll(
  ".flight-item, .airline-item, [class*=flightCard], [class*=flight-box]"
))
  .filter(el => {
    const t = el.innerText || "";
    return t.match(/¥\d{3,}/) && t.match(/\d{2}:\d{2}/);
  })
  .map(el => {
    const t = (el.innerText || "").replace(/\s+/g, " ");
    // ... 提取逻辑见 scraper 代码
  });
```

---

## 反爬与陷阱（来自 hotels.md 的经验）

1. **登录重定向检测：**
   ```python
   if "passport.ctrip.com" in page_info()["url"]:
       raise RuntimeError("ctrip wants login — URL schema mismatch")
   ```

2. **简化 URL 会跳登录：**
   - ❌ `flights.ctrip.com/search?dcity=SHA&acity=BJS...`（缺少必要参数）
   - ✅ 通过首页正常流程或完整 URL schema

3. **`window._objAllSearchResult`** 可能为空（与酒店相同），使用 DOM 提取

4. **价格正则陷阱：** 机票卡片中可能包含 "1,234人" 等数字，strip `\d+,\d+` 和 `\d+人` 后再匹配价格

5. **首页默认为国际机票**（类似酒店首页海外酒店 tab），需要切换到国内

---

## 行李额

携程行李额通常在列表中显示为小标签：
- "含20kg行李" / "含23kg×2行李"
- "无免费托运行李额"
- 或通过图标区分（✅ 含行李 / ⚠️ 无行李）
- 有时在展开详情后才能看到

---

## 预订链接

航班卡片通常可点击跳转到订单填写页。链接格式：
`https://flights.ctrip.com/international/booking/...`
提取 `el.querySelector("a")?.href` 或卡片自身的 data 属性。
