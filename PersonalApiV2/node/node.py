#!/usr/bin/env python3
"""PersonalApiV2 Node: poll demand, collect on aligned deadlines, POST batches."""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import signal
import socket
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from collectors import COLLECTOR_REGISTRY
from collectors.gold import GOLD_API_URL, GoldCollector, normalize_gold_url
from scheduler import BatchScheduler
from workers import DaemonExecutor, InterruptibleClient, NodeStopped

VERSION = "1.4.0"
LOG = logging.getLogger("personal-api-v2-node")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")


class ConfigurationError(ValueError):
    pass


class FatalApiError(RuntimeError):
    """Credential/name/protocol errors need operator intervention, not a retry loop."""


class ApiFailure(RuntimeError):
    def __init__(self, status: int, code: str):
        super().__init__(f"HTTP {status}: {code}")
        self.status = status
        self.code = code


def initialize(path: Path) -> None:
    template = json.loads(Path(__file__).with_name("config.example.json").read_text(encoding="utf-8"))
    template["node_id"] = str(uuid.uuid4())
    template["node_name"] = socket.gethostname()[:60] or "my-node"
    # Exclusive creation: never replace an existing key or installation identity.
    with path.open("x", encoding="utf-8") as stream:
        json.dump(template, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def load_config(path: Path) -> dict:
    def reject_duplicates(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ConfigurationError(f"JSON 字段重复: {key}")
            result[key] = value
        return result

    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=reject_duplicates)
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError("无法读取配置，请检查路径和 JSON 格式。") from exc
    if not isinstance(config, dict) or type(config.get("config_version")) is not int or config["config_version"] != 1:
        raise ConfigurationError("config_version 必须为整数 1。")
    server = config.get("server")
    if not isinstance(server, str) or server != server.strip():
        raise ConfigurationError("server 必须是完整接口 URL。")
    try:
        parsed = urlsplit(server)
        port = parsed.port
    except ValueError as exc:
        raise ConfigurationError("server URL 格式错误。") from exc
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or port == 0:
        raise ConfigurationError("server 不能包含账号、密码、查询参数或片段。")
    insecure = config.get("allow_insecure_http", False)
    if type(insecure) is not bool:
        raise ConfigurationError("allow_insecure_http 必须为布尔值。")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and (insecure or parsed.hostname in {"localhost", "127.0.0.1", "::1"})):
        raise ConfigurationError("server 必须使用 HTTPS；本机测试可使用 HTTP。")
    if not isinstance(config.get("key"), str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", config["key"]):
        raise ConfigurationError("请填写后台生成的 Key。")
    node_id = config.get("node_id")
    if not isinstance(node_id, str) or not IDENTIFIER.fullmatch(node_id):
        raise ConfigurationError("node_id 无效，请先用 --init 生成配置。")
    name = config.get("node_name")
    if not isinstance(name, str) or not name or name != name.strip() or len(name.encode("utf-8")) > 80 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ConfigurationError("node_name 必须为最多 80 字节的非空名称。")
    collectors = config.get("collectors")
    config.setdefault('poll_interval', 5)
    if type(config['poll_interval']) is not int or not 1 <= config['poll_interval'] <= 60:
        raise ConfigurationError('poll_interval 必须为 1—60 秒整数。')
    if not isinstance(collectors, dict) or set(collectors) != set(COLLECTOR_REGISTRY):
        raise ConfigurationError("collectors 必须列出本版全部功能: " + ", ".join(COLLECTOR_REGISTRY))
    for cid, settings in collectors.items():
        if not isinstance(settings, dict) or type(settings.get("enabled")) is not bool:
            raise ConfigurationError(f"{cid}.enabled 必须为布尔值。")
        interval = settings.get("interval")
        if type(interval) is not int or not 1 <= interval <= 86400:
            raise ConfigurationError(f"{cid}.interval 必须为 1—86400 秒整数。")
    weather = collectors["weather"]
    for field in ("city", "lang"):
        if not isinstance(weather.get(field), str) or not weather[field].strip() or len(weather[field]) > 100:
            raise ConfigurationError(f"weather.{field} 必须为非空字符串。")
    gold_url = normalize_gold_url(collectors["gold"].get("api_url"))
    try:
        parsed_gold = urlsplit(gold_url) if isinstance(gold_url, str) else None
    except ValueError as exc:
        raise ConfigurationError("gold.api_url 格式错误。") from exc
    if parsed_gold is None or parsed_gold.scheme != "https" or not parsed_gold.hostname:
        raise ConfigurationError("gold.api_url 必须为 HTTPS URL。")
    if parsed_gold.username or parsed_gold.password or parsed_gold.fragment:
        raise ConfigurationError("gold.api_url 不能包含账号、密码或片段。")
    collectors["gold"]["api_url"] = gold_url
    if type(collectors["gold"].get("use_env_proxy", True)) is not bool:
        raise ConfigurationError("gold.use_env_proxy 必须为布尔值。")
    collectors["gold"].setdefault("source", "minute" if gold_url == GOLD_API_URL else "quote")
    if collectors["gold"]["source"] not in ("auto", "quote", "minute"):
        raise ConfigurationError("gold.source 必须为 auto、quote 或 minute。")
    ports = collectors["port"]
    timeout = ports.get("timeout", 3)
    if type(timeout) not in (float, int) or not math.isfinite(timeout) or not 0.1 <= timeout <= 30:
        raise ConfigurationError("port.timeout 必须为 0.1—30 秒。")
    targets = ports.get("targets")
    if not isinstance(targets, list) or len(targets) > 100:
        raise ConfigurationError("port.targets 必须为最多 100 项的数组。")
    for target in targets:
        if not isinstance(target, dict) or not isinstance(target.get("host"), str) or not target["host"].strip() or type(target.get("port")) is not int or not 1 <= target["port"] <= 65535:
            raise ConfigurationError("每个 port.targets 必须包含非空 host 和 1—65535 的整数 port。")
    return config


class NodeClient:
    def __init__(self, config: dict, client: httpx.Client | None = None):
        self.config = config
        self.client = client or httpx.Client(timeout=httpx.Timeout(15, connect=5), follow_redirects=False)
        self.registration_lock = threading.Lock()

    def close(self) -> None:
        self.client.close()

    def request(self, endpoint: str, body: dict) -> dict:
        # Key is only a header; redirects are never followed to another server.
        response = self.client.post(
            self.config["server"], params={"group": "node", "type": endpoint},
            headers={"X-API-Key": self.config["key"]}, json=body,
        )
        if response.status_code in (400, 401, 403, 409, 413, 415) or 300 <= response.status_code < 400:
            labels = {401: "Key 已失效", 403: "访问被拒绝", 409: "节点名称冲突或能力配置不一致"}
            raise FatalApiError(f"HTTP {response.status_code}: {labels.get(response.status_code, '配置或协议错误，请检查服务端与 Node 版本')}")
        if response.status_code != 200:
            code = "request_failed"
            try:
                candidate = response.json().get("error", {}).get("code")
                if isinstance(candidate, str) and re.fullmatch(r"[a-z_]{1,64}", candidate):
                    code = candidate
            except (ValueError, AttributeError):
                pass
            raise ApiFailure(response.status_code, code)
        try:
            payload = response.json()
        except ValueError as exc:
            raise FatalApiError("服务端没有返回 JSON，请检查接口地址或插件输出冲突。") from exc
        if not isinstance(payload, dict) or payload.get("ok") is not True or not isinstance(payload.get("data"), dict):
            raise FatalApiError("服务端响应格式错误。")
        return payload["data"]

    def register(self) -> dict:
        with self.registration_lock:
            return self.request("register", {
                "node_id": self.config["node_id"], "node_name": self.config["node_name"], "version": VERSION,
                "poll_interval": self.config.get('poll_interval', 5),
                "collectors": {cid: {"interval": settings["interval"]} for cid, settings in self.config["collectors"].items() if settings["enabled"]},
            })

    def poll(self) -> dict:
        return self.request_registered('poll', {'node_id': self.config['node_id']})

    def report(self, cid: str, entry: dict) -> dict:
        return self.report_many({cid: entry})

    def report_many(self, entries: dict) -> dict:
        return self.request_registered('report', {'node_id': self.config['node_id'], 'collectors': entries})

    def request_registered(self, endpoint: str, body: dict) -> dict:
        try:
            return self.request(endpoint, body)
        except ApiFailure as exc:
            if exc.status != 404 or exc.code != "node_not_registered":
                raise
            self.register()
            return self.request(endpoint, body)


def sample(collector, key: str) -> dict:
    started = int(time.time())
    try:
        result = collector.safe_collect()
        entry = {
            "status": result.get("status", "ok"), "data": result.get("data"),
            "error": result.get("error"), "collected_at": started,
        }
        if entry["status"] not in ("ok", "error") or (entry["status"] == "ok" and entry["error"] is not None):
            raise ValueError("采集器返回了无效状态")
        if entry["error"] is not None:
            entry["error"] = str(entry["error"]).replace(key, "[redacted]").encode("utf-8")[:2000].decode("utf-8", errors="ignore")
        encoded = json.dumps(entry, ensure_ascii=False, allow_nan=False)
        if len(encoded.encode("utf-8")) > 500_000:
            raise ValueError("采集结果超过请求大小限制")
        return entry
    except Exception:
        # Do not serialize arbitrary exception messages containing upstream secrets.
        return {"status": "error", "data": None, "error": "采集结果无效或无法序列化，请检查采集器。", "collected_at": started}


def report_chunks(node_id: str, entries: dict):
    chunk = {}
    for cid, entry in entries.items():
        candidate = dict(chunk, **{cid: entry})
        size = len(json.dumps({'node_id': node_id, 'collectors': candidate}, ensure_ascii=False).encode('utf-8'))
        if chunk and size > 510_000:
            yield chunk
            chunk = {}
        chunk[cid] = entry
    if chunk:
        yield chunk


def run(config: dict) -> int:
    stop = threading.Event()
    signals = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, 'SIGBREAK'):
        signals.append(signal.SIGBREAK)
    previous_handlers = {sig: signal.getsignal(sig) for sig in signals}
    for sig in signals:
        signal.signal(sig, lambda *_: stop.set())
    transport = InterruptibleClient(NodeClient(config), stop)
    retry = 1
    pool = None
    try:
        while not stop.is_set():
            try:
                request_started = time.monotonic()
                registration = transport.register()
                break
            except FatalApiError as exc:
                LOG.error("注册失败: %s", exc)
                return 2
            except (httpx.HTTPError, ApiFailure):
                LOG.warning("暂时无法注册，%s 秒后重试", retry)
                stop.wait(retry)
                retry = min(retry * 2, 30)
        if stop.is_set():
            return 0
        LOG.info("节点注册成功: %s (%s)", config["node_name"], config["node_id"])

        enabled = {cid: settings for cid, settings in config['collectors'].items() if settings['enabled']}
        if not enabled:
            LOG.info("所有采集器均已关闭，已注册空能力列表，退出。")
            return 0
        instances = {cid: COLLECTOR_REGISTRY[cid](config=settings) for cid, settings in enabled.items()}
        pool = DaemonExecutor(max_workers=len(enabled), thread_name_prefix='collector')
        scheduler = BatchScheduler({cid: s['interval'] for cid, s in enabled.items()}, pool,
                                   lambda cid: sample(instances[cid], config['key']), request_started)
        scheduler.apply_plan(registration.get('collectors', {}), request_started)
        next_poll = time.monotonic() + config.get('poll_interval', 5)
        while not stop.is_set():
            now = time.monotonic()
            if now >= next_poll:
                started = time.monotonic()
                try:
                    scheduler.apply_plan(transport.poll()['collectors'], started)
                except (httpx.HTTPError, ApiFailure):
                    LOG.warning('需求轮询失败，已有需求到期后会自动停止采集')
                next_poll = time.monotonic() + config.get('poll_interval', 5)
            scheduler.tick(time.monotonic())
            entries = scheduler.ready(time.monotonic())
            for chunk in report_chunks(config['node_id'], entries):
                for attempt in range(3):
                    # Do not send data for cancelled/expired leases after a retry delay.
                    chunk = {cid: entry for cid, entry in chunk.items() if scheduler.active(cid, time.monotonic())}
                    if not chunk or stop.is_set():
                        break
                    started = time.monotonic()
                    try:
                        result = transport.report_many(chunk)
                        scheduler.apply_plan(result['collectors'], started)
                        LOG.info('合并上报: %s', ', '.join(chunk))
                        break
                    except (httpx.HTTPError, ApiFailure):
                        LOG.warning('合并上报失败 (%s/3)', attempt + 1)
                        if attempt < 2:
                            stop.wait(2 ** attempt)
            stop.wait(0.05)
        return 0
    except (NodeStopped, KeyboardInterrupt):
        stop.set()
        return 0
    except (FatalApiError, ValueError, KeyError):
        LOG.error('协议、Key 或配置错误，请检查 Server/Node 版本与配置')
        return 2
    finally:
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
        transport.close()
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
        if stop.is_set():
            LOG.info('Node 已停止')


def diagnose_gold(direct: bool = False, source: str = "minute") -> int:
    """Public upstream only: never load config.json or contact PersonalApiV2."""
    import os
    import sys

    print(f"Node {VERSION} | Python {sys.version.split()[0]}")
    print("Python:", sys.executable)
    print("Node:", Path(__file__).resolve())
    print("Collector:", Path(sys.modules[GoldCollector.__module__].__file__).resolve())
    names = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy")
    print("Proxy environment names (values hidden):", ", ".join(name for name in names if os.environ.get(name)) or "none")
    print("Use environment proxy:", not direct)
    print("Gold source mode:", source)

    def observe(event, details):
        if event == "request":
            print("GET", details["url"])
            for name, value in details["headers"].items():
                print(f"{name}: {value}")
        elif event == "response":
            print("HTTP", details["status"])
            for name, value in details["headers"].items():
                print(f"{name}: {value}")
        else:
            print(details["message"])

    try:
        result = GoldCollector({"use_env_proxy": not direct, "source": source}).collect(observer=observe)
        for name, metal in result["data"]["metals"].items():
            print(name, metal.get("sell_price"), metal.get("unit"), metal.get("updated"), metal.get("error", ""))
        for name, rate in result["data"].get("exchange_rates", {}).items():
            print(name, rate.get("rate"), rate.get("updated"), rate.get("error", ""))
        if result["data"].get("note"):
            print(result["data"]["note"])
        if result["status"] != "ok":
            print(result["error"])
            return 1
        return 0
    except Exception as exc:
        # Only public URLs are used here; no credentials/configuration are read.
        print(f"{type(exc).__name__}: {exc}")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    parser.add_argument("--init", type=Path, metavar="PATH", help="生成包含本机唯一 ID 的配置，不覆盖已有文件")
    parser.add_argument("--check", action="store_true", help="校验配置，不联系服务器或采集数据")
    parser.add_argument("--diagnose-gold", action="store_true", help="仅诊断新浪金价，显示程序路径与实际请求；不读取配置或联系 Server")
    parser.add_argument("--direct", action="store_true", help="与 --diagnose-gold 配合，忽略环境代理做直连对照")
    parser.add_argument("--gold-source", choices=("auto", "quote", "minute"), help="与 --diagnose-gold 配合，指定行情入口；默认 minute")
    args = parser.parse_args()
    if args.direct and not args.diagnose_gold:
        parser.error("--direct 仅可与 --diagnose-gold 一起使用。")
    if args.gold_source and not args.diagnose_gold:
        parser.error("--gold-source 仅可与 --diagnose-gold 一起使用。")
    if args.diagnose_gold and (args.init or args.check):
        parser.error("--diagnose-gold 不能与 --init 或 --check 同时使用。")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # httpx's request logger must not expose a URL accidentally supplied by a user.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        if args.diagnose_gold:
            return diagnose_gold(args.direct, args.gold_source or "minute")
        if args.init:
            initialize(args.init)
            LOG.info("配置已生成，请填写 Key 并检查节点名称、采集器开关: %s", args.init)
            return 0
        config = load_config(args.config)
        if args.check:
            LOG.info("配置有效，启用功能: %s", ", ".join(cid for cid, item in config["collectors"].items() if item["enabled"]) or "无")
            return 0
        return run(config)
    except (ConfigurationError, OSError) as exc:
        LOG.error("%s", exc if isinstance(exc, ConfigurationError) else "无法创建配置；文件可能已存在或目录不可写。")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
