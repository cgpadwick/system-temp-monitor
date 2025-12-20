# system-temp-monitor

Monitor basic system temperatures through a simple web ui.

![system temp monitor](./res/temp-monitor.png)

## Run (dev)

```bash
cd /home/cpadwick/code/system-temp-monitor
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# optional: make temps available
# sudo apt-get install -y lm-sensors && sudo sensors-detect

uvicorn monitor.app:app --host 0.0.0.0 --port 9090
```

## Install + run (packaged)

```bash
cd /home/cpadwick/code/system-temp-monitor
python -m venv .venv
source .venv/bin/activate
pip install -e .

system-temp-monitor
```

Open:
- UI: http://localhost:9090/
- JSON snapshot: http://localhost:9090/api/latest
- SSE stream: http://localhost:9090/api/stream
- Prometheus metrics: http://localhost:9090/metrics

## Notes
- CPU/memory come from `psutil`.
- Temperatures use `psutil.sensors_temperatures()` (requires kernel + `lm-sensors` on many distros).
- NVIDIA GPU stats are collected via `nvidia-smi` if present.

## Service (systemd)
See `systemd/monitor.service` and `scripts/install_service.sh`.

After installing (e.g. `./scripts/install_service.sh`), the service is named:

- `monitor@<username>.service`

Common commands:

```bash
# replace "$USER" with the target username if needed
sudo systemctl start  "monitor@${USER}.service"
sudo systemctl stop   "monitor@${USER}.service"
sudo systemctl status "monitor@${USER}.service"
```

## License
Apache-2.0. See [LICENSE](LICENSE).
