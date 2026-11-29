"""Persistent local log (SQLite). Entries are created from real backend results."""
import csv
import json
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

_SECRET = re.compile(
    r"(?i)\b(password|passwd|pwd|token|secret|api[_-]?key|authorization|cookie|session)\b\s*[=:]\s*\S+")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
_WIN_USER = re.compile(r"(?i)([A-Za-z]:\\Users\\)[^\\\s\"']+")
_NIX_USER = re.compile(r"(/home/|/Users/)[^/\s\"']+")
MAX_FIELD = 2000


def redact(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, default=str)
    value = _SECRET.sub(lambda m: f"{m.group(1)}=[REDACTED]", value)
    value = _BEARER.sub("Bearer [REDACTED]", value)
    value = _WIN_USER.sub(r"\1<user>", value)
    value = _NIX_USER.sub(r"\1<user>", value)
    return value[:MAX_FIELD]


COLUMNS = ("id", "ts", "action_id", "category", "operation", "target", "before", "after",
           "status", "error", "rollback_status", "details")


class LogService:
    def __init__(self, path):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS logs (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT,"
                " action_id TEXT, category TEXT, operation TEXT, target TEXT, before TEXT, after TEXT,"
                " status TEXT, error TEXT, rollback_status TEXT, details TEXT)")
            self._db.commit()

    def record(self, category, operation, status, target="", before=None, after=None, error="",
               rollback_status="", details=None, action_id=None) -> str:
        action_id = action_id or uuid.uuid4().hex[:12]
        ts = datetime.now().astimezone().isoformat(timespec="seconds")
        with self._lock:
            self._db.execute(
                "INSERT INTO logs (ts, action_id, category, operation, target, before, after, status,"
                " error, rollback_status, details) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (ts, action_id, redact(category), redact(operation), redact(target), redact(before),
                 redact(after), redact(status), redact(error), redact(rollback_status), redact(details)))
            self._db.commit()
        return action_id

    def update_rollback(self, action_id, rollback_status):
        with self._lock:
            self._db.execute("UPDATE logs SET rollback_status=? WHERE action_id=? AND category='optimizer'",
                             (redact(rollback_status), action_id))
            self._db.commit()

    def query(self, search="", category="", status="", date_from="", date_to="", limit=500, offset=0):
        where, args = [], []
        if search:
            like = "%" + search.replace("%", r"\%").replace("_", r"\_") + "%"
            where.append("(operation LIKE ? ESCAPE '\\' OR target LIKE ? ESCAPE '\\' OR error LIKE ? "
                         "ESCAPE '\\' OR details LIKE ? ESCAPE '\\' OR action_id LIKE ? ESCAPE '\\')")
            args += [like] * 5
        if category:
            where.append("category=?"); args.append(category)
        if status:
            where.append("status=?"); args.append(status)
        if date_from:
            where.append("substr(ts,1,10)>=?"); args.append(date_from)
        if date_to:
            where.append("substr(ts,1,10)<=?"); args.append(date_to)
        sql = "SELECT * FROM logs" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
        args += [max(1, min(int(limit), 1000)), max(0, int(offset))]
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM logs").fetchone()[0]

    def clear(self) -> int:
        with self._lock:
            n = self.count()
            self._db.execute("DELETE FROM logs")
            self._db.commit()
            return n

    def prune(self, days: int) -> int:
        cutoff = (datetime.now().astimezone() - timedelta(days=days)).isoformat(timespec="seconds")
        with self._lock:
            cur = self._db.execute("DELETE FROM logs WHERE ts<?", (cutoff,))
            self._db.commit()
            return cur.rowcount

    def export(self, path: Path) -> int:
        with self._lock:
            rows = [dict(r) for r in self._db.execute("SELECT * FROM logs ORDER BY id").fetchall()]
        if path.suffix.lower() == ".csv":
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=COLUMNS)
                w.writeheader()
                w.writerows(rows)
        else:
            path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), "utf-8")
        return len(rows)

    def all_rows(self, category=None):
        sql, args = "SELECT * FROM logs", []
        if category:
            sql += " WHERE category=?"; args.append(category)
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def close(self):
        with self._lock:
            self._db.close()
