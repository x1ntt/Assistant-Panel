#!/usr/bin/env python3
"""Test three public gold-price providers with Python 3.9+ (standard library only).

    python gold_api_tester.py                         # Interactive menu
    python gold_api_tester.py --provider all          # Two samples, 30 s apart
    python gold_api_tester.py --provider sina --rounds 1 --raw
    python gold_api_tester.py --provider gold-api --rounds 3 --interval 60

All displayed times are Beijing time. No PersonalApiV2 Key/configuration is read.
The providers use different markets/price definitions; compare a provider against
its own previous sample, not against another provider's number.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import ssl
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

BEIJING = timezone(timedelta(hours=8))
PROVIDERS = {
    "sina": ("新浪行情", [("sina", "https://hq.sinajs.cn/list=hf_XAU,gds_AU9999,hf_XAG")]),
    "gold-api": ("Gold API", [
        ("XAU", "https://api.gold-api.com/price/XAU"),
        ("XAG", "https://api.gold-api.com/price/XAG"),
    ]),
    "standard-bullion": ("Standard Bullion", [("spot", "https://standardbullion.com/spot-prices.json")]),
}


@dataclass(frozen=True)
class Quote:
    symbol: str
    name: str
    unit: str
    prices: dict[str, str]
    quoted_at: datetime


def number(value) -> str:
    if isinstance(value, bool) or value is None:
        raise ValueError("报价缺少有效数字")
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"报价不是数字：{value!r}") from exc
    if not result.is_finite() or result <= 0:
        raise ValueError(f"报价必须为有限正数：{value!r}")
    return format(result.normalize(), "f")


def iso_time(value) -> datetime:
    if not isinstance(value, str):
        raise ValueError("响应缺少行情时间")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        raise ValueError("上游行情时间缺少时区，无法确认更新时间")
    return result


def parse_quotes(provider: str, instrument: str, text: str) -> list[Quote]:
    if provider == "sina":
        # Parse data strings only; never eval/execute the JavaScript response.
        entries = dict(re.findall(r'\bvar\s+hq_str_(\w+)\s*=\s*"([^"\r\n]*)"\s*;', text))
        rows = []
        for symbol, name, unit in [
            ("gds_AU9999", "沪金 Au99.99", "人民币/克"),
            ("hf_XAU", "伦敦金", "美元/金衡盎司"),
            ("hf_XAG", "伦敦银", "美元/金衡盎司"),
        ]:
            fields = entries.get(symbol, "").split(",")
            if len(fields) < 14:
                raise ValueError(f"新浪未返回 {symbol} 的完整报价")
            quoted = datetime.strptime(fields[12] + " " + fields[6], "%Y-%m-%d %H:%M:%S").replace(tzinfo=BEIJING)
            prices = {"最新价": number(fields[0]), "最高价": number(fields[4]), "最低价": number(fields[5])}
            rows.append(Quote(symbol, name, unit, prices, quoted))
        return rows
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ValueError("响应必须为 JSON 对象")
    if provider == "gold-api":
        if payload.get("symbol") != instrument or payload.get("currency") != "USD":
            raise ValueError("Gold API 返回了非预期的品种或币种")
        return [Quote(instrument, str(payload.get("name", instrument)), "美元/金衡盎司",
                      {"现货参考价": number(payload.get("price"))}, iso_time(payload.get("updatedAt")))]
    if provider == "standard-bullion":
        if payload.get("unit") != "USD per troy ounce":
            raise ValueError("Standard Bullion 报价单位发生变化，请检查原始响应")
        quoted = iso_time(payload.get("updated"))
        metals = payload.get("metals")
        if not isinstance(metals, list):
            raise ValueError("Standard Bullion 缺少 metals 数组")
        rows = []
        for metal in metals:
            if not isinstance(metal, dict) or metal.get("symbol") not in {"XAU", "XAG"}:
                continue
            rows.append(Quote(metal["symbol"], str(metal.get("name", metal["symbol"])), "美元/金衡盎司",
                              {"商家卖价 ask": number(metal.get("ask")), "商家买价 bid": number(metal.get("bid"))}, quoted))
        if {row.symbol for row in rows} != {"XAU", "XAG"} or len(rows) != 2:
            raise ValueError("Standard Bullion 未返回完整的金、银报价")
        return rows
    raise ValueError("未知数据源")


def compare(current: list[Quote], previous: list[Quote] | None) -> list[str]:
    if previous is None:
        return ["首次采样，作为下一轮的比较基准。"]
    baseline = {quote.symbol: quote for quote in previous}
    output = []
    for quote in current:
        old = baseline.get(quote.symbol)
        if old is None:
            output.append(f"{quote.name}：新出现的品种。")
            continue
        price = "价格有变化" if quote.prices != old.prices else "价格未变化"
        if quote.quoted_at > old.quoted_at:
            clock = "行情时间推进"
        elif quote.quoted_at < old.quoted_at:
            clock = "行情时间倒退，请检查缓存或上游数据"
        else:
            clock = "行情时间未变化"
        output.append(f"{quote.name}：{price}；{clock}。")
    return output


def fetch(provider, instrument, url, context, timeout, show_raw, previous):
    headers = {"User-Agent": "Mozilla/5.0 (compatible; GoldApiTester/1.0)",
               "Accept": "application/json, application/javascript, */*",
               "Accept-Encoding": "identity", "Host": urlsplit(url).netloc, "Connection": "close"}
    if provider == "sina":
        headers["Referer"] = "https://finance.sina.com.cn/"
    request = Request(url, headers=headers, method="GET")
    print(f"\n--- {PROVIDERS[provider][0]} / {instrument} ---")
    print("GET", request.full_url)
    for name, value in request.header_items():
        print(f"{name}: {value}")
    started = time.monotonic()
    try:
        with urlopen(request, timeout=timeout, context=context) as response:
            print(f"HTTP {response.status} · 耗时 {time.monotonic() - started:.2f} 秒")
            print("接收时间：", datetime.now(BEIJING).isoformat(timespec="seconds"))
            if response.geturl() != url:
                print("跳转后的 URL：", response.geturl())
            for name in ["Date", "Age", "Cache-Control", "Last-Modified", "ETag", "Content-Type"]:
                if response.headers.get(name) is not None:
                    print(f"{name}: {response.headers[name]}")
            body = response.read(2 * 1024 * 1024 + 1)
            if len(body) > 2 * 1024 * 1024:
                raise ValueError("响应超过 2 MiB，停止解析")
            encoding = "gb18030" if provider == "sina" else "utf-8-sig"
            text = body.decode(encoding)
            print("响应 SHA256：", hashlib.sha256(body).hexdigest())
            if show_raw:
                print("\n原始响应：\n" + text)
            quotes = parse_quotes(provider, instrument, text)
            now = datetime.now(timezone.utc)
            for quote in quotes:
                print(f"\n{quote.name} [{quote.symbol}] · {quote.unit}")
                print("；".join(f"{name}={value}" for name, value in quote.prices.items()))
                age = (now - quote.quoted_at).total_seconds()
                print(f"行情时间：{quote.quoted_at.astimezone(BEIJING).isoformat(timespec='seconds')}（距接收时约 {age:.0f} 秒）")
            print("\n与上次成功采样比较：")
            for line in compare(quotes, previous):
                print("  " + line)
            return quotes
    except HTTPError as exc:
        try:
            detail = exc.read(1000).decode("utf-8", errors="replace")
        except OSError:
            detail = "无法读取错误响应正文。"
        print(f"请求失败：HTTP {exc.code}，{exc.reason}\n{detail}")
    except (URLError, OSError, ValueError, UnicodeError, InvalidOperation) as exc:
        print(f"请求或解析失败：{type(exc).__name__}: {exc}")
        if isinstance(exc, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(exc):
            print("证书校验失败：请检查系统证书，或通过 --ca-file 指定可信 CA 文件。")
    return None


def run(provider, rounds, interval, timeout, show_raw, context):
    selected = list(PROVIDERS) if provider == "all" else [provider]
    previous = {}
    failures = 0
    requests = 0
    for turn in range(1, rounds + 1):
        print(f"\n{'=' * 18} 第 {turn}/{rounds} 轮 {'=' * 18}")
        for source in selected:
            for instrument, url in PROVIDERS[source][1]:
                requests += 1
                key = (source, instrument)
                quotes = fetch(source, instrument, url, context, timeout, show_raw, previous.get(key))
                if quotes is None:
                    failures += 1
                else:
                    previous[key] = quotes
        if turn < rounds:
            print(f"\n等待 {interval:g} 秒后复测，Ctrl+C 结束。", flush=True)
            time.sleep(interval)
    print(f"\n测试完成：{requests - failures}/{requests} 次请求及解析成功，{failures} 次失败。")
    print("数值不变不等于故障：行情时间、缓存周期和休市状态需一起判断。")
    return 1 if failures else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider", choices=["all", *PROVIDERS], help="指定数据源后直接测试，不显示菜单")
    parser.add_argument("--rounds", type=int, default=2, help="采样轮数，默认 2")
    parser.add_argument("--interval", type=float, default=30, help="轮次间隔秒数，默认 30，多轮至少 30 秒")
    parser.add_argument("--timeout", type=float, default=12, help="单次网络操作超时秒数，默认 12")
    parser.add_argument("--raw", action="store_true", help="额外打印完整原始响应")
    parser.add_argument("--ca-file", help="可选：可信 CA 证书文件 PEM 路径，保持 TLS 校验")
    args = parser.parse_args(argv)
    if not 1 <= args.rounds <= 100:
        parser.error("--rounds 必须为 1—100")
    if not 0 < args.interval <= 3600 or (args.rounds > 1 and args.interval < 30):
        parser.error("多轮采样的 --interval 必须为 30—3600 秒")
    if not 0 < args.timeout <= 120:
        parser.error("--timeout 必须大于 0 且不超过 120 秒")
    try:
        context = ssl.create_default_context(cafile=args.ca_file)
    except (OSError, ssl.SSLError) as exc:
        parser.error(f"无法加载 CA 证书：{exc}")
    print("三个公开行情源 · 时间统一为北京时间 · 无需 API Key")
    print("国内 Au99.99 为人民币/克；国际金银为美元/金衡盎司。")
    print("Standard Bullion 展示其商家买卖报价；Gold API 实时报价建议至少间隔 30 秒请求。")
    if args.provider:
        return run(args.provider, args.rounds, args.interval, args.timeout, args.raw, context)
    while True:
        print(f"\n1 新浪行情  2 Gold API  3 Standard Bullion  4 全部测试  0 退出\n本次设置：{args.rounds} 轮，间隔 {args.interval:g} 秒。")
        choice = input("选择 [4]：").strip() or "4"
        provider = {"1": "sina", "2": "gold-api", "3": "standard-bullion", "4": "all"}.get(choice)
        if choice == "0":
            return 0
        if provider is None:
            print("请输入 0—4。")
            continue
        run(provider, args.rounds, args.interval, args.timeout, args.raw, context)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已停止测试。")
        sys.exit(130)
    except EOFError:
        print("\n输入已结束；自动运行可指定 --provider all。")
