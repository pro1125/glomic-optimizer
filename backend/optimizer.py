"""Discrete, reversible optimizer actions and the transaction-style engine that applies them.

Every action follows: preview -> snapshot -> apply smallest change -> independent readback ->
log real result -> track change for rollback.
"""
import hashlib
import json
import os
import secrets
import shutil
import threading
import time
import uuid

import psutil

from . import network_diagnostics as net
from . import macos, permissions, power, powershell, process_monitor, runner
from . import validation as v
from .results import ActionError, result

MAX_REQUESTS = 20
MAX_PARAM_BYTES = 2000
DNS_PRESETS = {"cloudflare": ["1.1.1.1", "1.0.0.1"], "google": ["8.8.8.8", "8.8.4.4"],
               "quad9": ["9.9.9.9", "149.112.112.112"]}


class Action:
    key = ""
    meta: dict = {}

    def info(self, params=None):
        return {"key": self.key, **self.meta}

    def preview(self, params):  # -> result dict (status success == valid)
        raise NotImplementedError

    def apply(self, params, elevate=False):  # -> {"target","before","after"} or raises ActionError
        raise NotImplementedError

    def rollback(self, change, elevate=False):  # -> {"after_rollback": ...} or raises ActionError
        raise NotImplementedError


# ---------------------------------------------------------------- power plan
class PowerPlanAction(Action):
    key = "power_plan"
    meta = {"title": "Switch power plan",
            "what": "Changes the active Windows power plan.",
            "why": "A performance plan avoids aggressive CPU down-clocking, which can reduce stutter on some systems.",
            "risks": "Higher power draw and heat; faster battery drain on laptops. Gains depend on your hardware and game.",
            "effect": "CPU responsiveness (not a guaranteed FPS gain)", "restart": False, "undo": True, "admin": "no"}

    def _target(self, params):
        t = params.get("target")
        if t not in power.GUIDS:
            raise ActionError("failed", "Unknown power plan target.")
        if not permissions.is_windows():
            raise ActionError("unsupported", "Power plans are only supported on Windows.")
        return t

    def preview(self, params):
        try:
            t = self._target(params)
        except ActionError as e:
            return result(e.status, str(e))
        cur = power.active_scheme()
        if cur is None:
            return result("failed", "Could not read the current power plan.")
        if power.GUIDS[t] not in {s["guid"] for s in power.list_schemes()}:
            return result("unsupported", f"The {power.LABELS[t]} plan is not available on this PC.")
        noop = cur["guid"] == power.GUIDS[t]
        return result("success", "Already active; nothing to change." if noop else "Ready.", noop=noop,
                      target=f"Power plan: {cur['name'] or cur['guid']} -> {power.LABELS[t]}",
                      before=cur, planned={"guid": power.GUIDS[t], "name": power.LABELS[t]}, needs_admin=False)

    def apply(self, params):
        t = self._target(params)
        guid = power.GUIDS[t]
        before = power.active_scheme()
        r = runner.run(["powercfg.exe", "/setactive", guid], timeout=10)
        if not r.ok:
            raise ActionError("failed", "powercfg could not change the plan.", error=(r.stderr or r.error)[:200])
        after = power.active_scheme()
        if not after or after["guid"] != guid:
            if before:
                runner.run(["powercfg.exe", "/setactive", before["guid"]], timeout=10)
            raise ActionError("failed", "Verification failed: Windows did not switch plans. The previous plan was restored.")
        return {"target": f"Power plan -> {power.LABELS[t]}", "before": before, "after": after}

    def rollback(self, change):
        cur = power.active_scheme()
        if not cur or cur["guid"] != change["after"]["guid"]:
            raise ActionError("unsupported", "The power plan was changed by something else since; not touching it.",
                              rollback_status="not_owned")
        prev = change["before"]["guid"]
        if not power.valid_guid(prev):
            raise ActionError("failed", "Stored previous plan is invalid.")
        r = runner.run(["powercfg.exe", "/setactive", prev], timeout=10)
        now = power.active_scheme()
        if not r.ok or not now or now["guid"] != prev:
            raise ActionError("failed", "Could not restore the previous power plan.")
        return {"after_rollback": now}


# ------------------------------------------------------------ game priority
def _prio_name(val):
    for n, label in (("NORMAL_PRIORITY_CLASS", "normal"), ("ABOVE_NORMAL_PRIORITY_CLASS", "above_normal"),
                     ("BELOW_NORMAL_PRIORITY_CLASS", "below_normal"), ("HIGH_PRIORITY_CLASS", "high"),
                     ("IDLE_PRIORITY_CLASS", "idle"), ("REALTIME_PRIORITY_CLASS", "realtime")):
        if getattr(psutil, n, object()) == val:
            return label
    return str(val)


class GamePriorityAction(Action):
    key = "game_priority"
    LEVELS = {"normal": "NORMAL_PRIORITY_CLASS", "above_normal": "ABOVE_NORMAL_PRIORITY_CLASS"}
    meta = {"title": "Game process priority",
            "what": "Sets the CPU priority class of one selected game process (Normal or Above Normal only).",
            "why": "Gives the game slightly more scheduler preference when other apps compete for CPU.",
            "risks": "Can starve background apps and rarely helps on systems that are not CPU-bound. Realtime is never used.",
            "effect": "CPU scheduling under load", "restart": False, "undo": True, "admin": "sometimes"}

    def __init__(self, games):
        self.games = games

    def _resolve(self, params):
        pid, level = params.get("pid"), params.get("level", "above_normal")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 4:
            raise ActionError("failed", "Invalid process ID.")
        if level not in self.LEVELS:
            raise ActionError("failed", "Only Normal or Above Normal are allowed.")
        const = getattr(psutil, self.LEVELS[level], None)
        if const is None:
            raise ActionError("unsupported", "Priority classes are only supported on Windows (macOS only lets administrators raise a process's priority).")
        try:
            p = psutil.Process(pid)
            exe, ct, name = p.exe(), p.create_time(), p.name()
        except psutil.NoSuchProcess:
            raise ActionError("failed", "That process is no longer running.")
        except psutil.AccessDenied:
            raise ActionError("needs_admin", "Windows denied access to that process (it may run as administrator).")
        expect = params.get("create_time")
        if expect is not None and (not isinstance(expect, (int, float)) or abs(expect - ct) > 1.5):
            raise ActionError("failed", "Process identity changed (the PID was reused). Refresh and try again.")
        prot, reason = process_monitor.is_protected(name, exe, pid)
        if prot:
            raise ActionError("failed", f"Protected process ({reason}); not changed.")
        if not self.games.exe_is_known(exe):
            raise ActionError("failed", "This process is not one of your saved or discovered games.")
        return p, const, level, name, ct

    def preview(self, params):
        try:
            p, const, level, name, ct = self._resolve(params)
            cur = p.nice()
        except ActionError as e:
            return result(e.status, str(e))
        except psutil.AccessDenied:
            return result("needs_admin", "Windows denied access to that process.")
        except psutil.NoSuchProcess:
            return result("failed", "That process is no longer running.")
        return result("success", "Already at that priority; nothing to change." if cur == const else "Ready.",
                      noop=cur == const, target=f"{name} (PID {p.pid}): {_prio_name(cur)} -> {level}",
                      before={"priority": _prio_name(cur)}, planned={"priority": level}, needs_admin=False)

    def apply(self, params):
        p, const, level, name, ct = self._resolve(params)
        try:
            before = p.nice()
            p.nice(const)
            after = p.nice()
        except psutil.AccessDenied:
            raise ActionError("needs_admin", "Windows denied changing this process's priority.")
        except psutil.NoSuchProcess:
            raise ActionError("failed", "The process ended before it could be changed.")
        if after != const:
            try:
                p.nice(before)
            except psutil.Error:
                pass
            raise ActionError("failed", "Verification failed: the priority did not change.")
        return {"target": f"{name} (PID {p.pid})",
                "before": {"pid": p.pid, "create_time": ct, "priority": _prio_name(before), "raw": int(before)},
                "after": {"pid": p.pid, "create_time": ct, "priority": level, "raw": int(after)}}

    def rollback(self, change):
        b, a = change["before"], change["after"]
        try:
            p = psutil.Process(a["pid"])
            if abs(p.create_time() - a["create_time"]) > 1.5:
                raise psutil.NoSuchProcess(a["pid"])
        except psutil.NoSuchProcess:
            return {"after_rollback": {"note": "Process already ended; its priority reset by itself."}}
        try:
            if p.nice() != a["raw"]:
                raise ActionError("unsupported", "Priority was changed by something else since; not touching it.",
                                  rollback_status="not_owned")
            p.nice(b["raw"])
            if p.nice() != b["raw"]:
                raise ActionError("failed", "Could not verify the restored priority.")
        except psutil.AccessDenied:
            raise ActionError("needs_admin", "Windows denied restoring the priority.")
        except psutil.NoSuchProcess:
            return {"after_rollback": {"note": "Process ended during restore."}}
        return {"after_rollback": {"priority": b["priority"]}}


# ----------------------------------------------------------- close one app
class CloseProcessAction(Action):
    key = "close_process"
    meta = {"title": "Close one background app",
            "what": "Asks one selected app to close, the same as clicking its close button (WM_CLOSE).",
            "why": "Frees CPU/RAM used by an app you do not need while gaming.",
            "risks": "Unsaved work in that app may be lost. The app is never force-killed. This cannot be undone by Glomic.",
            "effect": "CPU/RAM headroom", "restart": False, "undo": False, "admin": "sometimes"}

    def _resolve(self, params):
        pid = params.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 4:
            raise ActionError("failed", "Invalid process ID.")
        try:
            p = psutil.Process(pid)
            name, exe, ct = p.name(), p.exe(), p.create_time()
        except psutil.NoSuchProcess:
            raise ActionError("failed", "That process is no longer running.")
        except psutil.AccessDenied:
            raise ActionError("needs_admin", "Windows denied access to that process.")
        if not isinstance(params.get("create_time"), (int, float)) or abs(params["create_time"] - ct) > 1.5:
            raise ActionError("failed", "Process identity changed. Refresh the list and try again.")
        prot, reason = process_monitor.is_protected(name, exe, pid)
        if prot:
            raise ActionError("failed", f"Protected process ({reason}); Glomic will not close it.")
        if permissions.is_mac() and not macos.bundle_id_for_exe(exe):
            raise ActionError("unsupported", f"{name} is not a regular app, so Glomic will not close it on macOS.")
        return p, name

    def info(self, params=None):
        d = super().info(params)
        if permissions.is_mac():
            d["what"] = "Asks one selected app to quit the normal way, the same as choosing Quit (it may show its own save prompt)."
        return d

    def preview(self, params):
        try:
            p, name = self._resolve(params)
        except ActionError as e:
            return result(e.status, str(e))
        return result("success", "Ready. Unsaved work in this app may be lost.", noop=False,
                      target=f"Close {name} (PID {p.pid})", before={"running": True}, planned={"running": False},
                      needs_admin=False, irreversible=True)

    def apply(self, params):
        p, name = self._resolve(params)
        if permissions.is_mac():
            r = macos.quit_app(macos.bundle_id_for_exe(p.exe()))
        else:
            r = runner.run(["taskkill.exe", "/PID", str(p.pid)], timeout=10)
        try:
            p.wait(timeout=8)
        except psutil.TimeoutExpired:
            raise ActionError("partial", f"{name} did not close (it may be asking to save, or has no window). Not force-killed.")
        except psutil.NoSuchProcess:
            pass
        if p.is_running():
            raise ActionError("failed", f"{name} is still running ({(r.stderr or r.error)[:100]}).")
        return {"target": f"{name} (PID {p.pid})", "before": {"running": True}, "after": {"running": False}}

    def rollback(self, change):
        raise ActionError("unsupported", "Closing an app cannot be undone by Glomic. Reopen it yourself.",
                          rollback_status="irreversible")


# --------------------------------------------------------------------- DNS
class DnsAction(Action):
    key = "dns_servers"
    meta = {"title": "Change DNS servers for one adapter",
            "what": "Sets IPv4 DNS servers on one network adapter to a preset you choose.",
            "why": "Some networks have slow DNS resolvers; a different resolver can shorten name lookups (not game ping).",
            "risks": "Wrong DNS can break name resolution; some networks/VPNs require their own DNS. Privacy policy changes with the provider.",
            "effect": "DNS lookup time only", "restart": False, "undo": True, "admin": "yes", "elevatable": True}

    def _resolve(self, params):
        if not (permissions.is_windows() or permissions.is_mac()):
            raise ActionError("unsupported", "DNS changes are only supported on Windows and macOS.")
        idx = params.get("adapter_index")
        try:
            v.as_int(idx, 1, 1_000_000, "adapter index")
        except ValueError as e:
            raise ActionError("failed", str(e))
        if "preset" in params:
            if params["preset"] not in DNS_PRESETS:
                raise ActionError("failed", "Unknown DNS preset.")
            servers = DNS_PRESETS[params["preset"]]
        else:
            try:
                servers = [v.valid_dns_ipv4(s) for s in (params.get("servers") or [])][:2]
            except ValueError as e:
                raise ActionError("failed", str(e))
            if not servers:
                raise ActionError("failed", "Provide a preset or one or two DNS servers.")
        ad = next((a for a in net.list_adapters_ps() if a.get("InterfaceIndex") == idx), None)
        if not ad:
            raise ActionError("failed", "That network adapter was not found.")
        if str(ad.get("Status")).lower() != "up":
            raise ActionError("failed", "That adapter is not connected.")
        return idx, servers, ad

    def preview(self, params):
        try:
            idx, servers, ad = self._resolve(params)
        except ActionError as e:
            return result(e.status, str(e))
        cur = net.get_dns(idx)
        if cur is None:
            return result("failed", "Could not read the adapter's current DNS servers.")
        return result("success", "Already set; nothing to change." if cur == servers else
                      ("Ready. Requires administrator rights." if not permissions.is_admin() else "Ready."),
                      noop=cur == servers, target=f"{ad.get('Name')}: DNS {', '.join(cur) or 'automatic'} -> {', '.join(servers)}",
                      before={"servers": cur, "static": net.is_static_dns(ad.get("InterfaceGuid"))}, planned={"servers": servers},
                      needs_admin=True)

    @staticmethod
    def _run(key, elevate, **args):
        """Run a DNS template. Already admin -> run directly. Otherwise, only if the user asked for it
        (elevate=True), run that one fixed template behind a UAC prompt. The app is never restarted.
        Returns (ok, error_text). Raises ActionError("cancelled") if the user declines the prompt."""
        if permissions.is_mac():
            svc = net.service_for_index(args.get("index"))
            if not svc:
                raise ActionError("failed", "That network service was not found.")
            margs = {"service": svc, **({"servers": args["servers"]} if key == "dns_set" else {})}
            r = macos.run_template(key, elevate=elevate, is_admin=permissions.is_admin(), **margs)
            if r.error == "needs_admin":
                raise ActionError("needs_admin", "Changing DNS needs your password.")
            if r.returncode == macos.UAC_CANCELLED or r.timed_out:
                raise ActionError("cancelled", "Permission was not granted (the macOS password prompt was declined or timed out). Nothing was changed.")
            return r.ok, (r.stderr or r.error)[:200]
        if permissions.is_admin():
            r, _ = powershell.run_template(key, **args)
            return r.ok, (r.stderr or r.error)[:200]
        if not elevate:
            raise ActionError("needs_admin", "Changing DNS needs administrator rights.")
        r = powershell.run_template_elevated(key, **args)
        if r.returncode == powershell.UAC_CANCELLED:
            raise ActionError("cancelled", "Administrator permission was not granted (the Windows prompt was declined). Nothing was changed.")
        if r.timed_out:
            raise ActionError("cancelled", "The Windows permission prompt timed out. Nothing was changed.")
        return r.ok, (r.stderr or r.error)[:200]

    def apply(self, params, elevate=False):
        idx, servers, ad = self._resolve(params)
        if not permissions.is_admin() and not elevate:
            raise ActionError("needs_admin", "Changing DNS needs administrator rights. Use \u201cGrant permission\u201d to approve it with the system prompt.")
        cur = net.get_dns(idx)
        before = {"index": idx, "servers": cur, "static": net.is_static_dns(ad.get("InterfaceGuid")), "adapter": ad.get("Name")}
        ok, err = self._run("dns_set", elevate, index=idx, servers=servers)
        if not ok:
            raise ActionError("failed", "The system rejected the DNS change.", error=err)
        now = net.get_dns(idx)  # independent readback, works without admin
        if now != servers:
            try:
                self._restore(idx, before, elevate)
            except ActionError:
                pass
            raise ActionError("failed", "Verification failed: DNS servers did not match. The previous setting was restored.")
        return {"target": f"{ad.get('Name')} DNS", "before": before, "after": {"index": idx, "servers": now}}

    @classmethod
    def _restore(cls, idx, before, elevate=False):
        if before.get("static") and before.get("servers"):
            ok, _ = cls._run("dns_set", elevate, index=idx, servers=before["servers"][:2])
        else:
            ok, _ = cls._run("dns_reset", elevate, index=idx)
        return ok

    def rollback(self, change, elevate=False):
        idx = change["after"]["index"]
        if net.get_dns(idx) != change["after"]["servers"]:
            raise ActionError("unsupported", "DNS was changed by something else since; not touching it.", rollback_status="not_owned")
        if not permissions.is_admin() and not elevate:
            raise ActionError("needs_admin", "Restoring DNS needs administrator rights.")
        if not self._restore(idx, change["before"], elevate):
            raise ActionError("failed", "The system rejected restoring DNS.")
        expected = change["before"]["servers"] if change["before"].get("static") else None
        now = net.get_dns(idx)
        if expected is not None and now != expected:
            raise ActionError("failed", "Could not verify the restored DNS servers.")
        return {"after_rollback": {"servers": now}}


# ------------------------------------------------------------------ engine
class Optimizer:
    def __init__(self, log, tracker, games, session_id=None, data_dir=None):
        from .game_graphics import GameGraphicsAction
        from .tweaks import WindowsTweakAction
        from .mac_actions import MacPowerAction
        self.log, self.tracker = log, tracker
        self.session_id = session_id or uuid.uuid4().hex[:8]
        self.games = games
        self.actions = {a.key: a for a in (MacPowerAction() if permissions.is_mac() else PowerPlanAction(), GamePriorityAction(games), CloseProcessAction(), DnsAction(),
                                           WindowsTweakAction(games), GameGraphicsAction(games, data_dir))}
        self._lock = threading.Lock()
        self._tokens = {}

    @staticmethod
    def _norm(requests):
        if not isinstance(requests, list) or not 1 <= len(requests) <= MAX_REQUESTS:
            raise ValueError(f"Provide 1 to {MAX_REQUESTS} actions.")
        clean = []
        for r in requests:
            if not isinstance(r, dict) or not isinstance(r.get("key"), str) or not isinstance(r.get("params", {}), dict):
                raise ValueError("Each action needs a key and a params object.")
            if len(json.dumps(r.get("params", {}))) > MAX_PARAM_BYTES:
                raise ValueError("Action parameters are too large.")
            clean.append({"key": r["key"], "params": r.get("params", {})})
        return clean

    @staticmethod
    def _hash(reqs):
        return hashlib.sha256(json.dumps(reqs, sort_keys=True).encode()).hexdigest()

    def preview(self, requests):
        reqs = self._norm(requests)
        items = []
        for r in reqs:
            a = self.actions.get(r["key"])
            if not a:
                items.append({**result("failed", "Unknown action."), "key": r["key"], "info": {}})
                continue
            try:
                pv = a.preview(r["params"])
            except Exception as e:  # never let a preview crash the bridge
                pv = result("failed", f"Preview failed: {type(e).__name__}")
            items.append({**pv, "key": r["key"], "info": a.info(r["params"])})
        token = secrets.token_urlsafe(16)
        self._tokens = {t: x for t, x in self._tokens.items() if x[1] > time.time()}
        self._tokens[token] = (self._hash(reqs), time.time() + 600)
        return result("success", "Review the changes below.", items=items, token=token,
                      admin_now=permissions.is_admin())

    def apply(self, requests, token, owner_plan=None, elevate=False):
        reqs = self._norm(requests)
        tok = self._tokens.pop(token, None) if isinstance(token, str) else None
        if not tok or tok[1] < time.time() or tok[0] != self._hash(reqs):
            return result("failed", "Please review the changes first (the preview expired or the request changed).")
        if not self._lock.acquire(blocking=False):
            return result("failed", "Another optimization is already running.")
        try:
            results = [self._apply_one(r, owner_plan, elevate) for r in reqs]
        finally:
            self._lock.release()
        st = {r["status"] for r in results}
        overall = "success" if st == {"success"} else "failed" if "success" not in st and "partial" not in st else "partial"
        return result(overall, "Finished. Each action's real result is listed.", results=results)

    def _apply_one(self, req, owner_plan, elevate=False):
        key, params = req["key"], req["params"]
        aid = uuid.uuid4().hex[:12]
        a = self.actions.get(key)
        if not a:
            return {**result("failed", "Unknown action."), "key": key, "action_id": aid}

        def done(status, msg, **kw):
            self.log.record("optimizer", a.meta["title"], status, target=kw.get("target", ""), before=kw.get("before"),
                            after=kw.get("after"), error="" if status == "success" else msg, details={"owner_plan": owner_plan},
                            action_id=aid)
            return {**result(status, msg), "key": key, "action_id": aid, "target": kw.get("target", ""),
                    "can_elevate": bool(kw.get("can_elevate")) or (status == "needs_admin" and bool(a.meta.get("elevatable")))}

        try:
            pv = a.preview(params)
            if pv["status"] != "success":
                return done(pv["status"], pv["message"])
            if pv.get("noop"):
                return done("success", "Already in the desired state; nothing was changed.", target=pv.get("target", ""))
            can_elevate = bool(elevate and a.meta.get("elevatable"))
            if pv.get("needs_admin") and not permissions.is_admin() and not can_elevate:
                return done("needs_admin", "This action needs administrator rights. Nothing was changed.", target=pv.get("target", ""),
                            can_elevate=bool(a.meta.get("elevatable")))
            out = a.apply(params, elevate=True) if can_elevate else a.apply(params)
        except ActionError as e:
            return done(e.status, str(e))
        except Exception as e:
            return done("failed", f"Unexpected error: {type(e).__name__}")
        reversible = a.meta["undo"]
        cid = self.tracker.add(key, out["target"], out["before"], out["after"], reversible=reversible,
                               owner_plan=owner_plan, session_id=self.session_id, log_action_id=aid)
        res = done("success", "Applied and verified by reading the setting back." if reversible else
                   "Done and verified. This change cannot be undone by Glomic.",
                   target=out["target"], before=out["before"], after=out["after"])
        res["change_id"] = cid
        res["summary"] = out.get("summary", [])
        return res

    def rollback(self, change_id, elevate=False):
        ch = self.tracker.get(change_id) if isinstance(change_id, str) else None
        if not ch:
            return result("failed", "Unknown change.")
        if ch["status"] != "applied":
            return result("failed", f"This change is '{ch['status']}' and cannot be rolled back.")
        a = self.actions.get(ch["action_key"])
        if not a:
            return result("failed", "Unknown action type.")
        if not self._lock.acquire(blocking=False):
            return result("failed", "Another optimization is already running.")
        try:
            try:
                out = a.rollback(ch, elevate=True) if (elevate and a.meta.get("elevatable")) else a.rollback(ch)
                self.tracker.update(change_id, status="rolled_back")
                self.log.update_rollback(ch["log_action_id"], "rolled_back")
                self.log.record("optimizer", "Rollback: " + a.meta["title"], "success", target=ch["target"],
                                before=ch["after"], after=out.get("after_rollback"), rollback_status="rolled_back")
                return result("success", "Restored and verified.", change_id=change_id)
            except ActionError as e:
                rs = e.data.get("rollback_status") or ("rollback_failed" if e.status not in ("needs_admin", "cancelled") else "applied")
                if rs in ("not_owned", "rollback_failed", "irreversible"):
                    self.tracker.update(change_id, status=rs, note=str(e))
                    self.log.update_rollback(ch["log_action_id"], rs)
                self.log.record("optimizer", "Rollback: " + a.meta["title"], e.status, target=ch["target"], error=str(e),
                                rollback_status=rs)
                return result(e.status, str(e), change_id=change_id, can_elevate=bool(e.status == "needs_admin" and a.meta.get("elevatable")))
        finally:
            self._lock.release()

    def restore_session_priorities(self):
        """On app exit: put back process priorities this session changed (safe, process-scoped)."""
        n = 0
        for ch in self.tracker.list():
            if ch["action_key"] == "game_priority" and ch["status"] == "applied" and ch["session_id"] == self.session_id:
                if self.rollback(ch["id"])["status"] == "success":
                    n += 1
        return n


# ------------------------------------------------------------ recommendations
def mac_login_items(dirs=None):
    """Read-only listing of LaunchAgents (the usual way apps start at login on macOS)."""
    import plistlib
    from pathlib import Path
    out = []
    for scope, d in dirs or (("Current user", Path.home() / "Library" / "LaunchAgents"), ("All users", Path("/Library/LaunchAgents"))):
        try:
            files = sorted(Path(d).glob("*.plist"))[:80]
        except OSError:
            continue
        for f in files:
            try:
                with open(f, "rb") as fh:
                    pl = plistlib.load(fh)
            except (OSError, ValueError):
                continue
            cmd = " ".join(pl.get("ProgramArguments") or [pl.get("Program", "")]) if isinstance(pl, dict) else ""
            out.append({"scope": scope, "name": (pl.get("Label") if isinstance(pl, dict) else None) or f.stem, "command": str(cmd)[:200]})
    return out


def startup_entries():
    """Read-only listing of per-user and machine startup entries."""
    out = []
    if permissions.is_mac():
        return mac_login_items()
    if not permissions.is_windows():
        return out
    try:
        import winreg
        for hive, label in ((winreg.HKEY_CURRENT_USER, "Current user"), (winreg.HKEY_LOCAL_MACHINE, "All users")):
            try:
                with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                    i = 0
                    while True:
                        try:
                            name, val, _ = winreg.EnumValue(k, i)
                        except OSError:
                            break
                        out.append({"scope": label, "name": name, "command": str(val)[:200]})
                        i += 1
            except OSError:
                continue
    except ImportError:
        pass
    return out


def game_mode_state():
    if not permissions.is_windows():
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar") as k:
            val, _ = winreg.QueryValueEx(k, "AutoGameModeEnabled")
            return "on" if val else "off"
    except OSError:
        return "default"


def analyze(system_disk=None, games=None):
    """Read-only scan. Every finding says what it is based on; nothing is changed."""
    wi = permissions.windows_info()
    findings = []
    cur = power.active_scheme()
    if permissions.is_mac():
        st = macos.power_state()
        if st["supported"]:
            on = st["low_power"]
            findings.append({"id": "power", "title": f"Low Power Mode: {'on' if on else 'off'}", "severity": "suggest" if on else "info",
                             "detail": "Low Power Mode lowers CPU/GPU performance to save energy. Turning it off is optional and reversible (macOS asks for your password).",
                             "action": {"key": "power_plan", "params": {"target": "high_performance"}} if on else None})
        else:
            findings.append({"id": "power", "title": "Low Power Mode: not available on this Mac", "severity": "info",
                             "detail": "pmset did not report Low Power Mode for this Mac.", "action": None})
    elif cur:
        k = power.key_for_guid(cur["guid"])
        findings.append({"id": "power", "title": f"Power plan: {cur['name'] or cur['guid']}", "severity": "suggest" if k in ("balanced", "power_saver") else "info",
                         "detail": "Windows power plans can limit CPU boost behaviour. Switching is optional and reversible.",
                         "action": {"key": "power_plan", "params": {"target": "high_performance"}} if k != "high_performance" else None})
    elif permissions.is_windows():
        findings.append({"id": "power", "title": "Power plan: unavailable", "severity": "info", "detail": "powercfg did not return the active plan.", "action": None})
    procs = [p for p in process_monitor.list_processes("memory", 40)
             if p["memory_bytes"] > 500 * 1024 ** 2 or (p["cpu_percent"] or 0) >= 5]
    findings.append({"id": "procs", "title": f"{len(procs)} background process(es) using notable CPU/RAM",
                     "severity": "suggest" if procs else "info", "detail": "Review them in the Background apps list. Nothing is closed automatically.",
                     "action": None, "processes": procs[:10]})
    st = startup_entries()
    findings.append({"id": "startup", "title": f"{len(st)} startup entr{'y' if len(st) == 1 else 'ies'} found" if (permissions.is_windows() or permissions.is_mac()) else "Startup items: unavailable",
                     "severity": "info", "detail": ("Read-only list from LaunchAgents. Manage them in System Settings > General > Login Items." if permissions.is_mac()
                                                    else "Read-only list from the Run registry keys. Manage them in Windows Settings > Apps > Startup."),
                     "startup": st[:30], "settings_page": "startup_apps", "action": None})
    if system_disk:
        pct = 100 * system_disk["free"] / system_disk["total"]
        findings.append({"id": "disk", "title": f"{'Startup disk' if permissions.is_mac() else 'System drive'} {pct:.0f}% free", "severity": "warn" if pct < 15 else "info",
                         "detail": "Low free space can slow installs and shader caching. Use the Storage tab to review safe cleanup.", "action": None, "link": "storage"})
    gm = game_mode_state()
    if gm:
        findings.append({"id": "gamemode", "title": f"Windows Game Mode: {gm}", "severity": "info",
                         "detail": "Glomic does not edit this setting. You can review it in Windows Settings.", "settings_page": "game_mode", "action": None})
    from .tweaks import recommendations
    findings.extend(recommendations(games))
    for f in findings:  # the power-plan suggestion is part of the one-click Optimize set
        f.setdefault("recommended", bool(f.get("action")) and f.get("severity") == "suggest")
    return {"findings": findings, "os": wi}
