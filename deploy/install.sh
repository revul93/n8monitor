#!/usr/bin/env bash
# n8monitor install script for Ubuntu 24.04
# Run as root: sudo bash install.sh
set -euo pipefail

PROJECT=n8monitor
OPT=/opt/${PROJECT}
ETC=/etc/${PROJECT}
VAR=/var/lib/${PROJECT}

echo "==> Installing system packages"
apt-get update -qq
apt-get install -y -qq \
    python3 python3-venv python3-pip \
    iputils-ping \
    sqlite3 \
    curl

echo "==> Creating service user"
id -u ${PROJECT} &>/dev/null || useradd --system --no-create-home --shell /sbin/nologin ${PROJECT}

echo "==> Creating directories"
mkdir -p ${OPT} ${ETC} ${VAR}
chown -R ${PROJECT}:${PROJECT} ${OPT} ${ETC} ${VAR}
chmod 750 ${ETC} ${VAR}

echo "==> Copying application code"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "${SCRIPT_DIR}")"

cp -r "${REPO_DIR}/poller"  ${OPT}/
cp -r "${REPO_DIR}/server"  ${OPT}/
cp -r "${REPO_DIR}/web/dist" ${OPT}/web/

echo "==> Creating Python venv and installing dependencies"
python3 -m venv ${OPT}/venv
${OPT}/venv/bin/pip install --quiet --upgrade pip
${OPT}/venv/bin/pip install --quiet \
    fastapi \
    uvicorn[standard] \
    pyyaml

echo "==> Installing config"
if [ ! -f ${ETC}/config.yaml ]; then
    cp "${SCRIPT_DIR}/config.yaml" ${ETC}/config.yaml
    echo "  Installed default config. Edit ${ETC}/config.yaml before starting."
else
    echo "  Config already exists; skipping."
fi

echo "==> Setting permissions"
chown -R ${PROJECT}:${PROJECT} ${OPT} ${VAR}
chmod 640 ${ETC}/config.yaml

echo "==> Initializing SQLite database"
sudo -u ${PROJECT} ${OPT}/venv/bin/python -c "
import sys; sys.path.insert(0,'${OPT}')
from poller.config import load_config, get_db_path
from poller.db import init_db
cfg = load_config('${ETC}/config.yaml')
init_db(get_db_path(cfg))
print('  Database initialized.')
"

echo "==> Installing systemd units"
cp "${SCRIPT_DIR}/n8monitor-poller.service" /etc/systemd/system/
cp "${SCRIPT_DIR}/n8monitor-api.service"    /etc/systemd/system/
systemctl daemon-reload

echo ""
echo "==> Installation complete!"
echo ""
echo "Next steps:"
echo "  1. Edit /etc/n8monitor/config.yaml"
echo "  2. Create /etc/n8monitor/env with SMTP_USER and SMTP_PASS if needed"
echo "  3. Enable and start services:"
echo "       systemctl enable --now n8monitor-poller n8monitor-api"
echo "  4. Check status:"
echo "       systemctl status n8monitor-poller n8monitor-api"
echo "  5. View logs:"
echo "       journalctl -u n8monitor-poller -f"
echo "       journalctl -u n8monitor-api -f"
echo "  6. Open dashboard: http://<server-ip>:8080"
