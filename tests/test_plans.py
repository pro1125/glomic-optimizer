import json
import pytest
from backend import plans


class G:
    def __init__(self, running=True): self.running = running
    def with_status(self):
        return [{"id": "g1", "name": "Game", "running": self.running, "pid": 99, "create_time": 5.0}]


def store(tmp_path, running=True):
    return plans.PlanStore(tmp_path / "p.json", G(running))


def test_defaults_and_versioned_file(tmp_path):
    s = store(tmp_path); d = s.get()
    assert d["active"] == "balanced" and d["plans"]["balanced"]["actions"] == []
    s.set_active("gaming")
    assert json.loads((tmp_path / "p.json").read_text())["version"] == 1


def test_switching_plan_applies_nothing(tmp_path):
    s = store(tmp_path); s.set_active("gaming")
    assert s.get()["active"] == "gaming"  # only state changes; requests_for is a separate explicit step


def test_validation_rejects_bad_actions(tmp_path):
    s = store(tmp_path)
    for bad in ([{"key": "format", "params": {}}], [{"key": "power_plan", "params": {"target": "x"}}],
                [{"key": "game_priority", "params": {"game_id": "g", "level": "realtime"}}], "nope", [{"key": "power_plan"}] * 11):
        with pytest.raises(ValueError):
            s.save_plan("custom", bad)
    with pytest.raises(ValueError):
        s.save_plan("../evil", [])


def test_requests_resolve_running_game(tmp_path):
    s = store(tmp_path)
    s.save_plan("custom", [{"key": "game_priority", "params": {"game_id": "g1", "level": "above_normal"}}])
    r = s.requests_for("custom")
    assert r["requests"][0]["params"] == {"pid": 99, "create_time": 5.0, "level": "above_normal"}


def test_requests_skip_game_not_running(tmp_path):
    s = store(tmp_path, running=False)
    s.save_plan("custom", [{"key": "game_priority", "params": {"game_id": "g1"}}])
    r = s.requests_for("custom")
    assert r["requests"] == [] and "not running" in r["skipped"][0]["reason"]


def test_corrupt_plan_file_falls_back(tmp_path):
    (tmp_path / "p.json").write_text("{{{")
    assert store(tmp_path).get()["active"] == "balanced"
