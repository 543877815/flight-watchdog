"""城市-IATA 码映射表。

支持：中文名 → IATA 码，IATA 码 → 元信息（国家/地区、是否中国境内）。
用于自动解析用户输入的出发/到达城市名，判断国内/国际航线。

用法:
    from data.cities import resolve_city, is_domestic_route
    code = resolve_city("香港")       # → "HKG"
    is_domestic = is_domestic_route("SHA", "BJS")  # → True
"""

# ── 中文名 → IATA 码 ──────────────────────────────────
# 用户可用任意中文名输入，系统自动映射到标准 IATA 三字码

NAME_TO_IATA: dict[str, str] = {
    # 中国大陆
    "上海": "SHA",   "上海市": "SHA",
    "北京": "BJS",   "北京市": "BJS",
    "广州": "CAN",   "广州市": "CAN",
    "深圳": "SZX",   "深圳市": "SZX",
    "成都": "CTU",   "成都市": "CTU",
    "重庆": "CKG",   "重庆市": "CKG",
    "杭州": "HGH",   "杭州市": "HGH",
    "南京": "NKG",   "南京市": "NKG",
    "武汉": "WUH",   "武汉市": "WUH",
    "西安": "XIY",   "西安市": "XIY",
    "厦门": "XMN",   "厦门市": "XMN",
    "昆明": "KMG",   "昆明市": "KMG",
    "三亚": "SYX",   "三亚市": "SYX",
    "海口": "HAK",   "海口市": "HAK",
    "长沙": "CSX",   "长沙市": "CSX",
    "青岛": "TAO",   "青岛市": "TAO",
    "大连": "DLC",   "大连市": "DLC",
    "沈阳": "SHE",   "沈阳市": "SHE",
    "天津": "TSN",   "天津市": "TSN",
    "郑州": "CGO",   "郑州市": "CGO",
    "济南": "TNA",   "济南市": "TNA",

    # 港澳台
    "香港": "HKG",   "中国香港": "HKG", "香港特别行政区": "HKG",
    "澳门": "MFM",   "中国澳门": "MFM",
    "台北": "TPE",   "台湾台北": "TPE", "台北市": "TPE",
    "高雄": "KHH",   "台湾高雄": "KHH",

    # 日本
    "东京": "TYO",   "日本东京": "TYO",
    "大阪": "OSA",   "日本大阪": "OSA",
    "名古屋": "NGO", "日本名古屋": "NGO",
    "札幌": "SPK",   "日本札幌": "SPK",
    "福冈": "FUK",   "日本福冈": "FUK",
    "首尔": "SEL",   "韩国首尔": "SEL", "汉城": "SEL",
    "仁川": "SEL",   "韩国": "SEL",     "seoul": "SEL",
    "冲绳": "OKA",   "日本冲绳": "OKA",

    # 韩国
    "首尔": "SEL",   "韩国首尔": "SEL",
    "济州": "CJU",   "韩国济州": "CJU",
    "釜山": "PUS",   "韩国釜山": "PUS",

    # 东南亚
    "曼谷": "BKK",   "泰国曼谷": "BKK",
    "普吉": "HKT",   "泰国普吉": "HKT",
    "新加坡": "SIN",
    "吉隆坡": "KUL", "马来西亚吉隆坡": "KUL",
    "河内": "HAN",   "越南河内": "HAN",
    "胡志明": "SGN", "越南胡志明": "SGN", "胡志明市": "SGN",
    "马尼拉": "MNL", "菲律宾马尼拉": "MNL",

    # 澳新
    "墨尔本": "MEL", "澳大利亚墨尔本": "MEL",
    "悉尼": "SYD",   "澳大利亚悉尼": "SYD",
    "布里斯班": "BNE", "澳大利亚布里斯班": "BNE",
    "奥克兰": "AKL", "新西兰奥克兰": "AKL",

    # 欧洲
    "伦敦": "LON",   "英国伦敦": "LON",
    "巴黎": "PAR",   "法国巴黎": "PAR",
    "法兰克福": "FRA", "德国法兰克福": "FRA",
    "罗马": "ROM",   "意大利罗马": "ROM",
    "莫斯科": "MOW", "俄罗斯莫斯科": "MOW",

    # 北美
    "纽约": "NYC",   "美国纽约": "NYC",
    "洛杉矶": "LAX", "美国洛杉矶": "LAX",
    "旧金山": "SFO", "美国旧金山": "SFO",
    "温哥华": "YVR", "加拿大温哥华": "YVR",
    "多伦多": "YTO", "加拿大多伦多": "YTO",
}


# ── IATA 码 → 元信息 ──────────────────────────────────
# is_china: True 表示该城市属于中国大陆/港澳台（用于判断国内/国际）

IATA_INFO: dict[str, dict] = {
    "SHA": {"name_zh": "上海",      "name_en": "Shanghai",      "country": "CN", "is_china": True},
    "BJS": {"name_zh": "北京",      "name_en": "Beijing",       "country": "CN", "is_china": True},
    "PEK": {"name_zh": "北京",      "name_en": "Beijing",       "country": "CN", "is_china": True},
    "CAN": {"name_zh": "广州",      "name_en": "Guangzhou",     "country": "CN", "is_china": True},
    "SZX": {"name_zh": "深圳",      "name_en": "Shenzhen",      "country": "CN", "is_china": True},
    "CTU": {"name_zh": "成都",      "name_en": "Chengdu",       "country": "CN", "is_china": True},
    "CKG": {"name_zh": "重庆",      "name_en": "Chongqing",     "country": "CN", "is_china": True},
    "HGH": {"name_zh": "杭州",      "name_en": "Hangzhou",      "country": "CN", "is_china": True},
    "NKG": {"name_zh": "南京",      "name_en": "Nanjing",       "country": "CN", "is_china": True},
    "WUH": {"name_zh": "武汉",      "name_en": "Wuhan",         "country": "CN", "is_china": True},
    "XIY": {"name_zh": "西安",      "name_en": "Xi'an",         "country": "CN", "is_china": True},
    "XMN": {"name_zh": "厦门",      "name_en": "Xiamen",        "country": "CN", "is_china": True},
    "KMG": {"name_zh": "昆明",      "name_en": "Kunming",       "country": "CN", "is_china": True},
    "SYX": {"name_zh": "三亚",      "name_en": "Sanya",         "country": "CN", "is_china": True},
    "HAK": {"name_zh": "海口",      "name_en": "Haikou",        "country": "CN", "is_china": True},
    "CSX": {"name_zh": "长沙",      "name_en": "Changsha",      "country": "CN", "is_china": True},
    "TAO": {"name_zh": "青岛",      "name_en": "Qingdao",       "country": "CN", "is_china": True},
    "DLC": {"name_zh": "大连",      "name_en": "Dalian",        "country": "CN", "is_china": True},
    "SHE": {"name_zh": "沈阳",      "name_en": "Shenyang",      "country": "CN", "is_china": True},
    "TSN": {"name_zh": "天津",      "name_en": "Tianjin",       "country": "CN", "is_china": True},
    "CGO": {"name_zh": "郑州",      "name_en": "Zhengzhou",     "country": "CN", "is_china": True},
    "TNA": {"name_zh": "济南",      "name_en": "Jinan",         "country": "CN", "is_china": True},

    "HKG": {"name_zh": "香港",      "name_en": "Hong Kong",     "country": "HK", "is_china": True},
    "MFM": {"name_zh": "澳门",      "name_en": "Macau",         "country": "MO", "is_china": True},
    "TPE": {"name_zh": "台北",      "name_en": "Taipei",        "country": "TW", "is_china": True},
    "KHH": {"name_zh": "高雄",      "name_en": "Kaohsiung",     "country": "TW", "is_china": True},

    "TYO": {"name_zh": "东京",      "name_en": "Tokyo",         "country": "JP", "is_china": False},
    "OSA": {"name_zh": "大阪",      "name_en": "Osaka",         "country": "JP", "is_china": False},
    "NGO": {"name_zh": "名古屋",    "name_en": "Nagoya",        "country": "JP", "is_china": False},
    "SPK": {"name_zh": "札幌",      "name_en": "Sapporo",       "country": "JP", "is_china": False},
    "FUK": {"name_zh": "福冈",      "name_en": "Fukuoka",       "country": "JP", "is_china": False},
    "SEL": {"name_zh": "首尔",      "name_en": "Seoul",          "country": "KR", "is_china": False},
    "OKA": {"name_zh": "冲绳",      "name_en": "Okinawa",       "country": "JP", "is_china": False},

    "SEL": {"name_zh": "首尔",      "name_en": "Seoul",         "country": "KR", "is_china": False},
    "CJU": {"name_zh": "济州",      "name_en": "Jeju",          "country": "KR", "is_china": False},
    "PUS": {"name_zh": "釜山",      "name_en": "Busan",         "country": "KR", "is_china": False},

    "BKK": {"name_zh": "曼谷",      "name_en": "Bangkok",       "country": "TH", "is_china": False},
    "HKT": {"name_zh": "普吉",      "name_en": "Phuket",        "country": "TH", "is_china": False},
    "SIN": {"name_zh": "新加坡",    "name_en": "Singapore",     "country": "SG", "is_china": False},
    "KUL": {"name_zh": "吉隆坡",    "name_en": "Kuala Lumpur",  "country": "MY", "is_china": False},
    "HAN": {"name_zh": "河内",      "name_en": "Hanoi",         "country": "VN", "is_china": False},
    "SGN": {"name_zh": "胡志明",    "name_en": "Ho Chi Minh",   "country": "VN", "is_china": False},
    "MNL": {"name_zh": "马尼拉",    "name_en": "Manila",        "country": "PH", "is_china": False},

    "MEL": {"name_zh": "墨尔本",    "name_en": "Melbourne",     "country": "AU", "is_china": False},
    "SYD": {"name_zh": "悉尼",      "name_en": "Sydney",        "country": "AU", "is_china": False},
    "BNE": {"name_zh": "布里斯班",  "name_en": "Brisbane",      "country": "AU", "is_china": False},
    "AKL": {"name_zh": "奥克兰",    "name_en": "Auckland",      "country": "NZ", "is_china": False},

    "LON": {"name_zh": "伦敦",      "name_en": "London",        "country": "GB", "is_china": False},
    "PAR": {"name_zh": "巴黎",      "name_en": "Paris",         "country": "FR", "is_china": False},
    "FRA": {"name_zh": "法兰克福",  "name_en": "Frankfurt",     "country": "DE", "is_china": False},
    "ROM": {"name_zh": "罗马",      "name_en": "Rome",          "country": "IT", "is_china": False},
    "MOW": {"name_zh": "莫斯科",    "name_en": "Moscow",        "country": "RU", "is_china": False},

    "NYC": {"name_zh": "纽约",      "name_en": "New York",      "country": "US", "is_china": False},
    "LAX": {"name_zh": "洛杉矶",    "name_en": "Los Angeles",   "country": "US", "is_china": False},
    "SFO": {"name_zh": "旧金山",    "name_en": "San Francisco", "country": "US", "is_china": False},
    "YVR": {"name_zh": "温哥华",    "name_en": "Vancouver",     "country": "CA", "is_china": False},
    "YTO": {"name_zh": "多伦多",    "name_en": "Toronto",       "country": "CA", "is_china": False},
}


# ── 平台特定覆盖 ──────────────────────────────────────
# 如果某个平台使用非标准 IATA 码，在这里覆盖
# 当前所有平台均使用标准 IATA 三字码

PLATFORM_OVERRIDES: dict[str, dict[str, str]] = {
    "tongcheng": {
        "BJS": "PEK",  # 同程用 PEK 而非 BJS
    },
}


def resolve_city(name: str) -> str:
    """将城市名解析为 IATA 三字码。

    支持：中文名（"香港", "墨尔本"）→ IATA 码
    也支持直接传入 IATA 码（"HKG", "MEL"）→ 原样返回
    不区分大小写。

    Raises:
        KeyError: 无法识别的城市名
    """
    # 直接是 IATA 码
    upper = name.upper().strip()
    if upper in IATA_INFO:
        return upper

    # 中文名查找
    if name in NAME_TO_IATA:
        return NAME_TO_IATA[name]

    raise KeyError(
        f"无法识别的城市: '{name}'。"
        f"请使用中文名（如 '香港'）或 IATA 三字码（如 'HKG'）。"
        f"已注册城市: {', '.join(sorted(NAME_TO_IATA.keys()))}"
    )


def get_city_name(code: str, lang: str = "zh") -> str:
    """IATA 码 → 城市显示名。"""
    info = IATA_INFO.get(code.upper())
    if not info:
        return code
    return info.get("name_zh" if lang == "zh" else "name_en", code)


def is_china(code: str) -> bool:
    """判断 IATA 码是否属于中国（含港澳台）。"""
    info = IATA_INFO.get(code.upper())
    return info["is_china"] if info else False


def is_domestic_route(dep_code: str, arr_code: str) -> bool:
    """判断航线是否为国内航线。双方都在中国境内即为国内。"""
    return is_china(dep_code) and is_china(arr_code)


def resolve_route(depart: str, arrive: str) -> tuple[str, str, str]:
    """解析航线：返回 (depart_code, arrive_code, type)。

    type: "domestic" | "international"
    """
    dep_code = resolve_city(depart)
    arr_code = resolve_city(arrive)
    route_type = "domestic" if is_domestic_route(dep_code, arr_code) else "international"
    return dep_code, arr_code, route_type


def get_platform_code(platform: str, iata_code: str) -> str:
    """获取平台特定的城市代码（如有覆盖则返回覆盖值，否则返回 IATA）。"""
    overrides = PLATFORM_OVERRIDES.get(platform, {})
    return overrides.get(iata_code.upper(), iata_code.upper())


def register_city(name: str, iata: str, name_en: str = "", country: str = "XX", is_china: bool = False):
    """动态注册新城市（运行时扩展，不修改文件）。

    用法:
        register_city("珀斯", "PER", "Perth", "AU", False)
    """
    NAME_TO_IATA[name] = iata.upper()
    IATA_INFO[iata.upper()] = {
        "name_zh": name,
        "name_en": name_en or name,
        "country": country,
        "is_china": is_china,
    }
