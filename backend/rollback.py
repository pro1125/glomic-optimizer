"""Tracks every change the app applies so it can be reviewed and rolled back."""
import threading
import uuid
from datetime import datetime

from .config import JsonStore

STATUSES = ("applied", "rolled_back", "rollback_failed", "not_owned", "irreversible")


class ChangeTracker:
    def __init__(self, path):
        self._store = JsonStore(path, {"version": 1, "changes": []})
        self._lock = threading.RLock()

    def _load(self):
        d = self._store.load()
        if not isinstance(d.get("changes"), list):
            d = {"version": 1, "changes": []}
        return d

    def add(self, action_key, target, before, after, reversible=True, owner_plan=None,
            session_id="", log_action_id="") -> str:
        with self._lock:
            d = self._load()
            cid = uuid.uuid4().hex[:12]
            d["changes"].append({
                "id": cid, "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                "action_key": action_key, "target": target, "before": before, "after": after,
                "status": "applied" if reversible else "irreversible", "reversible": reversible,
                "owner_plan": owner_plan, "session_id": session_id, "log_action_id": log_action_id,
                "note": ""})
            self._store.save(d)
            return cid

    def get(self, cid):
        return next((c for c in self._load()["changes"] if c["id"] == cid), None)

    def update(self, cid, **fields):
        with self._lock:
            d = self._load()
            for c in d["changes"]:
                if c["id"] == cid:
                    if "status" in fields and fields["status"] not in STATUSES:
                        raise ValueError("bad status")
                    c.update(fields)
                    self._store.save(d)
                    return c
        return None

    def list(self):
        return list(reversed(self._load()["changes"]))
