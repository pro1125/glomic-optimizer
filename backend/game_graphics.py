"""Finds a library game's own graphics-settings data and lowers heavy options, with a backup and verified readback.

Supported, documented formats only:
  * Unreal Engine  %LOCALAPPDATA%\\<Project>\\Saved\\Config\\<Windows*>\\GameUserSettings.ini  ([ScalabilityGroups] sg.* keys)
  * Unity          HKCU\\Software\\<Company>\\<Product>\\UnityGraphicsQuality_h*  (PlayerPrefs quality level)

Never touched: save games, profiles, accounts, anti-cheat or game binaries. Only keys that already exist are
changed, values are only ever lowered (never raised), and the game must be closed. The UI only names a game
from the user's library; every path comes from discovery here.
"""
import hashlib
import os
import re
import shutil
import sys
import time
from pathlib import Path

from . import config, macprefs, permissions, regstore
from . import validation as v
from .optimizer import Action
from .results import ActionError, result

UE_SUBDIRS = ("WindowsNoEditor", "WindowsClient", "Windows", "Mac", "MacNoEditor", "MacClient")  # Windows and macOS build folders
# Performance caps for Unreal scalability groups (0 low .. 4 cinematic). ViewDistance and Resolution are
# deliberately left alone: they change what you can see / how sharp the image is, not just how heavy it is.
UE_CAPS = {"sg.ShadowQuality": 1, "sg.GlobalIlluminationQuality": 1, "sg.ReflectionQuality": 1,
           "sg.PostProcessQuality": 1, "sg.EffectsQuality": 1, "sg.FoliageQuality": 1, "sg.ShadingQuality": 1,
           "sg.AntiAliasingQuality": 1, "sg.TextureQuality": 2}
KEY_LINE = re.compile(r"^(?P<k>sg\.[A-Za-z]+)\s*=\s*(?P<v>-?\d+)\s*$")
MAX_INI_BYTES = 512 * 1024


def _be():
    return macprefs if permissions.is_mac() else regstore


def _int_kind():
    return "int" if permissions.is_mac() else "dword"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def name_matches(game: dict, folder: str) -> bool:
    f = _norm(folder)
    if len(f) < 4:
        return False
    for cand in (game.get("name", ""), Path(game.get("exe") or "x").stem if game.get("exe") else "",
                 Path(game.get("install_dir") or "").name):
        c = _norm(cand)
        if len(c) >= 4 and (c in f or f in c):
            return True
    return False


def _ue_bases(local_appdata=None):
    if local_appdata:
        return [local_appdata]
    if permissions.is_mac():  # packaged UE games on macOS keep per-project folders in these locations
        lib = os.path.join(os.path.expanduser("~"), "Library")
        return [os.path.join(lib, "Preferences"), os.path.join(lib, "Application Support"), os.path.join(lib, "Application Support", "Epic")]
    return [os.environ.get("LOCALAPPDATA")]


def find_unreal(games, local_appdata=None, limit=400):
    out = []
    for base in _ue_bases(local_appdata):
        if not base or not os.path.isdir(base):
            continue
        try:
            names = sorted(os.listdir(base))[:limit]
        except OSError:
            continue
        for folder in names:
            for sub in UE_SUBDIRS:
                ini = os.path.join(base, folder, "Saved", "Config", sub, "GameUserSettings.ini")
                if not os.path.isfile(ini) or os.path.islink(ini) or os.path.getsize(ini) > MAX_INI_BYTES:
                    continue
                for g in games:
                    if name_matches(g, folder):
                        out.append({"game_id": g["id"], "game_name": g["name"], "kind": "unreal", "path": ini, "label": f"{folder} ({sub})"})
                break
    return out


def find_unity(games):
    try:
        vals = (macprefs if permissions.is_mac() else regstore).unity_quality_values()
    except regstore.RegError:
        return []
    out = []
    for q in vals:
        for g in games:
            if name_matches(g, q["product"]) or name_matches(g, q["company"] + q["product"]):
                out.append({"game_id": g["id"], "game_name": g["name"], "kind": "unity", "path": q["path"],
                            "name": q["name"], "value": q["value"], "label": f"{q['company']} / {q['product']}"})
    return out


def discover(games, local_appdata=None):
    if not (permissions.is_windows() or permissions.is_mac()) and local_appdata is None:
        return []
    return find_unreal(games, local_appdata) + find_unity(games)


# ------------------------------------------------------------------ Unreal ini editing
def _read_ini(path):
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        raise ActionError("unsupported", "This settings file uses an encoding Glomic does not edit.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ActionError("unsupported", "This settings file uses an encoding Glomic does not edit.")
    return raw, text


def plan_unreal(text):
    """Return [(key, old, new)] for existing [ScalabilityGroups] keys above their cap."""
    changes, section = [], ""
    for line in text.splitlines():
        s = line.strip().lstrip("\ufeff")
        if s.startswith("[") and s.endswith("]"):
            section = s
            continue
        if section != "[ScalabilityGroups]":
            continue
        m = KEY_LINE.match(s)
        if m and m["k"] in UE_CAPS and int(m["v"]) > UE_CAPS[m["k"]]:
            changes.append((m["k"], int(m["v"]), UE_CAPS[m["k"]]))
    return changes


def set_ini_values(text, updates):
    """Rewrite only the named keys inside [ScalabilityGroups]; everything else is byte-for-byte preserved."""
    out, section = [], ""
    for line in text.splitlines(keepends=True):
        s = line.strip().lstrip("\ufeff")
        if s.startswith("[") and s.endswith("]"):
            section = s
        elif section == "[ScalabilityGroups]":
            m = KEY_LINE.match(s)
            if m and m["k"] in updates:
                eol = line[len(line.rstrip("\r\n")):]
                line = f"{m['k']}={updates[m['k']]}{eol}"
        out.append(line)
    return "".join(out)


def ini_values(text):
    vals, section = {}, ""
    for line in text.splitlines():
        s = line.strip().lstrip("\ufeff")
        if s.startswith("[") and s.endswith("]"):
            section = s
        elif section == "[ScalabilityGroups]":
            m = KEY_LINE.match(s)
            if m:
                vals[m["k"]] = int(m["v"])
    return vals


def _write_atomic(path, text, had_bom):
    tmp = path + ".glomic.tmp"
    data = text.encode("utf-8")
    if had_bom:
        data = b"\xef\xbb\xbf" + data
    Path(tmp).write_bytes(data)
    os.replace(tmp, path)


class GameGraphicsAction(Action):
    key = "game_graphics"
    meta = {"title": "Optimize a game's graphics settings file",
            "what": "Finds the game's own graphics settings (Unreal GameUserSettings.ini or Unity quality level) and lowers heavy options such as shadows, effects and post-processing. A backup copy is saved first.",
            "why": "Shadows, reflections and post-processing are usually the costliest options per visible benefit, so lowering them can raise frame rate on weaker hardware.",
            "risks": "The game will look a bit less detailed. The game must be closed. Unsupported games are skipped. Games may reset the file when updated.",
            "effect": "Lower graphics quality for higher/steadier FPS (varies by game)", "restart": False, "undo": True, "admin": "no"}

    def __init__(self, games, data_dir=None, local_appdata=None):
        self._games, self._data_dir, self._lad = games, data_dir, local_appdata

    def _game(self, params):
        gid = params.get("game_id")
        if not isinstance(gid, str) or not 1 <= len(gid) <= 16:
            raise ActionError("failed", "Choose a game from your library.")
        g = self._games.get(gid)
        if not g:
            raise ActionError("failed", "That game is not in your library.")
        status = {x["id"]: x for x in self._games.with_status()}.get(gid, {})
        if status.get("running"):
            raise ActionError("failed", f"Close {g['name']} first. Games overwrite their settings file when they exit.")
        return g

    def _find(self, g):
        found = [c for c in discover([g], self._lad) if c["game_id"] == g["id"]]
        if not found:
            raise ActionError("unsupported", f"No supported graphics settings found for {g['name']}. Launch the game once, change a graphics option, close it, then try again. (Supported: Unreal Engine and Unity games.)")
        return found

    def _targets(self, g):
        """-> [(cfg, changes[(key, old, new)])] with only entries that would change something."""
        res = []
        for cfg in self._find(g):
            if cfg["kind"] == "unreal":
                try:
                    _, text = _read_ini(cfg["path"])
                except OSError:
                    continue
                ch = plan_unreal(text)
            else:
                ch = [(cfg["name"], cfg["value"], cfg["value"] - 1)] if cfg["value"] >= 1 else []
            res.append((cfg, ch))
        return res

    def preview(self, params):
        try:
            g = self._game(params)
            targets = self._targets(g)
        except ActionError as e:
            return result(e.status, str(e))
        lines = [f"{os.path.basename(os.path.dirname(c['path'])) if c['kind'] == 'unreal' else c['label']}: {k} {o} \u2192 {n}"
                 for c, ch in targets for k, o, n in ch]
        noop = not lines
        return result("success", "Already at or below the performance caps; nothing to change." if noop else "Ready. A backup copy is saved first.",
                      noop=noop, target=f"{g['name']}: {len(lines)} graphics setting(s)", lines=lines, needs_admin=False,
                      before={"files": [c["path"] for c, ch in targets if ch]}, planned={"changes": len(lines)})

    def apply(self, params):
        g = self._game(params)
        done, backups, applied = [], [], []
        for cfg, ch in self._targets(g):
            if not ch:
                continue
            if cfg["kind"] == "unreal":
                raw, text = _read_ini(cfg["path"])
                bdir = Path(config.data_dir(self._data_dir)) / "graphics_backups" / f"{int(time.time())}-{g['id']}"
                bdir.mkdir(parents=True, exist_ok=True)
                bpath = bdir / "GameUserSettings.ini"
                shutil.copy2(cfg["path"], bpath)
                backups.append(str(bpath))
                new_text = set_ini_values(text, {k: n for k, o, n in ch})
                _write_atomic(cfg["path"], new_text, raw.startswith(b"\xef\xbb\xbf"))
                now = ini_values(_read_ini(cfg["path"])[1])
                if any(now.get(k) != n for k, o, n in ch):
                    shutil.copy2(bpath, cfg["path"])
                    raise ActionError("failed", "Verification failed: the settings file did not keep the new values. The original was restored from the backup.")
                applied.append({"kind": "unreal", "path": cfg["path"], "changes": [{"key": k, "old": o, "new": n} for k, o, n in ch]})
            else:
                k, o, n = ch[0]
                try:
                    _be().write(cfg["path"], k, _int_kind(), n)
                    cur = _be().read(cfg["path"], k)
                except regstore.RegError as e:
                    raise ActionError("failed", str(e))
                if not cur or cur["value"] != n:
                    try:
                        _be().write(cfg["path"], k, _int_kind(), o)
                    except regstore.RegError:
                        pass
                    raise ActionError("failed", "Verification failed: the system did not keep the new value. The previous value was restored.")
                applied.append({"kind": "unity", "path": cfg["path"], "changes": [{"key": k, "old": o, "new": n}]})
            done.append(cfg)
        if not applied:
            raise ActionError("failed", "Nothing needed changing.")
        summary = [f"{a['path'] if a['kind'] == 'unity' else os.path.basename(os.path.dirname(a['path']))}: {c['key']} {c['old']} \u2192 {c['new']}"
                   for a in applied for c in a["changes"]]
        return {"target": f"{g['name']} graphics settings", "before": {"game": g["name"], "backups": backups, "items": applied},
                "after": {"game_id": g["id"], "items": applied}, "summary": summary}

    def rollback(self, change):
        items = change["after"]["items"]
        restored = skipped = 0
        for it in items:
            if it["kind"] == "unreal":
                try:
                    raw, text = _read_ini(it["path"])
                except (OSError, ActionError):
                    skipped += len(it["changes"])
                    continue
                cur = ini_values(text)
                back = {c["key"]: c["old"] for c in it["changes"] if cur.get(c["key"]) == c["new"]}
                skipped += len(it["changes"]) - len(back)
                if back:
                    _write_atomic(it["path"], set_ini_values(text, back), raw.startswith(b"\xef\xbb\xbf"))
                    now = ini_values(_read_ini(it["path"])[1])
                    if any(now.get(k) != o for k, o in back.items()):
                        raise ActionError("failed", "Could not verify the restored graphics settings.")
                    restored += len(back)
            else:
                c = it["changes"][0]
                try:
                    cur = _be().read(it["path"], c["key"])
                    if not cur or cur["value"] != c["new"]:
                        skipped += 1
                        continue
                    _be().write(it["path"], c["key"], _int_kind(), c["old"])
                    if _be().read(it["path"], c["key"])["value"] != c["old"]:
                        raise ActionError("failed", "Could not verify the restored graphics setting.")
                    restored += 1
                except regstore.RegError as e:
                    raise ActionError("failed", str(e))
        if not restored:
            raise ActionError("unsupported", "The game changed these settings since; not touching them.", rollback_status="not_owned")
        return {"after_rollback": {"restored": restored, "left_alone": skipped}}
