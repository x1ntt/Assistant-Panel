"""Sina gold quotes adapted to the existing PersonalApiV2 metals contract."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import json
import math
import re
import ssl
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from .base import Collector

GOLD_API_URL = "https://hq.sinajs.cn/list=hf_XAU,gds_AU9999,hf_XAG"
LEGACY_GOLD_API_URL = "https://tmini.net/api/gold-price"
SINA_REFERER = "https://finance.sina.com.cn/futures/quotes/hf_XAU.shtml"
SINA_HEADERS = {
    "Referer": SINA_REFERER,
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Cache-Control": "no-cache",
}
TARGET_METALS = ["黄金_9999", "伦敦金(现货黄金)", "白银价格"]
INSTRUMENTS = [
    ("黄金_9999", "gds_AU9999", "元/克"),
    ("伦敦金(现货黄金)", "hf_XAU", "美元/盎司"),
    ("白银价格", "hf_XAG", "美元/盎司"),
]
BEIJING = timezone(timedelta(hours=8))
MINUTE_BASE_URL = "https://stock.finance.sina.com.cn/futures/api/jsonp.php/var%20_gold=/GlobalFuturesService.getGlobalFuturesMinLine?symbol="
MINUTE_INSTRUMENTS = [("伦敦金(现货黄金)", "XAU", "hf_XAU"), ("白银价格", "XAG", "hf_XAG")]
QUOTE_RETRY_SECONDS = 300
FX_API_URL = "https://vip.stock.finance.sina.com.cn/forex/api/jsonp.php/var%20_fx=/NewForexService.getMinKline?symbol=fx_susdcny&scale=1&datalen=1"
TROY_OUNCE_GRAMS = Decimal("31.1034768")
SOURCE_MAX_AGE = 900


class SinaForbidden(ValueError):
    """A rejected quote endpoint can be replaced by the public minute service."""


def normalize_gold_url(value):
    """Upgrade the old default in memory without rewriting identity/Key/settings."""
    if value is None or (isinstance(value, str) and value.strip().rstrip("/") == LEGACY_GOLD_API_URL):
        return GOLD_API_URL
    return value


def _price(value: str, optional: bool = False):
    if isinstance(value, bool):
        raise ValueError("报价不是有效数字")
    if optional and not value.strip():
        return None
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("报价不是有效数字") from exc
    if optional and result == 0:
        return None
    if not math.isfinite(result) or result <= 0:
        raise ValueError("报价不是有效正数")
    return result


def parse_sina_quotes(text: str) -> dict[str, Any]:
    # Data extraction only: never execute/eval the JavaScript returned upstream.
    entries = dict(re.findall(r'\bvar\s+hq_str_(\w+)\s*=\s*"([^"\r\n]*)"\s*;', text))
    metals = {}
    dates = []
    for target, symbol, unit in INSTRUMENTS:
        fields = entries.get(symbol, "").split(",")
        try:
            if len(fields) < 14:
                raise ValueError("缺少完整行情数据")
            quoted = datetime.strptime(fields[12] + " " + fields[6], "%Y-%m-%d %H:%M:%S").replace(tzinfo=BEIJING)
            latest = _price(fields[0])
            metals[target] = {
                # Compatibility name: the panel historically reads sell_price.
                # This value is the latest quote, not an executable dealer ask.
                "sell_price": latest,
                "last_price": latest,
                "price_type": "latest",
                "today_price": _price(fields[8], optional=True),
                "high_price": _price(fields[4], optional=True),
                "low_price": _price(fields[5], optional=True),
                "unit": unit,
                "updated": quoted.isoformat(timespec="seconds"),
                "quoted_at": int(quoted.timestamp()),
                "symbol": symbol,
            }
            dates.append(quoted.date().isoformat())
        except (ValueError, OverflowError) as exc:
            metals[target] = {"error": f"新浪 {symbol}：{exc}", "symbol": symbol, "unit": unit}
    # The desktop panel displays the two gold instruments, not silver. A silver-
    # only response must not advertise healthy gold data to existing clients.
    usable_gold = any("sell_price" in metals[name] for name in TARGET_METALS[:2])
    return {
        "status": "ok" if usable_gold else "error",
        "error": None if usable_gold else "新浪未返回有效黄金报价，请检查上游响应。",
        "data": {"metals": metals, "date": max(dates) if dates else None, "source": "sina.com.cn", "transport": "quote"},
    }


def parse_sina_minutes(text: str, symbol: str) -> dict[str, Any]:
    """Extract JSON only; minute points are not daily OHLC or dealer prices."""
    if symbol not in {"XAU", "XAG"}:
        raise ValueError("新浪分钟入口只支持此处已验证的 XAU/XAG。")
    match = re.fullmatch(r'\s*(?:/\*.*?\*/\s*)?var\s+_gold\s*=\s*\((\{.*\})\)\s*;\s*', text, re.S)
    if not match:
        raise ValueError("新浪分钟响应不是预期的 JSONP 数据。")
    payload = json.loads(match.group(1))
    rows = payload.get("minLine_1d") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("新浪分钟接口未提供行情数据。")
    points = []
    for row in rows:
        if not isinstance(row, list) or len(row) not in (6, 10):
            raise ValueError("新浪分钟记录格式发生变化。")
        offset = 4 if len(row) == 10 else 0
        stamp, clock = row[-1], row[offset]
        if not isinstance(stamp, str) or not isinstance(clock, str):
            raise ValueError("新浪分钟记录缺少有效时间。")
        quoted = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BEIJING)
        if quoted.strftime("%H:%M") != clock:
            raise ValueError("新浪分钟记录的时间字段不一致。")
        price = _price(row[offset + 1])
        points.append((quoted, price))
    quoted, latest = max(points, key=lambda point: point[0])
    return {
        "sell_price": latest, "last_price": latest, "price_type": "minute",
        "today_price": None, "high_price": None, "low_price": None,
        "unit": "美元/盎司", "updated": quoted.isoformat(timespec="seconds"),
        "quoted_at": int(quoted.timestamp()), "symbol": "hf_" + symbol,
        "source": "sina-minute", "resolution_seconds": 60,
    }


def parse_sina_fx(text: str) -> dict[str, Any]:
    match = re.fullmatch(r'\s*(?:/\*.*?\*/\s*)?var\s+_fx\s*=\s*\((\[.*\])\)\s*;\s*', text, re.S)
    if not match:
        raise ValueError("新浪汇率响应不是预期的 JSONP 数据。")
    rows = json.loads(match.group(1))
    if not isinstance(rows, list) or not rows:
        raise ValueError("新浪未返回 USD/CNY 汇率。")
    points = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("d"), str):
            raise ValueError("新浪汇率记录缺少有效时间。")
        quoted = datetime.strptime(row["d"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=BEIJING)
        points.append((quoted, _price(row.get("c"))))
    quoted, rate = max(points, key=lambda point: point[0])
    return {"status": "ok", "base": "USD", "quote": "CNY", "rate": rate, "error": None,
            "quoted_at": int(quoted.timestamp()), "updated": quoted.isoformat(timespec="seconds"),
            "source": "sina-minute", "symbol": "fx_susdcny", "resolution_seconds": 60}


def _source_stale(quoted_at, now):
    return not isinstance(quoted_at, int) or now - quoted_at > SOURCE_MAX_AGE or quoted_at - now > 300


def _reference_price(london, rate):
    with localcontext() as context:
        context.prec = 40
        value = Decimal(str(london)) * Decimal(str(rate)) / TROY_OUNCE_GRAMS
        price = float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return _price(price)


def enrich_with_fx(result: dict, fx: dict, now: int) -> dict:
    """The same sample supplies XAU and FX; never label their conversion as SGE."""
    data = result["data"]
    metals = data["metals"]
    for metal in metals.values():
        if "sell_price" in metal:
            metal["stale"] = _source_stale(metal.get("quoted_at"), now)
    fx["stale"] = fx["status"] != "ok" or _source_stale(fx.get("quoted_at"), now)
    data["exchange_rates"] = {"USD_CNY": fx}
    london = metals.get("伦敦金(现货黄金)", {})
    derived = {"name": "9999参考价（伦敦金折算）", "estimated": True,
               "unit": "元/克", "price_type": "derived", "source": "sina-xau-usdcny"}
    price = None
    if "sell_price" in london and fx["status"] == "ok":
        try:
            price = _reference_price(london["sell_price"], fx["rate"])
        except (InvalidOperation, ValueError, OverflowError):
            derived["error"] = "9999折算结果无效，未发布参考价。"
    if price is not None:
        quoted_at = min(london["quoted_at"], fx["quoted_at"])
        derived.update({"sell_price": price, "last_price": price,
                        "today_price": None, "high_price": None, "low_price": None,
                        "quoted_at": quoted_at, "updated": datetime.fromtimestamp(quoted_at, BEIJING).isoformat(timespec="seconds"),
                        "gold_quoted_at": london["quoted_at"], "fx_quoted_at": fx["quoted_at"],
                        "fx_rate": fx["rate"], "troy_ounce_grams": str(TROY_OUNCE_GRAMS),
                        "formula": "XAU_USD_PER_OZ * USD_CNY / 31.1034768",
                        "stale": london["stale"] or fx["stale"]})
    else:
        derived.setdefault("error", "无法折算9999参考价：" + ("伦敦金不可用。" if "sell_price" not in london else "USD/CNY 汇率不可用。"))
        derived["stale"] = True
    # Always return the requested reference price, even if the quote endpoint
    # also supplies an actual domestic price with a different market definition.
    metals["黄金_9999"] = derived
    data["calculated_at"] = now
    data["partial"] = ("sell_price" not in derived or "sell_price" not in london
                       or fx["status"] != "ok" or any("error" in metal for metal in metals.values()))
    data["note"] = "9999为伦敦金与USD/CNY折算参考价，未包含国内溢价/折价及费用；各行情时间分别保留。"
    usable = "sell_price" in london or fx["status"] == "ok"
    result["status"] = "ok" if usable else "error"
    result["error"] = None if usable else "伦敦金与汇率均不可用，请查看各项 error 或运行 --diagnose-gold。"
    return result


class GoldCollector(Collector):
    name = "gold"
    description = "新浪行情 (9999折算参考价 / 伦敦金 / USD/CNY / 伦敦银)"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__(config)
        self.api_url = normalize_gold_url(self.config.get("api_url"))
        self.use_env_proxy = self.config.get("use_env_proxy", True)
        self.source = self.config.get("source", "minute" if self.api_url == GOLD_API_URL else "quote")
        if self.source not in ("auto", "quote", "minute"):
            raise ValueError("gold.source 必须为 auto、quote 或 minute。")
        self._quote_retry_at = 0.0
        # Use system roots as well, including Windows' certificate store.
        self.ssl_context = ssl.create_default_context()

    def _get(self, url, observer):
        if observer:
            observer("request", {"url": url, "headers": dict(SINA_HEADERS)})
        response = httpx.get(url, timeout=10, verify=self.ssl_context, follow_redirects=False,
                             trust_env=self.use_env_proxy, headers=dict(SINA_HEADERS))
        if observer:
            observer("response", {"status": response.status_code, "headers": {
                name: response.headers[name] for name in ("server", "content-type", "via", "x-cache") if name in response.headers}})
        if len(response.content) > 2 * 1024 * 1024:
            raise ValueError("新浪行情响应超过 2 MiB，停止解析。")
        return response

    def _quote(self, observer):
        urls = [self.api_url]
        parsed = urlsplit(self.api_url)
        # A second public URL form avoids reusing a cached refusal. Only retry
        # the known Sina endpoint, never rewrite a custom proxy or its tokens.
        if (self.source == "quote" and parsed.scheme == "https" and parsed.hostname == "hq.sinajs.cn"
                and parsed.path == "/list=hf_XAU,gds_AU9999,hf_XAG" and not parsed.query):
            urls.append("https://hq.sinajs.cn/?rn=" + str(time.time_ns()) + "&list=hf_XAU,gds_AU9999,hf_XAG")
        for index, url in enumerate(urls):
            response = self._get(url, observer)
            if response.status_code == 403:
                if index + 1 < len(urls):
                    continue
                raise SinaForbidden("新浪行情 HTTP 403：已发送 Referer 和浏览器请求头，仍被上游或代理拒绝。"
                                 "请在该机器运行 python3 node.py --diagnose-gold；再加 --direct 对比代理影响。"
                                 "若两种方式均为 403，需进一步检查该机器的出口访问；不是 PersonalApiV2 Key 认证错误。")
            response.raise_for_status()
            return parse_sina_quotes(response.content.decode("gb18030"))

    def _minute(self, observer):
        metals = {}
        for name, symbol, quote_symbol in MINUTE_INSTRUMENTS:
            try:
                response = self._get(MINUTE_BASE_URL + symbol, observer)
                response.raise_for_status()
                metals[name] = parse_sina_minutes(response.content.decode("gb18030"), symbol)
            except (httpx.HTTPError, ValueError, UnicodeError, OverflowError) as exc:
                detail = ("HTTP " + str(exc.response.status_code)) if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__ + ": " + str(exc)
                metals[name] = {"error": "新浪分钟 " + symbol + "：" + detail, "symbol": quote_symbol, "unit": "美元/盎司"}
        usable_gold = "sell_price" in metals["伦敦金(现货黄金)"]
        dates = [datetime.fromtimestamp(metal["quoted_at"], BEIJING).date().isoformat()
                 for metal in metals.values() if "quoted_at" in metal]
        return {
            "status": "ok" if usable_gold else "error",
            "error": None if usable_gold else "新浪分钟黄金获取失败：" + metals["伦敦金(现货黄金)"]["error"] + "；请运行 python3 node.py --diagnose-gold 查看请求。",
            "data": {"metals": metals, "date": max(dates) if dates else None,
                     "source": "sina.com.cn", "transport": "minute"},
        }

    def _market(self, observer=None) -> dict[str, Any]:
        if self.source == "minute":
            return self._minute(observer)
        can_fallback = self.source == "auto" and self.api_url == GOLD_API_URL
        if can_fallback and time.monotonic() < self._quote_retry_at:
            if observer:
                observer("fallback", {"message": "报价入口处于 403 冷却期，使用新浪分钟行情。"})
            return self._minute(observer)
        try:
            return self._quote(observer)
        except SinaForbidden:
            if not can_fallback:
                raise
            self._quote_retry_at = time.monotonic() + QUOTE_RETRY_SECONDS
            if observer:
                observer("fallback", {"message": "报价入口返回 403，改取 stock.finance.sina.com.cn 分钟行情；五分钟后重试报价入口。"})
            return self._minute(observer)

    def collect(self, *, observer=None) -> dict[str, Any]:
        try:
            result = self._market(observer)
        except (httpx.HTTPError, ValueError, UnicodeError, OverflowError) as exc:
            detail = "HTTP " + str(exc.response.status_code) if isinstance(exc, httpx.HTTPStatusError) else str(exc)
            result = {"data": {"source": "sina.com.cn", "transport": self.source, "metals": {
                "伦敦金(现货黄金)": {"error": "伦敦金采集失败：" + detail, "unit": "美元/盎司"},
                "白银价格": {"error": "金属报价采集失败：" + detail, "unit": "美元/盎司"}}}}
        try:
            response = self._get(FX_API_URL, observer)
            response.raise_for_status()
            fx = parse_sina_fx(response.content.decode("gb18030"))
        except (httpx.HTTPError, ValueError, UnicodeError, OverflowError) as exc:
            detail = "HTTP " + str(exc.response.status_code) if isinstance(exc, httpx.HTTPStatusError) else str(exc)
            fx = {"status": "error", "base": "USD", "quote": "CNY", "rate": None,
                  "quoted_at": None, "error": "新浪USD/CNY采集失败：" + detail, "source": "sina-minute"}
        return enrich_with_fx(result, fx, int(time.time()))
