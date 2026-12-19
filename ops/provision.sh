#!/usr/bin/env bash
set -euo pipefail

release_id="${1:?release id is required}"
archive="${2:-/home/ubuntu/facadegpt-release-20260916.tar.gz}"
source_config="/home/ubuntu/s.yaml"
release_dir="/opt/facadegpt/releases/${release_id}"

sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  ca-certificates certbot curl nginx python3-certbot-nginx python3-pip python3-venv python3-yaml

if ! sudo swapon --show=NAME --noheadings | grep -qx '/swapfile'; then
  if [ ! -f /swapfile ]; then
    sudo fallocate -l 2G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
  fi
  sudo swapon /swapfile
fi
if ! grep -q '^/swapfile ' /etc/fstab; then
  printf '%s\n' '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

sudo mkdir -p /opt/facadegpt/releases /var/lib/facadegpt/renders /etc/facadegpt
sudo mkdir -p "${release_dir}"
sudo tar -xzf "${archive}" -C "${release_dir}"
sudo chown -R ubuntu:ubuntu /opt/facadegpt /var/lib/facadegpt
sudo chmod 700 "${release_dir}/keys"
sudo chmod 600 "${release_dir}/keys/"* 2>/dev/null || true

if [ ! -x /opt/facadegpt/venv/bin/python ]; then
  python3 -m venv /opt/facadegpt/venv
fi
/opt/facadegpt/venv/bin/python -m pip install --upgrade pip
/opt/facadegpt/venv/bin/python -m pip install -r "${release_dir}/requirements.txt" oss2

sudo python3 - "${source_config}" /etc/facadegpt/facadegpt.env <<'PY'
import json
import sys
from pathlib import Path

import yaml

source = Path(sys.argv[1])
target = Path(sys.argv[2])
config = yaml.safe_load(source.read_text(encoding="utf-8"))
env = config["resources"]["facadegpt"]["props"]["environmentVariables"]

overrides = {
    "PORT": "9000",
    "PYTHONUNBUFFERED": "1",
    "FACADEGPT_DB": "/var/lib/facadegpt/facadegpt.db",
    "FACADEGPT_RENDERS_DIR": "/var/lib/facadegpt/renders",
    "FACADEGPT_COOKIE_SECURE": "1",
    "OSS_DB_SYNC_ON_WRITE": "0",
    "OSS_BUCKET": "",
}
selected = {
    key: str(value)
    for key, value in env.items()
    if key not in {"PATH", "PYTHONPATH", "FACADEGPT_DB", "FACADEGPT_RENDERS_DIR"}
}
if "OSS_ENDPOINT" in selected:
    selected["OSS_ENDPOINT"] = selected["OSS_ENDPOINT"].replace("-internal", "")
selected.update(overrides)
target.write_text(
    "\n".join(f"{key}={json.dumps(value, ensure_ascii=True)}" for key, value in sorted(selected.items())) + "\n",
    encoding="utf-8",
)
PY
sudo chown root:root /etc/facadegpt/facadegpt.env
sudo chmod 600 /etc/facadegpt/facadegpt.env
sudo rm -f "${source_config}"

sudo ln -sfn "${release_dir}" /opt/facadegpt/current
sudo install -m 0644 "${release_dir}/ops/facadegpt.service" /etc/systemd/system/facadegpt.service
sudo install -m 0644 "${release_dir}/ops/facadegpt-backup.service" /etc/systemd/system/facadegpt-backup.service
sudo install -m 0644 "${release_dir}/ops/facadegpt-backup.timer" /etc/systemd/system/facadegpt-backup.timer
sudo install -m 0644 "${release_dir}/ops/nginx-facadegpt.conf" /etc/nginx/sites-available/facadegpt
sudo ln -sfn /etc/nginx/sites-available/facadegpt /etc/nginx/sites-enabled/facadegpt
sudo rm -f /etc/nginx/sites-enabled/default

sudo nginx -t
sudo systemctl daemon-reload
sudo systemctl disable --now facadegpt-backup.timer
sudo systemctl enable --now nginx facadegpt.service
sudo systemctl restart facadegpt.service nginx

curl --fail --silent --show-error --retry 20 --retry-delay 2 http://127.0.0.1:9000/api/health
