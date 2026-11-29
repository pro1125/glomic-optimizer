"""GPU, driver and DirectX diagnostics from real sources only (CIM, dxdiag, optional nvidia-smi)."""
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from . import macos, permissions, powershell, runner

OFFICIAL_LINKS = {
    "nvidia_drivers": "https://www.nvidia.com/Download/index.aspx",
    "amd_drivers": "https://www.amd.com/en/support",
    "intel_drivers": "https://www.intel.com/content/www/us/en/download-center/home.html",
    "directx_runtime": "https://www.microsoft.com/en-us/download/details.aspx?id=35",
    "glomic_site": "https://glomicoptimizer.netlify.app/",
    "glomic_account": "https://glomicoptimizer.netlify.app/account",
}


def vendor_of(name: str) -> str:
    n = (name or "").lower()
    if "nvidia" in n:
        return "NVIDIA"
    if "amd" in n or "radeon" in n:
        return "AMD"
    if "intel" in n:
        return "Intel"
    return "Other/Unknown"


def get_gpus():
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    if permissions.is_mac():
        return macos.gpus()
    if not permissions.is_windows():
        return {"available": False, "reason": "GPU detection uses Windows CIM or macOS system_profiler.", "gpus": [], "read_at": now}
    r, parsed = powershell.run_template("gpus")
    items = powershell.as_list(parsed)
    if not r.ok or not items:
        return {"available": False, "reason": "Windows did not return GPU details (" + (r.error or "no data") + ").",
                "gpus": [], "read_at": now}
    gpus = [{"name": g.get("Name"), "vendor": vendor_of(g.get("Name", "")), "driver_version": g.get("DriverVersion"),
             "driver_date": str(g.get("DriverDate") or "")[:20]} for g in items if g.get("Name")]
    return {"available": True, "gpus": gpus, "source": "Win32_VideoController (CIM)", "read_at": now,
            "note": "VRAM size is not shown: this API under-reports GPUs with more than 4 GB."}


def _find_nvidia_smi():
    p = shutil.which("nvidia-smi")
    if p:
        return p
    for cand in (r"C:\Windows\System32\nvidia-smi.exe", r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"):
        if os.path.isfile(cand):
            return cand
    return None


def vendor_tools():
    smi = _find_nvidia_smi()
    return {"NVIDIA": {"available": bool(smi), "tool": "nvidia-smi (read-only queries)" if smi else None,
                       "note": "" if smi else "nvidia-smi not found. GPU temperature/utilization stay unavailable."},
            "AMD": {"available": False, "tool": None,
                    "note": "No supported read-only integration in V2.0. Use AMD Software for sensors."},
            "Intel": {"available": False, "tool": None,
                      "note": "No supported read-only integration in V2.0. Use Intel Graphics Software."}}


def nvidia_sensors():
    smi = _find_nvidia_smi()
    if not smi:
        return {"available": False, "reason": "nvidia-smi not found (no NVIDIA tool installed)."}
    q = "name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw"
    r = runner.run([smi, f"--query-gpu={q}", "--format=csv,noheader,nounits"], timeout=6)
    if not r.ok:
        return {"available": False, "reason": "nvidia-smi failed: " + (r.error or r.stderr.strip()[:120])}
    gpus = []
    for line in r.stdout.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6:
            continue

        def num(x):
            try:
                return float(x)
            except ValueError:
                return None
        gpus.append({"name": parts[0], "temp_c": num(parts[1]), "util_percent": num(parts[2]),
                     "mem_used_mib": num(parts[3]), "mem_total_mib": num(parts[4]), "power_w": num(parts[5])})
    return {"available": bool(gpus), "gpus": gpus, "source": "nvidia-smi",
            "read_at": datetime.now().astimezone().isoformat(timespec="seconds")}


DX_KEYS = {"Card name": "card", "Driver Version": "driver_version", "Driver Date/Size": "driver_date",
           "Feature Levels": "feature_levels", "Driver Model": "driver_model", "DDI Version": "ddi_version"}


def parse_dxdiag(text: str) -> dict:
    out = {"directx_version": None, "devices": []}
    cur = None
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z][A-Za-z /]+?):\s*(.*)$", line)
        if not m:
            continue
        k, val = m.group(1).strip(), m.group(2).strip()
        if k == "DirectX Version" and not out["directx_version"]:
            out["directx_version"] = val
        elif k == "Card name":
            cur = {"card": val}
            out["devices"].append(cur)
        elif k in DX_KEYS and cur is not None and DX_KEYS[k] not in cur:
            cur[DX_KEYS[k]] = val
    return out


def run_dxdiag(work_dir: Path):
    if not permissions.is_windows():
        return {"available": False, "reason": "dxdiag exists only on Windows."}
    fd, tmp = tempfile.mkstemp(prefix="dxdiag_", suffix=".txt", dir=str(work_dir))
    os.close(fd)
    try:
        r = runner.run(["dxdiag.exe", "/t", tmp], timeout=90)
        if not r.ok:
            return {"available": False, "reason": "dxdiag did not finish (" + (r.error or f"exit {r.returncode}") + ")."}
        raw = Path(tmp).read_bytes()
        for enc in ("utf-16", "utf-8-sig", "cp1252"):
            try:
                text = raw.decode(enc)
                if "DirectX" in text:
                    break
            except UnicodeError:
                continue
        else:
            return {"available": False, "reason": "Could not read the dxdiag report."}
        parsed = parse_dxdiag(text)
        parsed.update(available=True, source="dxdiag /t (labels parsed for English Windows)",
                      read_at=datetime.now().astimezone().isoformat(timespec="seconds"))
        if not parsed["devices"]:
            parsed["note"] = "No display devices could be parsed (non-English Windows language?)."
        return parsed
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
