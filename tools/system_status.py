"""Small local resource snapshot. No process names or device identifiers."""

import os
import shutil
import time
from pathlib import Path

from core.budget import free_memory_gib


def _windows_metrics():
    import ctypes as c
    kernel = c.windll.kernel32
    readings = {}

    def sample():
        counters = [c.c_ulonglong() for _ in range(3)]
        if kernel.GetSystemTimes(*(c.byref(value) for value in counters)):
            idle, system, user = (counter.value for counter in counters)
            return idle, system + user
        return None

    first = sample()
    power = (c.c_ubyte * 12)()
    if kernel.GetSystemPowerStatus(c.byref(power)):
        if power[0] in (0, 1):
            readings["plugged_in"] = bool(power[0])
        if power[1] != 128 and power[2] <= 100:
            readings["battery_percent"] = power[2]
    if first:
        time.sleep(0.15)
        second = sample()
        if second and second[1] > first[1]:
            busy = 1 - (second[0] - first[0]) / (second[1] - first[1])
            readings["cpu_percent"] = round(min(1, max(0, busy)) * 100, 1)
    return readings


def system_status():
    drive = shutil.disk_usage(Path(__file__).resolve().parent)
    data = {"disk_free_gib": round(drive.free / 2**30, 2),
            "disk_total_gib": round(drive.total / 2**30, 2)}
    memory = free_memory_gib()
    if memory is not None:
        data["memory_free_gib"] = round(memory, 2)
    if os.name == "nt":
        data.update(_windows_metrics())
    return data


def describe_status(data):
    parts = [f"Disk {data['disk_free_gib']} of {data['disk_total_gib']} GiB free"]
    if "memory_free_gib" in data:
        parts.append(f"RAM {data['memory_free_gib']} GiB available")
    if "cpu_percent" in data:
        parts.append(f"CPU {data['cpu_percent']}% busy")
    if "battery_percent" in data:
        parts.append(f"Battery {data['battery_percent']}%")
    if "plugged_in" in data:
        parts.append("Plugged in" if data["plugged_in"] else "On battery")
    return " · ".join(parts)
