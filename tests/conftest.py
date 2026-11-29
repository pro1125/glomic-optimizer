import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from backend import runner, optimizer, permissions, power, config
from backend.logging_service import LogService
from backend.rollback import ChangeTracker


class FakeGames:
    def __init__(self, known=True): self.known = known
    def exe_is_known(self, exe): return self.known


class FakePower:
    """Simulates powercfg state so we can test apply/verify/rollback on any OS."""
    def __init__(self, active="balanced", fail_set=False, ignore_set=False):
        self.active = power.GUIDS[active]; self.fail_set = fail_set; self.ignore_set = ignore_set; self.calls = []
    def run(self, args, timeout=15):
        self.calls.append(args)
        exe = os.path.basename(args[0]).lower()
        assert exe == "powercfg.exe"
        if args[1] == "/getactivescheme":
            return runner.RunResult(0, f"Power Scheme GUID: {self.active}  (Plan)")
        if args[1] == "/list":
            return runner.RunResult(0, "\n".join(f"Power Scheme GUID: {g}  ({k})" for k, g in power.GUIDS.items()))
        if args[1] == "/setactive":
            if self.fail_set: return runner.RunResult(1, stderr="denied")
            if not self.ignore_set: self.active = args[2]
            return runner.RunResult(0)
        raise AssertionError(args)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(permissions, "is_windows", lambda: True)
    log = LogService(tmp_path / "l.sqlite3")
    tr = ChangeTracker(tmp_path / "c.json")
    fp = FakePower()
    monkeypatch.setattr(runner, "run", fp.run)
    opt = optimizer.Optimizer(log, tr, FakeGames(), "sess1")
    yield type("E", (), dict(log=log, tr=tr, fp=fp, opt=opt, tmp=tmp_path, mp=monkeypatch))
    log.close()


@pytest.fixture(autouse=True)
def _not_a_mac(monkeypatch):
    """The existing tests describe Windows/Linux behaviour; macOS tests (test_macos.py) switch it on themselves.
    Keeps the suite identical when it is run on a real Mac."""
    monkeypatch.setattr(permissions, "is_mac", lambda: False)
    if sys.platform == "darwin":
        monkeypatch.setenv("GLOMIC_SECURE_STORE", "off")  # never write test tokens into a real Keychain
