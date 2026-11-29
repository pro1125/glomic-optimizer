import pytest, psutil
from backend import optimizer, permissions, power, process_monitor
from backend.optimizer import GamePriorityAction
from conftest import FakeGames, FakePower

REQ = [{"key": "power_plan", "params": {"target": "high_performance"}}]


def do_apply(e, reqs=REQ):
    pv = e.opt.preview(reqs)
    return e.opt.apply(reqs, pv["token"])


def test_apply_requires_preview_token(env):
    assert env.opt.apply(REQ, "bogus")["status"] == "failed"
    assert env.fp.active == power.GUIDS["balanced"]


def test_token_bound_to_exact_request_and_single_use(env):
    pv = env.opt.preview(REQ)
    other = [{"key": "power_plan", "params": {"target": "power_saver"}}]
    assert env.opt.apply(other, pv["token"])["status"] == "failed"
    pv = env.opt.preview(REQ)
    assert env.opt.apply(REQ, pv["token"])["status"] == "success"
    assert env.opt.apply(REQ, pv["token"])["status"] == "failed"


def test_power_plan_applied_verified_logged_tracked(env):
    r = do_apply(env)
    assert r["status"] == "success"
    assert env.fp.active == power.GUIDS["high_performance"]
    ch = env.tr.list()
    assert len(ch) == 1 and ch[0]["status"] == "applied"
    assert ch[0]["before"]["guid"] == power.GUIDS["balanced"]
    rows = env.log.query(category="optimizer")
    assert rows and rows[0]["status"] == "success"


def test_failed_verification_restores_and_reports_failure(env):
    env.fp.ignore_set = True
    r = do_apply(env)
    assert r["status"] == "failed"
    assert env.tr.list() == []
    assert env.log.query(status="failed")


def test_command_failure_is_failure_not_success(env):
    env.fp.fail_set = True
    r = do_apply(env)
    assert r["results"][0]["status"] == "failed"
    assert env.tr.list() == []


def test_noop_changes_nothing(env):
    env.fp.active = power.GUIDS["high_performance"]
    r = do_apply(env)
    assert r["results"][0]["status"] == "success" and "nothing was changed" in r["results"][0]["message"]
    assert env.tr.list() == []
    assert not any(c[1] == "/setactive" for c in env.fp.calls)


def test_rollback_restores_and_verifies(env):
    cid = do_apply(env)["results"][0]["change_id"]
    r = env.opt.rollback(cid)
    assert r["status"] == "success"
    assert env.fp.active == power.GUIDS["balanced"]
    assert env.tr.get(cid)["status"] == "rolled_back"
    assert env.opt.rollback(cid)["status"] == "failed"  # cannot roll back twice


def test_rollback_refuses_if_changed_by_someone_else(env):
    cid = do_apply(env)["results"][0]["change_id"]
    env.fp.active = power.GUIDS["power_saver"]
    r = env.opt.rollback(cid)
    assert r["status"] == "unsupported"
    assert env.fp.active == power.GUIDS["power_saver"]
    assert env.tr.get(cid)["status"] == "not_owned"


def test_unknown_action_and_bad_input_rejected(env):
    pv = env.opt.preview([{"key": "format_disk", "params": {}}])
    assert pv["items"][0]["status"] == "failed"
    with pytest.raises(ValueError):
        env.opt.preview([])
    with pytest.raises(ValueError):
        env.opt.preview([{"key": "power_plan", "params": "x"}])
    with pytest.raises(ValueError):
        env.opt.preview([{"key": "power_plan", "params": {"target": "x" * 5000}}])
    bad = env.opt.preview([{"key": "power_plan", "params": {"target": "'; rm -rf /"}}])
    assert bad["items"][0]["status"] == "failed"


def test_unsupported_off_windows(env):
    env.mp.setattr(permissions, "is_windows", lambda: False)
    assert env.opt.preview(REQ)["items"][0]["status"] == "unsupported"


def test_dns_needs_admin(env):
    env.mp.setattr(optimizer.net, "list_adapters_ps", lambda: [{"InterfaceIndex": 5, "Name": "Ethernet", "Status": "Up", "InterfaceGuid": "{x}"}])
    env.mp.setattr(optimizer.net, "get_dns", lambda i: ["192.168.1.1"])
    env.mp.setattr(optimizer.net, "is_static_dns", lambda g: False)
    env.mp.setattr(permissions, "is_admin", lambda: False)
    req = [{"key": "dns_servers", "params": {"adapter_index": 5, "preset": "cloudflare"}}]
    r = env.opt.apply(req, env.opt.preview(req)["token"])
    assert r["results"][0]["status"] == "needs_admin"
    assert env.tr.list() == []


def test_dns_rejects_bad_servers(env):
    env.mp.setattr(optimizer.net, "list_adapters_ps", lambda: [{"InterfaceIndex": 5, "Name": "E", "Status": "Up", "InterfaceGuid": "{x}"}])
    for bad in (["127.0.0.1"], ["0.0.0.0"], ["not-an-ip"], ["1.1.1.1; calc"]):
        pv = env.opt.preview([{"key": "dns_servers", "params": {"adapter_index": 5, "servers": bad}}])
        assert pv["items"][0]["status"] == "failed"


# ---- process priority / close ----
class FakeProc:
    def __init__(self, pid=1234, name="game.exe", exe="C:\\Games\\game.exe", nice=32, ct=1000.0, deny=False):
        self.pid, self._name, self._exe, self._nice, self._ct, self.deny = pid, name, exe, nice, ct, deny
    def name(self): return self._name
    def exe(self): return self._exe
    def create_time(self): return self._ct
    def nice(self, v=None):
        if self.deny and v is not None: raise psutil.AccessDenied()
        if v is None: return self._nice
        self._nice = v


@pytest.fixture
def prio(env, monkeypatch):
    monkeypatch.setattr(psutil, "NORMAL_PRIORITY_CLASS", 32, raising=False)
    monkeypatch.setattr(psutil, "ABOVE_NORMAL_PRIORITY_CLASS", 32768, raising=False)
    p = FakeProc()
    monkeypatch.setattr(psutil, "Process", lambda pid: p if pid == 1234 else (_ for _ in ()).throw(psutil.NoSuchProcess(pid)))
    return p


def prio_req(**kw):
    params = {"pid": 1234, "create_time": 1000.0, "level": "above_normal"}; params.update(kw)
    return [{"key": "game_priority", "params": params}]


def test_priority_apply_and_rollback(env, prio):
    r = do_apply(env, prio_req())
    assert r["results"][0]["status"] == "success" and prio._nice == 32768
    cid = r["results"][0]["change_id"]
    assert env.opt.rollback(cid)["status"] == "success" and prio._nice == 32


def test_priority_never_allows_realtime_or_high(env, prio):
    for lvl in ("realtime", "high", "REALTIME_PRIORITY_CLASS"):
        assert env.opt.preview(prio_req(level=lvl))["items"][0]["status"] == "failed"


def test_priority_rejects_reused_pid(env, prio):
    assert env.opt.preview(prio_req(create_time=5.0))["items"][0]["status"] == "failed"


def test_priority_rejects_unknown_game_and_protected(env, prio):
    env.opt.actions["game_priority"].games = FakeGames(known=False)
    assert "not one of your" in env.opt.preview(prio_req())["items"][0]["message"]
    env.opt.actions["game_priority"].games = FakeGames()
    prio._name = "MsMpEng.exe"
    assert "Protected" in env.opt.preview(prio_req())["items"][0]["message"]


def test_priority_access_denied_is_needs_admin(env, prio):
    prio.deny = True
    r = do_apply(env, prio_req())
    assert r["results"][0]["status"] == "needs_admin" and env.tr.list() == []


def test_priority_rollback_when_process_gone(env, prio, monkeypatch):
    cid = do_apply(env, prio_req())["results"][0]["change_id"]
    monkeypatch.setattr(psutil, "Process", lambda pid: (_ for _ in ()).throw(psutil.NoSuchProcess(pid)))
    assert env.opt.rollback(cid)["status"] == "success"


def test_protected_rules():
    for n, e in (("lsass.exe", ""), ("MsMpEng.exe", ""), ("EasyAntiCheat.exe", ""), ("avastsvc.exe", ""), ("x.exe", "C:\\Program Files\\Kaspersky\\x.exe")):
        assert process_monitor.is_protected(n, e, 4000)[0], n
    assert process_monitor.is_protected("chrome.exe", "C:\\x\\chrome.exe", 4000) == (False, "")
    assert process_monitor.is_protected("anything.exe", "", 4)[0]


def test_close_refuses_protected_and_stale(env, monkeypatch):
    p = FakeProc(name="avgsvc.exe", exe="C:\\avg\\avgsvc.exe")
    monkeypatch.setattr(psutil, "Process", lambda pid: p)
    r = env.opt.preview([{"key": "close_process", "params": {"pid": 1234, "create_time": 1000.0}}])
    assert r["items"][0]["status"] == "failed"
    p2 = FakeProc(name="notes.exe", exe="C:\\apps\\notes.exe")
    monkeypatch.setattr(psutil, "Process", lambda pid: p2)
    r = env.opt.preview([{"key": "close_process", "params": {"pid": 1234, "create_time": 1.0}}])
    assert r["items"][0]["status"] == "failed"


def test_concurrent_operations_blocked(env):
    pv = env.opt.preview(REQ)
    assert env.opt._lock.acquire(blocking=False)
    try:
        assert env.opt.apply(REQ, pv["token"])["status"] == "failed"
    finally:
        env.opt._lock.release()


# ---- grant administrator permission on demand (UAC prompt, app stays open) ----
class FakeDns:
    """Simulates adapter DNS state plus the elevated helper, so the UAC path is testable on any OS."""
    def __init__(self, env, declined=False, ignore=False):
        self.servers, self.declined, self.ignore, self.elevated_calls = ["192.168.1.1"], declined, ignore, []
        env.mp.setattr(optimizer.net, "list_adapters_ps", lambda: [{"InterfaceIndex": 5, "Name": "Ethernet", "Status": "Up", "InterfaceGuid": "{x}"}])
        env.mp.setattr(optimizer.net, "get_dns", lambda i: list(self.servers))
        env.mp.setattr(optimizer.net, "is_static_dns", lambda g: True)
        env.mp.setattr(permissions, "is_admin", lambda: False)
        env.mp.setattr(optimizer.powershell, "run_template_elevated", self.elevated)

    def elevated(self, key, timeout=120, **args):
        self.elevated_calls.append((key, args))
        if self.declined:
            return optimizer.runner.RunResult(optimizer.powershell.UAC_CANCELLED)
        if not self.ignore and key == "dns_set":
            self.servers = list(args["servers"])
        return optimizer.runner.RunResult(0)


DNS_REQ = [{"key": "dns_servers", "params": {"adapter_index": 5, "preset": "cloudflare"}}]


def test_dns_without_grant_reports_needs_admin_and_offers_elevation(env):
    f = FakeDns(env)
    r = env.opt.apply(DNS_REQ, env.opt.preview(DNS_REQ)["token"])  # elevate defaults to False
    item = r["results"][0]
    assert item["status"] == "needs_admin" and item["can_elevate"] is True
    assert f.elevated_calls == [] and env.tr.list() == []  # no UAC prompt unless the user asked for it


def test_dns_apply_with_grant_runs_one_elevated_step_and_is_tracked(env):
    f = FakeDns(env)
    pv = env.opt.preview(DNS_REQ)
    assert pv["admin_now"] is False and pv["items"][0]["needs_admin"] is True and pv["items"][0]["info"]["elevatable"] is True
    r = env.opt.apply(DNS_REQ, pv["token"], elevate=True)
    assert r["results"][0]["status"] == "success"
    assert f.elevated_calls == [("dns_set", {"index": 5, "servers": ["1.1.1.1", "1.0.0.1"]})]
    ch = env.tr.list()
    assert len(ch) == 1 and ch[0]["status"] == "applied" and f.servers == ["1.1.1.1", "1.0.0.1"]


def test_dns_uac_declined_is_cancelled_and_changes_nothing(env):
    f = FakeDns(env, declined=True)
    r = env.opt.apply(DNS_REQ, env.opt.preview(DNS_REQ)["token"], elevate=True)
    assert r["results"][0]["status"] == "cancelled"
    assert env.tr.list() == [] and f.servers == ["192.168.1.1"]


def test_dns_elevated_change_that_fails_verification_is_restored(env):
    f = FakeDns(env, ignore=True)  # elevated step "succeeds" but the setting does not change
    r = env.opt.apply(DNS_REQ, env.opt.preview(DNS_REQ)["token"], elevate=True)
    assert r["results"][0]["status"] == "failed" and env.tr.list() == []


def test_dns_rollback_needs_grant_then_works_with_it(env):
    f = FakeDns(env)
    env.opt.apply(DNS_REQ, env.opt.preview(DNS_REQ)["token"], elevate=True)
    cid = env.tr.list()[0]["id"]
    plain = env.opt.rollback(cid)
    assert plain["status"] == "needs_admin" and plain["can_elevate"] is True
    assert env.tr.get(cid)["status"] == "applied"  # still restorable
    ok = env.opt.rollback(cid, elevate=True)
    assert ok["status"] == "success" and f.servers == ["192.168.1.1"]
    assert env.tr.get(cid)["status"] == "rolled_back"


def test_dns_rollback_uac_declined_keeps_change_restorable(env):
    f = FakeDns(env)
    env.opt.apply(DNS_REQ, env.opt.preview(DNS_REQ)["token"], elevate=True)
    cid = env.tr.list()[0]["id"]
    f.declined = True
    r = env.opt.rollback(cid, elevate=True)
    assert r["status"] == "cancelled" and env.tr.get(cid)["status"] == "applied"


def test_elevate_flag_never_applies_to_non_elevatable_actions(env):
    env.mp.setattr(permissions, "is_admin", lambda: False)
    pv = env.opt.preview(REQ)
    assert env.opt.apply(REQ, pv["token"], elevate=True)["results"][0]["status"] == "success"  # power plan: no admin anyway


def test_elevated_wrapper_only_allows_fixed_dns_templates():
    from backend import powershell
    import base64, re
    for bad in ("cpu_name", "gpus", "adapters", "dns_get", "nonsense"):
        with pytest.raises(ValueError): powershell.build_elevated_wrapper(bad)
    with pytest.raises(ValueError): powershell.build_elevated_wrapper("dns_set", index=5, servers=["1.1.1.1; calc"])
    w = powershell.build_elevated_wrapper("dns_set", index=5, servers=["1.1.1.1", "1.0.0.1"])
    assert "-Verb RunAs" in w and "exit 1223" in w
    inner = base64.b64decode(re.search(r"'-EncodedCommand','([A-Za-z0-9+/=]+)'", w).group(1)).decode("utf-16-le")
    assert "Set-DnsClientServerAddress -InterfaceIndex 5 -ServerAddresses '1.1.1.1','1.0.0.1'" in inner
    assert "calc" not in inner


def test_elevated_runner_uses_allowlisted_powershell_only(env):
    from backend import powershell
    seen = []
    env.mp.setattr(optimizer.runner, "run", lambda args, timeout=15: (seen.append((args, timeout)), optimizer.runner.RunResult(0))[1])
    powershell.run_template_elevated("dns_reset", index=5)
    args, timeout = seen[0]
    assert args[0] == "powershell.exe" and "-Command" in args and timeout >= 60
