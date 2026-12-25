"""TCP 端口连通性检测采集器。"""

import socket
from typing import Any

from .base import Collector


class PortCollector(Collector):
    name = "port"
    description = "TCP 端口连通性检测"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__(config)
        raw_targets = self.config.get("targets", [
            {"host": "8.8.8.8", "port": 53, "name": "Google DNS"},
            {"host": "1.1.1.1", "port": 443, "name": "Cloudflare HTTPS"},
        ])
        self.targets = self._parse_targets(raw_targets)
        self.timeout: float = self.config.get("timeout", 3.0)

    @staticmethod
    def _parse_targets(raw: list) -> list[dict]:
        """将混合格式的目标列表统一为 {host, port, name} 格式。

        支持的格式:
          - 字符串: "8.8.8.8:53" 或 "example.com:443"
          - 字典: {"host": "1.2.3.4", "port": 22, "name": "SSH"}
        """
        result = []
        for t in raw:
            if isinstance(t, str):
                if ":" not in t:
                    continue
                host, port_str = t.rsplit(":", 1)
                try:
                    port = int(port_str)
                except ValueError:
                    continue
                result.append({"host": host, "port": port, "name": f"{host}:{port}"})
            elif isinstance(t, dict) and "host" in t and "port" in t:
                result.append({
                    "host": t["host"],
                    "port": int(t["port"]),
                    "name": t.get("name", f"{t['host']}:{t['port']}"),
                })
        return result

    def collect(self) -> dict[str, Any]:
        results = []
        for t in self.targets:
            host = t["host"]
            port = t["port"]
            name = t.get("name", f"{host}:{port}")
            reachable, latency_ms, error = self._check(host, port)
            results.append({
                "name": name,
                "host": host,
                "port": port,
                "reachable": reachable,
                "latency_ms": latency_ms,
                "error": error,
            })

        reachable_count = sum(1 for r in results if r["reachable"])
        return {
            "data": {
                "targets": results,
                "summary": {
                    "total": len(results),
                    "reachable": reachable_count,
                    "unreachable": len(results) - reachable_count,
                },
            }
        }

    def _check(self, host: str, port: int) -> tuple[bool, float | None, str | None]:
        """尝试 TCP 连接，返回 (可达, 延迟ms, 错误)。"""
        import time
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        start = time.monotonic()
        try:
            sock.connect((host, port))
            latency = round((time.monotonic() - start) * 1000, 2)
            return True, latency, None
        except socket.timeout:
            return False, None, "连接超时"
        except ConnectionRefusedError:
            latency = round((time.monotonic() - start) * 1000, 2)
            return False, latency, "连接被拒绝"
        except OSError as e:
            return False, None, str(e)
        finally:
            sock.close()
