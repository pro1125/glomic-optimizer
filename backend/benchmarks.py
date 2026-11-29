"""Import real frame-time captures (PresentMon / CapFrameX CSV) and compare only comparable runs."""
import csv
import math
import os
import threading
import uuid
from datetime import datetime

from .config import JsonStore

MAX_BYTES = 200 * 1024 * 1024
COLUMNS = ("MsBetweenPresents", "FrameTime", "msBetweenPresents", "MsBetweenSimulationStart")
METHOD = "Frame times from imported CSV; avg FPS = frames / total time; 1% low = 1000 / 99th-percentile frame time."


def parse_csv(path: str):
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError("File is larger than 200 MB.")
    with open(path, newline="", encoding="utf-8-sig") as f:
        r = csv.DictReader(f)
        col = next((c for c in (r.fieldnames or []) if c in COLUMNS), None)
        if not col:
            raise ValueError("No frame-time column found (expected MsBetweenPresents or FrameTime).")
        times = []
        for row in r:
            try:
                x = float(row[col])
            except (ValueError, TypeError, KeyError):
                continue
            if x > 0 and math.isfinite(x):
                times.append(x)
    if len(times) < 100:
        raise ValueError("Capture has fewer than 100 valid frames; too short to be meaningful.")
    total_ms = sum(times)
    s = sorted(times)
    p99 = s[min(len(s) - 1, math.ceil(0.99 * len(s)) - 1)]
    return {"column": col, "frames": len(times), "duration_s": round(total_ms / 1000, 2),
            "avg_fps": round(1000 * len(times) / total_ms, 1), "p1_low_fps": round(1000 / p99, 1)}


class BenchmarkStore:
    def __init__(self, path):
        self._store = JsonStore(path, {"version": 1, "runs": []})
        self._lock = threading.RLock()

    def runs(self):
        d = self._store.load()
        return d["runs"] if isinstance(d.get("runs"), list) else []

    def add(self, game_id, label, resolution, settings_note, stats, filename):
        run = {"id": uuid.uuid4().hex[:10], "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
               "game_id": game_id, "label": label, "resolution": resolution, "settings_note": settings_note,
               "method": METHOD, "source_column": stats["column"], "file": os.path.basename(filename),
               **{k: stats[k] for k in ("frames", "duration_s", "avg_fps", "p1_low_fps")}}
        with self._lock:
            d = {"version": 1, "runs": self.runs() + [run]}
            self._store.save(d)
        return run

    def compare(self, a_id, b_id):
        a = next((r for r in self.runs() if r["id"] == a_id), None)
        b = next((r for r in self.runs() if r["id"] == b_id), None)
        if not a or not b:
            return {"comparable": False, "reasons": ["Run not found."]}
        reasons = [f"{k} differs" for k in ("game_id", "resolution", "settings_note", "source_column") if a[k] != b[k]]
        if abs(a["duration_s"] - b["duration_s"]) > 0.25 * max(a["duration_s"], b["duration_s"]):
            reasons.append("capture durations differ by more than 25%")
        if reasons:
            return {"comparable": False, "reasons": reasons,
                    "message": "These runs are not comparable, so no difference is shown."}
        return {"comparable": True, "baseline": a, "run": b,
                "avg_fps_delta": round(b["avg_fps"] - a["avg_fps"], 1),
                "p1_low_delta": round(b["p1_low_fps"] - a["p1_low_fps"], 1),
                "caveat": "Same game, resolution, settings note and column. Differences include normal run-to-run "
                          "variance and may not be caused by any change made with this app."}
