"""黄金金价采集器 — 通过 tmini.net API 获取实时金价。"""

from typing import Any

import httpx

from .base import Collector

GOLD_API_URL = "https://tmini.net/api/gold-price"

# 需要采集的金属名称（API 返回的 name 字段精确匹配）
TARGET_METALS = ["黄金_9999", "伦敦金(现货黄金)", "白银价格"]


class GoldCollector(Collector):
    name = "gold"
    description = "实时黄金价格 (黄金9999 / 伦敦金 / 白银)"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__(config)
        self.api_url = self.config.get("api_url", GOLD_API_URL)

    def collect(self) -> dict[str, Any]:
        resp = httpx.get(self.api_url, timeout=10)
        resp.raise_for_status()
        payload = resp.json()

        metals_raw = payload.get("metals", [])
        by_name = {m["name"]: m for m in metals_raw if "name" in m}

        collected: dict[str, Any] = {}
        for target in TARGET_METALS:
            m = by_name.get(target)
            if m is None:
                collected[target] = {"error": f"API 响应中未找到 {target}"}
                continue
            collected[target] = {
                "sell_price": m.get("sell_price"),
                "today_price": m.get("today_price"),
                "high_price": m.get("high_price"),
                "low_price": m.get("low_price"),
                "unit": m.get("unit"),
                "updated": m.get("updated"),
            }

        return {
            "data": {
                "metals": collected,
                "date": payload.get("date"),
                "source": "tmini.net",
            }
        }
