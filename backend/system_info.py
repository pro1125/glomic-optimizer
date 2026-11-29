"""Real system inspection. Anything that cannot be read is reported as unavailable, never guessed."""
import platform
import shutil
import time
from datetime import datetime

import psutil

from . import graphics, macos, permissions, power, powershell

_static_cache = None
psutil.cpu_percent(None)  # prime the counter


def _system_drive() -> str:
    import os
    return os.environ.get("SystemDrive", "C:") + "\\" if permissions.is_windows() else "/"


def _cpu_name() -> str:
    if permissions.is_mac():
        return macos.cpu_name() or platform.processor() or "Unavailable"
    if permissions.is_windows():
        r, parsed = powershell.run_template("cpu_name")
        if parsed and isinstance(parsed, dict) and parsed.get("Name"):
            return str(parsed["Name"]).strip()
    return platform.processor() or "Unavailable"


def static_info(refresh: bool = False) -> dict:
    global _static_cache
    if _static_cache and not refresh:
        return _static_cache
    wi = permissions.windows_info()
    vm = psutil.virtual_memory()
    try:
        du = shutil.disk_usage(_system_drive())
        disk = {"total": du.total, "free": du.free, "drive": _system_drive()}
    except OSError:
        disk = None
    freq = psutil.cpu_freq()
    plan = power.active_scheme()
    if permissions.is_mac():
        st = macos.power_state()
        plan = {"name": f"Low Power Mode {'on' if st['low_power'] else 'off'}"} if st["supported"] else None
    _static_cache = {
        "os": wi, "cpu": {"name": _cpu_name(), "physical": psutil.cpu_count(logical=False),
                          "logical": psutil.cpu_count(), "max_mhz": round(freq.max) if freq and freq.max else None},
        "ram_total": vm.total, "disk": disk,
        "gpus": graphics.get_gpus(),
        "power_plan": plan["name"] if plan else None,
        "source": "psutil / system_profiler / pmset" if permissions.is_mac() else "psutil / Windows CIM / powercfg", "read_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    return _static_cache


def live_sample() -> dict:
    vm = psutil.virtual_memory()
    return {"t": time.time(), "cpu_percent": psutil.cpu_percent(None), "ram_percent": vm.percent,
            "ram_used": vm.used, "ram_total": vm.total}
