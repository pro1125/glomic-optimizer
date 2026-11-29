"""Process listing and the protection rules that stop the app touching critical processes."""
import os
import sys
import threading

import psutil

SYSTEM_NAMES = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "winlogon.exe", "svchost.exe", "dwm.exe", "explorer.exe", "fontdrvhost.exe",
    "memory compression", "audiodg.exe", "spoolsv.exe", "taskhostw.exe", "sihost.exe", "ctfmon.exe",
    "searchhost.exe", "startmenuexperiencehost.exe", "runtimebroker.exe", "securityhealthservice.exe",
    "securityhealthsystray.exe", "msmpeng.exe", "nissrv.exe", "mssense.exe", "smartscreen.exe",
    "wudfhost.exe", "conhost.exe", "lsm.exe", "dllhost.exe", "taskmgr.exe", "msedgewebview2.exe"}
SECURITY_WORDS = ("defender", "antivirus", "avast", "kaspersky", "norton", "mcafee", "bitdefender", "eset",
                  "malwarebytes", "avgsvc", "avgui", "avgnt", "avgwdsvc", "sophos", "crowdstrike", "sentinel", "trendmicro", "webroot", "avira")
ANTICHEAT_WORDS = ("easyanticheat", "battleye", "beservice", "vgc", "vgtray", "faceit", "esea", "xigncode",
                   "gameguard", "punkbuster", "ricochet", "equ8")
DRIVER_WORDS = ("nvcontainer", "nvdisplay", "amdrsserv", "radeonsoftware", "igfx", "intelgraphics", "realtek")


MAC_SYSTEM_NAMES = {"kernel_task", "launchd", "windowserver", "loginwindow", "finder", "dock", "systemuiserver", "coreaudiod",
                    "bluetoothd", "mds", "mds_stores", "cfprefsd", "securityd", "trustd", "distnoted", "notifyd", "powerd",
                    "syslogd", "opendirectoryd", "airportd", "usernoted", "controlcenter", "spotlight", "universalaccessd",
                    "coreservicesd", "launchservicesd", "hidd", "configd", "diskarbitrationd", "fseventsd"}
MAC_SYSTEM_PREFIXES = ("/system/", "/usr/", "/bin/", "/sbin/", "/private/var/", "/library/apple/", "/library/developer/commandlinetools/")
MAC_SECURITY_WORDS = ("xprotect", "xpc.launchd", "endpointsecurity", "littlesnitch", "objective-see", "jamf", "mdm")


def _is_mac() -> bool:
    from . import permissions
    return permissions.is_mac()


def is_protected(name: str, exe: str = "", pid: int = 0):
    """Return (protected, reason). Over-protecting is the safe failure mode."""
    n = (name or "").lower()
    e = (exe or "").lower()
    if _is_mac():
        if pid and pid <= 1:
            return True, "System process"
        if pid and pid == os.getpid():
            return True, "This app"
        if n in MAC_SYSTEM_NAMES or n.startswith("com.apple."):
            return True, "macOS system process"
        if e.startswith(MAC_SYSTEM_PREFIXES):
            return True, "Located in a macOS system folder"
        if any(w in n or w in e for w in MAC_SECURITY_WORDS + SECURITY_WORDS):
            return True, "Security / device-management software"
        if any(w in n or w in e for w in ANTICHEAT_WORDS):
            return True, "Anti-cheat software"
        return False, ""
    if pid and pid <= 4:
        return True, "System process"
    if pid and pid == os.getpid():
        return True, "This app"
    if n in SYSTEM_NAMES:
        return True, "Windows system process"
    sysroot = os.environ.get("SystemRoot", "")
    if sysroot and e.startswith(sysroot.lower() + os.sep):
        return True, "Located in the Windows folder"
    for words, reason in ((SECURITY_WORDS, "Security software"), (ANTICHEAT_WORDS, "Anti-cheat software"),
                          (DRIVER_WORDS, "Graphics/audio driver component")):
        if any(w in n or w in e for w in words):
            return True, reason
    return False, ""


_cache: dict = {}
_lock = threading.Lock()
_NCPU = psutil.cpu_count() or 1


def list_processes(sort: str = "cpu", limit: int = 30):
    """Snapshot processes. CPU% is of total CPU and is only meaningful on the 2nd+ call (needs a baseline)."""
    if sort not in ("cpu", "memory"):
        raise ValueError("sort must be cpu or memory")
    rows, seen = [], set()
    with _lock:
        for p in psutil.process_iter(["pid", "name"]):
            pid = p.info["pid"]
            try:
                seen.add(pid)
                proc = _cache.get(pid)
                if proc is None or proc.create_time() != p.create_time():
                    proc = _cache[pid] = p
                    proc.cpu_percent(None)
                    cpu_ready = False
                else:
                    cpu_ready = True
            except (psutil.Error, OSError):  # e.g. macOS refuses to report kernel_task; skip what we may not read
                _cache.pop(pid, None)
                continue
            try:
                exe = proc.exe()
            except (psutil.AccessDenied, psutil.ZombieProcess, OSError):
                exe = ""
            try:
                cpu = proc.cpu_percent(None) / _NCPU if cpu_ready else None
                mem = proc.memory_info().rss
                ct = proc.create_time()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            prot, reason = is_protected(p.info["name"] or "", exe, pid)
            rows.append({"pid": pid, "name": p.info["name"] or "?", "exe": exe, "cpu_percent": cpu,
                         "memory_bytes": mem, "create_time": ct, "protected": prot, "protected_reason": reason})
        for pid in list(_cache):
            if pid not in seen:
                _cache.pop(pid, None)
    key = (lambda r: r["cpu_percent"] or 0) if sort == "cpu" else (lambda r: r["memory_bytes"])
    rows.sort(key=key, reverse=True)
    return rows[:limit]