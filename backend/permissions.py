"""Windows version detection and administrator checks."""
import os
import sys


def is_windows() -> bool:
    return os.name == "nt"


def is_mac() -> bool:
    return sys.platform == "darwin"


def platform_key() -> str:
    return "windows" if is_windows() else "mac" if is_mac() else "other"


def windows_info() -> dict:
    """OS description for the UI (name kept for compatibility; it also describes macOS)."""
    import platform
    if is_mac():
        ver = platform.mac_ver()[0] or ""
        try:
            major = int(ver.split(".")[0])
        except ValueError:
            major = 0
        supported = major >= 12
        return {"os": f"macOS {ver}".strip(), "build": None, "platform": "mac", "arch": platform.machine(),
                "supported": supported,
                "reason": "" if supported else "Glomic for Mac needs macOS 12 (Monterey) or newer; system-changing features are disabled."}
    if not is_windows():
        return {"os": platform.system() or "Unknown", "build": None, "platform": "other", "supported": False,
                "reason": "Glomic targets Windows 10/11 and macOS 12+. System-changing features are disabled on this OS."}
    v = sys.getwindowsversion()
    build = v.build
    name = "Windows 11" if build >= 22000 else "Windows 10"
    supported = v.major == 10 and build >= 17763
    return {"os": name, "build": build, "platform": "windows", "supported": supported,
            "reason": "" if supported else "This Windows build is older than Windows 10 1809; features are disabled."}


def is_admin() -> bool:
    if is_mac():
        try:
            return os.geteuid() == 0
        except AttributeError:
            return False
    if not is_windows():
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# Shown on the Settings > Permissions page. Honest about what needs elevation.
ACTION_PERMISSIONS = [
    {"feature": "Live monitoring, scans, diagnostics", "admin": "no", "note": "Read-only; never needs administrator rights."},
    {"feature": "Power plan change", "admin": "no", "note": "Normally works as a standard user. Some managed PCs block it."},
    {"feature": "Game process priority (Above Normal)", "admin": "sometimes",
     "note": "Works for games you started. A game running as administrator needs the app elevated."},
    {"feature": "Close a background app", "admin": "sometimes", "note": "Apps running as administrator cannot be closed from a standard session."},
    {"feature": "DNS server change", "admin": "yes",
     "note": "Changing adapter settings requires administrator rights. Use the \u201cGrant permission\u201d button: Windows asks once, only this one step runs elevated, and Glomic stays open."},
    {"feature": "Cleanup: user temp, crash dumps, shader cache", "admin": "no", "note": "Files in your own profile."},
    {"feature": "Cleanup: Windows\\Temp", "admin": "yes", "note": "Protected folder; without admin, files are skipped and reported."},
    {"feature": "Start with Windows (opt-in)", "admin": "no", "note": "Writes one value under HKCU\\...\\Run for the current user."},
]


MAC_ACTION_PERMISSIONS = [
    {"feature": "Live monitoring, scans, diagnostics", "admin": "no", "note": "Read-only; never needs your password."},
    {"feature": "Low Power Mode on/off", "admin": "yes",
     "note": "macOS asks for your password (the system prompt) for this one step. Only that fixed command runs elevated and Glomic stays open."},
    {"feature": "Close a background app", "admin": "sometimes", "note": "Asks the app to quit. Apps owned by another user or the system cannot be closed."},
    {"feature": "DNS server change", "admin": "yes",
     "note": "Changing network settings needs your password. Use \u201cGrant permission\u201d: macOS asks once, only that one step runs elevated."},
    {"feature": "Cleanup: caches, logs, Trash, shader cache", "admin": "no", "note": "Files in your own user account. The Trash may need Full Disk Access; protected files are skipped and reported."},
    {"feature": "Appearance tweaks (defaults)", "admin": "no", "note": "Per-user preferences. Some Accessibility settings are protected by macOS and may be refused; Glomic checks and reports."},
    {"feature": "Start at login (opt-in)", "admin": "no", "note": "Writes one LaunchAgent file in ~/Library/LaunchAgents for your user."},
]


def action_permissions() -> list:
    return MAC_ACTION_PERMISSIONS if is_mac() else ACTION_PERMISSIONS
