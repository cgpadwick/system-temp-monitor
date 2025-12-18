#!/usr/bin/env bash
set -euo pipefail

# Installs and enables a per-user-instance systemd service:
#   monitor@<username>.service

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi

source .venv/bin/activate
pip install -r requirements.txt

sudo install -d /etc/systemd/system
sudo install -m 0644 systemd/monitor.service /etc/systemd/system/monitor@.service

sudo systemctl daemon-reload

user="${1:-$USER}"

expected_dir="/home/${user}/code/system-temp-monitor"
if [[ "$ROOT_DIR" != "$expected_dir" ]]; then
  echo "Warning: systemd unit assumes WorkingDirectory=$expected_dir" >&2
  echo "Current repo is at: $ROOT_DIR" >&2
  echo "Either move the repo or edit /etc/systemd/system/monitor@.service accordingly." >&2
fi

sudo systemctl enable --now "monitor@${user}.service"

echo "Service installed as monitor@${user}.service"
echo "UI: http://localhost:9090/"
