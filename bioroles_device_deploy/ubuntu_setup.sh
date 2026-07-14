#!/usr/bin/env bash
# Deploys scripts/websocket_bridge.py as a systemd service on a plain Ubuntu server.
# Run as root (or with sudo) on the Ubuntu box that will host the bridge.
#
# Usage:
#   1. Copy this repo (or at least scripts/websocket_bridge.py) onto the Ubuntu server.
#   2. Edit websocket_bridge.py's FRAPPE_BASE_URL / FRAPPE_API_KEY / FRAPPE_API_SECRET first --
#      this script does not do that for you.
#   3. sudo bash ubuntu_setup.sh /path/to/websocket_bridge.py
set -euo pipefail

BRIDGE_SRC="${1:?Usage: sudo bash ubuntu_setup.sh /path/to/websocket_bridge.py}"
INSTALL_DIR="/opt/bio_device_bridge"
SERVICE_NAME="bio-device-bridge"
LISTEN_PORT="7788"

if [[ $EUID -ne 0 ]]; then
  echo "Run this as root (sudo bash ubuntu_setup.sh ...)" >&2
  exit 1
fi

echo "==> Installing OS packages"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip ufw

echo "==> Setting up ${INSTALL_DIR}"
mkdir -p "${INSTALL_DIR}"
cp "${BRIDGE_SRC}" "${INSTALL_DIR}/websocket_bridge.py"

echo "==> Creating virtualenv + installing dependencies"
python3 -m venv "${INSTALL_DIR}/venv"
"${INSTALL_DIR}/venv/bin/pip" install --quiet --upgrade pip
"${INSTALL_DIR}/venv/bin/pip" install --quiet websockets httpx

echo "==> Creating a dedicated system user"
id -u bio_bridge &>/dev/null || useradd --system --no-create-home --shell /usr/sbin/nologin bio_bridge
chown -R bio_bridge:bio_bridge "${INSTALL_DIR}"

echo "==> Writing systemd unit"
cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=Bioroles WebSocket bridge -> Frappe Cloud
After=network.target

[Service]
Type=simple
User=bio_bridge
Group=bio_bridge
ExecStart=${INSTALL_DIR}/venv/bin/python ${INSTALL_DIR}/websocket_bridge.py
Restart=always
RestartSec=5
# Basic hardening -- relax if it causes issues with your specific setup.
NoNewPrivileges=true
ProtectSystem=full
ProtectHome=true

[Install]
WantedBy=multi-user.target
EOF

echo "==> Opening ${LISTEN_PORT}/tcp in ufw (leaves other rules untouched)"
ufw allow "${LISTEN_PORT}/tcp" comment "bio device bridge" || true

echo "==> Enabling and starting the service"
systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"

echo ""
echo "==> Done. Status:"
systemctl --no-pager status "${SERVICE_NAME}" || true
echo ""
echo "Tail logs with: journalctl -u ${SERVICE_NAME} -f"
echo "Verify the port is actually reachable from outside with, from another machine:"
echo "  nc -vz <this-server-public-ip> ${LISTEN_PORT}"
