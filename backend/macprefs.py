"""Per-user preference access through the system `defaults` tool (mirrors regstore's interface).

Domains and keys are validated; this module is not exposed to the frontend. Values: kinds "bool", "int", "sz".
Using `defaults` (not editing plist files) keeps macOS's preference daemon in sync.
"""
import plistlib
import re
from pathlib import Path

from . import runner
from .regstore import RegError  # same error type so callers handle both back ends alike

DEFAULTS = "/usr/bin/defaults"
NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,120}$")


def _check(domain, name):
    if not NAME_RE.match(domain or "") or not NAME_RE.match(name or ""):
        raise RegError("Invalid preference name.")


def read(domain: str, name: str):
    """-> {"kind", "value"} or None when the key does not exist."""
    _check(domain, name)
    t = runner.run([DEFAULTS, "read-type", domain, name], timeout=8)
    if not t.ok:
        return None
    r = runner.run([DEFAULTS, "read", domain, name], timeout=8)
    if not r.ok:
        return None
    kind = t.stdout.strip().lower()
    val = r.stdout.strip()
    if "boolean" in kind:
        return {"kind": "bool", "value": 1 if val in ("1", "true", "yes") else 0}
    if "integer" in kind:
        try:
            return {"kind": "int", "value": int(val)}
        except ValueError:
            raise RegError("The setting has an unexpected value.")
    if "string" in kind:
        return {"kind": "sz", "value": val}
    raise RegError("The setting has an unsupported type; Glomic leaves it alone.")


def write(domain: str, name: str, kind: str, value) -> None:
    _check(domain, name)
    if kind == "bool":
        args = ["-bool", "true" if int(value) else "false"]
    elif kind == "int":
        args = ["-int", str(int(value))]
    elif kind == "sz":
        args = ["-string", str(value)]
    else:
        raise RegError("Unsupported value type.")
    r = runner.run([DEFAULTS, "write", domain, name, *args], timeout=8)
    if not r.ok:
        raise RegError("macOS refused the change: " + ((r.stderr or r.error).strip()[:120] or "unknown error"))


def delete(domain: str, name: str) -> None:
    _check(domain, name)
    r = runner.run([DEFAULTS, "delete", domain, name], timeout=8)
    if not r.ok and "does not exist" not in (r.stderr or ""):
        raise RegError("macOS refused the change: " + ((r.stderr or r.error).strip()[:120] or "unknown error"))


def unity_quality_values(limit_files: int = 400, prefs_dir=None):
    """Unity PlayerPrefs on macOS live in ~/Library/Preferences/unity.<Company>.<Product>.plist (read-only scan)."""
    base = Path(prefs_dir) if prefs_dir else Path.home() / "Library" / "Preferences"
    out = []
    try:
        files = sorted(base.glob("unity.*.plist"))[:limit_files]
    except OSError:
        return out
    for f in files:
        domain = f.name[:-len(".plist")]
        rest = domain[len("unity."):]
        company, _, product = rest.partition(".")
        if not product or not NAME_RE.match(domain):
            continue
        try:
            with open(f, "rb") as fh:
                data = plistlib.load(fh)
        except (OSError, plistlib.InvalidFileException, ValueError):
            continue
        for k, val in data.items():
            if isinstance(k, str) and k.startswith("UnityGraphicsQuality_h") and isinstance(val, int) and not isinstance(val, bool):
                out.append({"path": domain, "name": k, "company": company, "product": product, "value": int(val)})
    return out
