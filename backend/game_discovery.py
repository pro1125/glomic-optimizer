"""Game library: discovery (Steam, Epic), manual add, running status. No injection, no DRM bypass."""
import hashlib
import json
import os
import re
import threading
import webbrowser
from pathlib import Path

import psutil

from . import permissions, process_monitor, validation as v
from .config import JsonStore
from .results import result

PROFILE_DEFAULT = {"priority": "normal", "power_plan": False}


def game_id(path: str) -> str:
    return hashlib.sha1(os.path.normcase(os.path.realpath(path)).encode()).hexdigest()[:12]


def validate_exe_path(p) -> str:
    if not isinstance(p, str) or not p or len(p) > 520 or v.CTRL_RE.search(p):
        raise ValueError("Invalid path.")
    path = Path(p)
    if permissions.is_mac():
        if not path.is_absolute() or path.suffix.lower() != ".app" or not path.is_dir():
            raise ValueError("Choose an existing .app with a full path.")
        if v.inside(str(path), "/System") or v.inside(str(path), "/usr") or v.inside(str(path), "/Library/Apple"):
            raise ValueError("Apps inside macOS system folders cannot be added as games.")
        return os.path.realpath(str(path))
    if not path.is_absolute() or path.suffix.lower() != ".exe" or not path.is_file():
        raise ValueError("Choose an existing .exe file with a full path.")
    sr = os.environ.get("SystemRoot")
    if sr and v.inside(str(path), sr):
        raise ValueError("Programs inside the Windows folder cannot be added as games.")
    return os.path.realpath(str(path))


def _steam_root():
    if permissions.is_mac():
        c = Path.home() / "Library" / "Application Support" / "Steam"
        return str(c) if c.is_dir() else None
    if permissions.is_windows():
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                return winreg.QueryValueEx(k, "SteamPath")[0]
        except (OSError, ImportError):
            pass
        for c in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"):
            if os.path.isdir(c):
                return c
    return None


def steam_library_dirs(root=None):
    """All Steam library folders (one per disk that holds games). Read-only."""
    root = root or _steam_root()
    if not root:
        return []
    libs = {os.path.realpath(root)}
    try:
        vdf = Path(root, "steamapps", "libraryfolders.vdf").read_text("utf-8", "replace")
        libs |= {os.path.realpath(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', vdf)}
    except OSError:
        pass
    return sorted(l for l in libs if os.path.isdir(os.path.join(l, "steamapps")))


def discover_steam(root=None, limit=500):
    root = root or _steam_root()
    if not root:
        return []
    libs = {os.path.realpath(root)}
    try:
        vdf = Path(root, "steamapps", "libraryfolders.vdf").read_text("utf-8", "replace")
        libs |= {os.path.realpath(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', vdf)}
    except OSError:
        pass
    games = []
    for lib in libs:
        apps = Path(lib, "steamapps")
        if not apps.is_dir():
            continue
        for acf in apps.glob("appmanifest_*.acf"):
            try:
                t = acf.read_text("utf-8", "replace")
            except OSError:
                continue
            name = re.search(r'"name"\s+"([^"]+)"', t)
            inst = re.search(r'"installdir"\s+"([^"]+)"', t)
            appid = re.search(r"appmanifest_(\d+)\.acf", acf.name)
            if not (name and inst and appid) or "steamworks" in name.group(1).lower():
                continue
            d = apps / "common" / inst.group(1)
            if d.is_dir() and v.inside(str(d), str(apps / "common")):
                games.append({"id": game_id(str(d)), "name": name.group(1)[:80], "exe": "", "install_dir": str(d),
                              "source": "steam", "appid": appid.group(1)})
            if len(games) >= limit:
                return games
    return games


def _epic_manifests_default():
    if permissions.is_mac():
        return str(Path.home() / "Library" / "Application Support" / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests")
    return r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests"


def discover_epic(manifests=None):
    d = Path(manifests or _epic_manifests_default())
    games = []
    if not d.is_dir():
        return games
    for f in d.glob("*.item"):
        try:
            j = json.loads(f.read_text("utf-8"))
            loc, exe = j.get("InstallLocation", ""), j.get("LaunchExecutable", "")
            full = os.path.join(loc, exe)
            if j.get("DisplayName") and exe and os.path.isfile(full):
                games.append({"id": game_id(full), "name": str(j["DisplayName"])[:80], "exe": os.path.realpath(full),
                              "install_dir": os.path.realpath(loc), "source": "epic", "appid": ""})
        except (OSError, ValueError):
            continue
    return games


class GameLibrary:
    def __init__(self, path):
        self._store = JsonStore(path, {"version": 1, "games": []})
        self._lock = threading.RLock()

    def _load(self):
        d = self._store.load()
        if not isinstance(d.get("games"), list):
            d = {"version": 1, "games": []}
        return d

    def games(self):
        return self._load()["games"]

    def get(self, gid):
        return next((g for g in self.games() if g["id"] == gid), None)

    def _merge(self, found):
        with self._lock:
            d = self._load()
            known = {g["id"]: g for g in d["games"]}
            for g in found:
                if g["id"] not in known:
                    d["games"].append({**g, "profile": dict(PROFILE_DEFAULT)})
            self._store.save(d)
            return len(found)

    def discover(self, steam_root=None, epic_manifests=None):
        found = discover_steam(steam_root) + (discover_epic(epic_manifests) if permissions.is_windows() or permissions.is_mac() or epic_manifests else [])
        return self._merge(found)

    def add_manual(self, exe_path):
        exe = validate_exe_path(exe_path)
        g = {"id": game_id(exe), "name": Path(exe).stem[:80], "exe": exe, "install_dir": os.path.dirname(exe),
             "source": "manual", "appid": ""}
        self._merge([g])
        return self.get(g["id"])

    def remove(self, gid):
        with self._lock:
            d = self._load()
            n = len(d["games"])
            d["games"] = [g for g in d["games"] if g["id"] != gid]
            self._store.save(d)
            return len(d["games"]) < n

    def set_profile(self, gid, profile):
        if not isinstance(profile, dict) or profile.get("priority") not in ("normal", "above_normal") \
                or not isinstance(profile.get("power_plan"), bool):
            raise ValueError("Profile needs priority (normal/above_normal) and power_plan (true/false).")
        with self._lock:
            d = self._load()
            for g in d["games"]:
                if g["id"] == gid:
                    g["profile"] = {"priority": profile["priority"], "power_plan": profile["power_plan"]}
                    self._store.save(d)
                    return g
        raise ValueError("Unknown game.")

    def exe_is_known(self, exe_path: str) -> bool:
        if not exe_path:
            return False
        p = os.path.normcase(os.path.realpath(exe_path))
        for g in self.games():
            if g.get("exe") and os.path.normcase(os.path.realpath(g["exe"])) == p:
                return True
            if g.get("exe", "").lower().endswith(".app") and v.inside(p, os.path.realpath(g["exe"])):
                return True
            if g["source"] != "manual" and g.get("install_dir") and v.inside(p, g["install_dir"]):
                return True
        return False

    def with_status(self):
        procs = process_monitor.list_processes("memory", limit=100000)
        out = []
        for g in self.games():
            run = []
            for p in procs:
                if not p["exe"]:
                    continue
                pe = os.path.normcase(os.path.realpath(p["exe"]))
                if (g.get("exe") and g["exe"].lower().endswith(".app") and v.inside(pe, os.path.realpath(g["exe"]))) or \
                        (g.get("exe") and pe == os.path.normcase(os.path.realpath(g["exe"]))) or \
                        (not g.get("exe") and g.get("install_dir") and v.inside(pe, g["install_dir"])):
                    run.append(p)
            main = max(run, key=lambda r: r["memory_bytes"]) if run else None
            out.append({**g, "running": bool(run),
                        "pid": main["pid"] if main else None, "create_time": main["create_time"] if main else None,
                        "memory_bytes": sum(r["memory_bytes"] for r in run) if run else None,
                        "cpu_percent": (sum(r["cpu_percent"] or 0 for r in run) if run and all(r["cpu_percent"] is not None for r in run) else None),
                        "process_count": len(run)})
        return out

    def launch(self, gid):
        g = self.get(gid)
        if not g:
            return result("failed", "Unknown game.")
        if g["source"] == "steam" and re.fullmatch(r"\d{1,10}", g.get("appid", "")):
            webbrowser.open(f"steam://rungameid/{g['appid']}")
            return result("success", "Asked Steam to start the game (launcher and DRM are untouched).")
        if g.get("exe") and os.path.isfile(g["exe"]):
            if not (permissions.is_windows() or permissions.is_mac()):
                return result("unsupported", "Launching requires Windows or macOS.")
            import subprocess
            try:
                if permissions.is_mac():
                    subprocess.Popen(["/usr/bin/open", g["exe"]], close_fds=True)  # works for .app bundles and plain executables
                else:
                    subprocess.Popen([g["exe"]], cwd=os.path.dirname(g["exe"]), close_fds=True)
            except OSError as e:
                return result("failed", f"The system could not start the program: {e.strerror or e}")
            return result("success", "Started the program. Check that it opened; this app does not monitor its startup.")
        return result("unsupported", "No launchable executable is known for this game. Start it from its launcher.")
