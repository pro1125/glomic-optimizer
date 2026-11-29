"""Allowlisted temp/cache scan and safe deletion with real byte accounting."""
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import uuid

import psutil

from . import game_discovery, permissions, validation as v

MAX_FILES = 50_000
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

CATEGORIES = {
    "user_temp": {"label": "User temp files", "min_age_h": 24, "admin": False,
                  "note": "Files in your temp folder older than 24 hours. Files in use are skipped."},
    "windows_temp": {"label": "Windows temp files", "min_age_h": 24, "admin": True,
                     "note": "Needs administrator rights; without them files are skipped and reported."},
    "crash_dumps": {"label": "Crash dumps", "min_age_h": 24, "admin": False,
                    "note": "App crash dump files. You lose them for debugging."},
    "wer_reports": {"label": "Windows error reports", "min_age_h": 24, "admin": False,
                    "note": "Archived/queued error report files."},
    "shader_cache": {"label": "DirectX shader cache", "min_age_h": 0, "admin": False,
                     "note": "Rebuilt automatically; the first launch of some games may stutter while it refills."},
    "drive_temp": {"label": "Temp folders on this disk", "min_age_h": 24, "admin": False,
                   "note": "Files older than 24 hours in <disk>\\Temp and <disk>\\tmp. Check the largest files before deleting."},
    "steam_shader_cache": {"label": "Steam shader cache", "min_age_h": 0, "admin": False,
                           "note": "steamapps\\shadercache for Steam libraries on this disk. Steam rebuilds it; first launches may stutter."},
    "mac_caches": {"label": "App caches (~/Library/Caches)", "min_age_h": 168, "admin": False,
                   "note": "Files older than 7 days in your cache folder. Apps rebuild caches; first launches may be slower. Files in use are skipped."},
    "mac_logs": {"label": "Logs and crash reports (~/Library/Logs)", "min_age_h": 24, "admin": False,
                 "note": "Log and crash-report files older than 24 hours. You lose them for debugging."},
    "mac_trash": {"label": "Trash (~/.Trash)", "min_age_h": 0, "admin": False,
                  "note": "Permanently deletes what is in your Trash. If macOS blocks access, give Glomic Full Disk Access or empty the Trash in Finder."},
    "mac_xcode": {"label": "Xcode build data (DerivedData)", "min_age_h": 24, "admin": False,
                  "note": "Only present if you use Xcode. Xcode rebuilds it; the next build is slower."},
    "mac_volume_trash": {"label": "Trash on this disk", "min_age_h": 0, "admin": False,
                         "note": "Permanently deletes items you moved to the Trash from this disk."},
}
SYSTEM_KEYS = ("user_temp", "windows_temp", "crash_dumps", "wer_reports", "shader_cache")
DRIVE_KEYS = ("drive_temp", "steam_shader_cache")
MAC_SYSTEM_KEYS = ("mac_caches", "mac_logs", "mac_trash", "mac_xcode")
MAC_DRIVE_KEYS = ("mac_volume_trash", "steam_shader_cache")


def _drive_of(path: str) -> str:
    if permissions.is_mac():  # volumes live under /Volumes/<Name>; everything else is the startup disk
        parts = [p for p in path.split("/") if p]
        return "/Volumes/" + parts[1].lower() if len(parts) >= 2 and parts[0] == "Volumes" else "/"
    return os.path.splitdrive(path)[0].lower() or "/"


def default_roots() -> dict:
    roots = {}
    t = tempfile.gettempdir()
    if os.path.basename(t).lower() in ("temp", "tmp"):
        roots["user_temp"] = [t]
    if permissions.is_windows():
        sr, la = os.environ.get("SystemRoot"), os.environ.get("LOCALAPPDATA")
        if sr:
            roots["windows_temp"] = [os.path.join(sr, "Temp")]
        if la:
            roots["crash_dumps"] = [os.path.join(la, "CrashDumps")]
            roots["wer_reports"] = [os.path.join(la, "Microsoft", "Windows", "WER", "ReportArchive"),
                                    os.path.join(la, "Microsoft", "Windows", "WER", "ReportQueue")]
            roots["shader_cache"] = [os.path.join(la, "D3DSCache")]
    if permissions.is_mac():
        home = os.path.expanduser("~")
        lib = os.path.join(home, "Library")
        roots["mac_caches"] = [os.path.join(lib, "Caches")]
        roots["mac_logs"] = [os.path.join(lib, "Logs")]
        roots["mac_trash"] = [os.path.join(home, ".Trash")]
        roots["mac_xcode"] = [os.path.join(lib, "Developer", "Xcode", "DerivedData")]
    return roots


def valid_root(path: str) -> bool:
    """A cleanup root must be a real directory, deep enough, and not a drive/home/system root."""
    rp = os.path.realpath(path)
    if not os.path.isdir(rp) or os.path.dirname(rp) == rp:
        return False
    if len([p for p in rp.replace("\\", "/").split("/") if p]) < 2:
        return False
    bad = {os.path.realpath(os.path.expanduser("~"))}
    for var in ("SystemRoot", "USERPROFILE", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "APPDATA"):
        if os.environ.get(var):
            bad.add(os.path.realpath(os.environ[var]))
    if permissions.is_mac():  # never treat the home folder or its personal folders as a cleanup root
        home = os.path.realpath(os.path.expanduser("~"))
        bad |= {os.path.join(home, d) for d in ("Library", "Documents", "Desktop", "Downloads", "Pictures", "Movies", "Music", "Applications")}
        bad |= {"/Users", "/Volumes", "/Applications", "/System", "/Library", "/private", "/usr"}
    return os.path.normcase(rp) not in {os.path.normcase(b) for b in bad}


def _is_link(st) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & REPARSE)


class StorageScanner:
    def __init__(self, roots=None):
        self._roots = roots
        self._scans = {}
        self._busy = threading.Lock()

    def roots(self):
        return self._roots if self._roots is not None else default_roots()

    @staticmethod
    def _system_drive() -> str:
        return (os.environ.get("SystemDrive", "C:") + "\\") if permissions.is_windows() else "/"

    def system_disk(self, drive=None):
        drive = drive or self._system_drive()
        du = shutil.disk_usage(drive)
        return {"drive": drive, "total": du.total, "free": du.free, "used": du.used}

    def list_disks(self):
        """Fixed and removable disks the user may choose to scan (no optical drives, no network shares)."""
        out, sysd = [], self._system_drive()
        try:
            parts = psutil.disk_partitions(all=False)
        except Exception:
            parts = []
        for p in parts:
            opts = (p.opts or "").lower()
            if "cdrom" in opts or not p.fstype:
                continue
            if permissions.is_mac() and (p.mountpoint.startswith("/System/Volumes/") or p.mountpoint.startswith("/private/")):
                continue  # hidden macOS system volumes (Data, VM, Preboot...) share the startup disk's space
            try:
                du = shutil.disk_usage(p.mountpoint)
            except OSError:
                continue
            out.append({"drive": p.mountpoint, "fstype": p.fstype, "removable": "removable" in opts, "total": du.total,
                        "free": du.free, "used": du.used, "is_system": _drive_of(p.mountpoint) == _drive_of(sysd)
                        if permissions.is_windows() else p.mountpoint == sysd})
        if not out:
            d = self.system_disk()
            out.append({**d, "fstype": "", "removable": False, "is_system": True})
        return out

    def roots_for(self, drive):
        if self._roots is not None:
            return self._roots
        sysd = self._system_drive()
        is_sys = drive == sysd or _drive_of(drive) == _drive_of(sysd) and permissions.is_windows()
        roots = default_roots() if is_sys else {}
        if permissions.is_mac() and not is_sys:
            roots["mac_volume_trash"] = [os.path.join(drive, ".Trashes", str(os.getuid()))]
        if permissions.is_mac():
            libs = [l for l in game_discovery.steam_library_dirs() if _drive_of(l) == _drive_of(drive)]
            if libs:
                roots["steam_shader_cache"] = [os.path.join(l, "steamapps", "shadercache") for l in libs]
        if permissions.is_windows():
            if not is_sys:
                roots["drive_temp"] = [os.path.join(drive, "Temp"), os.path.join(drive, "tmp")]
            libs = [l for l in game_discovery.steam_library_dirs() if _drive_of(l) == _drive_of(drive)]
            if libs:
                roots["steam_shader_cache"] = [os.path.join(l, "steamapps", "shadercache") for l in libs]
        return roots

    def _keys_for(self, drive, roots):
        if self._roots is not None:
            return list(CATEGORIES)
        sysd = self._system_drive()
        is_sys = drive == sysd or (permissions.is_windows() and _drive_of(drive) == _drive_of(sysd))
        if permissions.is_mac():
            return (list(MAC_SYSTEM_KEYS) + [k for k in MAC_DRIVE_KEYS if k in roots and k != "mac_volume_trash"]) if is_sys else list(MAC_DRIVE_KEYS)
        if is_sys:
            return list(SYSTEM_KEYS) + [k for k in DRIVE_KEYS if k in roots]
        return list(DRIVE_KEYS)

    def scan(self, now=None, drive=None):
        now = now or time.time()
        if drive is not None and drive not in [d["drive"] for d in self.list_disks()]:
            raise ValueError("Choose one of the listed disks.")
        drive = drive or self._system_drive()
        all_roots = self.roots_for(drive)
        scan_id, cats = uuid.uuid4().hex[:12], {}
        store = {}
        for key in self._keys_for(drive, all_roots):
            meta = CATEGORIES[key]
            roots = [r for r in all_roots.get(key, []) if valid_root(r) and (self._roots is not None or _drive_of(r) == _drive_of(drive))]
            if not roots:
                cats[key] = {**meta, "key": key, "available": False, "files": 0, "bytes": 0, "top": [],
                             "reason": "Folder not present or not eligible on this system."}
                continue
            cutoff = now - meta["min_age_h"] * 3600
            files, total, denied, truncated = [], 0, 0, False
            for root in roots:
                for dp, dn, fn in os.walk(root, followlinks=False, onerror=lambda e: None):
                    dn[:] = [d for d in dn if not os.path.islink(os.path.join(dp, d))]
                    for f in fn:
                        p = os.path.join(dp, f)
                        try:
                            st = os.lstat(p)
                        except OSError:
                            denied += 1
                            continue
                        if not stat.S_ISREG(st.st_mode) or _is_link(st) or st.st_mtime > cutoff:
                            continue
                        if len(files) >= MAX_FILES:
                            truncated = True
                            break
                        files.append((p, root, st.st_size, st.st_mtime))
                        total += st.st_size
            store[key] = files
            top = sorted(files, key=lambda x: x[2], reverse=True)[:8]
            cats[key] = {**meta, "key": key, "available": True, "files": len(files), "bytes": total,
                         "denied": denied, "truncated": truncated, "top": [{"path": t[0], "bytes": t[2]} for t in top]}
        self._scans[scan_id] = {"files": store, "free_before": self.system_disk(drive)["free"], "drive": drive}
        if len(self._scans) > 5:
            self._scans.pop(next(iter(self._scans)))
        return {"scan_id": scan_id, "categories": cats, "disk": self.system_disk(drive), "timestamp": time.time(),
                "note": "Sizes are estimates until cleanup finishes; only measured results are reported afterwards."}

    def cleanup(self, scan_id, categories):
        sc = self._scans.get(scan_id)
        if not sc:
            return {"status": "failed", "message": "Scan expired. Run a new scan and review it first."}
        if not isinstance(categories, list) or not categories or any(c not in CATEGORIES for c in categories):
            return {"status": "failed", "message": "Invalid categories."}
        if not self._busy.acquire(blocking=False):
            return {"status": "failed", "message": "A cleanup is already running."}
        try:
            drive = sc.get("drive")
            free_before = self.system_disk(drive)["free"]
            out = {}
            for c in dict.fromkeys(categories):
                deleted = freed = skipped = 0
                for path, root, size, mtime in sc["files"].get(c, []):
                    if self._delete_one(path, root, size, mtime):
                        deleted += 1
                        freed += size
                    else:
                        skipped += 1
                out[c] = {"deleted": deleted, "skipped": skipped, "bytes_freed": freed}
            free_after = self.system_disk(drive)["free"]
            sc["files"] = {k: v_ for k, v_ in sc["files"].items() if k not in out}
            total = sum(o["bytes_freed"] for o in out.values())
            skipped = sum(o["skipped"] for o in out.values())
            return {"status": "partial" if skipped else "success",
                    "message": f"Removed files totalling {total} bytes; {skipped} skipped (in use, changed, protected or denied).",
                    "categories": out, "bytes_freed": total, "free_before": free_before, "free_after": free_after,
                    "free_delta_bytes": free_after - free_before,
                    "note": "bytes_freed sums files actually deleted; the free-space change can differ because other programs write to the disk."}
        finally:
            self._busy.release()

    @staticmethod
    def _delete_one(path, root, size, mtime) -> bool:
        """Delete only if the path still resolves inside the approved root and is unchanged since the scan."""
        try:
            if not v.inside(path, root):
                return False
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode) or _is_link(st) or st.st_size != size or st.st_mtime != mtime:
                return False
            os.remove(path)
            return True
        except OSError:
            return False
