"""macOS support, tested with simulated command output so it runs on any OS (including Windows and Linux CI).

Every command goes through backend.runner.run, which these tests replace with a scripted fake. On a real Mac the
fake is still used, so the suite never changes your settings.
"""
import json, os, plistlib, sys, time
import pytest
from backend import (account, game_discovery, game_graphics, macos, macprefs, mac_actions, optimizer, permissions,
                     process_monitor, regstore, runner, secure_store, storage_scan, tweaks, network_diagnostics as net)
from backend.bridge import Bridge

OK = runner.RunResult


class FakeMac:
    """Scripted macOS: pmset, networksetup, defaults, osascript, sysctl, system_profiler."""
    def __init__(self, mp, lowpower=True, dns=None, admin_prompt="grant", lpm_supported=True):
        self.lowpower, self.lpm_supported, self.admin_prompt = lowpower, lpm_supported, admin_prompt
        self.dns = dns if dns is not None else {"Wi-Fi": [], "Thunderbolt Bridge": []}
        self.prefs, self.calls, self.scripts = {}, [], []
        mp.setattr(permissions, "is_mac", lambda: True)
        mp.setattr(permissions, "is_windows", lambda: False)
        mp.setattr(permissions, "is_admin", lambda: False)
        mp.setattr(runner, "run", self.run)

    def run(self, args, timeout=15):
        self.calls.append(args)
        exe, rest = os.path.basename(args[0]), args[1:]
        if exe == "pmset" and rest == ["-g"]:
            body = "System-wide power settings:\nCurrently in use:\n standby 1\n"
            if self.lpm_supported:
                body += f" lowpowermode         {1 if self.lowpower else 0}\n"
            return OK(0, body)
        if exe == "networksetup":
            if rest[0] == "-listallnetworkservices":
                return OK(0, "An asterisk (*) denotes that a network service is disabled.\nWi-Fi\nThunderbolt Bridge\n*USB 10/100/1000 LAN\n")
            if rest[0] == "-getdnsservers":
                d = self.dns.get(rest[1])
                if d is None:
                    return OK(1, "", "not found")
                return OK(0, "\n".join(d) + "\n" if d else "There aren't any DNS Servers set on %s.\n" % rest[1])
            if rest[0] == "-listallhardwareports":
                return OK(0, "Hardware Port: Wi-Fi\nDevice: en0\nEthernet Address: aa:bb\n\nHardware Port: Thunderbolt Bridge\nDevice: bridge0\n")
            if rest[0] == "-setdnsservers":
                return self._root(lambda: self.dns.__setitem__(rest[1], [] if rest[2] == "Empty" else list(rest[2:])))
        if exe == "osascript" and not rest[1].startswith("do shell script"):
            return OK(0, "")  # polite quit (tell application ... to quit): no administrator prompt
        if exe == "osascript":
            self.scripts.append(rest[1])
            if self.admin_prompt == "decline":
                return OK(1, "", "execution error: User canceled. (-128)")
            return self._elevated(rest[1])
        if exe == "defaults":
            return self._defaults(rest)
        if exe == "sysctl":
            return OK(0, "Apple M2 Pro\n")
        if exe == "system_profiler":
            return self._profiler(rest[0])
        if exe == "open":
            return OK(0, "")
        return OK(127, "", "unexpected command: " + " ".join(args))

    def _root(self, fn):
        fn()
        return OK(0, "")

    def _elevated(self, script):
        assert script.startswith('do shell script "') and script.endswith('" with administrator privileges'), script
        cmd = script[len('do shell script "'):-len('" with administrator privileges')]
        import shlex
        argv = shlex.split(cmd.replace('\\"', '"').replace("\\\\", "\\"))
        if os.path.basename(argv[0]) == "pmset":
            self.lowpower = argv[-1] == "1"
            return OK(0, "")
        return self.run(argv)

    def _defaults(self, a):
        verb, domain, key = a[0], a[1], a[2]
        if verb == "read-type":
            v = self.prefs.get((domain, key))
            return OK(1, "", "does not exist") if v is None else OK(0, f"Type is {dict(bool='boolean', int='integer', sz='string')[v[0]]}\n")
        if verb == "read":
            v = self.prefs.get((domain, key))
            return OK(1, "", "does not exist") if v is None else OK(0, f"{v[1]}\n")
        if verb == "write":
            kind = {"-bool": "bool", "-int": "int", "-string": "sz"}[a[3]]
            val = (1 if a[4] == "true" else 0) if kind == "bool" else int(a[4]) if kind == "int" else a[4]
            if (domain, key) in getattr(self, "deny", set()):
                return OK(1, "", "Could not write domain")
            self.prefs[(domain, key)] = (kind, val)
            return OK(0, "")
        if verb == "delete":
            self.prefs.pop((domain, key), None)
            return OK(0, "")

    def _profiler(self, kind):
        if kind == "SPDisplaysDataType":
            return OK(0, json.dumps({"SPDisplaysDataType": [{"sppci_model": "Apple M2 Pro", "spdisplays_vendor": "sppci_vendor_Apple", "sppci_cores": "19", "spdisplays_mtlgpufamilysupport": "spdisplays_metal3"}]}))
        return OK(0, json.dumps({"SPAirPortDataType": [{"spairport_airport_interfaces": [{"_name": "en0", "spairport_current_network_information": {
            "_name": "HomeNet", "spairport_signal_noise": "-58 dBm / -92 dBm", "spairport_network_phymode": "802.11ax", "spairport_network_channel": "149 (5GHz, 80MHz)", "spairport_network_rate": 1200}}]}]}))


@pytest.fixture
def mac(env):
    m = FakeMac(env.mp)
    env.opt.actions["power_plan"] = mac_actions.MacPowerAction()  # the real app picks this at startup on a Mac
    return m


def run(e, reqs, **kw):
    pv = e.opt.preview(reqs)
    return pv, e.opt.apply(reqs, pv["token"], **kw)


LPM_OFF = [{"key": "power_plan", "params": {"target": "high_performance"}}]
DNS_REQ = [{"key": "dns_servers", "params": {"adapter_index": 1, "preset": "cloudflare"}}]


# ---------------------------------------------------------------- platform detection
def test_os_info_and_permissions_are_mac_aware(mac, monkeypatch):
    import platform
    monkeypatch.setattr(platform, "mac_ver", lambda: ("14.5", ("", "", ""), ""))
    i = permissions.windows_info()
    assert i["platform"] == "mac" and i["os"] == "macOS 14.5" and i["supported"]
    monkeypatch.setattr(platform, "mac_ver", lambda: ("10.15.7", ("", "", ""), ""))
    assert not permissions.windows_info()["supported"]
    assert any("password" in r["note"].lower() for r in permissions.action_permissions())


def test_runner_allows_only_the_fixed_mac_tools():
    for ok in ("/usr/bin/pmset", "/usr/sbin/networksetup", "/usr/bin/defaults", "/usr/bin/osascript"):
        assert os.path.basename(ok) in runner.ALLOWED
    with pytest.raises(ValueError):
        runner.run(["/bin/sh", "-c", "echo hi"])
    with pytest.raises(ValueError):
        runner.run(["/usr/bin/curl", "http://example.com"])


# ---------------------------------------------------------------- Low Power Mode ("power plan")
def test_pmset_parse_and_unsupported_macs(mac):
    assert macos.parse_lowpower(" lowpowermode         1\n") is True and macos.parse_lowpower("x") is None
    mac.lpm_supported = False
    r = optimizer.Optimizer.__new__(optimizer.Optimizer)  # preview only needs the action
    pv = mac_actions.MacPowerAction().preview({"target": "high_performance"})
    assert pv["status"] == "unsupported" and "does not offer" in pv["message"]


def test_low_power_off_needs_grant_then_runs_one_elevated_pmset(mac, env):
    pv = env.opt.preview(LPM_OFF)
    it = pv["items"][0]
    assert it["status"] == "success" and it["needs_admin"] is True and it["info"]["elevatable"] is True
    assert it["target"] == "Low Power Mode: on -> off"
    plain = env.opt.apply(LPM_OFF, pv["token"])  # no grant
    assert plain["results"][0]["status"] == "needs_admin" and plain["results"][0]["can_elevate"] is True and mac.scripts == []
    _, r = run(env, LPM_OFF, elevate=True)
    assert r["results"][0]["status"] == "success" and mac.lowpower is False
    assert mac.scripts == ['do shell script "/usr/bin/pmset -a lowpowermode 0" with administrator privileges']
    assert r["results"][0]["summary"] == ["Low Power Mode: on \u2192 off"]
    cid = env.tr.list()[0]["id"]
    assert env.opt.rollback(cid)["status"] == "needs_admin"
    assert env.opt.rollback(cid, elevate=True)["status"] == "success" and mac.lowpower is True


def test_declining_the_password_prompt_changes_nothing(mac, env):
    mac.admin_prompt = "decline"
    _, r = run(env, LPM_OFF, elevate=True)
    assert r["results"][0]["status"] == "cancelled" and mac.lowpower is True and env.tr.list() == []


def test_power_plan_names_map_onto_the_one_mac_switch(mac, env):
    mac.lowpower = False
    saver = [{"key": "power_plan", "params": {"target": "power_saver"}}]
    assert env.opt.preview(saver)["items"][0]["target"] == "Low Power Mode: off -> on"
    assert env.opt.preview(LPM_OFF)["items"][0]["noop"] is True


# ---------------------------------------------------------------- DNS through networksetup + password prompt
def test_dns_parsing_and_adapter_list(mac):
    assert macos.parse_dns("There aren't any DNS Servers set on Wi-Fi.\n") == []
    assert macos.parse_dns("1.1.1.1\n1.0.0.1\n") == ["1.1.1.1", "1.0.0.1"]
    ads = net.list_adapters_ps()
    assert [(a["InterfaceIndex"], a["Name"], a["Status"]) for a in ads] == [(1, "Wi-Fi", "Up"), (2, "Thunderbolt Bridge", "Up"), (3, "USB 10/100/1000 LAN", "Disabled")]


def test_dns_change_on_mac_with_grant_verifies_and_rolls_back(mac, env):
    pv = env.opt.preview(DNS_REQ)
    assert pv["items"][0]["status"] == "success" and pv["items"][0]["needs_admin"] is True
    plain = env.opt.apply(DNS_REQ, pv["token"])
    assert plain["results"][0]["status"] == "needs_admin" and mac.dns["Wi-Fi"] == []
    _, r = run(env, DNS_REQ, elevate=True)
    assert r["results"][0]["status"] == "success" and mac.dns["Wi-Fi"] == ["1.1.1.1", "1.0.0.1"]
    assert mac.scripts == ['do shell script "/usr/sbin/networksetup -setdnsservers Wi-Fi 1.1.1.1 1.0.0.1" with administrator privileges']
    cid = env.tr.list()[0]["id"]
    assert env.opt.rollback(cid, elevate=True)["status"] == "success" and mac.dns["Wi-Fi"] == []
    assert mac.scripts[-1].endswith("Empty\" with administrator privileges")


def test_dns_prompt_declined_and_unknown_service_rejected(mac, env):
    mac.admin_prompt = "decline"
    assert run(env, DNS_REQ, elevate=True)[1]["results"][0]["status"] == "cancelled" and mac.dns["Wi-Fi"] == []
    with pytest.raises(ValueError): macos.run_template("dns_set", elevate=True, service="Wi-Fi; rm -rf ~", servers=["1.1.1.1"])
    with pytest.raises(ValueError): macos.run_template("dns_set", elevate=True, service="Evil Service", servers=["1.1.1.1"])
    with pytest.raises(ValueError): macos.run_template("dns_set", elevate=True, service="Wi-Fi", servers=["1.1.1.1; reboot"])
    with pytest.raises(ValueError): macos.run_template("rm_everything", elevate=True)
    assert not any("rm" in s for s in mac.scripts)


def test_applescript_quoting_cannot_be_broken_out_of():
    import re
    s = macos.applescript_for(["/usr/sbin/networksetup", "-setdnsservers", 'a"b; do shell script "x', "1.1.1.1"])
    inner = s[len('do shell script "'):-len('" with administrator privileges')]
    assert not re.search(r'(?<!\\)"', inner), "an unescaped quote would end the AppleScript string early"
    assert s.startswith('do shell script "') and s.endswith('" with administrator privileges')


# ---------------------------------------------------------------- system info, GPU, Wi-Fi
def test_gpu_cpu_and_wifi_from_system_profiler(mac):
    g = macos.gpus()
    assert g["available"] and g["gpus"][0]["name"] == "Apple M2 Pro (19-core GPU)" and g["gpus"][0]["vendor"] == "Apple"
    assert macos.cpu_name() == "Apple M2 Pro"
    w = macos.wifi_info()
    assert w["available"] and w["ssid"] == "HomeNet" and w["radio"] == "802.11ax"
    assert macos.hardware_ports() == {"en0": "Wi-Fi", "bridge0": "Thunderbolt Bridge"}


# ---------------------------------------------------------------- `defaults` tweaks (the Mac "Optimize" extras)
ANIM = [{"key": "windows_tweak", "params": {"tweak": "window_animations_off"}}]


def test_defaults_tweak_preview_apply_verify_and_rollback(mac, env):
    mac.prefs[("NSGlobalDomain", "NSAutomaticWindowAnimationsEnabled")] = ("bool", 1)
    it = env.opt.preview(ANIM)["items"][0]
    assert it["lines"] == ["defaults NSGlobalDomain NSAutomaticWindowAnimationsEnabled: 1 \u2192 0"] and it["needs_admin"] is False
    _, r = run(env, ANIM)
    assert r["results"][0]["status"] == "success" and mac.prefs[("NSGlobalDomain", "NSAutomaticWindowAnimationsEnabled")] == ("bool", 0)
    assert env.opt.rollback(env.tr.list()[0]["id"])["status"] == "success"
    assert mac.prefs[("NSGlobalDomain", "NSAutomaticWindowAnimationsEnabled")] == ("bool", 1)


def test_protected_setting_refused_by_macos_is_reported_not_faked(mac, env):
    mac.deny = {("com.apple.universalaccess", "reduceTransparency")}
    _, r = run(env, [{"key": "windows_tweak", "params": {"tweak": "reduce_transparency"}}])
    assert r["results"][0]["status"] == "failed" and env.tr.list() == []


def test_unknown_or_windows_only_tweaks_rejected_on_mac(mac, env):
    assert env.opt.preview([{"key": "windows_tweak", "params": {"tweak": "game_dvr_off"}}])["items"][0]["status"] == "failed"
    gp = [{"key": "windows_tweak", "params": {"tweak": "gpu_high_perf", "game_id": "x"}}]
    assert env.opt.preview(gp)["items"][0]["status"] == "unsupported"
    with pytest.raises(macprefs.RegError): macprefs.read("bad domain!", "k")
    with pytest.raises(macprefs.RegError): macprefs.write("NSGlobalDomain", "k; rm", "bool", 1)


def test_mac_recommendations_and_analyze(mac, env):
    f = {x["id"]: x for x in tweaks.recommendations([])}
    assert set(f) == {"tweak:window_animations_off", "tweak:launch_animation_off", "tweak:reduce_transparency"}
    assert not any(x["recommended"] for x in f.values())
    out = optimizer.analyze(None, [])
    power = next(x for x in out["findings"] if x["id"] == "power")
    assert power["title"] == "Low Power Mode: on" and power["recommended"] is True and power["action"]["key"] == "power_plan"
    assert "Login Items" in next(x for x in out["findings"] if x["id"] == "startup")["detail"]


# ---------------------------------------------------------------- Unity / Unreal graphics on macOS
def test_unity_plist_discovery_and_defaults_edit(mac, env, tmp_path, monkeypatch):
    pref = tmp_path / "unity.Acme.Space Miner.plist"  # real Unity names can contain spaces, which the allowlist rejects
    pref2 = tmp_path / "unity.Acme.SpaceMiner.plist"
    pref2.write_bytes(plistlib.dumps({"UnityGraphicsQuality_h1669003810": 4, "Other": "x"}, fmt=plistlib.FMT_BINARY))
    found = macprefs.unity_quality_values(prefs_dir=tmp_path)
    assert found == [{"path": "unity.Acme.SpaceMiner", "name": "UnityGraphicsQuality_h1669003810", "company": "Acme", "product": "SpaceMiner", "value": 4}]
    mac.prefs[("unity.Acme.SpaceMiner", "UnityGraphicsQuality_h1669003810")] = ("int", 4)
    monkeypatch.setattr(macprefs, "unity_quality_values", lambda limit_files=400, prefs_dir=None: found)
    g = {"id": "g3", "name": "SpaceMiner", "exe": "", "install_dir": "", "source": "manual"}

    class Games:
        def get(self, i): return g
        def games(self): return [g]
        def with_status(self): return [{**g, "running": False}]
    a = game_graphics.GameGraphicsAction(Games(), data_dir=str(tmp_path), local_appdata=str(tmp_path / "none"))
    out = a.apply({"game_id": "g3"})
    assert mac.prefs[("unity.Acme.SpaceMiner", "UnityGraphicsQuality_h1669003810")] == ("int", 3)
    a.rollback({"after": out["after"]})
    assert mac.prefs[("unity.Acme.SpaceMiner", "UnityGraphicsQuality_h1669003810")] == ("int", 4)


def test_unreal_mac_folders_are_searched(mac, tmp_path):
    ini = tmp_path / "Prefs" / "Fortnite" / "Saved" / "Config" / "Mac" / "GameUserSettings.ini"
    ini.parent.mkdir(parents=True)
    ini.write_text("[ScalabilityGroups]\nsg.ShadowQuality=3\n")
    g = {"id": "g1", "name": "Fortnite", "exe": "", "install_dir": "", "source": "epic"}
    assert [f["path"] for f in game_graphics.find_unreal([g], str(tmp_path / "Prefs"))] == [str(ini)]


# ---------------------------------------------------------------- polite quit + protection
def test_mac_protected_processes_and_quit_needs_a_real_app(mac):
    assert process_monitor.is_protected("WindowServer", "/System/Library/Foo", 120)[0]
    assert process_monitor.is_protected("Whatever", "/usr/libexec/x", 400)[0]
    assert process_monitor.is_protected("Finder", "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder", 300)[0]
    assert not process_monitor.is_protected("Discord", "/Applications/Discord.app/Contents/MacOS/Discord", 800)[0]


def test_bundle_id_and_quit_script(mac, tmp_path):
    app = tmp_path / "Chat.app" / "Contents"; (app / "MacOS").mkdir(parents=True)
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.chat"}))
    exe = str(app / "MacOS" / "Chat")
    assert macos.bundle_id_for_exe(exe) == "com.example.chat" and macos.bundle_id_for_exe("/usr/bin/top") is None
    macos.quit_app("com.example.chat")
    assert mac.scripts == [] and mac.calls[-1] == ["/usr/bin/osascript", "-e", 'tell application id "com.example.chat" to quit']
    with pytest.raises(ValueError): macos.quit_app('x" to quit\ndo shell script "evil')


def test_priority_is_honestly_unsupported_on_mac(mac, env):
    r = env.opt.preview([{"key": "game_priority", "params": {"pid": os.getpid() + 100000}}])["items"][0]
    assert r["status"] in ("unsupported", "failed")


# ---------------------------------------------------------------- storage on macOS
def test_mac_storage_categories_and_cleanup(mac, tmp_path, monkeypatch):
    home = tmp_path / "home"; caches = home / "Library" / "Caches" / "SomeApp"; trash = home / ".Trash"
    caches.mkdir(parents=True); trash.mkdir(parents=True)
    old = time.time() - 30 * 24 * 3600
    for f, size in ((caches / "a.bin", 100), (caches / "b.bin", 50), (trash / "t.bin", 70)):
        f.write_bytes(b"x" * size); os.utime(f, (old, old))
    (caches / "fresh.bin").write_bytes(b"y" * 10)  # newer than 7 days: kept
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(home) if p == "~" else p)
    sc = storage_scan.StorageScanner()
    monkeypatch.setattr(sc, "_system_drive", lambda: "/")
    monkeypatch.setattr(game_discovery, "steam_library_dirs", lambda root=None: [])
    r = sc.scan(drive="/")
    assert set(r["categories"]) == {"mac_caches", "mac_logs", "mac_trash", "mac_xcode"}
    assert r["categories"]["mac_caches"]["files"] == 2 and r["categories"]["mac_caches"]["bytes"] == 150
    assert r["categories"]["mac_trash"]["bytes"] == 70
    out = sc.cleanup(r["scan_id"], ["mac_caches"])
    assert out["bytes_freed"] == 150 and (caches / "fresh.bin").exists() and (trash / "t.bin").exists()


def test_mac_cleanup_roots_never_include_home_or_personal_folders(mac, tmp_path, monkeypatch):
    home = tmp_path / "home"
    for d in ("Documents", "Desktop", "Downloads", "Library"):
        (home / d).mkdir(parents=True)
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(home) if p == "~" else p)
    for d in ("Documents", "Desktop", "Downloads", "Library"):
        assert not storage_scan.valid_root(str(home / d))
    assert not storage_scan.valid_root(str(home))


def test_mac_disk_listing_skips_hidden_system_volumes(mac, monkeypatch):
    class P:
        def __init__(s, mp): s.mountpoint, s.fstype, s.opts = mp, "apfs", "rw"
    monkeypatch.setattr(storage_scan.psutil, "disk_partitions", lambda all=False: [P("/"), P("/System/Volumes/Data"), P("/System/Volumes/VM"), P("/Volumes/GameSSD")])
    monkeypatch.setattr(storage_scan.shutil, "disk_usage", lambda p: type("U", (), {"total": 100, "free": 40, "used": 60})())
    assert [d["drive"] for d in storage_scan.StorageScanner().list_disks()] == ["/", "/Volumes/GameSSD"]
    assert storage_scan._drive_of("/Volumes/GameSSD/SteamLibrary/x") == "/Volumes/gamessd" and storage_scan._drive_of("/Users/me") == "/"


# ---------------------------------------------------------------- games (.app bundles)
def test_manual_app_bundle_and_running_detection(mac, tmp_path, monkeypatch):
    app = tmp_path / "Cool Game.app"; (app / "Contents" / "MacOS").mkdir(parents=True)
    assert game_discovery.validate_exe_path(str(app)) == os.path.realpath(str(app))
    with pytest.raises(ValueError): game_discovery.validate_exe_path(str(tmp_path / "x.exe"))
    with pytest.raises(ValueError): game_discovery.validate_exe_path("/System/Applications/Chess.app")
    lib = game_discovery.GameLibrary(tmp_path / "games.json")
    g = lib.add_manual(str(app))
    inner = str(app / "Contents" / "MacOS" / "CoolGame")
    monkeypatch.setattr(process_monitor, "list_processes", lambda *a, **k: [{"exe": inner, "pid": 4242, "create_time": 1.0, "memory_bytes": 5, "cpu_percent": 1.0}])
    assert lib.exe_is_known(inner) and lib.with_status()[0]["running"] is True
    assert g["name"]


def test_steam_and_epic_use_mac_locations(mac, tmp_path, monkeypatch):
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path) if p == "~" else p)
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: tmp_path))
    steam = tmp_path / "Library" / "Application Support" / "Steam"
    (steam / "steamapps" / "common" / "Portal").mkdir(parents=True)
    (steam / "steamapps" / "appmanifest_400.acf").write_text('"AppState"\n{\n "name" "Portal"\n "installdir" "Portal"\n}\n')
    assert game_discovery._steam_root() == str(steam)
    assert [g["name"] for g in game_discovery.discover_steam()] == ["Portal"]
    assert game_discovery._epic_manifests_default().endswith("EpicGamesLauncher/Data/Manifests")


# ---------------------------------------------------------------- login storage in the Keychain
class FakeKeyring:
    def __init__(self): self.d = {}
    def set_password(self, s, k, v): self.d[(s, k)] = v
    def get_password(self, s, k): return self.d.get((s, k))
    def delete_password(self, s, k): self.d.pop((s, k))


def test_session_is_kept_in_the_keychain_not_in_a_file(mac, tmp_path, monkeypatch):
    kr = FakeKeyring()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("GLOMIC_SECURE_STORE", raising=False)
    monkeypatch.setitem(sys.modules, "keyring", kr)
    assert secure_store.available() and not secure_store.uses_dpapi()

    def srv(m, p, b=None, t=None):
        if p == "/auth/login": return 200, {"ok": True, "token": "k" * 40, "user": {"id": "u", "email": "a@b.co", "username": "Glo"}}
        return 200, {"ok": True}
    a = account.Account(tmp_path, srv); a.login("a@b.co", "correct-horse")
    assert not (tmp_path / "session.bin").exists() and len(kr.d) == 1
    stored = next(iter(kr.d.values()))
    assert "k" * 40 not in stored  # base64 payload, never the plain token text
    assert account.Account(tmp_path, srv).status()["user"]["username"] == "Glo"  # survives a restart
    a.logout(); assert kr.d == {}


# ---------------------------------------------------------------- bridge surface on macOS
def test_bridge_mac_paths(mac, tmp_path):
    b = Bridge(str(tmp_path))
    assert b.get_app_info()["os"]["platform"] == "mac"
    assert b.open_settings_page("startup_apps")["status"] == "success"
    assert mac.calls[-1] == ["/usr/bin/open", macos.SETTINGS_URLS["startup_apps"]]
    assert b.open_data_folder()["status"] == "success"
    assert b.get_permissions()["table"] == permissions.MAC_ACTION_PERMISSIONS
    assert b.run_dxdiag()["status"] == "unsupported"
    assert b.set_autostart(True)["status"] == "unsupported"  # only from the installed .app


def test_service_order_maps_devices_to_renamed_services_and_overview_works(mac, monkeypatch):
    text = ("An asterisk (*) denotes that a network service is disabled.\n(1) Home Wi-Fi\n(Hardware Port: Wi-Fi, Device: en0)\n\n"
            "(2) Thunderbolt Bridge\n(Hardware Port: Thunderbolt Bridge, Device: bridge0)\n\n(*) Old LAN\n(Hardware Port: USB, Device: en5)\n")
    assert macos.parse_service_order(text) == {"en0": "Home Wi-Fi", "bridge0": "Thunderbolt Bridge", "en5": "Old LAN"}
    orig = mac.run
    def run(args, timeout=15):
        if os.path.basename(args[0]) == "networksetup" and args[1] == "-listnetworkserviceorder":
            return OK(0, text)
        if os.path.basename(args[0]) == "networksetup" and args[1] == "-listallnetworkservices":
            return OK(0, "An asterisk (*) denotes that a network service is disabled.\nHome Wi-Fi\nThunderbolt Bridge\n")
        return orig(args, timeout)
    monkeypatch.setattr(runner, "run", run)
    import socket
    st = type("S", (), {"isup": True, "speed": 0})()
    ad = type("A", (), {"family": socket.AF_INET, "address": "192.168.1.20"})()
    monkeypatch.setattr(net.psutil, "net_if_stats", lambda: {"en0": st})
    monkeypatch.setattr(net.psutil, "net_if_addrs", lambda: {"en0": [ad]})
    o = net.overview()
    a = o["adapters"][0]
    assert a["name"] == "Home Wi-Fi" and a["interface_index"] == 1 and a["is_wifi_guess"] is True  # the Wi-Fi page can now offer DNS changes
    assert o["wifi"]["available"] and o["wifi"]["ssid"] == "HomeNet"


def test_process_list_skips_processes_the_os_will_not_let_us_read(monkeypatch):
    """Regression (found by the real macOS build): psutil.AccessDenied for kernel_task must not crash the list."""
    import psutil

    class Denied:
        info = {"pid": 0, "name": "kernel_task"}
        def create_time(self): raise psutil.AccessDenied(0, "kernel_task")
        def cpu_percent(self, i=None): raise psutil.AccessDenied(0, "kernel_task")

    class Fine:
        info = {"pid": 4321, "name": "Game"}
        def create_time(self): return 100.0
        def cpu_percent(self, i=None): return 0.0
        def exe(self): return "/Applications/Game.app/Contents/MacOS/Game"
        def memory_info(self): return type("M", (), {"rss": 1234})()

    monkeypatch.setattr(process_monitor.psutil, "process_iter", lambda attrs=None: [Denied(), Fine()])
    monkeypatch.setattr(process_monitor, "_cache", {})
    rows = process_monitor.list_processes("memory", 10)
    assert [r["pid"] for r in rows] == [4321]