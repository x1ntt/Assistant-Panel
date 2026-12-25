"""系统资源采集器 — CPU / 内存 / 磁盘IO / 网络 / 负载。"""

import platform
import re
import subprocess
import time
from typing import Any

import psutil

from .base import Collector

# 伪文件系统类型（Linux + Windows 通用）
_PSEUDO_FS = {"squashfs", "tmpfs", "devtmpfs", "overlay", "none", "sysfs",
              "proc", "devpts", "cgroup", "cgroup2", "pstore", "debugfs",
              "securityfs", "fusectl", "hugetlbfs", "mqueue", "rpc_pipefs",
              "nfsd", "autofs", "configfs", "binfmt_misc"}


def _get_partition_drive_map():
    """通过 WMI 获取分区到物理磁盘的映射 (Windows)。
    返回 {盘符: PhysicalDriveX}，失败返回空 dict。
    """
    if platform.system() != "Windows":
        return {}
    try:
        cmd = (
            'powershell -NoProfile -Command "'
            'Get-CimInstance Win32_LogicalDiskToPartition '
            '| Select-Object Dependent,Antecedent | Format-List'
            '"'
        )
        out = subprocess.check_output(cmd, shell=True, timeout=5, stderr=subprocess.DEVNULL)
        text = out.decode("utf-8", errors="ignore")
        mapping = {}
        vol = disk_num = None
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("Dependent"):
                m = line.split('"')
                if len(m) >= 2:
                    vol = m[1]
            elif line.startswith("Antecedent"):
                m = line.split("#")
                if len(m) >= 2:
                    disk_num = m[1].split(",")[0].strip()
            if vol and disk_num is not None:
                mapping[vol] = "PhysicalDrive" + str(disk_num)
                vol = disk_num = None
        return mapping
    except Exception:
        return {}


def _linux_part_to_disk(part_device):
    """从 Linux 分区设备名提取物理磁盘名。
    /dev/sda1 -> sda, /dev/nvme0n1p2 -> nvme0n1, /dev/vda1 -> vda
    """
    name = part_device.split("/")[-1]  # sda1, nvme0n1p2
    # NVMe: nvme0n1p2 -> nvme0n1
    m = re.match(r"(nvme\d+n\d+)p\d+", name)
    if m:
        return m.group(1)
    # 标准: sda1 -> sda, vdb2 -> vdb
    m = re.match(r"([a-z]+)\d*$", name)
    if m:
        return m.group(1)
    return name


class SystemCollector(Collector):
    name = "system"
    description = "本机系统资源 (CPU / 内存 / 磁盘IO / 网络 / 负载)"

    def __init__(self, config=None):
        super().__init__(config)
        self._prev_disk_io = None
        self._prev_disk_time = None
        self._prev_net_io = None
        self._prev_net_time = None

    def collect(self) -> dict[str, Any]:
        now = time.time()
        cpu_percent = psutil.cpu_percent(interval=0)
        mem = psutil.virtual_memory()

        # load_avg
        try:
            load1, load5, load15 = psutil.getloadavg()
        except (AttributeError, OSError):
            load1, load5, load15 = 0.0, 0.0, 0.0

        # ── 磁盘分区 + 使用率 ──
        partitions = []
        for p in psutil.disk_partitions(all=False):
            if p.fstype.lower() in _PSEUDO_FS:
                continue
            try:
                usage = psutil.disk_usage(p.mountpoint)
                partitions.append({
                    "device": p.device,
                    "mountpoint": p.mountpoint,
                    "fstype": p.fstype,
                    "total_gb": round(usage.total / (1024**3), 2),
                    "used_gb": round(usage.used / (1024**3), 2),
                    "percent": usage.percent,
                })
            except PermissionError:
                pass

        # ── 磁盘IO速度（按物理磁盘，兼容 Windows/Linux）──
        disk_io_per = psutil.disk_io_counters(perdisk=True) or {}
        disk_io_map = {}  # mountpoint -> {read_mb_s, write_mb_s, busy_percent}
        if self._prev_disk_io and self._prev_disk_time:
            dt = now - self._prev_disk_time
            if dt > 0:
                is_win = platform.system() == "Windows"
                win_map = _get_partition_drive_map() if is_win else {}
                for pp in partitions:
                    mp = pp["mountpoint"]
                    dev = pp["device"]
                    drive_key = None
                    if is_win:
                        drive_key = win_map.get(mp)
                    else:
                        # Linux: /dev/sda1 -> sda, /dev/nvme0n1p2 -> nvme0n1
                        base = _linux_part_to_disk(dev)
                        if base in disk_io_per:
                            drive_key = base
                    if not drive_key:
                        continue
                    d_io = disk_io_per.get(drive_key)
                    p_io = (self._prev_disk_io or {}).get(drive_key)
                    if d_io and p_io:
                        r_speed = round((d_io.read_bytes - p_io.read_bytes) / dt / (1024**2), 2)
                        w_speed = round((d_io.write_bytes - p_io.write_bytes) / dt / (1024**2), 2)
                        read_ms = d_io.read_time - p_io.read_time
                        write_ms = d_io.write_time - p_io.write_time
                        busy = round(min((read_ms + write_ms) / (dt * 1000) * 100, 100), 1)
                        disk_io_map[mp] = {
                            "read_mb_s": r_speed, "write_mb_s": w_speed, "busy_percent": busy
                        }
        self._prev_disk_io = disk_io_per
        self._prev_disk_time = now

        for pp in partitions:
            io = disk_io_map.get(pp["mountpoint"], {})
            pp["read_mb_s"] = io.get("read_mb_s", 0.0)
            pp["write_mb_s"] = io.get("write_mb_s", 0.0)
            pp["busy_percent"] = io.get("busy_percent", 0.0)

        # ── 网卡速率：采集所有接口，上下行均为0则隐藏 ──
        net_per = psutil.net_io_counters(pernic=True)
        net_ifaces = []
        if self._prev_net_io and self._prev_net_time:
            dt = now - self._prev_net_time
            if dt > 0:
                for name, cur in net_per.items():
                    prev = self._prev_net_io.get(name)
                    if not prev:
                        continue
                    up = (cur.bytes_sent - prev.bytes_sent) / dt
                    down = (cur.bytes_recv - prev.bytes_recv) / dt
                    if up < 1 and down < 1:
                        continue
                    net_ifaces.append({
                        "name": name,
                        "up_bytes_s": round(up),
                        "down_bytes_s": round(down),
                    })
        self._prev_net_io = net_per
        self._prev_net_time = now

        # 总流量（累计）
        net_total = psutil.net_io_counters()

        return {
            "data": {
                "cpu_percent": cpu_percent,
                "cpu_count": psutil.cpu_count(),
                "memory": {
                    "total_gb": round(mem.total / (1024**3), 2),
                    "used_gb": round(mem.used / (1024**3), 2),
                    "percent": mem.percent,
                },
                "partitions": partitions,
                "network_ifaces": net_ifaces,
                "network_total": {
                    "bytes_sent_mb": round(net_total.bytes_sent / (1024**2), 2),
                    "bytes_recv_mb": round(net_total.bytes_recv / (1024**2), 2),
                },
                "load_avg": {"1m": round(load1, 2), "5m": round(load5, 2), "15m": round(load15, 2)},
                "process_count": len(psutil.pids()),
                "uptime_hours": round((now - psutil.boot_time()) / 3600, 2),
            }
        }
