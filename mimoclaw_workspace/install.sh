#!/bin/bash
# InfoPanel Server 安装/卸载脚本 (Ubuntu 24.04)
# 用法:
#   sudo --preserve-env=INFOPANEL_TOKEN bash install.sh   # 安装/更新
#   sudo bash install.sh uninstall # 卸载

set -e

# ── 配置 ──
APP_NAME="infopanel_server"
APP_DIR="/opt/infopanel"
SERVICE_USER="infopanel"
TOKEN="${INFOPANEL_TOKEN:-}"

# ── 卸载 ──
if [ "$1" = "uninstall" ]; then
    echo "=========================================="
    echo "  InfoPanel Server 卸载"
    echo "=========================================="
    if [[ ! "$TOKEN" =~ ^[a-zA-Z0-9_-]+$ ]]; then
    echo "Set INFOPANEL_TOKEN (letters, digits, _ or -) before installing." >&2
    exit 1
fi

if [ "$EUID" -ne 0 ]; then
        echo "请使用 sudo 运行"; exit 1
    fi

    echo "[1/3] 停止服务..."
    systemctl stop "${APP_NAME}" 2>/dev/null || true
    systemctl disable "${APP_NAME}" 2>/dev/null || true

    echo "[2/3] 删除服务文件..."
    rm -f /etc/systemd/system/${APP_NAME}.service
    systemctl daemon-reload

    echo "[3/3] 删除应用目录和用户..."
    rm -rf "$APP_DIR"
    userdel "$SERVICE_USER" 2>/dev/null || true

    echo "卸载完成 ✓"
    exit 0
fi

# ── 安装/更新 ──
echo "=========================================="
echo "  InfoPanel Server 安装/更新"
echo "=========================================="

if [[ ! "$TOKEN" =~ ^[a-zA-Z0-9_-]+$ ]]; then
    echo "Set INFOPANEL_TOKEN (letters, digits, _ or -) before installing." >&2
    exit 1
fi

if [ "$EUID" -ne 0 ]; then
    echo "请使用 sudo 运行"; exit 1
fi

# ── 1. 安装依赖 ──
echo "[1/5] 安装系统依赖..."
apt-get update -qq
apt-get install -y -qq python3 python3-pip python3-venv > /dev/null
echo "  Python: $(python3 --version 2>&1)"

# ── 2. 创建用户（已存在则跳过）──
echo "[2/5] 检查服务用户..."
if ! id "$SERVICE_USER" &>/dev/null; then
    useradd --system --no-create-home --shell /usr/sbin/nologin "$SERVICE_USER"
    echo "  用户 $SERVICE_USER 已创建"
else
    echo "  用户 $SERVICE_USER 已存在，跳过"
fi

# ── 3. 部署/更新应用 ──
echo "[3/5] 部署应用文件..."
mkdir -p "$APP_DIR"

# 停止旧服务再更新
if systemctl is-active --quiet "${APP_NAME}"; then
    echo "  停止旧服务..."
    systemctl stop "${APP_NAME}"
fi

# 复制文件（排除 venv 和 __pycache__）
rsync -a --delete \
    --exclude='venv/' \
    --exclude='__pycache__/' \
    --exclude='*.pyc' \
    --exclude='.git/' \
    --exclude='test/' \
    --exclude='deploy/' \
    --exclude='install.sh' \
    ./ "$APP_DIR/"

# 重建 venv（如果不存在或缺少依赖）
if [ ! -d "$APP_DIR/venv" ]; then
    echo "  创建虚拟环境..."
    python3 -m venv "$APP_DIR/venv"
fi
source "$APP_DIR/venv/bin/activate"
pip install --quiet --upgrade pip
pip install --quiet fastapi uvicorn httpx psutil pyyaml
deactivate

echo "  应用已部署到 $APP_DIR"

# ── 4. 创建/更新 systemd 服务 ──
echo "[4/5] 配置 systemd 服务..."
cat > /etc/systemd/system/${APP_NAME}.service << UNIT
[Unit]
Description=InfoPanel Server
After=network.target

[Service]
Type=simple
User=${SERVICE_USER}
Group=${SERVICE_USER}
WorkingDirectory=${APP_DIR}
ExecStart=${APP_DIR}/venv/bin/python server.py
Restart=always
RestartSec=5
Environment="INFOPANEL_TOKEN=${TOKEN}"

NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=${APP_DIR}
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT

# ── 5. 启动服务 ──
echo "[5/5] 启动服务..."
systemctl daemon-reload
systemctl enable "${APP_NAME}" --quiet
systemctl restart "${APP_NAME}"

sleep 2
if systemctl is-active --quiet "${APP_NAME}"; then
    echo "  服务已启动 ✓"
else
    echo "  服务启动失败"
    journalctl -u "${APP_NAME}" -n 10 --no-pager
    exit 1
fi

# 验证
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8900/api/health 2>/dev/null || echo "000")
IP=$(hostname -I | awk '{print $1}')

echo ""
echo "=========================================="
echo "  安装完成!"
echo "=========================================="
echo ""
echo "  服务管理:"
echo "    状态:  systemctl status ${APP_NAME}"
echo "    日志:  journalctl -u ${APP_NAME} -f"
echo "    重启:  systemctl restart ${APP_NAME}"
echo "    停止:  systemctl stop ${APP_NAME}"
echo "    卸载:  sudo bash install.sh uninstall"
echo ""
echo "  API Token: ${TOKEN}"
echo "  面板地址:  http://${IP}:8900/info_index.html"
echo "  壁纸地址:  http://${IP}:8900/info_bj1.html"
echo "  健康检查:  HTTP ${HTTP_CODE}"
echo ""
echo "  Node 配置 (config.yaml):"
echo "    server: http://${IP}:8900"
echo "    token: ${TOKEN}"
echo ""
