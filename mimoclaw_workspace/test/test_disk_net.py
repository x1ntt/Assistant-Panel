"""测试获取磁盘IO和网卡流量信息"""
import psutil
import time

print("=" * 60)
print("磁盘 IO 信息")
print("=" * 60)

# 磁盘IO计数器
io = psutil.disk_io_counters()
print(f"读取次数:   {io.read_count}")
print(f"写入次数:   {io.write_count}")
print(f"读取字节:   {io.read_bytes / (1024**2):.2f} MB")
print(f"写入字节:   {io.write_bytes / (1024**2):.2f} MB")
print(f"读取时间:   {io.read_time} ms")
print(f"写入时间:   {io.write_time} ms")

# 每个磁盘的IO
print("\n--- 各磁盘 IO ---")
for part in psutil.disk_partitions(all=False):
    try:
        io_part = psutil.disk_io_counters(perdisk=True)
        name = part.device.replace("\\", "").replace(":", "")
        if name in io_part:
            p = io_part[name]
            print(f"  {part.device} ({part.mountpoint}): "
                  f"读 {p.read_bytes/(1024**2):.0f}MB / 写 {p.write_bytes/(1024**2):.0f}MB")
    except Exception:
        pass

print("\n" + "=" * 60)
print("网卡流量信息")
print("=" * 60)

# 全局网卡IO
net = psutil.net_io_counters()
print(f"总发送: {net.bytes_sent / (1024**2):.2f} MB")
print(f"总接收: {net.bytes_recv / (1024**2):.2f} MB")
print(f"发送包: {net.packets_sent}")
print(f"接收包: {net.packets_recv}")

# 每个网卡的IO
print("\n--- 各网卡流量 ---")
per_nic = psutil.net_io_counters(pernic=True)
for name, counters in per_nic.items():
    print(f"  {name}:")
    print(f"    ↑ {counters.bytes_sent / (1024**2):.2f} MB  "
          f"↓ {counters.bytes_recv / (1024**2):.2f} MB")

# 网卡地址信息
print("\n--- 网卡 IP 地址 ---")
addrs = psutil.net_if_addrs()
for name, addr_list in addrs.items():
    for addr in addr_list:
        if addr.family.name == "AF_INET":
            print(f"  {name}: {addr.address}")

print("\n" + "=" * 60)
print("实时速率测试 (2秒采样)")
print("=" * 60)

# 采样1
io1 = psutil.disk_io_counters()
net1 = psutil.net_io_counters()
t1 = time.time()

time.sleep(2)

# 采样2
io2 = psutil.disk_io_counters()
net2 = psutil.net_io_counters()
t2 = time.time()

dt = t2 - t1
print(f"采样间隔: {dt:.1f}s\n")

# 磁盘速率
read_speed = (io2.read_bytes - io1.read_bytes) / dt / (1024**2)
write_speed = (io2.write_bytes - io1.write_bytes) / dt / (1024**2)
read_iops = (io2.read_count - io1.read_count) / dt
write_iops = (io2.write_count - io1.write_count) / dt
print(f"磁盘读取速度: {read_speed:.2f} MB/s ({read_iops:.0f} IOPS)")
print(f"磁盘写入速度: {write_speed:.2f} MB/s ({write_iops:.0f} IOPS)")

# 网卡速率
net_up = (net2.bytes_sent - net1.bytes_sent) / dt / (1024**2)
net_down = (net2.bytes_recv - net1.bytes_recv) / dt / (1024**2)
print(f"\n网卡上行速率: {net_up:.2f} MB/s")
print(f"网卡下行速率: {net_down:.2f} MB/s")

# 每个网卡的速率
print("\n--- 各网卡实时速率 ---")
per_nic1 = psutil.net_io_counters(pernic=True)
time.sleep(1)
per_nic2 = psutil.net_io_counters(pernic=True)
dt2 = 1.0
for name in per_nic1:
    if name in per_nic2:
        up = (per_nic2[name].bytes_sent - per_nic1[name].bytes_sent) / dt2
        down = (per_nic2[name].bytes_recv - per_nic1[name].bytes_recv) / dt2
        if up > 0 or down > 0:
            print(f"  {name}: ↑ {up/1024:.1f} KB/s  ↓ {down/1024:.1f} KB/s")
