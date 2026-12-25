#!/usr/bin/env python3
"""Python 3.9+ standard library: estimate CNY/gram from London gold and USD/CNY.

    python3 gold_9999_estimator.py
    python3 gold_9999_estimator.py --json
    python3 gold_9999_estimator.py --fx-rate 7.2
    python3 gold_9999_estimator.py --gold-price 4000 --fx-rate 7.2

This is a currency/weight conversion, not an actual SGE Au99.99 quote. No API
Key, project configuration, Node modules or third-party dependencies are used.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import json
import re
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (HTTPRedirectHandler, HTTPSHandler, ProxyHandler,
                            Request, build_opener)

BEIJING = timezone(timedelta(hours=8))
TROY_OUNCE_GRAMS = Decimal("31.1034768")
GOLD_URL = "https://stock.finance.sina.com.cn/futures/api/jsonp.php/var%20_gold=/GlobalFuturesService.getGlobalFuturesMinLine?symbol=XAU"
FX_URL = "https://vip.stock.finance.sina.com.cn/forex/api/jsonp.php/var%20_fx=/NewForexService.getMinKline?symbol=fx_susdcny&scale=1&datalen=1"
MAX_BODY = 2 * 1024 * 1024


def positive_decimal(value) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ValueError("价格和汇率必须是有效正数。")
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("价格或汇率不是有效数字。") from exc
    if not result.is_finite() or result <= 0:
        raise ValueError("价格和汇率必须是有限正数。")
    return result


def beijing_time(value) -> datetime:
    if not isinstance(value, str):
        raise ValueError("上游缺少有效行情时间。")
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BEIJING)


def load_jsonp(text: str, variable: str):
    # Extract JSON only; never eval JS, including the upstream script comment.
    pattern = r'\s*(?:/\*.*?\*/\s*)?var\s+' + re.escape(variable) + r'\s*=\s*\((.*)\)\s*;\s*'
    match = re.fullmatch(pattern, text, re.S)
    if not match:
        raise ValueError("响应不是预期的新浪 JSONP 行情。")
    return json.loads(match.group(1), parse_float=Decimal)


def parse_gold(text: str) -> tuple[Decimal, datetime]:
    payload = load_jsonp(text, "_gold")
    rows = payload.get("minLine_1d") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("新浪未返回伦敦金分钟行情。")
    points = []
    for row in rows:
        if not isinstance(row, list) or len(row) not in (6, 10):
            raise ValueError("伦敦金分钟记录格式发生变化。")
        offset = 4 if len(row) == 10 else 0
        stamp = beijing_time(row[-1])
        if stamp.strftime("%H:%M") != row[offset]:
            raise ValueError("伦敦金记录的时间字段不一致。")
        points.append((positive_decimal(row[offset + 1]), stamp))
    return max(points, key=lambda point: point[1])


def parse_fx(text: str) -> tuple[Decimal, datetime]:
    rows = load_jsonp(text, "_fx")
    if not isinstance(rows, list) or not rows:
        raise ValueError("新浪未返回美元兑人民币分钟行情。")
    points = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("汇率分钟记录格式发生变化。")
        # c is the close/latest sampled USD/CNY rate: CNY paid for one USD.
        points.append((positive_decimal(row.get("c")), beijing_time(row.get("d"))))
    return max(points, key=lambda point: point[1])


def estimate(gold_price, fx_rate) -> Decimal:
    with localcontext() as context:
        context.prec = 40
        value = positive_decimal(gold_price) * positive_decimal(fx_rate) / TROY_OUNCE_GRAMS
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url: str, timeout: float, direct: bool, verbose: bool, context) -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Referer": "https://finance.sina.com.cn/",
        "Accept": "*/*", "Accept-Encoding": "identity",
        "Host": urlsplit(url).netloc, "Connection": "close",
    }
    request = Request(url, headers=headers, method="GET")
    if verbose:
        print("GET", request.full_url, file=sys.stderr)
        for name, value in request.header_items():
            print(f"{name}: {value}", file=sys.stderr)
    proxy = ProxyHandler({}) if direct else ProxyHandler()
    opener = build_opener(proxy, HTTPSHandler(context=context), NoRedirect())
    with opener.open(request, timeout=timeout) as response:
        if verbose:
            print("HTTP", response.status, file=sys.stderr)
        body = response.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise ValueError("行情响应超过 2 MiB，停止解析。")
    return body.decode("gb18030")


def snapshot(gold, fx, now=None) -> dict:
    now = now or datetime.now(BEIJING)
    warnings = []
    for label, (value, stamp) in [("伦敦金", gold), ("汇率", fx)]:
        if stamp is None:
            warnings.append(label + "由手动指定，未核实行情时间。")
        else:
            age = (now - stamp).total_seconds()
            if age > 900:
                warnings.append(label + "行情已超过15分钟，可能休市或上游停更，请核对数据时间。")
            elif age < -300:
                warnings.append(label + "行情时间晚于本机时间超过5分钟，请核对时钟。")
    return {
        "ok": True, "estimated": True, "name": "9999参考价（伦敦金折算）",
        "price_cny_per_gram": str(estimate(gold[0], fx[0])), "unit": "元/克",
        "gold": {"usd_per_troy_ounce": str(gold[0]),
                 "quoted_at": gold[1].isoformat(timespec="seconds") if gold[1] else None,
                 "source": "sina-minute" if gold[1] else "manual", "url": GOLD_URL if gold[1] else None},
        "fx": {"pair": "USD/CNY", "cny_per_usd": str(fx[0]),
               "quoted_at": fx[1].isoformat(timespec="seconds") if fx[1] else None,
               "source": "sina-minute" if fx[1] else "manual", "url": FX_URL if fx[1] else None},
        "troy_ounce_grams": str(TROY_OUNCE_GRAMS),
        "formula": "伦敦金(美元/金衡盎司) × USD/CNY ÷ 31.1034768",
        "calculated_at": now.isoformat(timespec="seconds"), "warnings": warnings,
        "note": "仅作单位与币种折算，未包含国内溢价/折价及费用，不是上金所Au99.99实际成交价。",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fx-rate", metavar="CNY_PER_USD", help="手动指定1美元兑多少人民币，省略则自动获取")
    parser.add_argument("--gold-price", metavar="USD_PER_OZ", help="手动指定伦敦金美元/金衡盎司价格，省略则自动获取")
    parser.add_argument("--json", action="store_true", help="输出 JSON，金额为十进制字符串")
    parser.add_argument("--verbose", action="store_true", help="向标准错误输出实际 URL / 请求头 / HTTP 状态")
    parser.add_argument("--direct", action="store_true", help="不使用环境代理")
    parser.add_argument("--timeout", type=float, default=12, help="每个网络操作超时秒数，默认12，最多60")
    parser.add_argument("--ca-file", help="可选：可信 CA 证书 PEM 文件路径")
    args = parser.parse_args(argv)
    if not 0 < args.timeout <= 60:
        parser.error("--timeout 必须大于0且不超过60秒。")
    try:
        # Validate all manual values before any network request.
        gold = (positive_decimal(args.gold_price), None) if args.gold_price is not None else None
        fx = (positive_decimal(args.fx_rate), None) if args.fx_rate is not None else None
        if gold is None or fx is None:
            context = ssl.create_default_context(cafile=args.ca_file)
            if gold is None:
                gold = parse_gold(fetch(GOLD_URL, args.timeout, args.direct, args.verbose, context))
            if fx is None:
                fx = parse_fx(fetch(FX_URL, args.timeout, args.direct, args.verbose, context))
        result = snapshot(gold, fx)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"{result['name']}：{result['price_cny_per_gram']} 元/克（估算）")
            print(f"伦敦金：{result['gold']['usd_per_troy_ounce']} 美元/金衡盎司")
            print("伦敦金时间：", result['gold']['quoted_at'] or "手动输入，时间未知")
            print(f"美元兑人民币：1 USD = {result['fx']['cny_per_usd']} CNY")
            print("汇率时间：", result['fx']['quoted_at'] or "手动输入，时间未知")
            print("公式：", result['formula'])
            print("计算时间：", result['calculated_at'], "（北京时间）")
            for warning in result['warnings']:
                print("提示：", warning)
            print(result['note'])
        return 0
    except (ValueError, InvalidOperation, OSError, HTTPError, URLError) as exc:
        message = str(exc)
        if "CERTIFICATE_VERIFY_FAILED" in message:
            message += "；请检查系统证书，或用 --ca-file 指定可信 CA 文件。"
        if args.json:
            print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
        else:
            print("获取或计算失败：" + message, file=sys.stderr)
            print("汇率接口受限时可用 --fx-rate 手动指定；--verbose 可显示请求信息。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已停止。", file=sys.stderr)
        sys.exit(130)
