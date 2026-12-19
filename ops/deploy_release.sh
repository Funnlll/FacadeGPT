#!/usr/bin/env bash
set -euo pipefail

archive="${1:?path to release archive is required}"
release_id="${2:-$(date +%Y%m%d-%H%M%S)}"
release_dir="/opt/facadegpt/releases/${release_id}"
previous_release="$(readlink -f /opt/facadegpt/current 2>/dev/null || true)"

sudo mkdir -p "${release_dir}"
sudo tar -xzf "${archive}" -C "${release_dir}"
if [ ! -d "${release_dir}/keys" ] && [ -n "${previous_release}" ] && [ -d "${previous_release}/keys" ]; then
  sudo cp -a "${previous_release}/keys" "${release_dir}/keys"
fi
sudo chown -R ubuntu:ubuntu "${release_dir}"
if [ -d "${release_dir}/keys" ]; then
  sudo chmod 700 "${release_dir}/keys"
  sudo chmod 600 "${release_dir}/keys/"* 2>/dev/null || true
fi

/opt/facadegpt/venv/bin/python -m pip install -r "${release_dir}/requirements.txt" oss2

sudo ln -sfn "${release_dir}" /opt/facadegpt/current
sudo install -m 0644 "${release_dir}/ops/facadegpt.service" /etc/systemd/system/facadegpt.service
sudo install -m 0644 "${release_dir}/ops/facadegpt-backup.service" /etc/systemd/system/facadegpt-backup.service
sudo install -m 0644 "${release_dir}/ops/facadegpt-backup.timer" /etc/systemd/system/facadegpt-backup.timer
sudo systemctl daemon-reload
sudo systemctl restart facadegpt.service

if ! curl --fail --silent --show-error --retry 20 --retry-connrefused --retry-delay 1 \
  http://127.0.0.1:9000/api/health >/dev/null; then
  if [ -n "${previous_release}" ]; then
    sudo ln -sfn "${previous_release}" /opt/facadegpt/current
    sudo systemctl restart facadegpt.service
  fi
  echo "Release health check failed; previous release restored" >&2
  exit 1
fi

if sudo grep -Eq '^OSS_BUCKET="?[^"[:space:]]+' /etc/facadegpt/facadegpt.env; then
  sudo systemctl enable --now facadegpt-backup.timer
else
  sudo systemctl disable --now facadegpt-backup.timer
fi
echo "DEPLOYED_RELEASE=${release_id}"
