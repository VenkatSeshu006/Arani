from __future__ import annotations

import functools
import os
import shutil
import subprocess
import time
from pathlib import Path


def _ttl(seconds: float):
    def deco(fn):
        cache: dict = {}

        @functools.wraps(fn)
        def wrapper(*args):
            now = time.monotonic()
            hit = cache.get(args)
            if hit and (now - hit[0]) < seconds:
                return hit[1]
            val = fn(*args)
            cache[args] = (now, val)
            return val

        wrapper.cache_clear = cache.clear
        return wrapper

    return deco


def read_cpu_percent() -> float:
    try:
        import psutil
        return round(float(psutil.cpu_percent(interval=None)), 1)
    except Exception:
        return 0.0


def read_memory_stats() -> dict:
    try:
        import psutil
        vm = psutil.virtual_memory()
        return {"percent": round(float(vm.percent), 1), "used_mb": round(vm.used / 1048576, 1)}
    except Exception:
        return {"percent": 0.0, "used_mb": 0.0}


def read_disk_stats(path: str | Path) -> dict:
    try:
        import psutil
        disk = psutil.disk_usage(str(path))
        return {"percent": round(float(disk.percent), 1), "used_mb": round(disk.used / 1048576, 1)}
    except Exception:
        return {"percent": 0.0, "used_mb": 0.0}


def read_process_stats() -> dict:
    try:
        import psutil
        process = psutil.Process(os.getpid())
        info = process.memory_info()
        return {
            "status": "available",
            "pid": process.pid,
            "working_set_mb": round(info.rss / 1048576, 1),
            "private_mb": round(info.rss / 1048576, 1),
        }
    except Exception:
        return {"status": "unavailable", "pid": os.getpid(), "working_set_mb": None, "private_mb": None}


@_ttl(5.0)
def read_gpu_stats() -> dict:
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return {"status": "unavailable", "provider": None, "devices": [], "reason": "nvidia-smi is unavailable"}
    try:
        result = subprocess.run(
            [nvidia_smi, "--query-gpu=name,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if result.returncode != 0:
            return {"status": "unavailable", "provider": "nvidia-smi", "devices": [], "reason": result.stderr.strip() or "nvidia-smi failed"}
        devices = []
        for line in result.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) >= 4:
                devices.append({
                    "name": parts[0],
                    "utilization_percent": float(parts[1]),
                    "memory_used_mb": float(parts[2]),
                    "memory_total_mb": float(parts[3]),
                })
        return {"status": "available", "provider": "nvidia-smi", "devices": devices, "reason": None}
    except Exception as exc:
        return {"status": "unavailable", "provider": "nvidia-smi", "devices": [], "reason": str(exc)}


@_ttl(5.0)
def read_gpu_process_stats() -> dict:
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return {"status": "unavailable", "provider": None, "processes": [], "truncated": False}
    try:
        result = subprocess.run(
            [nvidia_smi, "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if result.returncode != 0:
            return {"status": "unavailable", "provider": "nvidia-smi", "processes": [], "truncated": False}
        processes = []
        nonempty_output = bool(result.stdout.strip())
        for line in result.stdout.splitlines():
            parts = [part.strip() for part in line.split(",", 2)]
            if len(parts) == 3:
                try:
                    processes.append({"pid": int(parts[0]), "name": parts[1], "memory_used_mb": float(parts[2])})
                except (ValueError, TypeError):
                    continue
        if nonempty_output and not processes:
            return {"status": "unavailable", "provider": "nvidia-smi", "processes": [], "truncated": False}
        return {"status": "available", "provider": "nvidia-smi", "processes": processes, "truncated": False}
    except Exception:
        return {"status": "unavailable", "provider": None, "processes": [], "truncated": False}


def ping_endpoint_ms(endpoint: str) -> float | None:
    return None


@_ttl(5.0)
def workspace_stats(workspace: str | Path) -> dict:
    root = Path(workspace)
    files = 0
    try:
        for path in root.rglob("*"):
            if path.is_file():
                files += 1
                if files >= 1000:
                    break
    except Exception:
        pass
    return {"files": files}


def collect_telemetry(workspace: str | Path, repo_root: str | Path, endpoint: str, active_tasks: int = 0) -> dict:
    return {
        "cpu": {"percent": read_cpu_percent()},
        "memory": read_memory_stats(),
        "disk": read_disk_stats(repo_root),
        "process": read_process_stats(),
        "gpu": read_gpu_stats(),
        "gpu_processes": read_gpu_process_stats(),
        "endpoint_latency_ms": ping_endpoint_ms(endpoint),
        "workspace": workspace_stats(workspace),
        "active_tasks": active_tasks,
    }
