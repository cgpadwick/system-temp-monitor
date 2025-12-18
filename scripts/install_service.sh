#!/usr/bin/env bash
set -euo pipefail

# Installs and enables a per-user-instance systemd service:
#   monitor@<username>.service

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -d .venv ]]; then
  # Use --upgrade-deps when available to ensure pip is present.
  python3 -m venv --upgrade-deps .venv 2>/dev/null || python3 -m venv .venv
fi

# Avoid system `pip` (PEP 668) by always invoking pip through the venv's python.
venv_python="$ROOT_DIR/.venv/bin/python"

if [[ ! -x "$venv_python" ]]; then
  echo "Error: venv python not found at $venv_python" >&2
  echo "If you're on Debian/Ubuntu, you may need: sudo apt-get install -y python3-venv" >&2
  exit 1
fi

"$venv_python" -m pip --version >/dev/null 2>&1 || "$venv_python" -m ensurepip --upgrade

"$venv_python" -m pip install -r requirements.txt
"$venv_python" -m pip install -e .

sudo install -d /etc/systemd/system
sudo install -m 0644 systemd/monitor.service /etc/systemd/system/monitor@.service

sudo systemctl daemon-reload

user="${1:-$USER}"
unit="monitor@${user}.service"

expected_dir="/home/${user}/code/system-temp-monitor"
if [[ "$ROOT_DIR" != "$expected_dir" ]]; then
  echo "Warning: systemd unit assumes WorkingDirectory=$expected_dir" >&2
  echo "Current repo is at: $ROOT_DIR" >&2
  echo "Either move the repo or edit /etc/systemd/system/monitor@.service accordingly." >&2
fi

sudo systemctl enable "$unit"

# If the service is already running, restart so unit changes take effect.
if sudo systemctl is-active --quiet "$unit"; then
  sudo systemctl restart "$unit"
else
  sudo systemctl start "$unit"
fi

echo "Service installed as $unit"
echo "UI: http://localhost:9090/"
