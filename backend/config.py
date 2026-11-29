"""Per-user configuration (settings, profile) stored as versioned JSON."""
import copy
import json
import os
import re
import sys
import threading
from pathlib import Path

from . import validation as v


def data_dir(override=None) -> Path:
    if override:
        p = Path(override)
    elif os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        p = Path(base) / "GlomicGameOptimizerV2"
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Application Support" / "GlomicOptimizer"
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        p = Path(base) / "glomic-game-optimizer-v2"
    p.mkdir(parents=True, exist_ok=True)
    return p


class JsonStore:
    """Atomic JSON file. A corrupt file is set aside, never silently trusted."""

    def __init__(self, path, default: dict):
        self.path = Path(path)
        self.default = default
        self._lock = threading.RLock()

    def load(self) -> dict:
        with self._lock:
            try:
                data = json.loads(self.path.read_text("utf-8"))
            except FileNotFoundError:
                return copy.deepcopy(self.default)
            except (ValueError, OSError):
                try:
                    self.path.replace(self.path.with_suffix(".corrupt"))
                except OSError:
                    pass
                return copy.deepcopy(self.default)
            return data if isinstance(data, dict) else copy.deepcopy(self.default)

    def save(self, data: dict) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
            os.replace(tmp, self.path)


SETTINGS_VERSION = 1
DEFAULTS = {
    "version": SETTINGS_VERSION,
    "theme": "dark",
    "accent": "violet",
    "animation": "full",
    "poll_interval_ms": 2000,
    "notifications": True,
    "log_retention_days": 90,
    "test_host": "cloudflare.com",
    "test_port": 443,
    "test_count": 10,
    "autostart": False,
    "profile": {"mode": "guest", "display_name": "", "color": "#8b5cf6"},
}
ENUMS = {
    "theme": ("dark", "light"),
    "accent": ("violet", "cyan", "green", "rose"),
    "animation": ("full", "reduced", "off"),
}
INTS = {"poll_interval_ms": (1000, 10000), "log_retention_days": (1, 3650),
        "test_port": (1, 65535), "test_count": (3, 50)}
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate_settings_patch(patch) -> dict:
    if not isinstance(patch, dict):
        raise ValueError("Settings must be an object.")
    clean = {}
    for k, val in patch.items():
        if k in ENUMS:
            if val not in ENUMS[k]:
                raise ValueError(f"{k} must be one of {ENUMS[k]}")
        elif k in INTS:
            v.as_int(val, *INTS[k], name=k)
        elif k == "notifications":
            if not isinstance(val, bool):
                raise ValueError("notifications must be true or false.")
        elif k == "test_host":
            if not v.valid_host(val):
                raise ValueError("Test host must be a valid hostname or IP address.")
        else:
            raise ValueError(f"Unknown or read-only setting: {k}")
        clean[k] = val
    return clean


def validate_profile(p) -> dict:
    if not isinstance(p, dict):
        raise ValueError("Profile must be an object.")
    mode = p.get("mode", "guest")
    if mode not in ("guest", "local"):
        raise ValueError("Profile mode must be guest or local.")
    name = v.clean_text(p.get("display_name", ""), 32, "Display name")
    color = p.get("color", "#8b5cf6")
    if not isinstance(color, str) or not COLOR_RE.match(color):
        raise ValueError("Color must look like #8b5cf6.")
    return {"mode": mode, "display_name": name, "color": color}


class Settings:
    def __init__(self, path):
        self._store = JsonStore(path, copy.deepcopy(DEFAULTS))
        self._lock = threading.RLock()

    def get(self) -> dict:
        with self._lock:
            merged = copy.deepcopy(DEFAULTS)
            loaded = self._store.load()
            for k in merged:
                if k in loaded and k != "profile":
                    merged[k] = loaded[k]
            if isinstance(loaded.get("profile"), dict):
                try:
                    merged["profile"] = validate_profile(loaded["profile"])
                except ValueError:
                    pass
            return merged

    def update(self, patch: dict) -> dict:
        with self._lock:
            clean = validate_settings_patch(patch)
            cur = self.get()
            cur.update(clean)
            self._store.save(cur)
            return cur

    def set_profile(self, profile: dict) -> dict:
        with self._lock:
            cur = self.get()
            cur["profile"] = validate_profile(profile)
            self._store.save(cur)
            return cur

    def set_autostart_flag(self, flag: bool) -> None:
        with self._lock:
            cur = self.get()
            cur["autostart"] = bool(flag)
            self._store.save(cur)
