import json, socket, threading
import pytest
from backend import benchmarks, config, game_discovery, graphics, network_diagnostics as nd, powershell, runner, validation as v
from backend.logging_service import LogService, redact
from backend.bridge import Bridge, EXPOSED


# ---- logging
def test_logs_persist_and_redact(tmp_path):
    p = tmp_path / "l.db"; l = LogService(p)
    l.record("optimizer", "op", "success", target=r"C:\Users\Alice\file", error="password=hunter2 token: abc Bearer xyz.123")
    l.close(); l2 = LogService(p); row = l2.query()[0]
    assert "hunter2" not in row["error"] and "abc" not in row["error"] and "xyz.123" not in row["error"]
    assert "Alice" not in row["target"]


def test_log_filters_and_export(tmp_path):
    l = LogService(tmp_path / "l.db")
    l.record("network", "t", "failed", error="boom"); l.record("storage", "s", "success")
    assert len(l.query(status="failed")) == 1 and len(l.query(category="storage")) == 1 and len(l.query(search="boom")) == 1
    assert len(l.query(search="%")) == 0
    out = tmp_path / "o.csv"; assert l.export(out) == 2 and "boom" in out.read_text()
    assert l.clear() == 2 and l.count() == 0


# ---- config
def test_settings_validation_and_defaults(tmp_path):
    s = config.Settings(tmp_path / "s.json")
    assert s.get()["theme"] == "dark" and s.get()["autostart"] is False
    for bad in ({"theme": "neon"}, {"poll_interval_ms": 5}, {"poll_interval_ms": True}, {"unknown": 1}, {"test_host": "a b; calc"}, {"autostart": True}, "x"):
        with pytest.raises(ValueError):
            s.update(bad)
    assert s.update({"theme": "light", "test_port": 80})["theme"] == "light"
    assert config.Settings(tmp_path / "s.json").get()["test_port"] == 80


def test_profile_validation(tmp_path):
    s = config.Settings(tmp_path / "s.json")
    with pytest.raises(ValueError): s.set_profile({"mode": "admin"})
    with pytest.raises(ValueError): s.set_profile({"mode": "local", "color": "red"})
    with pytest.raises(ValueError): s.set_profile({"mode": "local", "display_name": "x" * 40})
    assert s.set_profile({"mode": "local", "display_name": "Ana\x00", "color": "#112233"})["profile"]["display_name"] == "Ana"


# ---- runner / powershell
def test_runner_allowlist():
    for bad in (["cmd.exe", "/c", "dir"], ["calc.exe"], "powercfg", [], ["powershell.exe", 1]):
        with pytest.raises(ValueError):
            runner.run(bad)


def test_powershell_templates_validated():
    s = powershell.build_script("dns_set", index=7, servers=["1.1.1.1", "8.8.8.8"])
    assert "-InterfaceIndex 7" in s and "'1.1.1.1','8.8.8.8'" in s
    for kw in ({"index": "7; calc", "servers": ["1.1.1.1"]}, {"index": 7, "servers": ["1.1.1.1'; calc #"]}, {"index": 7, "servers": []}, {"index": 7, "servers": ["1.1.1.1"] * 3}, {"index": True, "servers": ["1.1.1.1"]}):
        with pytest.raises(ValueError):
            powershell.build_script("dns_set", **kw)
    with pytest.raises(ValueError): powershell.build_script("anything_else")
    with pytest.raises(ValueError): powershell.build_script("gpus", x=1)


# ---- network
def _server():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(50)
    threading.Thread(target=lambda: [s.accept() for _ in range(100)], daemon=True).start()
    return s, s.getsockname()[1]


def test_network_probe_real_socket():
    s, port = _server()
    r = nd.NetworkTester().run("127.0.0.1", port, 5)
    assert r["status"] == "success" and r["probes_sent"] == 5 and r["loss_percent"] == 0 and r["latency"]["avg_ms"] >= 0
    assert "not ICMP" in r["method"] and r["dns"]["available"] is False


def test_network_all_fail_is_failure_not_success():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    r = nd.NetworkTester().run("127.0.0.1", port, 3)
    assert r["status"] == "failed" and r["loss_percent"] == 100 and r["latency"] is None


def test_network_validation():
    t = nd.NetworkTester()
    assert t.run("bad host!", 80, 5)["status"] == "failed"
    with pytest.raises(ValueError): t.run("example.com", 70000, 5)
    with pytest.raises(ValueError): t.run("example.com", 80, 1000)


def test_network_cancel():
    s, port = _server(); t = nd.NetworkTester(); t._cancel.set()
    orig = t._cancel.clear; t._cancel.clear = lambda: None  # simulate cancel arriving immediately
    assert t.run("127.0.0.1", port, 5)["status"] == "cancelled"


def test_hosts():
    for ok in ("example.com", "1.2.3.4", "a-b.co.uk", "::1"): assert v.valid_host(ok)
    for bad in ("", "a b", "http://x.com", "x.com/path", "a;b", "-x.com", "x" * 300, None, 5): assert not v.valid_host(bad)


# ---- benchmarks
def _csv(tmp_path, name, ms, n=500, col="MsBetweenPresents"):
    p = tmp_path / name; p.write_text(col + ",x\n" + "\n".join(f"{ms},1" for _ in range(n))); return str(p)


def test_benchmark_math_and_validation(tmp_path):
    st = benchmarks.parse_csv(_csv(tmp_path, "a.csv", 10.0))
    assert st["avg_fps"] == 100.0 and st["p1_low_fps"] == 100.0 and st["frames"] == 500
    with pytest.raises(ValueError): benchmarks.parse_csv(_csv(tmp_path, "s.csv", 10, n=5))
    bad = tmp_path / "b.csv"; bad.write_text("foo,bar\n1,2\n")
    with pytest.raises(ValueError): benchmarks.parse_csv(str(bad))


def test_benchmark_compare_only_when_comparable(tmp_path):
    b = benchmarks.BenchmarkStore(tmp_path / "b.json")
    mk = lambda lab, res, ms, note="ultra": b.add("g1", lab, res, note, benchmarks.parse_csv(_csv(tmp_path, f"{lab}{res}{ms}.csv", ms)), "f.csv")
    a, c = mk("baseline", "1920x1080", 10), mk("after", "1920x1080", 8)
    r = b.compare(a["id"], c["id"]); assert r["comparable"] and r["avg_fps_delta"] == 25.0
    d = mk("after", "2560x1440", 8); assert not b.compare(a["id"], d["id"])["comparable"]
    e = mk("after", "1920x1080", 8, note="low"); assert not b.compare(a["id"], e["id"])["comparable"]


# ---- games
def test_manual_game_validation(tmp_path, monkeypatch):
    exe = tmp_path / "g.exe"; exe.write_bytes(b"MZ")
    lib = game_discovery.GameLibrary(tmp_path / "g.json")
    g = lib.add_manual(str(exe)); assert lib.exe_is_known(str(exe)) and g["profile"]["priority"] == "normal"
    for bad in ("relative.exe", str(tmp_path / "x.txt"), str(tmp_path / "missing.exe"), "", 5, str(tmp_path / "g.exe") + "\x00"):
        with pytest.raises(ValueError): lib.add_manual(bad)
    sysdir = tmp_path / "Windows"; sysdir.mkdir(); (sysdir / "n.exe").write_bytes(b"MZ")
    monkeypatch.setenv("SystemRoot", str(sysdir))
    with pytest.raises(ValueError): lib.add_manual(str(sysdir / "n.exe"))
    with pytest.raises(ValueError): lib.set_profile(g["id"], {"priority": "realtime", "power_plan": False})


def test_steam_discovery_parses_manifests(tmp_path):
    steam = tmp_path / "Steam"; apps = steam / "steamapps"; (apps / "common" / "Cool Game").mkdir(parents=True)
    (apps / "libraryfolders.vdf").write_text('"libraryfolders"{"0"{"path" "%s"}}' % str(steam).replace("\\", "\\\\"))
    (apps / "appmanifest_123.acf").write_text('"AppState"{"name" "Cool Game" "installdir" "Cool Game"}')
    (apps / "appmanifest_228980.acf").write_text('"AppState"{"name" "Steamworks Common Redistributables" "installdir" "x"}')
    found = game_discovery.discover_steam(str(steam))
    assert [g["name"] for g in found] == ["Cool Game"] and found[0]["appid"] == "123"


# ---- graphics
def test_dxdiag_parse():
    t = "DirectX Version: DirectX 12\n   Card name: NVIDIA GeForce RTX\n Driver Version: 31.0.1\n Feature Levels: 12_1\n Driver Model: WDDM 3.1\n"
    d = graphics.parse_dxdiag(t)
    assert d["directx_version"] == "DirectX 12" and d["devices"][0]["driver_model"] == "WDDM 3.1"


# ---- bridge security
@pytest.fixture
def bridge(tmp_path): return Bridge(str(tmp_path))


def test_bridge_exposes_only_declared_methods(bridge):
    public = {n for n in dir(bridge) if not n.startswith("_") and callable(getattr(bridge, n))}
    assert public == set(EXPOSED)
    for n in public: assert not any(w in n for w in ("exec", "shell", "command", "registry", "eval", "powershell", "delete_file"))


def test_bridge_rejects_bad_input_without_crashing(bridge):
    assert bridge.open_settings_page("calc.exe")["status"] == "failed"
    assert bridge.open_external("http://evil")["status"] == "failed"
    assert bridge.update_settings({"theme": "x"})["status"] == "failed"
    assert bridge.get_logs({"date_from": "yesterday"})["status"] == "failed"
    assert bridge.run_network_test("bad host", 80, 5)["status"] == "failed"
    assert bridge.cleanup_storage("x", ["user_temp"], False)["status"] == "failed"
    assert bridge.cleanup_storage("x", "user_temp", True)["status"] == "failed"
    assert bridge.clear_logs(False)["status"] == "failed"
    assert bridge.apply_actions([{"key": "power_plan", "params": {"target": "high_performance"}}], "x")["status"] == "failed"
    assert bridge.apply_actions("x", "t")["status"] == "failed"
    assert bridge.rollback_change({"a": 1})["status"] == "failed"
    assert bridge.delete_local_data("delete")["status"] == "failed"
    assert bridge.import_benchmark("nope", "baseline", "1920x1080")["status"] == "failed"
    assert bridge.set_autostart("yes")["status"] == "failed"


def test_bridge_results_are_json_serialisable_and_structured(bridge):
    for call in (bridge.get_app_info, bridge.get_live_sample, bridge.analyze_pc, bridge.get_plans, bridge.list_changes, bridge.get_permissions,
                 bridge.get_profile_stats, bridge.scan_storage, bridge.list_games, bridge.get_logs, bridge.get_graphics_info):
        r = call(); json.dumps(r); assert r["status"] in ("success", "partial", "failed", "cancelled", "unsupported", "needs_admin")


def test_delete_local_data_requires_exact_text_and_clears(bridge):
    bridge.update_settings({"theme": "light"}); bridge._log.record("x", "y", "success")
    assert bridge.delete_local_data("DELETE")["status"] == "success"
    assert bridge._log.count() == 0 and bridge.get_settings()["settings"]["theme"] == "dark"


def test_export_path_validation(tmp_path):
    for bad in ("rel.json", str(tmp_path / "x.exe"), str(tmp_path / "nodir" / "x.json"), str(tmp_path)):
        with pytest.raises(ValueError): v.valid_export_path(bad, (".json",))
    assert v.valid_export_path(str(tmp_path / "ok.json"), (".json",))
