#!/usr/bin/env python3
"""
InfoPanel Node — 数据采集节点
根据配置文件启动采集器，定时向 Server 推送数据。
"""

import argparse
import logging
import platform
import socket
import sys
import time
import threading
from pathlib import Path
from typing import Any

import httpx
import yaml

from collectors import COLLECTOR_REGISTRY

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("node")


def load_config(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def make_node_id(cfg: dict) -> str:
    """生成节点 ID，优先用配置里的，否则用 hostname。"""
    if cfg.get("node_id"):
        return cfg["node_id"]
    return socket.gethostname()


def run_collector_loop(
    collector_name: str,
    collector,
    node_id: str,
    server_url: str,
    api_token: str,
    interval: int,
    stop_event: threading.Event,
):
    """单个采集器的循环线程。"""
    log.info("启动采集器: %s (间隔 %ds)", collector_name, interval)
    headers = {"Authorization": f"Bearer {api_token}"} if api_token else {}
    while not stop_event.is_set():
        try:
            result = collector.safe_collect()
            report = {
                "node_id": node_id,
                "node_name": node_id,
                "collectors": {collector_name: result},
            }
            resp = httpx.post(
                f"{server_url}/api/report",
                json=report,
                headers=headers,
                timeout=10,
            )
            resp.raise_for_status()
            log.info("[%s] 数据已推送 (%s)", collector_name, result.get("status", "ok"))
        except Exception as e:
            log.error("[%s] 推送失败: %s", collector_name, e)

        stop_event.wait(interval)


def heartbeat_loop(node_id: str, server_url: str, api_token: str, stop_event: threading.Event):
    """心跳线程。"""
    headers = {"Authorization": f"Bearer {api_token}"} if api_token else {}
    while not stop_event.is_set():
        try:
            httpx.post(
                f"{server_url}/api/heartbeat",
                json={"node_id": node_id},
                headers=headers,
                timeout=5,
            )
        except Exception:
            pass
        stop_event.wait(15)


def main():
    parser = argparse.ArgumentParser(description="InfoPanel Node 数据采集节点")
    parser.add_argument(
        "-c", "--config",
        default=str(Path(__file__).parent / "config.yaml"),
        help="配置文件路径 (默认: config.yaml)",
    )
    args = parser.parse_args()

    cfg = load_config(args.config)
    node_id = make_node_id(cfg)
    server_url = cfg.get("server", "http://localhost:8900").rstrip("/")
    api_token = cfg.get("token", "")
    collectors_cfg = cfg.get("collectors", {})

    log.info("=" * 50)
    log.info("InfoPanel Node 启动")
    log.info("  节点 ID: %s", node_id)
    log.info("  服务端: %s", server_url)
    log.info("=" * 50)

    # 检查 server 连通性
    try:
        resp = httpx.get(f"{server_url}/api/health", timeout=5)
        resp.raise_for_status()
        log.info("服务端连通正常: %s", resp.json())
    except Exception as e:
        log.warning("⚠ 无法连接服务端: %s — 数据将在服务端启动后自动送达", e)

    stop_event = threading.Event()
    threads: list[threading.Thread] = []

    # 启动心跳线程
    hb = threading.Thread(
        target=heartbeat_loop,
        args=(node_id, server_url, api_token, stop_event),
        daemon=True,
    )
    hb.start()
    threads.append(hb)

    # 启动各采集器线程
    for cname, ccfg in collectors_cfg.items():
        if cname not in COLLECTOR_REGISTRY:
            log.warning("未知采集器: %s，跳过", cname)
            continue

        interval = ccfg.get("interval", 30) if isinstance(ccfg, dict) else 30
        extra_cfg = ccfg if isinstance(ccfg, dict) else {}

        collector_cls = COLLECTOR_REGISTRY[cname]
        collector = collector_cls(config=extra_cfg)

        t = threading.Thread(
            target=run_collector_loop,
            args=(cname, collector, node_id, server_url, api_token, interval, stop_event),
            daemon=True,
        )
        t.start()
        threads.append(t)

    if not threads:
        log.error("没有可用的采集器，请检查配置文件。")
        sys.exit(1)

    log.info("所有采集器已启动，按 Ctrl+C 停止...")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        log.info("正在停止...")
        stop_event.set()
        for t in threads:
            t.join(timeout=5)
        log.info("已停止。")


if __name__ == "__main__":
    main()
