"""Disk picker, Optimize tweaks, game graphics finder, plans and the optional online account."""
import json, os, time
import pytest
from backend import account, game_discovery, game_graphics, optimizer, permissions, plans, regstore, secure_store, storage_scan, tweaks
from backend.bridge import Bridge, EXPOSED


# ---------------------------------------------------------------- fakes
class FakeReg:
    """In-memory stand-in for HKCU so every code path is testable on any OS."""
    def __init__(self, mp, unity=None, fail_write=False, ignore_write=False):
        self.d, self.unity, self.fail_write, self.ignore_write, self.writes = {}, unity or [], fail_write, ignore_write, []
        mp.setattr(regstore, "read", self.read); mp.setattr(regstore, "write", self.write)
        mp.setattr(regstore, "delete", self.delete); mp.setattr(regstore, "unity_quality_values", lambda limit_keys=800: [dict(u) for u in self.unity])
    def read(self, p, n): return dict(self.d[(p, n)]) if (p, n) in self.d else None
    def write(self, p, n, k, v):
        if self.fail_write: raise regstore.RegError("denied")
        self.writes.append((p, n, v))
        if not self.ignore_write: self.d[(p, n)] = {"kind": k, "value": v}
        for u in self.unity:
            if (u["path"], u["name"]) == (p, n): u["value"] = v
    def delete(self, p, n): self.d.pop((p, n), None)


class Games:
    def __init__(self, games, running=()):
        self._g, self._run = {g["id"]: g for g in games}, set(running)
    def get(self, gid): return self._g.get(gid)
    def games(self): return list(self._g.values())
    def exe_is_known(self, exe): return True
    def with_status(self): return [{**g, "running": g["id"] in self._run} for g in self._g.values()]


@pytest.fixture
def winenv(env):
    env.mp.setattr(permissions, "is_windows", lambda: True)
    return env


def run(e, reqs, **kw):
    pv = e.opt.preview(reqs)
    return pv, e.opt.apply(reqs, pv["token"], **kw)


# ---------------------------------------------------------------- Windows tweaks (Optimize button)
GM = [{"key": "windows_tweak", "params": {"tweak": "game_mode"}}]
DVR = [{"key": "windows_tweak", "params": {"tweak": "game_dvr_off"}}]


def test_tweak_preview_shows_exact_before_after_and_needs_no_admin(winenv):
    FakeReg(winenv.mp)
    item = winenv.opt.preview(GM)["items"][0]
    assert item["status"] == "success" and item["needs_admin"] is False
    assert item["lines"] == ["HKCU\\Software\\Microsoft\\GameBar\\AutoGameModeEnabled: not set \u2192 1"]
    assert item["info"]["title"] == "Turn on Windows Game Mode"


def test_tweak_apply_verifies_tracks_and_reports_what_changed(winenv):
    reg = FakeReg(winenv.mp)
    reg.d[(r"System\GameConfigStore", "GameDVR_Enabled")] = {"kind": "dword", "value": 1}
    _, r = run(winenv, DVR)
    res = r["results"][0]
    assert res["status"] == "success"
    assert res["summary"] == ["HKCU\\System\\GameConfigStore\\GameDVR_Enabled: 1 \u2192 0",
                              "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\GameDVR\\AppCaptureEnabled: not set \u2192 0"]
    assert reg.d[(r"System\GameConfigStore", "GameDVR_Enabled")]["value"] == 0
    assert len(winenv.tr.list()) == 1 and winenv.log.query(category="optimizer")


def test_tweak_rollback_restores_old_value_and_removes_new_ones(winenv):
    reg = FakeReg(winenv.mp)
    reg.d[(r"System\GameConfigStore", "GameDVR_Enabled")] = {"kind": "dword", "value": 1}
    run(winenv, DVR)
    cid = winenv.tr.list()[0]["id"]
    assert winenv.opt.rollback(cid)["status"] == "success"
    assert reg.d[(r"System\GameConfigStore", "GameDVR_Enabled")]["value"] == 1
    assert (r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled") not in reg.d


def test_tweak_rollback_refuses_when_changed_by_something_else(winenv):
    reg = FakeReg(winenv.mp)
    run(winenv, GM)
    reg.d[(r"Software\Microsoft\GameBar", "AutoGameModeEnabled")]["value"] = 0
    r = winenv.opt.rollback(winenv.tr.list()[0]["id"])
    assert r["status"] == "unsupported" and winenv.tr.get(winenv.tr.list()[0]["id"])["status"] == "not_owned"


def test_tweak_already_set_is_a_noop(winenv):
    reg = FakeReg(winenv.mp)
    reg.d[(r"Software\Microsoft\GameBar", "AutoGameModeEnabled")] = {"kind": "dword", "value": 1}
    _, r = run(winenv, GM)
    assert r["results"][0]["status"] == "success" and winenv.tr.list() == [] and reg.writes == []


def test_tweak_verification_failure_restores_and_tracks_nothing(winenv):
    FakeReg(winenv.mp, ignore_write=True)
    _, r = run(winenv, DVR)
    assert r["results"][0]["status"] == "failed" and winenv.tr.list() == []


def test_tweak_write_denied_is_reported(winenv):
    FakeReg(winenv.mp, fail_write=True)
    assert run(winenv, GM)[1]["results"][0]["status"] == "failed"


def test_tweak_unknown_id_and_off_windows(winenv):
    FakeReg(winenv.mp)
    assert winenv.opt.preview([{"key": "windows_tweak", "params": {"tweak": "../../evil"}}])["items"][0]["status"] == "failed"
    winenv.mp.setattr(permissions, "is_windows", lambda: False)
    assert winenv.opt.preview(GM)["items"][0]["status"] == "unsupported"


def test_gpu_preference_only_for_library_game_with_real_exe(winenv, tmp_path):
    reg = FakeReg(winenv.mp)
    exe = tmp_path / "Game.exe"; exe.write_bytes(b"MZ")
    g = {"id": "g1", "name": "Cool Game", "exe": str(exe), "install_dir": str(tmp_path), "source": "manual"}
    winenv.opt.actions["windows_tweak"]._games = Games([g])
    req = [{"key": "windows_tweak", "params": {"tweak": "gpu_high_perf", "game_id": "g1"}}]
    assert run(winenv, req)[1]["results"][0]["status"] == "success"
    assert reg.d[(tweaks.GPU_PREF_PATH, os.path.realpath(str(exe)))] == {"kind": "sz", "value": "GpuPreference=2;"}
    bad = [{"key": "windows_tweak", "params": {"tweak": "gpu_high_perf", "game_id": "nope"}}]
    assert winenv.opt.preview(bad)["items"][0]["status"] == "failed"


def test_analyze_recommends_only_settings_not_already_applied(winenv):
    reg = FakeReg(winenv.mp)
    f = {x["id"]: x for x in tweaks.recommendations([])}
    assert set(f) == {"tweak:game_mode", "tweak:game_dvr_off", "tweak:transparency_off"}
    assert f["tweak:game_mode"]["recommended"] and not f["tweak:transparency_off"]["recommended"]
    reg.d[(r"Software\Microsoft\GameBar", "AutoGameModeEnabled")] = {"kind": "dword", "value": 1}
    assert "tweak:game_mode" not in {x["id"] for x in tweaks.recommendations([])}


# ---------------------------------------------------------------- game graphics (Plans)
UE_INI = ("\ufeff[ScalabilityGroups]\r\nsg.ResolutionQuality=100.000000\r\nsg.ViewDistanceQuality=3\r\nsg.ShadowQuality=3\r\n"
          "sg.TextureQuality=3\r\nsg.EffectsQuality=0\r\nsg.PostProcessQuality=4\r\n\r\n[Other]\r\nsg.ShadowQuality=9\r\nName=Keep\r\n")


def ue_setup(tmp_path, running=False):
    ini = tmp_path / "FortniteGame" / "Saved" / "Config" / "WindowsClient" / "GameUserSettings.ini"
    ini.parent.mkdir(parents=True)
    ini.write_bytes(UE_INI.encode("utf-8"))
    g = {"id": "g1", "name": "Fortnite", "exe": "", "install_dir": str(tmp_path / "x"), "source": "epic"}
    return ini, g, game_graphics.GameGraphicsAction(Games([g], ["g1"] if running else []), data_dir=str(tmp_path / "data"), local_appdata=str(tmp_path))


def test_unreal_finder_matches_library_game_and_ignores_others(winenv, tmp_path):
    ini, g, _ = ue_setup(tmp_path)
    (tmp_path / "Microsoft" / "Saved" / "Config" / "Windows").mkdir(parents=True)
    (tmp_path / "Microsoft" / "Saved" / "Config" / "Windows" / "GameUserSettings.ini").write_text("[x]")
    found = game_graphics.find_unreal([g], str(tmp_path))
    assert [f["path"] for f in found] == [str(ini)]


def test_unreal_plan_only_lowers_known_keys_and_skips_view_distance(winenv, tmp_path):
    ini, g, a = ue_setup(tmp_path)
    ch = {k: (o, n) for k, o, n in game_graphics.plan_unreal(UE_INI)}
    assert ch == {"sg.ShadowQuality": (3, 1), "sg.TextureQuality": (3, 2), "sg.PostProcessQuality": (4, 1)}
    pv = a.preview({"game_id": "g1"})
    assert pv["status"] == "success" and len(pv["lines"]) == 3


def test_unreal_apply_edits_in_place_backs_up_and_verifies(winenv, tmp_path):
    ini, g, a = ue_setup(tmp_path)
    out = a.apply({"game_id": "g1"})
    new = ini.read_bytes().decode("utf-8")
    assert new.startswith("\ufeff") and "\r\n" in new and "Name=Keep" in new and "sg.ShadowQuality=9" in new  # other section untouched
    assert "sg.ShadowQuality=1" in new and "sg.ViewDistanceQuality=3" in new and "sg.ResolutionQuality=100.000000" in new
    backups = list((tmp_path / "data" / "graphics_backups").rglob("GameUserSettings.ini"))
    assert len(backups) == 1 and backups[0].read_bytes().decode("utf-8") == UE_INI
    assert len(out["summary"]) == 3


def test_unreal_rollback_restores_only_what_it_changed(winenv, tmp_path):
    ini, g, a = ue_setup(tmp_path)
    out = a.apply({"game_id": "g1"})
    ini.write_bytes(ini.read_bytes().replace(b"sg.TextureQuality=2", b"sg.TextureQuality=0"))  # user changed one key since
    a.rollback({"after": out["after"]})
    t = ini.read_bytes().decode("utf-8")
    assert "sg.ShadowQuality=3" in t and "sg.PostProcessQuality=4" in t and "sg.TextureQuality=0" in t


def test_unreal_rollback_not_owned_when_nothing_matches(winenv, tmp_path):
    ini, g, a = ue_setup(tmp_path)
    out = a.apply({"game_id": "g1"})
    ini.write_bytes(UE_INI.replace("sg.", "sg.").encode("utf-8").replace(b"=3", b"=0").replace(b"=4", b"=0"))
    with pytest.raises(optimizer.ActionError) as e:
        a.rollback({"after": out["after"]})
    assert e.value.data["rollback_status"] == "not_owned"


def test_graphics_refuses_running_game_and_unknown_game(winenv, tmp_path):
    _, g, a = ue_setup(tmp_path, running=True)
    r = a.preview({"game_id": "g1"})
    assert r["status"] == "failed" and "Close Fortnite" in r["message"]
    assert a.preview({"game_id": "zzz"})["status"] == "failed"
    assert a.preview({"game_id": 5})["status"] == "failed"


def test_graphics_unsupported_game_explains_why(winenv, tmp_path):
    g = {"id": "g2", "name": "Some Indie", "exe": "", "install_dir": "", "source": "manual"}
    winenv.mp.setattr(regstore, "unity_quality_values", lambda limit_keys=800: [])
    a = game_graphics.GameGraphicsAction(Games([g]), data_dir=str(tmp_path), local_appdata=str(tmp_path))
    r = a.preview({"game_id": "g2"})
    assert r["status"] == "unsupported" and "Unreal" in r["message"]


def test_utf16_ini_is_refused_not_corrupted(winenv, tmp_path):
    ini, g, a = ue_setup(tmp_path)
    ini.write_bytes(UE_INI.encode("utf-16"))
    assert a.preview({"game_id": "g1"})["status"] in ("unsupported", "failed")
    assert ini.read_bytes() == UE_INI.encode("utf-16")


def test_unity_quality_lowered_by_one_and_restored(winenv, tmp_path):
    reg = FakeReg(winenv.mp, unity=[{"path": r"Software\Acme\Space Miner", "name": "UnityGraphicsQuality_h1669003810", "company": "Acme", "product": "Space Miner", "value": 4}])
    g = {"id": "g3", "name": "Space Miner", "exe": "", "install_dir": "", "source": "manual"}
    a = game_graphics.GameGraphicsAction(Games([g]), data_dir=str(tmp_path), local_appdata=str(tmp_path / "none"))
    out = a.apply({"game_id": "g3"})
    assert reg.unity[0]["value"] == 3
    a.rollback({"after": out["after"]})
    assert reg.unity[0]["value"] == 4


def test_unity_never_goes_below_zero(winenv, tmp_path):
    FakeReg(winenv.mp, unity=[{"path": r"Software\Acme\Space Miner", "name": "UnityGraphicsQuality_h1", "company": "Acme", "product": "Space Miner", "value": 0}])
    g = {"id": "g3", "name": "Space Miner", "exe": "", "install_dir": "", "source": "manual"}
    a = game_graphics.GameGraphicsAction(Games([g]), data_dir=str(tmp_path), local_appdata=str(tmp_path / "none"))
    assert a.preview({"game_id": "g3"})["noop"] is True


def test_engine_runs_game_graphics_end_to_end(winenv, tmp_path):
    ini, g, a = ue_setup(tmp_path)
    winenv.opt.actions["game_graphics"] = a
    req = [{"key": "game_graphics", "params": {"game_id": "g1"}}]
    pv, r = run(winenv, req)
    assert pv["items"][0]["lines"] and r["results"][0]["status"] == "success" and r["results"][0]["summary"]
    cid = winenv.tr.list()[0]["id"]
    assert winenv.opt.rollback(cid)["status"] == "success"
    assert ini.read_bytes().decode("utf-8") == UE_INI


# ---------------------------------------------------------------- plans
def test_plans_accept_game_graphics_and_skip_running_games(tmp_path):
    class G:
        def __init__(self, running): self.running = running
        def with_status(self): return [{"id": "g1", "name": "Game", "running": self.running, "pid": 1, "create_time": 1.0}]
    s = plans.PlanStore(tmp_path / "p.json", G(False))
    s.save_plan("custom", [{"key": "game_graphics", "params": {"game_id": "g1", "evil": "x"}}])
    assert s.get()["plans"]["custom"]["actions"] == [{"key": "game_graphics", "params": {"game_id": "g1"}}]
    assert s.requests_for("custom")["requests"] == [{"key": "game_graphics", "params": {"game_id": "g1"}}]
    s2 = plans.PlanStore(tmp_path / "p.json", G(True))
    r = s2.requests_for("custom")
    assert r["requests"] == [] and "running" in r["skipped"][0]["reason"]
    for bad in ({"game_id": ""}, {"game_id": 3}, {}):
        with pytest.raises(ValueError): s.save_plan("custom", [{"key": "game_graphics", "params": bad}])


# ---------------------------------------------------------------- storage: choose a disk
def test_list_disks_has_usage_and_a_system_disk():
    d = storage_scan.StorageScanner().list_disks()
    assert d and all({"drive", "total", "free", "used", "is_system"} <= set(x) for x in d) and any(x["is_system"] for x in d)


def test_scan_rejects_disk_not_in_list_and_accepts_listed_one():
    sc = storage_scan.StorageScanner()
    with pytest.raises(ValueError): sc.scan(drive="Z:\\definitely-not-a-disk")
    d = sc.list_disks()[0]["drive"]
    assert sc.scan(drive=d)["disk"]["drive"] == d


def test_other_disk_scans_only_its_own_categories_and_cleans_them(tmp_path, monkeypatch):
    monkeypatch.setattr(permissions, "is_windows", lambda: True)
    root = tmp_path / "Temp"; root.mkdir()
    old = time.time() - 72 * 3600
    for i in range(2):
        f = root / f"a{i}.tmp"; f.write_bytes(b"x" * 50); os.utime(f, (old, old))
    monkeypatch.setattr(storage_scan, "_drive_of", lambda p: "sys" if str(p).startswith("SYSTEM-DISK") else "data")  # works on any OS
    monkeypatch.setattr(game_discovery, "steam_library_dirs", lambda root=None: [])  # ignore this PC's real Steam libraries
    sc = storage_scan.StorageScanner()
    monkeypatch.setattr(sc, "list_disks", lambda: [{"drive": str(tmp_path)}])
    monkeypatch.setattr(sc, "_system_drive", lambda: "SYSTEM-DISK")
    r = sc.scan(drive=str(tmp_path))
    assert set(r["categories"]) == {"drive_temp", "steam_shader_cache"}
    assert r["categories"]["drive_temp"]["files"] == 2 and r["categories"]["drive_temp"]["bytes"] == 100
    out = sc.cleanup(r["scan_id"], ["drive_temp"])
    assert out["bytes_freed"] == 100 and not list(root.iterdir())


# ---------------------------------------------------------------- online account
class FakeServer:
    def __init__(self): self.calls, self.fail = [], None
    def __call__(self, method, path, body=None, token=None):
        self.calls.append((method, path, body, token))
        if self.fail: raise self.fail
        if path == "/auth/register": return 200, {"ok": True, "resend_after": 60}
        if path == "/auth/verify":
            return (200, {"ok": True, "token": "t" * 40, "user": {"id": "u1", "email": body["email"], "username": "Glo"}}) if body["code"] == "123456" \
                else (400, {"ok": False, "error": {"code": "invalid_code", "message": "x"}})
        if path == "/auth/login":
            return (200, {"ok": True, "token": "s" * 40, "user": {"id": "u1", "email": body["email"], "username": "Glo"}}) if body["password"] == "correct-horse" \
                else (401, {"ok": False, "error": {"code": "invalid_credentials", "message": "x"}})
        if path == "/auth/me": return (200, {"ok": True, "user": {"id": "u1", "email": "a@b.co", "username": "Glo"}}) if token else (401, {"ok": False, "error": {"code": "invalid_token", "message": "x"}})
        return 200, {"ok": True}


def test_register_verify_signs_in_and_never_exposes_the_token(tmp_path):
    srv = FakeServer(); a = account.Account(tmp_path, srv)
    assert a.register("A@B.co", "Glo_1", "correct-horse")["status"] == "success"
    assert srv.calls[0][2] == {"email": "a@b.co", "username": "Glo_1", "password": "correct-horse"}
    r = a.verify("a@b.co", "123456")
    assert r["status"] == "success" and r["account"]["logged_in"] and "token" not in json.dumps(r) and r["account"]["user"]["username"] == "Glo"
    f = tmp_path / "session.bin"
    if secure_store.uses_dpapi():  # Windows: stored, but DPAPI-protected (never plain text)
        assert f.exists() and b"t" * 40 not in f.read_bytes() and b"a@b.co" not in f.read_bytes()
    else:  # no DPAPI: nothing is written to disk at all
        assert not f.exists()


@pytest.mark.skipif(not secure_store.uses_dpapi(), reason="Windows DPAPI only")
def test_session_survives_an_app_restart_via_dpapi_and_logout_removes_it(tmp_path):
    srv = FakeServer(); a = account.Account(tmp_path, srv); a.login("a@b.co", "correct-horse")
    b = account.Account(tmp_path, srv)  # "restart"
    assert b.status()["logged_in"] and b.status()["user"]["username"] == "Glo"
    b.logout(); assert not (tmp_path / "session.bin").exists()
    assert not account.Account(tmp_path, srv).status()["logged_in"]


@pytest.mark.skipif(not secure_store.uses_dpapi(), reason="Windows DPAPI only")
def test_dpapi_round_trip_and_tamper_detection():
    blob = secure_store.protect(b"secret-token")
    assert blob and b"secret-token" not in blob and secure_store.unprotect(blob) == b"secret-token"
    assert secure_store.unprotect(blob[:-3] + b"xyz") is None


def test_wrong_code_and_wrong_password_use_friendly_messages(tmp_path):
    a = account.Account(tmp_path, FakeServer())
    r = a.verify("a@b.co", "000000")
    assert r["status"] == "failed" and r["message"] == account.FRIENDLY["invalid_code"] and not a.status()["logged_in"]
    assert a.login("a@b.co", "nope")["message"] == account.FRIENDLY["invalid_credentials"]


def test_logout_clears_session_and_tells_server(tmp_path):
    srv = FakeServer(); a = account.Account(tmp_path, srv)
    a.login("a@b.co", "correct-horse"); assert a.status()["logged_in"]
    assert a.logout()["status"] == "success" and not a.status()["logged_in"]
    assert ("POST", "/auth/logout", None, "s" * 40) in srv.calls


def test_offline_is_reported_plainly(tmp_path):
    srv = FakeServer(); srv.fail = OSError("down"); a = account.Account(tmp_path, srv)
    r = a.login("a@b.co", "correct-horse")
    assert r["status"] == "failed" and r["offline"] and "internet" in r["message"]


def test_status_check_drops_a_rejected_session_but_keeps_it_when_offline(tmp_path):
    srv = FakeServer(); a = account.Account(tmp_path, srv); a.login("a@b.co", "correct-horse")
    srv.fail = OSError("down"); assert a.status(check=True)["logged_in"]
    srv.fail = None; a._token = None; a._token = "x" * 40
    srv2 = lambda m, p, b=None, t=None: (401, {"ok": False, "error": {"code": "invalid_token", "message": "x"}})
    a._t = srv2; assert not a.status(check=True)["logged_in"]


def test_client_side_validation_rejects_bad_input_before_any_network_call(tmp_path):
    srv = FakeServer(); a = account.Account(tmp_path, srv)
    for call in (lambda: a.register("not-an-email", "Glo", "correct-horse"), lambda: a.register("a@b.co", "x", "correct-horse"),
                 lambda: a.register("a@b.co", "Glo_1", "short"), lambda: a.verify("a@b.co", "12ab56"), lambda: a.login("a@b.co", "")):
        with pytest.raises(ValueError): call()
    assert srv.calls == []


def test_api_base_cannot_be_redirected_to_a_remote_host(monkeypatch):
    monkeypatch.setenv("GLOMIC_API_BASE", "http://evil.example/api")
    assert account._api_base() == account.API_BASE and account.API_BASE.startswith("https://glomicoptimizer.netlify.app/")
    monkeypatch.setenv("GLOMIC_API_BASE", "http://localhost:8888/api")
    assert account._api_base() == "http://localhost:8888/api"


def test_unexpected_server_reply_never_logs_you_in(tmp_path):
    a = account.Account(tmp_path, lambda m, p, b=None, t=None: (200, {"ok": True, "token": "short", "user": {}}))
    assert a.login("a@b.co", "pw")["status"] == "failed" and not a.status()["logged_in"]


# ---------------------------------------------------------------- bridge surface
def test_bridge_new_methods_are_declared_validated_and_safe(tmp_path):
    b = Bridge(str(tmp_path))
    for n in ("list_disks", "find_graphics_configs", "account_status", "account_register", "account_verify", "account_resend", "account_login", "account_logout"):
        assert n in EXPOSED
    assert b.list_disks()["status"] == "success" and b.find_graphics_configs()["status"] == "success"
    assert b.scan_storage("Z:\\nope")["status"] == "failed" and b.scan_storage(5)["status"] == "failed"
    assert b.account_login("bad", "x")["status"] == "failed" and b.account_verify("a@b.co", "abc")["status"] == "failed"
    s = b.account_status(); json.dumps(s); assert s["account"]["logged_in"] is False
    assert b.get_app_info()["account"]["logged_in"] is False


def test_html_error_pages_get_a_clear_message_not_a_generic_one(tmp_path):
    for code, expect in ((404, "not live"), (502, "had a problem"), (200, "unexpected reply")):
        a = account.Account(tmp_path, lambda m, p, b=None, t=None, c=code: (c, None))
        r = a.register("a@b.co", "Glo_1", "correct-horse")
        assert r["status"] == "failed" and expect in r["message"] and r["http_status"] == code
