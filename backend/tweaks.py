"""Fixed allowlist of per-user Windows tweaks. Every one is previewed, verified by reading it back, and undoable.

Nothing here accepts a registry path from the UI: the UI can only name a tweak id (and, for the GPU
preference, a game from the user's own library).
"""
import os

from . import macprefs, permissions, regstore
from . import validation as v
from .optimizer import Action
from .results import ActionError, result

HIVE = "HKCU"


def _be():
    """Preference back end: the per-user registry on Windows, the `defaults` system on macOS."""
    return macprefs if permissions.is_mac() else regstore


def _tweaks():
    return TWEAKS_MAC if permissions.is_mac() else TWEAKS


def _line(p, n, cur, val):
    where = f"defaults {p} {n}" if permissions.is_mac() else f"{HIVE}\\{p}\\{os.path.basename(n) if p == GPU_PREF_PATH else n}"
    return f"{where}: {fmt_value(cur)} \u2192 {val}"


GPU_PREF_PATH = r"Software\Microsoft\DirectX\UserGpuPreferences"

TWEAKS = {
    "game_mode": {
        "title": "Turn on Windows Game Mode",
        "what": "Sets the per-user Game Mode switch to on.",
        "why": "Game Mode asks Windows to favour the running game and hold back some background work such as driver and update activity.",
        "risks": "Effect varies by PC and game; a few older titles behave better with it off.",
        "effect": "Scheduling hint (not a guaranteed FPS gain)", "recommended": True,
        "values": [(r"Software\Microsoft\GameBar", "AutoGameModeEnabled", "dword", 1)],
    },
    "game_dvr_off": {
        "title": "Turn off background game recording (Game DVR)",
        "what": "Disables Xbox Game Bar background capture for your account.",
        "why": "Background capture uses some GPU, CPU and disk bandwidth while you play.",
        "risks": "Win+Alt+G clips and 'record last 30 seconds' stop working until you undo this.",
        "effect": "Less background capture overhead", "recommended": True,
        "values": [(r"System\GameConfigStore", "GameDVR_Enabled", "dword", 0),
                   (r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", "dword", 0)],
    },
    "transparency_off": {
        "title": "Turn off Windows transparency effects",
        "what": "Disables the translucent taskbar/Start/window effects.",
        "why": "Transparency makes the desktop compositor do extra GPU work, which matters most on weak or shared graphics.",
        "risks": "Windows looks flatter. The saving is small on a modern GPU.",
        "effect": "Slightly lower desktop GPU load", "recommended": False,
        "values": [(r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "EnableTransparency", "dword", 0)],
    },
}
TWEAKS_MAC = {
    "window_animations_off": {
        "title": "Turn off window animations",
        "what": "Sets the per-user 'automatic window animations' preference to off.",
        "why": "Window open/close animations use a little GPU time and add a short delay to every action.",
        "risks": "Windows open and close without the zoom effect. Each app picks the change up the next time it is opened.",
        "effect": "Slightly snappier window handling", "recommended": False,
        "values": [("NSGlobalDomain", "NSAutomaticWindowAnimationsEnabled", "bool", 0)],
    },
    "launch_animation_off": {
        "title": "Turn off the Dock launch bounce",
        "what": "Sets the Dock's app-launch animation preference to off.",
        "why": "Removes the bouncing icon animation while an app starts.",
        "risks": "Cosmetic only. It takes effect after the Dock restarts (log out and back in).",
        "effect": "Cosmetic", "recommended": False,
        "values": [("com.apple.dock", "launchanim", "bool", 0)],
    },
    "reduce_transparency": {
        "title": "Reduce transparency (Accessibility)",
        "what": "Turns on the 'Reduce transparency' accessibility preference for your account.",
        "why": "Translucent menus and sidebars make the window server do extra GPU work, which matters most on lower-end Macs.",
        "risks": "macOS looks flatter. Recent macOS versions may refuse this write; Glomic checks and tells you if it did not stick.",
        "effect": "Slightly lower desktop GPU load", "recommended": False,
        "values": [("com.apple.universalaccess", "reduceTransparency", "bool", 1)],
    },
}
GPU_PREF = {
    "title": "Use the high-performance GPU for one game",
    "what": "Sets the same per-app option as Windows Settings > Display > Graphics > High performance.",
    "why": "On PCs with both integrated and dedicated graphics, this stops a game from landing on the weaker GPU.",
    "risks": "Does nothing on single-GPU desktops. Laptops use more battery while the game runs.",
    "effect": "Chooses which GPU renders this game", "recommended": False,
}


def fmt_value(cur):
    if cur is None:
        return "not set"
    return str(cur["value"])


class WindowsTweakAction(Action):
    key = "windows_tweak"
    meta = {"title": "Windows setting tweak", "what": "Changes one fixed per-user Windows setting.",
            "why": "See the specific setting.", "risks": "Each setting can be undone from Settings > Tracked changes.",
            "effect": "Varies", "restart": False, "undo": True, "admin": "no"}

    def __init__(self, games=None):
        self._games = games

    # ---- metadata for the review dialog -------------------------------------------------
    def info(self, params=None):
        base = dict(self.meta)
        t = (params or {}).get("tweak")
        d = GPU_PREF if t == "gpu_high_perf" and not permissions.is_mac() else _tweaks().get(t)
        if d:
            base.update({k: d[k] for k in ("title", "what", "why", "risks", "effect")})
        return {"key": self.key, **base}

    # ---- planning -----------------------------------------------------------------------
    def _plan(self, params):
        if not (permissions.is_windows() or permissions.is_mac()):
            raise ActionError("unsupported", "These settings can only be changed on Windows or macOS.")
        t = params.get("tweak")
        if t == "gpu_high_perf":
            if permissions.is_mac():
                raise ActionError("unsupported", "Per-app GPU choice is managed by macOS and has no setting to change.")
            gid = params.get("game_id")
            g = self._games.get(gid) if (self._games and isinstance(gid, str)) else None
            exe = (g or {}).get("exe", "")
            if not g or not exe or not os.path.isfile(exe) or not exe.lower().endswith(".exe"):
                raise ActionError("failed", "Pick a game from your library that has a known .exe file.")
            return GPU_PREF["title"] + f": {g['name']}", [(GPU_PREF_PATH, os.path.realpath(exe), "sz", "GpuPreference=2;")]
        d = _tweaks().get(t)
        if not d:
            raise ActionError("failed", "Unknown tweak.")
        return d["title"], list(d["values"])

    @staticmethod
    def _read(path, name):
        try:
            return _be().read(path, name)
        except regstore.RegError as e:
            raise ActionError("failed", str(e))

    @staticmethod
    def _same(cur, kind, value):
        return cur is not None and cur["kind"] == kind and cur["value"] == value

    def preview(self, params):
        try:
            title, vals = self._plan(params)
            states = [(p, n, k, val, self._read(p, n)) for p, n, k, val in vals]
        except ActionError as e:
            return result(e.status, str(e))
        lines = [_line(p, n, cur, val) for p, n, k, val, cur in states]
        noop = all(self._same(cur, k, val) for p, n, k, val, cur in states)
        return result("success", "Already set; nothing to change." if noop else "Ready. No administrator rights needed.",
                      noop=noop, target=title, lines=lines, needs_admin=False,
                      before=[{"path": p, "name": n, "state": cur} for p, n, k, val, cur in states],
                      planned=[{"path": p, "name": n, "kind": k, "value": val} for p, n, k, val, cur in states])

    # ---- apply / rollback ---------------------------------------------------------------
    def apply(self, params):
        title, vals = self._plan(params)
        before = [{"path": p, "name": n, "state": self._read(p, n)} for p, n, k, val in vals]
        written = []
        try:
            for (p, n, k, val), b in zip(vals, before):
                if self._same(b["state"], k, val):
                    continue
                _be().write(p, n, k, val)
                written.append((p, n, b["state"]))
        except regstore.RegError as e:
            self._undo(written)
            raise ActionError("failed", str(e))
        after = []
        for p, n, k, val in vals:
            cur = self._read(p, n)  # independent readback
            if not self._same(cur, k, val):
                self._undo(written)
                raise ActionError("failed", "Verification failed: the system did not keep the new value. The previous setting was restored.")
            after.append({"path": p, "name": n, "kind": k, "value": val})
        summary = [_line(p, n, b["state"], val) for (p, n, k, val), b in zip(vals, before)]
        return {"target": title, "before": before, "after": after, "summary": summary}

    @staticmethod
    def _undo(written):
        for p, n, old in reversed(written):
            try:
                if old is None:
                    _be().delete(p, n)
                else:
                    _be().write(p, n, old["kind"], old["value"])
            except regstore.RegError:
                pass

    def rollback(self, change):
        after, before = change["after"], change["before"]
        for a in after:
            if not self._same(self._read(a["path"], a["name"]), a["kind"], a["value"]):
                raise ActionError("unsupported", "This setting was changed by something else since; not touching it.", rollback_status="not_owned")
        try:
            for b in before:
                if b["state"] is None:
                    _be().delete(b["path"], b["name"])
                else:
                    _be().write(b["path"], b["name"], b["state"]["kind"], b["state"]["value"])
        except regstore.RegError as e:
            raise ActionError("failed", str(e))
        for b in before:
            cur = self._read(b["path"], b["name"])
            ok = cur is None if b["state"] is None else self._same(cur, b["state"]["kind"], b["state"]["value"])
            if not ok:
                raise ActionError("failed", "Could not verify the restored setting.")
        return {"after_rollback": {"restored": len(before)}}


def recommendations(games):
    """Findings for analyze(): only settings that are not already in the wanted state."""
    out = []
    if not (permissions.is_windows() or permissions.is_mac()):
        return out
    for tid, d in _tweaks().items():
        try:
            cur = [_be().read(p, n) for p, n, k, val in d["values"]]
        except regstore.RegError:
            continue
        if all(WindowsTweakAction._same(c, k, val) for c, (p, n, k, val) in zip(cur, d["values"])):
            continue
        out.append({"id": "tweak:" + tid, "title": d["title"], "severity": "suggest" if d["recommended"] else "info",
                    "detail": d["why"], "recommended": d["recommended"],
                    "action": {"key": "windows_tweak", "params": {"tweak": tid}}})
    for g in [] if permissions.is_mac() else games or []:
        exe = g.get("exe") or ""
        if not (exe and os.path.isfile(exe)):
            continue
        try:
            cur = _be().read(GPU_PREF_PATH, os.path.realpath(exe))
        except regstore.RegError:
            break
        if WindowsTweakAction._same(cur, "sz", "GpuPreference=2;"):
            continue
        out.append({"id": "gpu:" + g["id"], "title": f"High-performance GPU for {g['name']}", "severity": "info",
                    "detail": GPU_PREF["why"], "recommended": False,
                    "action": {"key": "windows_tweak", "params": {"tweak": "gpu_high_perf", "game_id": g["id"]}}})
    return out
