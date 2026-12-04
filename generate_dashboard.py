#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kobo Libra 2 待機資訊面板產圖程式 (1264 x 1680, 16階灰階 PNG)
功能：國曆日期、台灣假期名稱、農曆與二十四節氣、今日天氣概況與溫度、穿衣提示
"""

import argparse
import datetime
import os
import sys
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

try:
    from lunar_python import Solar
except ImportError:
    Solar = None

# ================= 使用者設定區 =================
CITY_NAME = os.environ.get("CITY_NAME", "新北市土城區")
LAT = float(os.environ.get("LAT", "24.9722"))
LON = float(os.environ.get("LON", "121.4433"))
OUTPUT_PATH = os.environ.get("OUTPUT_PATH", "dashboard.png")
# ===============================================

WIDTH, HEIGHT = 1264, 1680
TZ_TW = datetime.timezone(datetime.timedelta(hours=8))

WEEKDAYS_ZH = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

# 台灣固定國定假日與重要節日 (月, 日): 名稱
SOLAR_HOLIDAYS = {
    (1, 1): "中華民國開國紀念日（元旦）",
    (2, 28): "和平紀念日",
    (4, 4): "兒童節",
    (5, 1): "勞動節",
    (9, 28): "教師節",
    (10, 10): "國慶日",
    (10, 25): "台灣光復節",
    (12, 25): "行憲紀念日",
}

# 農曆傳統節日 (農曆月, 農曆日): 名稱
LUNAR_HOLIDAYS = {
    (1, 1): "春節（大年初一）",
    (1, 2): "春節（大年初二）",
    (1, 3): "春節（大年初三）",
    (1, 15): "元宵節",
    (5, 5): "端午節",
    (7, 7): "七夕",
    (7, 15): "中元節",
    (8, 15): "中秋節",
    (9, 9): "重陽節",
}

WMO_WEATHER_MAP = {
    0: ("晴朗無雲", "sun"),
    1: ("大致晴朗", "sun"),
    2: ("多雲時晴", "partly_cloudy"),
    3: ("陰天多雲", "cloud"),
    45: ("起霧", "cloud"),
    48: ("濃霧", "cloud"),
    51: ("毛毛細雨", "rain"),
    53: ("小雨", "rain"),
    55: ("綿綿細雨", "rain"),
    61: ("短暫陣雨", "rain"),
    63: ("中雨", "rain"),
    65: ("大雨", "rain"),
    80: ("局部陣雨", "rain"),
    81: ("陣雨", "rain"),
    82: ("強陣雨", "rain"),
    95: ("雷陣雨", "storm"),
    96: ("雷雨", "storm"),
    99: ("強雷雨", "storm"),
}


def find_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        # GitHub Actions Ubuntu (fonts-noto-cjk) & Linux
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansTC-Bold.otf" if bold else "/usr/share/fonts/opentype/noto/NotoSansTC-Regular.otf",
        # Windows fallback
        "C:/Windows/Fonts/msjhbd.ttc" if bold else "C:/Windows/Fonts/msjh.ttc",
        # macOS fallback
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def get_lunar_and_holiday(now: datetime.datetime):
    """計算農曆日期、二十四節氣與台灣假期名稱"""
    holiday_name = SOLAR_HOLIDAYS.get((now.month, now.day), "")
    lunar_text = ""
    jieqi_text = ""

    if Solar is not None:
        solar = Solar.fromYmd(now.year, now.month, now.day)
        lunar = solar.getLunar()
        lunar_month = lunar.getMonthInChinese()
        lunar_day = lunar.getDayInChinese()
        lunar_text = f"農曆{lunar_month}月{lunar_day}"

        # 檢查除夕（農曆十二月最後一天：隔天是正月初一）
        tomorrow = now + datetime.timedelta(days=1)
        tmr_lunar = Solar.fromYmd(tomorrow.year, tomorrow.month, tomorrow.day).getLunar()
        if tmr_lunar.getMonth() == 1 and tmr_lunar.getDay() == 1:
            holiday_name = "農曆除夕"
        elif (lunar.getMonth(), lunar.getDay()) in LUNAR_HOLIDAYS:
            lunar_h = LUNAR_HOLIDAYS[(lunar.getMonth(), lunar.getDay())]
            holiday_name = f"{holiday_name} / {lunar_h}" if holiday_name else lunar_h

        # 二十四節氣
        current_jq = lunar.getJieQi()
        if current_jq:
            jieqi_text = f"今日節氣：{current_jq}"
            if current_jq == "清明":
                holiday_name = f"{holiday_name} / 清明節" if holiday_name else "清明節"
        else:
            prev_jq = lunar.getPrevJieQi(True)
            next_jq = lunar.getNextJieQi(True)
            next_solar = next_jq.getSolar()
            next_dt = datetime.date(next_solar.getYear(), next_solar.getMonth(), next_solar.getDay())
            days_left = (next_dt - now.date()).days
            jieqi_text = f"{prev_jq.getName()}後・距{next_jq.getName()} {days_left} 天"
    else:
        lunar_text = "（請安裝 lunar-python 顯示農曆）"
        jieqi_text = ""

    return holiday_name, lunar_text, jieqi_text


def fetch_weather(demo: bool = False):
    """從 Open-Meteo 免費 API 取得台灣即時天氣與今日預報（免 API Key）"""
    if demo:
        return {
            "temp": 19,
            "apparent": 18,
            "min_temp": 15,
            "max_temp": 22,
            "rain_prob": 20,
            "desc": "多雲時晴",
            "icon": "partly_cloudy",
            "humidity": 72,
        }

    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={LAT}&longitude={LON}"
        "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"
        "&timezone=Asia%2FTaipei&forecast_days=1"
    )
    resp = requests.get(url, timeout=20)
    resp.raise_for_status()
    data = resp.json()

    cur = data["current"]
    daily = data["daily"]
    wcode = int(cur.get("weather_code", 2))
    desc, icon = WMO_WEATHER_MAP.get(wcode, ("多雲", "cloud"))

    return {
        "temp": round(cur["temperature_2m"]),
        "apparent": round(cur["apparent_temperature"]),
        "min_temp": round(daily["temperature_2m_min"][0]),
        "max_temp": round(daily["temperature_2m_max"][0]),
        "rain_prob": int(daily["precipitation_probability_max"][0] or 0),
        "desc": desc,
        "icon": icon,
        "humidity": int(cur.get("relative_humidity_2m", 70)),
    }


def get_clothing_advice(w: dict) -> tuple[str, str]:
    """依據體感溫度、日夜溫差與降雨機率產生兩行穿衣提示"""
    t = w["apparent"]
    spread = w["max_temp"] - w["min_temp"]
    rain = w["rain_prob"]

    if t >= 30:
        line1 = "天氣炎熱，建議透氣短袖、防曬與多補水"
    elif t >= 25:
        line1 = "溫暖微熱，短袖或薄棉質衣物即可"
    elif t >= 21:
        line1 = "氣候舒適，建議短袖搭薄襯衫或薄外套"
    elif t >= 17:
        line1 = "微涼舒適，建議長袖上衣加防風薄外套"
    elif t >= 13:
        line1 = "偏冷，建議洋蔥式穿搭：長袖、針織衫加外套"
    else:
        line1 = "寒流低溫，務必穿保暖厚外套與防風配件"

    extras = []
    if spread >= 7:
        extras.append(f"日夜溫差達 {spread}°C，早晚記得添衣")
    if rain >= 60:
        extras.append("降雨機率高，出門請攜帶雨具並穿防滑鞋")
    elif rain >= 30:
        extras.append("局部有短暫雨，建議隨身備折疊傘")
    else:
        extras.append("今日降雨機率低，適合戶外活動")

    return line1, "；".join(extras)


def draw_weather_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, icon_type: str):
    """手繪高對比電子紙向量風天氣圖示"""
    stroke = 10
    if icon_type == "sun":
        r = 56
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=0, width=stroke)
        import math
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            x1, y1 = cx + 76 * math.cos(rad), cy + 76 * math.sin(rad)
            x2, y2 = cx + 104 * math.cos(rad), cy + 104 * math.sin(rad)
            draw.line((x1, y1, x2, y2), fill=0, width=stroke)
    elif icon_type == "partly_cloudy":
        # Sun behind
        sx, sy, sr = cx - 42, cy - 36, 42
        draw.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), outline=0, width=stroke)
        import math
        for deg in [180, 225, 270, 315]:
            rad = math.radians(deg)
            draw.line((sx + 56 * math.cos(rad), sy + 56 * math.sin(rad),
                       sx + 76 * math.cos(rad), sy + 76 * math.sin(rad)), fill=0, width=stroke)
        # Cloud front
        draw.rounded_rectangle((cx - 75, cy - 4, cx + 95, cy + 68), radius=36, fill=255, outline=0, width=stroke)
        draw.ellipse((cx - 48, cy - 46, cx + 38, cy + 40), fill=255, outline=0, width=stroke)
        draw.ellipse((cx + 8, cy - 26, cx + 78, cy + 44), fill=255, outline=0, width=stroke)
        draw.rectangle((cx - 42, cy + 2, cx + 62, cy + 60), fill=255)
        draw.line((cx - 40, cy + 68, cx + 60, cy + 68), fill=0, width=stroke)
    elif icon_type in ("rain", "storm"):
        draw.rounded_rectangle((cx - 90, cy - 46, cx + 90, cy + 26), radius=36, fill=240, outline=0, width=stroke)
        draw.ellipse((cx - 56, cy - 88, cx + 30, cy - 2), fill=240, outline=0, width=stroke)
        draw.ellipse((cx + 4, cy - 68, cx + 74, cy + 2), fill=240, outline=0, width=stroke)
        draw.rectangle((cx - 50, cy - 40, cx + 56, cy + 18), fill=240)
        draw.line((cx - 54, cy + 26, cx + 54, cy + 26), fill=0, width=stroke)
        for dx in (-48, 0, 48):
            draw.line((cx + dx + 8, cy + 46, cx + dx - 10, cy + 88), fill=0, width=stroke)
    else:  # cloud
        draw.rounded_rectangle((cx - 92, cy - 22, cx + 92, cy + 54), radius=38, fill=240, outline=0, width=stroke)
        draw.ellipse((cx - 56, cy - 68, cx + 34, cy + 22), fill=240, outline=0, width=stroke)
        draw.ellipse((cx + 6, cy - 46, cx + 78, cy + 26), fill=240, outline=0, width=stroke)
        draw.rectangle((cx - 52, cy - 16, cx + 60, cy + 46), fill=240)
        draw.line((cx - 56, cy + 54, cx + 56, cy + 54), fill=0, width=stroke)


def render_dashboard(now: datetime.datetime, weather: dict, out_path: str):
    img = Image.new("L", (WIDTH, HEIGHT), 255)  # 8-bit grayscale, white background
    draw = ImageDraw.Draw(img)

    holiday_name, lunar_text, jieqi_text = get_lunar_and_holiday(now)
    weekday = WEEKDAYS_ZH[now.weekday()]
    tip1, tip2 = get_clothing_advice(weather)

    # Fonts
    f_year = find_font(44, bold=False)
    f_day_big = find_font(220, bold=True)
    f_weekday = find_font(62, bold=True)
    f_holiday = find_font(38, bold=True)
    f_lunar = find_font(42, bold=False)
    f_city = find_font(48, bold=True)
    f_temp_big = find_font(150, bold=True)
    f_temp_sub = find_font(42, bold=False)
    f_tip_title = find_font(42, bold=True)
    f_tip_body = find_font(38, bold=False)
    f_footer = find_font(32, bold=False)

    # Outer subtle frame
    draw.rounded_rectangle((44, 44, WIDTH - 44, HEIGHT - 44), radius=36, outline=180, width=3)

    # === Zone 1: 日期、假期、農曆與節氣 ===
    draw.text((WIDTH // 2, 118), f"{now.year} 年 {now.month} 月", fill=60, font=f_year, anchor="mm")

    # Big Day Number on left, Weekday + Holiday on right
    draw.text((370, 290), f"{now.day:02d}", fill=0, font=f_day_big, anchor="mm")
    draw.text((790, 240), weekday, fill=0, font=f_weekday, anchor="mm")

    if holiday_name:
        bbox = draw.textbbox((0, 0), holiday_name, font=f_holiday)
        tw = bbox[2] - bbox[0]
        pw = max(tw + 64, 240)
        px0 = 790 - pw // 2
        draw.rounded_rectangle((px0, 306, px0 + pw, 378), radius=36, fill=235, outline=0, width=3)
        draw.text((790, 342), holiday_name, fill=0, font=f_holiday, anchor="mm")
    else:
        draw.text((790, 342), "平日・祝你有美好的一天", fill=100, font=f_footer, anchor="mm")

    lunar_line = f"{lunar_text}　|　{jieqi_text}" if jieqi_text else lunar_text
    draw.text((WIDTH // 2, 466), lunar_line, fill=40, font=f_lunar, anchor="mm")

    # Divider 1
    draw.line((100, 540, WIDTH - 100, 540), fill=160, width=3)

    # === Zone 2: 今日天氣與溫度 ===
    draw.text((WIDTH // 2, 626), f"{CITY_NAME}・{weather['desc']}", fill=0, font=f_city, anchor="mm")

    draw_weather_icon(draw, 340, 820, weather["icon"])
    draw.text((810, 790), f"{weather['temp']}°C", fill=0, font=f_temp_big, anchor="mm")
    draw.text(
        (810, 916),
        f"高低 {weather['min_temp']}° / {weather['max_temp']}°　降雨 {weather['rain_prob']}%",
        fill=50,
        font=f_temp_sub,
        anchor="mm",
    )
    draw.text(
        (810, 978),
        f"體感 {weather['apparent']}°C　濕度 {weather['humidity']}%",
        fill=90,
        font=f_footer,
        anchor="mm",
    )

    # Divider 2
    draw.line((100, 1066, WIDTH - 100, 1066), fill=160, width=3)

    # === Zone 3: 穿衣提示卡片 ===
    draw.rounded_rectangle((100, 1136, WIDTH - 100, 1456), radius=36, fill=242, outline=0, width=4)
    draw.text((WIDTH // 2, 1208), "今日穿衣提示", fill=0, font=f_tip_title, anchor="mm")
    draw.line((220, 1254, WIDTH - 220, 1254), fill=180, width=2)
    draw.text((WIDTH // 2, 1320), tip1, fill=0, font=f_tip_body, anchor="mm")
    draw.text((WIDTH // 2, 1388), tip2, fill=60, font=f_footer, anchor="mm")

    # === Zone 4: 底部更新時間 ===
    update_str = now.strftime("%Y/%m/%d %H:%M")
    draw.text(
        (WIDTH // 2, 1554),
        f"最後更新：{update_str}（每日 06:00 / 12:00 / 18:00 自動刷新）",
        fill=90,
        font=f_footer,
        anchor="mm",
    )

    img.save(out_path, format="PNG", optimize=True)
    print(f"已產生待機圖片：{out_path} ({WIDTH}x{HEIGHT})")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="使用離線範例資料測試產圖")
    args = parser.parse_args()

    now = datetime.datetime.now(TZ_TW)
    weather = fetch_weather(demo=args.demo)
    render_dashboard(now, weather, OUTPUT_PATH)


if __name__ == "__main__":
    main()
