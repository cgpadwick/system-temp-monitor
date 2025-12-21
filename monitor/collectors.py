from __future__ import annotations

import re
import shutil
import subprocess
from typing import Dict, Iterable, Tuple

import psutil


def collect_cpu() -> Dict[str, float]:
    out: Dict[str, float] = {}

    out["cpu_percent"] = float(psutil.cpu_percent(interval=None))

    try:
        load1, load5, load15 = psutil.getloadavg()
        out["load1"] = float(load1)
        out["load5"] = float(load5)
        out["load15"] = float(load15)
    except (AttributeError, OSError):
        pass

    vm = psutil.virtual_memory()
    out["mem_used_bytes"] = float(vm.used)
    out["mem_total_bytes"] = float(vm.total)
    out["mem_percent"] = float(vm.percent)

    return out


def _iter_temperature_sensors() -> Iterable[Tuple[str, float]]:
    """Yields (name, temp_c) for all temperature readings."""
    try:
        temps = psutil.sensors_temperatures(fahrenheit=False)
    except Exception:
        return

    for chip, entries in (temps or {}).items():
        for idx, e in enumerate(entries):
            label = (
                getattr(e, "label", None)
                or getattr(e, "name", None)
                or f"temp{idx}"
            )
            key = f"temp_{_sanitize(chip)}_{_sanitize(label)}"
            if e.current is None:
                continue
            yield key, float(e.current)


def collect_temperatures() -> Dict[str, float]:
    out: Dict[str, float] = {}
    for k, v in _iter_temperature_sensors():
        out[k] = v

    # Convenience rollups
    if out:
        out["temp_max_c"] = max(out.values())
        out["temp_min_c"] = min(out.values())
        out["temp_avg_c"] = sum(out.values()) / float(len(out))

    return out


def _sanitize(s: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "_" for ch in s).strip("_")


def collect_nvidia_gpu() -> Dict[str, float]:
    """Collect NVIDIA GPU stats via nvidia-smi if available.

    Exposes values for GPU 0 only (common single-GPU case).
    """
    if not shutil.which("nvidia-smi"):
        return {}

    cmd = [
        "nvidia-smi",
        "--query-gpu=index,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw",
        "--format=csv,noheader,nounits",
    ]

    try:
        p = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=3.0)
    except Exception:
        return {}

    lines = [ln.strip() for ln in (p.stdout or "").strip().splitlines() if ln.strip()]
    if not lines:
        return {}

    # Prefer GPU index 0 if present; otherwise take first line.
    chosen = None
    for ln in lines:
        parts = [x.strip() for x in ln.split(",")]
        if parts and parts[0] == "0":
            chosen = parts
            break
    if chosen is None:
        chosen = [x.strip() for x in lines[0].split(",")]

    # index, temp.gpu, util.gpu, mem.used, mem.total, power.draw
    if len(chosen) < 3:
        return {}

    temp_c = _parse_optional_float(chosen[1])
    util_pct = _parse_optional_float(chosen[2])
    mem_used_mib = _parse_optional_float(chosen[3]) if len(chosen) > 3 else None
    mem_total_mib = _parse_optional_float(chosen[4]) if len(chosen) > 4 else None
    power_w = _parse_optional_float(chosen[5]) if len(chosen) > 5 else None

    out: Dict[str, float] = {}
    if temp_c is not None:
        out["gpu_temp_c"] = temp_c
    if util_pct is not None:
        out["gpu_util_percent"] = util_pct
    if mem_used_mib is not None:
        out["gpu_mem_used_bytes"] = mem_used_mib * 1024.0 * 1024.0
    if mem_total_mib is not None:
        out["gpu_mem_total_bytes"] = mem_total_mib * 1024.0 * 1024.0
    if power_w is not None:
        out["gpu_power_w"] = power_w

    # Some platforms (e.g. NVIDIA GB10 / DGX Spark) report memory usage as
    # "Not Supported" in the main table and return [N/A] for memory.used/total
    # queries, but still show per-process GPU memory usage. As a fallback,
    # derive used bytes by summing the per-process "GPU Memory Usage" column.
    if "gpu_mem_used_bytes" not in out:
        used_fallback = _collect_nvidia_gpu_mem_used_from_process_table(gpu_index=0)
        if used_fallback is not None:
            out["gpu_mem_used_bytes"] = float(used_fallback)

    return out


_PROC_MEM_RE = re.compile(r"(?P<mib>\d+)\s*MiB")


def _collect_nvidia_gpu_mem_used_from_process_table(gpu_index: int = 0) -> float | None:
    if not shutil.which("nvidia-smi"):
        return None

    try:
        p = subprocess.run(["nvidia-smi"], check=True, capture_output=True, text=True, timeout=3.0)
    except Exception:
        return None

    text = p.stdout or ""
    if not text:
        return None

    total_mib = 0
    in_processes = False

    for raw in text.splitlines():
        line = raw.strip("\n")

        if "| Processes:" in line:
            in_processes = True
            continue

        if not in_processes:
            continue

        # Process rows look like:
        # |    0   N/A  N/A            2270      G   /usr/lib/xorg/Xorg                       18MiB |
        if "MiB" not in line:
            continue
        if "|" not in line:
            continue

        # Extract GPU id from the first column after '|'
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if not cols:
            continue

        # The first pipe-separated column begins with GPU id; parse the first token.
        first_col = cols[0]
        first_tokens = first_col.split()
        if not first_tokens:
            continue
        try:
            gpu = int(first_tokens[0])
        except ValueError:
            continue
        if gpu != gpu_index:
            continue

        # Sum the last MiB value on the line (GPU Memory Usage column).
        matches = list(_PROC_MEM_RE.finditer(line))
        if not matches:
            continue
        mib = int(matches[-1].group("mib"))
        total_mib += mib

    if total_mib <= 0:
        return None
    return float(total_mib) * 1024.0 * 1024.0


def _parse_optional_float(token: str) -> float | None:
    t = (token or "").strip()
    # Some drivers return values like "[N/A]" in csv,noheader,nounits mode.
    if not t:
        return None
    t = t.strip("[]")
    if t.upper() in {"N/A", "NA", "NONE"}:
        return None
    # Be tolerant of units if nounits isn't honored.
    for suffix in ("W", "%", "MiB"):
        if t.endswith(suffix):
            t = t[: -len(suffix)].strip()
    try:
        return float(t)
    except ValueError:
        return None


def collect_all() -> Dict[str, float]:
    out: Dict[str, float] = {}

    try:
        out.update(collect_cpu())
    except Exception:
        pass

    try:
        out.update(collect_temperatures())
    except Exception:
        pass

    # GPU is optional
    try:
        out.update(collect_nvidia_gpu())
    except Exception:
        pass

    return out
