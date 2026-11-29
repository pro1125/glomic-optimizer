"""Power plan helpers built on the documented powercfg tool."""
import re

from . import permissions, runner

GUID_RE = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
GUIDS = {
    "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "high_performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
    "power_saver": "a1841308-3541-4fab-bc81-f71556f20b4a",
    "ultimate": "e9a42b02-d5df-448d-aa00-03f14749eb61",
}
LABELS = {"balanced": "Balanced", "high_performance": "High performance",
          "power_saver": "Power saver", "ultimate": "Ultimate Performance"}


def valid_guid(s) -> bool:
    return isinstance(s, str) and bool(GUID_RE.fullmatch(s))


def _parse_line(line: str):
    m = GUID_RE.search(line)
    if not m:
        return None
    name = re.search(r"\((.*?)\)", line[m.end():])
    return {"guid": m.group(0).lower(), "name": name.group(1) if name else ""}


def active_scheme():
    if not permissions.is_windows():
        return None
    r = runner.run(["powercfg.exe", "/getactivescheme"], timeout=10)
    return _parse_line(r.stdout) if r.ok else None


def list_schemes():
    if not permissions.is_windows():
        return []
    r = runner.run(["powercfg.exe", "/list"], timeout=10)
    if not r.ok:
        return []
    return [s for s in (_parse_line(l) for l in r.stdout.splitlines()) if s]


def key_for_guid(guid: str):
    return next((k for k, g in GUIDS.items() if g == (guid or "").lower()), None)
