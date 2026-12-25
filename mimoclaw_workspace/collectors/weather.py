"""天气采集器 — 使用 wttr.in 免费 API。"""

from typing import Any

import httpx

from .base import Collector


class WeatherCollector(Collector):
    name = "weather"
    description = "当前天气信息 (基于 wttr.in)"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__(config)
        self.city = self.config.get("city", "Beijing")
        self.lang = self.config.get("lang", "zh")

    def collect(self) -> dict[str, Any]:
        url = f"https://wttr.in/{self.city}?format=j1&lang={self.lang}"
        resp = httpx.get(url, timeout=15, headers={"Accept-Language": self.lang})
        resp.raise_for_status()
        data = resp.json()

        current = data.get("current_condition", [{}])[0]
        weather_desc_list = current.get("lang_zh", current.get("weatherDesc", [{}]))
        desc = weather_desc_list[0].get("value", "") if weather_desc_list else ""

        # 未来 3 天预报
        forecast = []
        for day in data.get("weather", [])[:3]:
            forecast.append({
                "date": day.get("date"),
                "max_temp_c": day.get("maxtempC"),
                "min_temp_c": day.get("mintempC"),
                "avg_temp_c": day.get("avgtempC"),
                "desc": day.get("hourly", [{}])[4].get("lang_zh", [{}])[0].get("value", "")
                         if len(day.get("hourly", [])) > 4 else "",
            })

        return {
            "data": {
                "city": self.city,
                "temperature_c": current.get("temp_C"),
                "feels_like_c": current.get("FeelsLikeC"),
                "humidity": current.get("humidity"),
                "wind_kmph": current.get("windspeedKmph"),
                "wind_dir": current.get("winddir16Point"),
                "visibility_km": current.get("visibility"),
                "uv_index": current.get("uvIndex"),
                "pressure_mb": current.get("pressure"),
                "description": desc,
                "forecast": forecast,
            }
        }
