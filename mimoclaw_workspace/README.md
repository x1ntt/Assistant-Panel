# InfoPanel — 信息聚合仪表盘

轻量级信息聚合系统。Node 采集数据 → Server 存储 & 提供 API → Client (Web 仪表盘) 展示。

## 架构

```
┌──────────┐   HTTP POST    ┌──────────┐   HTTP GET    ┌──────────┐
│  Node A  │ ──────────────→│  Server  │←──────────────│  Client  │
│ (系统资源)│                │ (内存存储)│               │ (Web仪表盘)│
└──────────┘                └──────────┘               └──────────┘
                             ↑
┌──────────┐   HTTP POST    │
│  Node B  │ ───────────────┘
│ (金价/天气)│
└──────────┘
```

## 快速开始

### 1. 安装依赖

```bash
cd infopanel
pip install -r requirements.txt
```

依赖说明：
- `fastapi`: Web 框架
- `uvicorn`: ASGI 服务器
- `httpx`: HTTP 客户端（用于天气采集）
- `psutil`: 系统资源监控
- `pyyaml`: YAML 配置解析
- `python-multipart`: 文件上传支持（壁纸管理）

### 2. 启动 Server

```bash
python server.py
# 访问 http://localhost:8900 查看仪表盘
# API 端点: http://localhost:8900/api/nodes
```

### 3. 启动 Node

```bash
# 使用默认配置
python node.py

# 指定配置文件
python node.py -c config.yaml
```

Node 会根据 `config.yaml` 中定义的采集器，定时向 Server 推送数据。

## 配置说明

### 环境变量

- `INFOPANEL_TOKEN`: API 认证 Token，用于 Node 推送和壁纸管理

### 编辑 `config.yaml`

```yaml
node_id: my-pc                    # 节点标识（可选，默认用主机名）
server: http://localhost:8900     # Server 地址

collectors:
  system:                         # 系统资源采集
    interval: 10                  # 每 10 秒采集一次

  gold:                           # 黄金金价
    interval: 60                  # 每 60 秒

  weather:                        # 天气
    interval: 300                 # 每 5 分钟
    city: Beijing                 # 城市
    lang: zh                      # 语言

  port:                           # TCP 端口检测
    interval: 30
    timeout: 3.0
    targets:
      - host: 8.8.8.8
        port: 53
        name: Google DNS
      - host: 127.0.0.1
        port: 3306
        name: MySQL
```

### 只需要部分采集器？

只写你需要的，不需要的删掉即可：

```yaml
# 只采集系统资源和端口
collectors:
  system:
    interval: 10
  port:
    interval: 30
    targets:
      - host: 192.168.1.1
        port: 80
        name: 路由器
```

## 内置采集器

| 采集器 | 说明 | 需要 API Key |
|--------|------|:---:|
| `system` | CPU / 内存 / 磁盘 / 网络 / 负载 / 进程数 | ❌ |
| `gold` | 黄金金价 (XAU → USD/CNY) | ❌ |
| `weather` | 天气 (基于 wttr.in) | ❌ |
| `port` | TCP 端口连通性检测 | ❌ |

## JSON API

Server 提供以下 API，可供任何 HTTP 工具调用：

### 节点管理

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/nodes` | 所有节点数据 |
| GET | `/api/nodes/{id}` | 单个节点数据 |
| GET | `/api/collectors` | 采集器 → 节点映射 |
| GET | `/api/health` | 健康检查 |
| POST | `/api/report` | Node 推送数据 |
| POST | `/api/heartbeat` | Node 心跳 |

### 壁纸管理

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/wallpaper` | 获取当前壁纸信息 |
| GET | `/api/wallpapers` | 获取所有壁纸列表 |
| POST | `/api/wallpaper` | 上传新壁纸（需认证） |
| POST | `/api/wallpaper/set` | 切换当前壁纸（需认证） |

### 示例

```bash
# 查看所有节点
curl http://localhost:8900/api/nodes | python -m json.tool

# 查看健康状态
curl http://localhost:8900/api/health

# 获取当前壁纸
curl http://localhost:8900/api/wallpaper

# 获取所有壁纸列表
curl http://localhost:8900/api/wallpapers

# 上传壁纸（需要 Token 认证）
curl -X POST http://localhost:8900/api/wallpaper \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F "file=@/path/to/image.jpg"

# 切换壁纸（需要 Token 认证）
curl -X POST http://localhost:8900/api/wallpaper/set \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name": "wallpaper_name.jpg"}'
```

## 壁纸管理

主面板支持壁纸管理功能，可以上传、切换和复用壁纸。

### 功能特性

- **上传壁纸**：支持 JPG、PNG、WebP 格式，最大 10MB
- **壁纸画廊**：所有上传的壁纸都会保留，可随时切换复用
- **自动同步**：主面板修改壁纸后，壁纸 HUD 自动更新显示
- **当前壁纸**：实时预览当前使用的壁纸

### 使用方法

1. 访问主面板：`http://your-server:8900/info_index.html`
2. 点击右上角 🎨 按钮打开壁纸设置
3. 上传新壁纸或从画廊中选择已有壁纸
4. 壁纸 HUD（`/info_bj1.html`）会自动更新

### 壁纸存储

- 壁纸保存在 `static/wallpapers/` 目录
- 当前壁纸记录在 `current_wallpaper.txt` 文件
- 默认壁纸为 `static/wallpaper.jpg`

## 多节点部署

每个机器上运行一个 Node，指向同一个 Server：

```bash
# 机器 A — 采集系统资源
# config.yaml:
#   node_id: server-a
#   collectors: { system: { interval: 10 } }

# 机器 B — 采集金价和天气
# config.yaml:
#   node_id: data-collector
#   collectors: { gold: {...}, weather: {...} }

# 机器 C — 采集端口
# config.yaml:
#   node_id: port-monitor
#   collectors: { port: { targets: [...] } }
```

所有数据汇总到同一个 Server，仪表盘自动展示。

## 自定义采集器

在 `collectors/` 下新建文件，继承 `Collector`：

```python
# collectors/my_collector.py
from .base import Collector

class MyCollector(Collector):
    name = "my_collector"
    description = "我的自定义采集器"

    def collect(self):
        return {
            "data": {
                "value": 42,
                "label": "答案"
            }
        }
```

然后在 `collectors/__init__.py` 中注册：

```python
from .my_collector import MyCollector
COLLECTOR_REGISTRY["my_collector"] = MyCollector
```

配置文件中即可使用：

```yaml
collectors:
  my_collector:
    interval: 60
```

## 项目结构

```
infopanel/
├── server.py               # Server 启动入口
├── node.py                 # Node 启动入口
├── config.yaml             # Node 配置文件
├── requirements.txt        # Python 依赖
├── install.sh              # 安装/卸载脚本 (Ubuntu)
├── current_wallpaper.txt   # 当前壁纸配置
├── collectors/             # 采集器模块
│   ├── __init__.py
│   ├── base.py             # 采集器基类
│   ├── system.py           # 系统资源
│   ├── gold.py             # 黄金金价
│   ├── weather.py          # 天气
│   └── port.py             # 端口检测
├── static/                 # 前端文件
│   ├── info_index.html     # 主面板
│   ├── info_bj1.html       # 壁纸 HUD
│   ├── style.css           # 样式表
│   ├── app.js              # 主面板逻辑
│   ├── wallpaper.jpg       # 默认壁纸
│   └── wallpapers/         # 壁纸存储目录
```

## 部署

### Ubuntu 服务器部署（推荐）

使用项目提供的安装脚本：

```bash
# 上传项目到服务器后执行
read -rs -p "InfoPanel token: " INFOPANEL_TOKEN
export INFOPANEL_TOKEN
sudo --preserve-env=INFOPANEL_TOKEN bash install.sh
unset INFOPANEL_TOKEN
```

安装脚本会自动：
- 创建专用用户 `infopanel`
- 部署到 `/opt/infopanel`
- 创建 Python 虚拟环境
- 安装所有依赖
- 创建 systemd 服务
- 启动服务

**服务管理命令：**

```bash
# 查看状态
systemctl status infopanel_server

# 查看日志
journalctl -u infopanel_server -f

# 重启服务
systemctl restart infopanel_server

# 停止服务
systemctl stop infopanel_server

# 卸载
sudo bash install.sh uninstall
```

### 手动部署

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 启动服务
python server.py
```
