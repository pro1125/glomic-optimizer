"""Editable, versioned plans. Switching a plan never applies anything by itself."""
import copy
import threading

from . import power
from . import validation as v
from .config import JsonStore

PLAN_NAMES = ("balanced", "gaming", "custom")
ALLOWED_KEYS = ("power_plan", "game_priority", "dns_servers", "game_graphics")
DESCRIPTIONS = {
    "balanced": "Inspection only. Nothing changes unless you add actions and approve them.",
    "gaming": "User-approved, reversible actions: a power plan, optional priority for one chosen game, and optional graphics-settings tuning for games Glomic can find.",
    "custom": "You choose individual supported actions.",
}
DEFAULT = {"version": 1, "active": "balanced", "plans": {
    "balanced": {"actions": []},
    "gaming": {"actions": [{"key": "power_plan", "params": {"target": "high_performance"}}]},
    "custom": {"actions": []}}}


def validate_actions(actions):
    if not isinstance(actions, list) or len(actions) > 10:
        raise ValueError("A plan can hold at most 10 actions.")
    clean = []
    for a in actions:
        if not isinstance(a, dict) or a.get("key") not in ALLOWED_KEYS or not isinstance(a.get("params", {}), dict):
            raise ValueError("Unsupported action in plan.")
        p = a.get("params", {})
        if a["key"] == "power_plan":
            if p.get("target") not in power.GUIDS:
                raise ValueError("Unknown power plan target.")
            clean.append({"key": "power_plan", "params": {"target": p["target"]}})
        elif a["key"] == "game_priority":
            if p.get("level", "above_normal") not in ("normal", "above_normal") or not isinstance(p.get("game_id"), str) \
                    or not (1 <= len(p["game_id"]) <= 16):
                raise ValueError("Game priority needs a game and a level of normal or above_normal.")
            clean.append({"key": "game_priority", "params": {"game_id": p["game_id"], "level": p.get("level", "above_normal")}})
        elif a["key"] == "game_graphics":
            if not isinstance(p.get("game_id"), str) or not (1 <= len(p["game_id"]) <= 16):
                raise ValueError("Game graphics needs a game from your library.")
            clean.append({"key": "game_graphics", "params": {"game_id": p["game_id"]}})
        else:
            if not isinstance(p.get("adapter_index"), int) or p.get("preset") not in ("cloudflare", "google", "quad9"):
                raise ValueError("DNS action needs an adapter and a preset.")
            v.as_int(p["adapter_index"], 1, 1_000_000, "adapter index")
            clean.append({"key": "dns_servers", "params": {"adapter_index": p["adapter_index"], "preset": p["preset"]}})
    return clean


class PlanStore:
    def __init__(self, path, games):
        self._store = JsonStore(path, copy.deepcopy(DEFAULT))
        self._games = games
        self._lock = threading.RLock()

    def _load(self):
        d = self._store.load()
        base = copy.deepcopy(DEFAULT)
        if isinstance(d.get("plans"), dict):
            for n in PLAN_NAMES:
                if isinstance(d["plans"].get(n), dict):
                    try:
                        base["plans"][n]["actions"] = validate_actions(d["plans"][n].get("actions", []))
                    except ValueError:
                        pass
        if d.get("active") in PLAN_NAMES:
            base["active"] = d["active"]
        return base

    def get(self):
        d = self._load()
        d["descriptions"] = DESCRIPTIONS
        return d

    def save_plan(self, name, actions):
        if name not in PLAN_NAMES:
            raise ValueError("Unknown plan.")
        with self._lock:
            d = self._load()
            d["plans"][name]["actions"] = validate_actions(actions)
            self._store.save(d)
        return self.get()

    def set_active(self, name):
        """Changes which plan is selected. Applies nothing."""
        if name not in PLAN_NAMES:
            raise ValueError("Unknown plan.")
        with self._lock:
            d = self._load()
            d["active"] = name
            self._store.save(d)
        return self.get()

    def requests_for(self, name):
        """Turn a plan into exact action requests for review. Skipped items are explained."""
        if name not in PLAN_NAMES:
            raise ValueError("Unknown plan.")
        reqs, skipped = [], []
        status = {g["id"]: g for g in self._games.with_status()}
        for a in self._load()["plans"][name]["actions"]:
            if a["key"] == "game_priority":
                g = status.get(a["params"]["game_id"])
                if not g:
                    skipped.append({"key": a["key"], "reason": "The selected game was removed from your library."})
                elif not g["running"]:
                    skipped.append({"key": a["key"], "reason": f"{g['name']} is not running. Start it, then apply the plan."})
                else:
                    reqs.append({"key": "game_priority", "params": {"pid": g["pid"], "create_time": g["create_time"],
                                                                     "level": a["params"]["level"]}})
            elif a["key"] == "game_graphics":
                g = status.get(a["params"]["game_id"])
                if not g:
                    skipped.append({"key": a["key"], "reason": "The selected game was removed from your library."})
                elif g["running"]:
                    skipped.append({"key": a["key"], "reason": f"{g['name']} is running. Close it so its graphics settings can be edited safely."})
                else:
                    reqs.append(a)
            else:
                reqs.append(a)
        return {"requests": reqs, "skipped": skipped}
