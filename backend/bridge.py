"""The ONLY surface exposed to the HTML frontend.

Each public method is an explicit, validated operation. There is no generic
"run command", registry, file-delete or PowerShell endpoint. Methods starting
with an underscore are private and are not exposed by pywebview.
"""
import functools
import json
import os
import re
import sys
import webbrowser
from pathlib import Path

from . import (APP_NAME, APP_VERSION, account, benchmarks, config, game_discovery, graphics, macos, network_diagnostics,
               optimizer, permissions, plans, process_monitor, runner, storage_scan, system_info)
from . import validation as v
from .logging_service import LogService
from .results import result
from .rollback import ChangeTracker

SETTINGS_PAGES = {"game_mode": "ms-settings:gaming-gamemode", "startup_apps": "ms-settings:startupapps",
                  "graphics": "ms-settings:display-advancedgraphics", "power": "ms-settings:powersleep",
                  "storage": "ms-settings:storagesense"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RES_RE = re.compile(r"^\d{3,5}x\d{3,5}$")

EXPOSED = (
    "get_app_info", "get_system_static", "get_live_sample", "get_gpu_sensors", "analyze_pc", "list_processes",
    "preview_actions", "apply_actions", "list_changes", "rollback_change", "get_logs", "export_logs", "clear_logs",
    "get_plans", "save_plan", "set_active_plan", "plan_requests", "get_network_overview", "run_network_test",
    "cancel_network_test", "list_disks", "scan_storage", "cleanup_storage", "list_games", "discover_games", "add_game_dialog",
    "remove_game", "set_game_profile", "launch_game", "import_benchmark", "list_benchmarks", "compare_benchmarks",
    "get_graphics_info", "run_dxdiag", "open_settings_page", "open_external", "get_settings", "update_settings",
    "set_autostart", "get_permissions", "get_profile_stats", "set_profile", "export_profile", "delete_local_data",
    "open_data_folder", "find_graphics_configs", "account_status", "account_register", "account_verify",
    "account_resend", "account_login", "account_logout")


def _safe(fn):
    @functools.wraps(fn)
    def wrapper(self, *a, **k):
        try:
            return fn(self, *a, **k)
        except ValueError as e:
            return result("failed", str(e))
        except Exception as e:
            try:
                self._log.record("app", f"Unexpected error in {fn.__name__}", "failed", error=f"{type(e).__name__}: {e}")
            except Exception:
                pass
            return result("failed", "Unexpected error. Details were written to the local log.")
    return wrapper


class Bridge:
    def __init__(self, data_directory=None, dialogs=None):
        self._dir = config.data_dir(data_directory)
        self._settings = config.Settings(self._dir / "settings.json")
        self._log = LogService(self._dir / "logs.sqlite3")
        self._tracker = ChangeTracker(self._dir / "changes.json")
        self._games = game_discovery.GameLibrary(self._dir / "games.json")
        self._opt = optimizer.Optimizer(self._log, self._tracker, self._games, data_dir=self._dir)
        self._plans = plans.PlanStore(self._dir / "plans.json", self._games)
        self._storage = storage_scan.StorageScanner()
        self._account = account.Account(self._dir, log=self._log)
        self._net = network_diagnostics.NetworkTester()
        self._bench = benchmarks.BenchmarkStore(self._dir / "benchmarks.json")
        self._dialogs = dialogs
        try:
            self._log.prune(self._settings.get()["log_retention_days"])
        except Exception:
            pass

    def _shutdown(self):
        n = self._opt.restore_session_priorities()
        if n:
            self._log.record("app", "Restored game priorities on exit", "success", details={"restored": n})

    # ---------------------------------------------------------- app / system
    @_safe
    def get_app_info(self):
        return result("success", "", name=APP_NAME, version=APP_VERSION, os=permissions.windows_info(),
                      is_admin=permissions.is_admin(), data_dir=str(self._dir), frozen=bool(getattr(sys, "frozen", False)),
                      settings=self._settings.get(), account=self._account.status_local())

    @_safe
    def get_system_static(self):
        return result("success", "", info=system_info.static_info())

    @_safe
    def get_live_sample(self):
        return result("success", "", sample=system_info.live_sample())

    @_safe
    def get_gpu_sensors(self):
        return result("success", "", sensors=graphics.nvidia_sensors())

    @_safe
    def analyze_pc(self):
        out = optimizer.analyze(self._storage.system_disk(), self._games.games())
        for f in out["findings"]:
            if f.get("action"):
                f["info"] = self._opt.actions[f["action"]["key"]].info(f["action"].get("params"))
            if f["id"] == "procs":
                f["info"] = self._opt.actions["close_process"].info()
        self._log.record("scan", "Analyze PC (read-only)", "success", details={"findings": len(out["findings"])})
        return result("success", "Read-only scan complete. Nothing was changed.", **out)

    @_safe
    def list_processes(self, sort="cpu"):
        return result("success", "", processes=process_monitor.list_processes(sort, 40),
                      note="CPU% is of total CPU. The first reading after start shows unavailable until a baseline exists.")

    # ----------------------------------------------------------- optimizer
    @_safe
    def preview_actions(self, requests):
        return self._opt.preview(requests)

    @_safe
    def apply_actions(self, requests, token, owner_plan=None, elevate=False):
        if owner_plan is not None and owner_plan not in plans.PLAN_NAMES:
            raise ValueError("Unknown plan.")
        if not isinstance(elevate, bool):
            raise ValueError("elevate must be true or false.")
        return self._opt.apply(requests, token, owner_plan, elevate)

    @_safe
    def list_changes(self):
        return result("success", "", changes=self._tracker.list())

    @_safe
    def rollback_change(self, change_id, elevate=False):
        if not isinstance(elevate, bool):
            raise ValueError("elevate must be true or false.")
        return self._opt.rollback(change_id, elevate)

    # ---------------------------------------------------------------- logs
    @_safe
    def get_logs(self, filters=None):
        f = filters if isinstance(filters, dict) else {}
        for d in ("date_from", "date_to"):
            if f.get(d) and not DATE_RE.match(str(f[d])):
                raise ValueError("Dates must look like 2026-10-24.")
        rows = self._log.query(search=v.clean_text(str(f.get("search", "")), 100, "search"),
                               category=str(f.get("category", ""))[:30], status=str(f.get("status", ""))[:20],
                               date_from=str(f.get("date_from", "")), date_to=str(f.get("date_to", "")),
                               limit=int(f.get("limit", 300)), offset=int(f.get("offset", 0)))
        return result("success", "", rows=rows, total=self._log.count())

    @_safe
    def export_logs(self):
        if not self._dialogs:
            return result("unsupported", "File dialogs are unavailable.")
        p = self._dialogs.save("glomic-logs.json", ("JSON (*.json)", "CSV (*.csv)"))
        if not p:
            return result("cancelled", "Export cancelled.")
        path = v.valid_export_path(p, (".json", ".csv"))
        n = self._log.export(path)
        self._log.record("logs", "Export logs", "success", details={"rows": n})
        return result("success", f"Exported {n} entries.", rows=n)

    @_safe
    def clear_logs(self, confirmed=False):
        if confirmed is not True:
            return result("failed", "Confirmation required.")
        n = self._log.clear()
        self._log.record("logs", "Logs cleared by user", "success", details={"removed": n})
        return result("success", f"Removed {n} entries.")

    # --------------------------------------------------------------- plans
    @_safe
    def get_plans(self):
        return result("success", "", **self._plans.get())

    @_safe
    def save_plan(self, name, actions):
        data = self._plans.save_plan(name, actions)
        self._log.record("plans", f"Saved plan '{name}'", "success", details={"actions": len(data["plans"][name]["actions"])})
        return result("success", "Plan saved. Nothing was applied.", **data)

    @_safe
    def set_active_plan(self, name):
        data = self._plans.set_active(name)
        return result("success", "Plan selected. Nothing was applied or reverted.", **data)

    @_safe
    def plan_requests(self, name):
        return result("success", "", **self._plans.requests_for(name))

    # ------------------------------------------------------------- network
    @_safe
    def get_network_overview(self):
        s = self._settings.get()
        return result("success", "", **network_diagnostics.overview(), test_defaults={
            "host": s["test_host"], "port": s["test_port"], "count": s["test_count"]}, dns_presets=list(optimizer.DNS_PRESETS))

    @_safe
    def run_network_test(self, host=None, port=None, count=None):
        s = self._settings.get()
        host = host if host is not None else s["test_host"]
        port = port if port is not None else s["test_port"]
        count = count if count is not None else s["test_count"]
        if not v.valid_host(host):
            raise ValueError("Enter a valid hostname or IP address.")
        v.as_int(port, 1, 65535, "port")
        v.as_int(count, 3, 50, "probe count")
        res = self._net.run(host, port, count)
        lat = res.get("latency") or {}
        self._log.record("network", "Latency/loss/DNS test", res["status"], target=f"{host}:{port}",
                         details={"probes": res.get("probes_sent"), "loss_percent": res.get("loss_percent"), **lat},
                         error="" if res["status"] == "success" else res["message"])
        return res

    @_safe
    def cancel_network_test(self):
        self._net.cancel()
        return result("success", "Cancel requested.")

    # ------------------------------------------------------------- storage
    @_safe
    def list_disks(self):
        return result("success", "", disks=self._storage.list_disks())

    @_safe
    def scan_storage(self, drive=None):
        if drive is not None and not isinstance(drive, str):
            raise ValueError("Choose one of the listed disks.")
        out = self._storage.scan(drive=drive)
        self._log.record("storage", "Scan temp/cache locations (read-only)", "success", target=out["disk"]["drive"],
                         details={"estimated_bytes": sum(c["bytes"] for c in out["categories"].values())})
        return result("success", "Scan complete. Nothing was deleted.", **out)

    @_safe
    def cleanup_storage(self, scan_id, categories, confirmed=False):
        if confirmed is not True:
            return result("failed", "Confirmation required.")
        if not isinstance(scan_id, str) or not isinstance(categories, list):
            raise ValueError("Invalid request.")
        out = self._storage.cleanup(scan_id, categories)
        if out.get("categories"):
            for c, r in out["categories"].items():
                self._log.record("storage_cleanup", f"Cleanup: {storage_scan.CATEGORIES[c]['label']}",
                                 "partial" if r["skipped"] else "success", target=c, details=r)
        else:
            self._log.record("storage_cleanup", "Cleanup", out["status"], error=out["message"])
        return out

    # --------------------------------------------------------------- games
    @_safe
    def list_games(self):
        return result("success", "", games=self._games.with_status(),
                      fps={"available": False, "message": "FPS measurement unavailable: Glomic reads no frame data from games. "
                           "Import a PresentMon/CapFrameX CSV capture below to see real numbers."})

    @_safe
    def discover_games(self):
        n = self._games.discover()
        self._log.record("games", "Discover installed games", "success", details={"found": n})
        return result("success", f"Found {n} installed game(s) from Steam/Epic.", found=n)

    @_safe
    def add_game_dialog(self):
        if not self._dialogs:
            return result("unsupported", "File dialogs are unavailable.")
        p = self._dialogs.open(("Applications (*.app)",) if permissions.is_mac() else ("Programs (*.exe)",))
        if not p:
            return result("cancelled", "Nothing selected.")
        g = self._games.add_manual(p)
        self._log.record("games", "Add game executable", "success", target=g["name"])
        return result("success", f"Added {g['name']}.", game=g)

    @_safe
    def remove_game(self, game_id):
        ok = self._games.remove(v.clean_text(game_id, 16, "game"))
        return result("success" if ok else "failed", "Removed from your library (files untouched)." if ok else "Unknown game.")

    @_safe
    def set_game_profile(self, game_id, profile):
        g = self._games.set_profile(v.clean_text(game_id, 16, "game"), profile)
        return result("success", "Game profile saved. It is applied only when you review and confirm it.", game=g)

    @_safe
    def launch_game(self, game_id):
        res = self._games.launch(v.clean_text(game_id, 16, "game"))
        self._log.record("games", "Launch game", res["status"], target=game_id, error="" if res["status"] == "success" else res["message"])
        return res

    @_safe
    def import_benchmark(self, game_id, label, resolution, settings_note=""):
        if self._games.get(game_id) is None:
            raise ValueError("Choose one of your games.")
        if label not in ("baseline", "after"):
            raise ValueError("Label must be baseline or after.")
        if not isinstance(resolution, str) or not RES_RE.match(resolution):
            raise ValueError("Resolution must look like 2560x1440.")
        note = v.clean_text(settings_note, 100, "settings note")
        if not self._dialogs:
            return result("unsupported", "File dialogs are unavailable.")
        p = self._dialogs.open(("Frame-time capture (*.csv)",))
        if not p:
            return result("cancelled", "Nothing selected.")
        path = Path(p)
        if not path.is_file() or path.suffix.lower() != ".csv":
            raise ValueError("Choose an existing .csv file.")
        stats = benchmarks.parse_csv(str(path))
        run = self._bench.add(game_id, label, resolution, note, stats, str(path))
        self._log.record("benchmark", "Import frame-time capture", "success", target=run["file"],
                         details={"avg_fps": run["avg_fps"], "frames": run["frames"]})
        return result("success", "Imported measured frame times.", run=run)

    @_safe
    def list_benchmarks(self):
        return result("success", "", runs=self._bench.runs(), method=benchmarks.METHOD)

    @_safe
    def compare_benchmarks(self, baseline_id, run_id):
        return result("success", "", **self._bench.compare(str(baseline_id)[:16], str(run_id)[:16]))

    # ------------------------------------------------------------ graphics
    @_safe
    def get_graphics_info(self):
        return result("success", "", gpus=graphics.get_gpus(), vendor_tools=graphics.vendor_tools(),
                      links=list(graphics.OFFICIAL_LINKS))

    @_safe
    def run_dxdiag(self):
        out = graphics.run_dxdiag(self._dir)
        self._log.record("graphics", "DirectX diagnostics (dxdiag)", "success" if out.get("available") else "unsupported",
                         error="" if out.get("available") else out.get("reason", ""))
        return result("success" if out.get("available") else "unsupported", out.get("reason", ""), report=out)

    @_safe
    def open_settings_page(self, key):
        if key not in SETTINGS_PAGES:
            raise ValueError("Unknown settings page.")
        if permissions.is_mac():
            r = runner.run([macos.OPEN, macos.SETTINGS_URLS.get(key, "x-apple.systempreferences:")], timeout=8)  # fixed allowlisted URLs
            return result("success" if r.ok else "failed", "Opened System Settings." if r.ok else "Could not open System Settings.")
        if not permissions.is_windows():
            return result("unsupported", "Settings pages are only available on Windows and macOS.")
        os.startfile(SETTINGS_PAGES[key])  # fixed allowlisted ms-settings: URI
        return result("success", "Opened Windows Settings.")

    @_safe
    def open_external(self, key):
        if key not in graphics.OFFICIAL_LINKS:
            raise ValueError("Unknown link.")
        webbrowser.open(graphics.OFFICIAL_LINKS[key])
        return result("success", "Opened in your browser.")

    # ------------------------------------------------------------ settings
    @_safe
    def get_settings(self):
        return result("success", "", settings=self._settings.get())

    @_safe
    def update_settings(self, patch):
        s = self._settings.update(patch)
        return result("success", "Saved.", settings=s)

    @_safe
    def set_autostart(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be true or false.")
        if permissions.is_mac():
            return self._mac_autostart(enabled)
        if not permissions.is_windows() or not getattr(sys, "frozen", False):
            return result("unsupported", "Start with Windows is only available in the installed Windows build.")
        import winreg
        name = "GlomicGameOptimizerV2"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                            winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, f'"{sys.executable}"')
            else:
                try:
                    winreg.DeleteValue(k, name)
                except FileNotFoundError:
                    pass
            try:
                present = winreg.QueryValueEx(k, name)[0] is not None
            except FileNotFoundError:
                present = False
        if present != enabled:
            self._log.record("settings", "Start with Windows", "failed", error="Verification failed")
            return result("failed", "Could not verify the startup entry.")
        self._settings.set_autostart_flag(enabled)
        self._log.record("settings", "Start with Windows " + ("enabled" if enabled else "disabled"), "success",
                         target="HKCU\\...\\Run\\GlomicGameOptimizerV2")
        return result("success", "Enabled." if enabled else "Disabled.", enabled=enabled)

    def _mac_autostart(self, enabled):
        """Start at login via one LaunchAgent plist in the user's own LaunchAgents folder (no admin rights)."""
        import plistlib
        if not getattr(sys, "frozen", False):
            return result("unsupported", "Start at login is only available in the installed Mac app.")
        plist = Path.home() / "Library" / "LaunchAgents" / "com.glomic.optimizer.plist"
        if enabled:
            plist.parent.mkdir(parents=True, exist_ok=True)
            plist.write_bytes(plistlib.dumps({"Label": "com.glomic.optimizer", "ProgramArguments": [sys.executable], "RunAtLoad": True}))
        else:
            try:
                plist.unlink()
            except FileNotFoundError:
                pass
        if plist.exists() != enabled:
            self._log.record("settings", "Start at login", "failed", error="Verification failed")
            return result("failed", "Could not verify the login item.")
        self._settings.set_autostart_flag(enabled)
        self._log.record("settings", "Start at login " + ("enabled" if enabled else "disabled"), "success", target=str(plist))
        return result("success", "Enabled." if enabled else "Disabled.", enabled=enabled)

    @_safe
    def get_permissions(self):
        return result("success", "", is_admin=permissions.is_admin(), os=permissions.windows_info(),
                      table=permissions.action_permissions())

    # ------------------------------------------------------- game graphics
    @_safe
    def find_graphics_configs(self):
        from . import game_graphics
        games = self._games.games()
        found = game_graphics.discover(games)
        return result("success", f"Found graphics settings for {len({f['game_id'] for f in found})} game(s)." if found else
                      "No supported graphics settings found yet for the games in your library.",
                      configs=[{"game_id": f["game_id"], "game_name": f["game_name"], "kind": f["kind"], "label": f["label"]} for f in found],
                      supported="Unreal Engine (GameUserSettings.ini) and Unity (quality level) games.")

    # ------------------------------------------------------------- account
    @_safe
    def account_status(self, check=False):
        return result("success", "", account=self._account.status(check is True))

    @_safe
    def account_register(self, email, username, password):
        return self._account.register(email, username, password)

    @_safe
    def account_verify(self, email, code):
        return self._account.verify(email, code)

    @_safe
    def account_resend(self, email):
        return self._account.resend(email)

    @_safe
    def account_login(self, email, password):
        return self._account.login(email, password)

    @_safe
    def account_logout(self):
        return self._account.logout()

    # ------------------------------------------------------------- profile
    @_safe
    def get_profile_stats(self):
        rows = self._log.all_rows()
        by_status, by_cat, freed, tests = {}, {}, 0, 0
        for r in rows:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
            by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
            if r["category"] == "storage_cleanup":
                try:
                    freed += int(json.loads(r["details"] or "{}").get("bytes_freed", 0))
                except (ValueError, TypeError):
                    pass
        applied = [c for c in self._tracker.list()]
        return result("success", "", profile=self._settings.get()["profile"], total_entries=len(rows),
                      by_status=by_status, by_category=by_cat, bytes_freed_total=freed,
                      changes_applied=len(applied), changes_rolled_back=sum(1 for c in applied if c["status"] == "rolled_back"),
                      first=rows[0]["ts"] if rows else None, last=rows[-1]["ts"] if rows else None,
                      note="Calculated from this PC's local log only.")

    @_safe
    def set_profile(self, profile):
        s = self._settings.set_profile(profile)
        return result("success", "Local profile saved. No account was created and nothing left this PC.", profile=s["profile"])

    @_safe
    def export_profile(self):
        if not self._dialogs:
            return result("unsupported", "File dialogs are unavailable.")
        p = self._dialogs.save("glomic-profile-export.json", ("JSON (*.json)",))
        if not p:
            return result("cancelled", "Export cancelled.")
        path = v.valid_export_path(p, (".json",))
        data = {"app": APP_NAME, "version": APP_VERSION, "settings": self._settings.get(), "plans": self._plans.get(),
                "games": [{k: g[k] for k in ("name", "source", "profile")} for g in self._games.games()]}
        path.write_text(json.dumps(data, indent=2), "utf-8")
        self._log.record("profile", "Export profile/config", "success")
        return result("success", "Exported settings, plans and game profiles (no logs, no file paths).")

    @_safe
    def delete_local_data(self, confirm_text=""):
        if confirm_text != "DELETE":
            return result("failed", "Type DELETE to confirm.")
        removed = []
        for name in ("settings.json", "plans.json", "games.json", "changes.json", "benchmarks.json"):
            p = self._dir / name
            if p.is_file():
                p.unlink()
                removed.append(name)
        self._log.clear()
        return result("success", "Deleted settings, plans, game library, change history, benchmarks and logs. "
                      "Changes already applied to your system stay in effect (their rollback history is gone).", removed=removed)

    @_safe
    def open_data_folder(self):
        if permissions.is_mac():
            r = runner.run([macos.OPEN, str(self._dir)], timeout=8)
            return result("success" if r.ok else "failed", "Opened." if r.ok else "Could not open the folder: " + str(self._dir))
        if not permissions.is_windows():
            return result("unsupported", "Open the folder manually: " + str(self._dir))
        os.startfile(str(self._dir))
        return result("success", "Opened.")
