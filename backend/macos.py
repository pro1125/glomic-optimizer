"""macOS system helpers: read-only inspection plus a few fixed, validated commands.

Rules (same as the Windows side):
  * Only absolute, fixed tool paths; arguments always a list (never a shell string).
  * Nothing from the UI is ever used as a command. Service names must match the live list from the system,
    DNS servers must be valid IPv4 addresses, and the elevated command is one of two fixed templates.
  * Administrator steps use the standard macOS password prompt (osascript "with administrator privileges"),
    so Glomic itself never runs as root and never stores your password.
"""
import json
import re
import shlex
from datetime import datetime

from . import runner
from . import validation as v

PMSET = "/usr/bin/pmset"
NETWORKSETUP = "/usr/sbin/networksetup"
SYSTEM_PROFILER = "/usr/sbin/system_profiler"
SYSCTL = "/usr/sbin/sysctl"
OSASCRIPT = "/usr/bin/osascript"
OPEN = "/usr/bin/open"

UAC_CANCELLED = 1223  # same code the Windows path uses for "user declined the permission prompt"
SERVICE_RE = re.compile(r"^[A-Za-z0-9 ._()&+/:,\-]{1,60}$")  # no quotes, backslashes or shell metacharacters
ELEVATABLE = {"dns_set", "dns_reset", "lowpower_set"}

# System Settings deep links (fixed allowlist). Unknown panes simply open System Settings.
SETTINGS_URLS = {
    "startup_apps": "x-apple.systempreferences:com.apple.LoginItems-Settings.extension",
    "power": "x-apple.systempreferences:com.apple.Battery-Settings.extension",
    "storage": "x-apple.systempreferences:com.apple.settings.Storage",
    "graphics": "x-apple.systempreferences:com.apple.Displays-Settings.extension",
    "game_mode": "x-apple.systempreferences:com.apple.Displays-Settings.extension",
}


def _now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ------------------------------------------------------------------ hardware (read-only)
def cpu_name() -> str:
    r = runner.run([SYSCTL, "-n", "machdep.cpu.brand_string"], timeout=5)
    return r.stdout.strip() if r.ok and r.stdout.strip() else ""


def gpus():
    r = runner.run([SYSTEM_PROFILER, "SPDisplaysDataType", "-json"], timeout=25)
    if not r.ok:
        return {"available": False, "reason": "system_profiler did not return GPU details (" + (r.error or f"exit {r.returncode}") + ").", "gpus": [], "read_at": _now()}
    try:
        items = json.loads(r.stdout).get("SPDisplaysDataType") or []
    except ValueError:
        items = []
    out = []
    for d in items:
        name = d.get("sppci_model") or d.get("_name")
        if not name:
            continue
        vendor = str(d.get("spdisplays_vendor") or d.get("sppci_vendor") or "")
        vendor = "Apple" if "apple" in vendor.lower() or "apple" in name.lower() else vendor.replace("sppci_vendor_", "").replace("spdisplays_vendor_", "").title() or "Other/Unknown"
        cores = d.get("sppci_cores")
        metal = d.get("spdisplays_mtlgpufamilysupport") or d.get("spdisplays_metal") or ""
        out.append({"name": name + (f" ({cores}-core GPU)" if cores else ""), "vendor": vendor,
                    "driver_version": str(metal).replace("spdisplays_", "").replace("_", " ") or "Managed by macOS", "driver_date": ""})
    if not out:
        return {"available": False, "reason": "No GPU entries were reported.", "gpus": [], "read_at": _now()}
    return {"available": True, "gpus": out, "source": "system_profiler SPDisplaysDataType", "read_at": _now(),
            "note": "Graphics drivers are part of macOS and update with macOS."}


# ------------------------------------------------------------------ power (Low Power Mode)
def parse_lowpower(text: str):
    m = re.search(r"^\s*lowpowermode\s+(\d)", text or "", re.M)
    return None if not m else m.group(1) == "1"


def power_state():
    """-> {"supported": bool, "low_power": bool|None}. Unsupported Macs do not list lowpowermode."""
    r = runner.run([PMSET, "-g"], timeout=8)
    if not r.ok:
        return {"supported": False, "low_power": None, "error": r.error or f"exit {r.returncode}"}
    lp = parse_lowpower(r.stdout)
    return {"supported": lp is not None, "low_power": lp}


# ------------------------------------------------------------------ network (read-only parts)
def parse_services(text: str):
    """`networksetup -listallnetworkservices` -> [(name, enabled)]; disabled services are prefixed with '*'."""
    out = []
    for line in (text or "").splitlines()[1:]:  # first line is an explanatory sentence
        line = line.rstrip()
        if not line:
            continue
        enabled = not line.startswith("*")
        name = line[1:].strip() if not enabled else line.strip()
        if SERVICE_RE.match(name):
            out.append((name, enabled))
    return out


def list_services():
    r = runner.run([NETWORKSETUP, "-listallnetworkservices"], timeout=8)
    return parse_services(r.stdout) if r.ok else []


def parse_dns(text: str):
    t = (text or "").strip()
    if not t or t.lower().startswith("there aren't any dns servers"):
        return []
    return [l.strip() for l in t.splitlines() if re.fullmatch(r"[0-9a-fA-F:.]+", l.strip())]


def parse_service_order(text: str):
    """`networksetup -listnetworkserviceorder` -> {device: service name}, e.g. {"en0": "Wi-Fi"} (handles renamed services)."""
    out, name = {}, None
    for line in (text or "").splitlines():
        m = re.match(r"^\((?:\d+|\*)\)\s+(.+)$", line.strip())
        if m:
            name = m.group(1).strip()
            continue
        d = re.search(r"Device:\s*([A-Za-z0-9_.\-]+)\)", line)
        if d and name:
            out[d.group(1)] = name
            name = None
    return out


def device_services():
    r = runner.run([NETWORKSETUP, "-listnetworkserviceorder"], timeout=8)
    return parse_service_order(r.stdout) if r.ok else {}


def hardware_ports():
    """`networksetup -listallhardwareports` -> {device: port name}, e.g. {"en0": "Wi-Fi"}."""
    r = runner.run([NETWORKSETUP, "-listallhardwareports"], timeout=8)
    out, port = {}, None
    for line in (r.stdout if r.ok else "").splitlines():
        if line.startswith("Hardware Port:"):
            port = line.split(":", 1)[1].strip()
        elif line.startswith("Device:") and port:
            out[line.split(":", 1)[1].strip()] = port
            port = None
    return out


def get_dns(service: str):
    if not SERVICE_RE.match(service or ""):
        return None
    r = runner.run([NETWORKSETUP, "-getdnsservers", service], timeout=8)
    return parse_dns(r.stdout) if r.ok else None


def wifi_info():
    """Wi-Fi details from system_profiler (the old `airport` tool is gone in recent macOS)."""
    r = runner.run([SYSTEM_PROFILER, "SPAirPortDataType", "-json"], timeout=25)
    if not r.ok:
        return {"available": False, "reason": "system_profiler could not read Wi-Fi state."}
    try:
        cards = json.loads(r.stdout).get("SPAirPortDataType") or []
        ifaces = (cards[0].get("spairport_airport_interfaces") if cards else None) or []
    except (ValueError, AttributeError, IndexError):
        ifaces = []
    for i in ifaces:
        cur = i.get("spairport_current_network_information")
        if not isinstance(cur, dict):
            continue
        ssid = cur.get("_name", "")
        info = {"state": "connected", "ssid": ssid if ssid and ssid != "<redacted>" else "hidden by macOS (needs Location permission)",
                "signal": cur.get("spairport_signal_noise"), "radio": cur.get("spairport_network_phymode"),
                "channel": cur.get("spairport_network_channel"), "tx_mbps": cur.get("spairport_network_rate")}
        return {"available": True, "source": "system_profiler SPAirPortDataType", **{k: v for k, v in info.items() if v is not None}}
    return {"available": False, "reason": "No connected Wi-Fi network was reported (wired connection or Wi-Fi off)."}


# ------------------------------------------------------------------ administrator steps (password prompt)
def applescript_for(args) -> str:
    """AppleScript that runs ONE fixed command with the standard administrator prompt.

    `args` is built only by the callers below from validated values; every token is shell-quoted and the whole
    command is escaped for an AppleScript string literal.
    """
    cmd = " ".join(shlex.quote(a) for a in args)
    esc = cmd.replace("\\", "\\\\").replace('"', '\\"')
    return f'do shell script "{esc}" with administrator privileges'


def _admin_args(key: str, service=None, servers=None, enabled=None):
    if key not in ELEVATABLE:
        raise ValueError("This action cannot be run with administrator rights.")
    if key in ("dns_set", "dns_reset"):
        if not SERVICE_RE.match(service or "") or service not in [n for n, _ in list_services()]:
            raise ValueError("Unknown network service.")
        if key == "dns_set":
            ips = [v.valid_dns_ipv4(s) for s in (servers or [])][:2]
            if not ips:
                raise ValueError("Provide one or two DNS servers.")
            return [NETWORKSETUP, "-setdnsservers", service, *ips]
        return [NETWORKSETUP, "-setdnsservers", service, "Empty"]
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false.")
    return [PMSET, "-a", "lowpowermode", "1" if enabled else "0"]


def run_template(key: str, elevate=False, is_admin=False, **args):
    """Run one fixed command. Already root -> directly; else, if the user asked for it, behind the macOS password prompt.

    Returns runner.RunResult; returncode 1223 means the prompt was declined.
    """
    argv = _admin_args(key, **args)
    if is_admin:
        return runner.run(argv, timeout=15)
    if not elevate:
        return runner.RunResult(1, error="needs_admin")
    r = runner.run([OSASCRIPT, "-e", applescript_for(argv)], timeout=120)
    if not r.ok and ("(-128)" in (r.stderr or "") or "User canceled" in (r.stderr or "")):
        return runner.RunResult(UAC_CANCELLED, stderr=r.stderr)
    return r


# ------------------------------------------------------------------ polite quit of one app
BUNDLE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,150}$")


def bundle_id_for_exe(exe: str):
    """Bundle identifier of the .app that owns this executable, or None for command-line tools."""
    import plistlib
    from pathlib import Path
    parts = Path(exe or "").parts
    for i, part in enumerate(parts):
        if part.lower().endswith(".app"):
            plist = Path(*parts[: i + 1]) / "Contents" / "Info.plist"
            try:
                with open(plist, "rb") as fh:
                    bid = plistlib.load(fh).get("CFBundleIdentifier")
            except (OSError, ValueError):
                return None
            return bid if isinstance(bid, str) and BUNDLE_ID_RE.match(bid) else None
    return None


def quit_app(bundle_id: str):
    """Ask the app to quit the normal way (it may show its own save prompt). Never force-kills."""
    if not BUNDLE_ID_RE.match(bundle_id or ""):
        raise ValueError("Invalid app identifier.")
    return runner.run([OSASCRIPT, "-e", f'tell application id "{bundle_id}" to quit'], timeout=15)
