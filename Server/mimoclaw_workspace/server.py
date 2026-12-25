#!/usr/bin/env python3
"""
InfoPanel Server — 信息聚合服务端
接收 Node 推送的数据，存于内存，提供 JSON API 和 Web 仪表盘。

安全措施:
- API_TOKEN: 节点推送需要携带 token 认证
- 速率限制: 每个 IP 每分钟最多 60 次请求
- 404 日志: 记录访问不存在路由的 IP
- 建议配合 Nginx 反向代理 + HTTPS 使用
"""

import logging
import os
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

# ── 日志配置 ──
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("infopanel")

# ── 安全配置 ──
API_TOKEN = os.environ["INFOPANEL_TOKEN"]
if not API_TOKEN.strip():
    raise RuntimeError("INFOPANEL_TOKEN is required")

app = FastAPI(title="InfoPanel Server", version="1.2.0")

# ---------------------------------------------------------------------------
# 404 日志中间件
# ---------------------------------------------------------------------------
class NotFoundLogger(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if response.status_code == 404:
            ip = request.client.host if request.client else "unknown"
            log.warning("404 NOT FOUND: %s %s from %s", request.method, request.url.path, ip)
        return response

app.add_middleware(NotFoundLogger)


# ---------------------------------------------------------------------------
# 速率限制
# ---------------------------------------------------------------------------
_rate_store: dict[str, list[float]] = defaultdict(list)
RATE_LIMIT = 60


def _check_rate(ip: str) -> bool:
    now = time.time()
    window = now - 60
    _rate_store[ip] = [t for t in _rate_store[ip] if t > window]
    if len(_rate_store[ip]) >= RATE_LIMIT:
        return False
    _rate_store[ip].append(now)
    return True


# ---------------------------------------------------------------------------
# Token 认证
# ---------------------------------------------------------------------------
def _verify_token(req: Request) -> bool:
    auth = req.headers.get("Authorization", "")
    if auth.startswith("Bearer ") and auth[7:] == API_TOKEN:
        return True
    if req.query_params.get("token") == API_TOKEN:
        return True
    return False


# ---------------------------------------------------------------------------
# 内存存储
# ---------------------------------------------------------------------------
store: dict[str, dict[str, Any]] = {}

STATIC_DIR = Path(__file__).parent / "static"
WALLPAPER_DIR = STATIC_DIR / "wallpapers"  # 壁纸存储目录

# 壁纸配置
ALLOWED_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
MAX_WALLPAPER_SIZE = 10 * 1024 * 1024  # 10MB

# 确保壁纸目录存在
WALLPAPER_DIR.mkdir(exist_ok=True)

# 当前壁纸配置文件
CURRENT_WALLPAPER_FILE = Path(__file__).parent / "current_wallpaper.txt"


# ---------------------------------------------------------------------------
# API: Node 推送 (需要认证)
# ---------------------------------------------------------------------------
@app.post("/api/report")
async def report(req: Request):
    """Node 上报采集数据。需要 token 认证。"""
    if not _check_rate(req.client.host):
        return JSONResponse({"error": "rate limit exceeded"}, status_code=429)
    if not _verify_token(req):
        return JSONResponse({"error": "unauthorized"}, status_code=401)

    body = await req.json()
    node_id = body.get("node_id", "unknown")
    now = time.time()

    if node_id not in store:
        store[node_id] = {
            "meta": {"node_name": body.get("node_name", node_id)},
            "collectors": {},
            "last_seen": now,
            "first_seen": now,
        }

    node = store[node_id]
    node["last_seen"] = now
    if body.get("node_name"):
        node["meta"]["node_name"] = body["node_name"]

    for name, entry in body.get("collectors", {}).items():
        node["collectors"][name] = {
            "data": entry.get("data"),
            "status": entry.get("status", "ok"),
            "error": entry.get("error"),
            "updated_at": now,
        }

    return {"ok": True, "node_id": node_id}


@app.post("/api/heartbeat")
async def heartbeat(req: Request):
    """Node 心跳。需要 token 认证。"""
    if not _verify_token(req):
        return JSONResponse({"error": "unauthorized"}, status_code=401)

    body = await req.json()
    node_id = body.get("node_id", "unknown")
    now = time.time()
    if node_id in store:
        store[node_id]["last_seen"] = now
    return {"ok": True}


# ---------------------------------------------------------------------------
# API: 查询 (公开)
# ---------------------------------------------------------------------------
@app.get("/api/nodes")
async def list_nodes():
    """返回所有节点及其最新数据。"""
    result = {}
    for nid, node in store.items():
        result[nid] = {
            "meta": node["meta"],
            "collectors": node["collectors"],
            "last_seen": node["last_seen"],
            "first_seen": node["first_seen"],
            "online": (time.time() - node["last_seen"]) < 60,
        }
    return result


@app.get("/api/nodes/{node_id}")
async def get_node(node_id: str):
    if node_id not in store:
        return JSONResponse({"error": "node not found"}, status_code=404)
    node = store[node_id]
    return {
        "meta": node["meta"],
        "collectors": node["collectors"],
        "last_seen": node["last_seen"],
        "first_seen": node["first_seen"],
        "online": (time.time() - node["last_seen"]) < 60,
    }


@app.get("/api/collectors")
async def list_collectors():
    cmap: dict[str, list[str]] = {}
    for nid, node in store.items():
        for cname in node["collectors"]:
            cmap.setdefault(cname, []).append(nid)
    return cmap


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "nodes": len(store),
        "uptime_collector_count": sum(len(n["collectors"]) for n in store.values()),
    }


# ---------------------------------------------------------------------------
# API: 壁纸管理
# ---------------------------------------------------------------------------
def _get_current_wallpaper() -> dict:
    """获取当前壁纸信息"""
    # 从配置文件读取当前壁纸
    if CURRENT_WALLPAPER_FILE.exists():
        current_name = CURRENT_WALLPAPER_FILE.read_text().strip()
        if current_name:
            wallpaper_path = WALLPAPER_DIR / current_name
            if wallpaper_path.exists():
                return {
                    "url": f"/static/wallpapers/{current_name}",
                    "name": current_name,
                    "updated_at": datetime.fromtimestamp(
                        wallpaper_path.stat().st_mtime
                    ).isoformat(),
                }

    # 默认壁纸
    default_wallpaper = STATIC_DIR / "wallpaper.jpg"
    if default_wallpaper.exists():
        return {
            "url": "/static/wallpaper.jpg",
            "name": "wallpaper.jpg",
            "updated_at": datetime.fromtimestamp(
                default_wallpaper.stat().st_mtime
            ).isoformat(),
        }

    return {"url": "/static/wallpaper.jpg", "name": "wallpaper.jpg", "updated_at": None}


@app.get("/api/wallpaper")
async def get_wallpaper():
    """获取当前壁纸信息"""
    return _get_current_wallpaper()


@app.get("/api/wallpapers")
async def list_wallpapers():
    """获取所有壁纸列表"""
    wallpapers = []

    # 添加默认壁纸
    default_wallpaper = STATIC_DIR / "wallpaper.jpg"
    if default_wallpaper.exists():
        wallpapers.append({
            "name": "wallpaper.jpg",
            "url": "/static/wallpaper.jpg",
            "size": default_wallpaper.stat().st_size,
            "updated_at": datetime.fromtimestamp(
                default_wallpaper.stat().st_mtime
            ).isoformat(),
            "is_default": True,
        })

    # 添加 wallpapers 目录中的壁纸
    for wallpaper_file in sorted(WALLPAPER_DIR.iterdir()):
        if wallpaper_file.suffix.lower() in ALLOWED_EXTENSIONS:
            wallpapers.append({
                "name": wallpaper_file.name,
                "url": f"/static/wallpapers/{wallpaper_file.name}",
                "size": wallpaper_file.stat().st_size,
                "updated_at": datetime.fromtimestamp(
                    wallpaper_file.stat().st_mtime
                ).isoformat(),
                "is_default": False,
            })

    return wallpapers


@app.post("/api/wallpaper")
async def upload_wallpaper(req: Request, file: UploadFile = File(...)):
    """上传壁纸图片（需要 Token 认证）"""
    if not _verify_token(req):
        return JSONResponse({"error": "unauthorized"}, status_code=401)

    # 验证文件类型
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return JSONResponse(
            {"error": f"不支持的格式，仅支持: {', '.join(ALLOWED_EXTENSIONS)}"},
            status_code=400,
        )

    # 验证文件大小
    content = await file.read()
    if len(content) > MAX_WALLPAPER_SIZE:
        return JSONResponse(
            {"error": "文件过大，最大 10MB"},
            status_code=400,
        )

    # 生成唯一文件名（保留原始文件名，避免冲突）
    original_name = Path(file.filename).stem
    wallpaper_name = f"{original_name}{ext}"
    wallpaper_path = WALLPAPER_DIR / wallpaper_name

    # 如果文件名已存在，添加时间戳
    if wallpaper_path.exists():
        timestamp = int(time.time())
        wallpaper_name = f"{original_name}_{timestamp}{ext}"
        wallpaper_path = WALLPAPER_DIR / wallpaper_name

    # 保存新壁纸
    wallpaper_path.write_bytes(content)

    # 设置为当前壁纸
    CURRENT_WALLPAPER_FILE.write_text(wallpaper_name)

    log.info("壁纸已上传: %s", wallpaper_name)
    return {
        "ok": True,
        "url": f"/static/wallpapers/{wallpaper_name}",
        "name": wallpaper_name,
    }


@app.post("/api/wallpaper/set")
async def set_wallpaper(req: Request):
    """设置当前壁纸（需要 Token 认证）"""
    if not _verify_token(req):
        return JSONResponse({"error": "unauthorized"}, status_code=401)

    body = await req.json()
    wallpaper_name = body.get("name")

    if not wallpaper_name:
        return JSONResponse({"error": "未指定壁纸名称"}, status_code=400)

    # 检查壁纸是否存在
    wallpaper_path = WALLPAPER_DIR / wallpaper_name
    if wallpaper_name == "wallpaper.jpg":
        wallpaper_path = STATIC_DIR / "wallpaper.jpg"

    if not wallpaper_path.exists():
        return JSONResponse({"error": "壁纸不存在"}, status_code=404)

    # 设置为当前壁纸
    CURRENT_WALLPAPER_FILE.write_text(wallpaper_name)

    log.info("壁纸已切换: %s", wallpaper_name)
    return {
        "ok": True,
        "url": f"/static/wallpapers/{wallpaper_name}" if wallpaper_name != "wallpaper.jpg" else "/static/wallpaper.jpg",
        "name": wallpaper_name,
    }


# ---------------------------------------------------------------------------
# 静态文件 & 页面 (info_ 前缀)
# ---------------------------------------------------------------------------
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def index():
    """默认主页返回 404"""
    return JSONResponse({"error": "not found"}, status_code=404)


@app.get("/info_index.html", response_class=HTMLResponse)
async def info_index():
    return (STATIC_DIR / "info_index.html").read_text(encoding="utf-8")


@app.get("/info_bj1.html", response_class=HTMLResponse)
async def info_bj1():
    return (STATIC_DIR / "info_bj1.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn

    log.info("InfoPanel Server 启动")
    log.info("API Token: %s%s", API_TOKEN[:4], "*" * (len(API_TOKEN) - 4))
    log.info("面板地址: /info_index.html")
    log.info("壁纸地址: /info_bj1.html")
    uvicorn.run(app, host="0.0.0.0", port=8900, log_level="info")
