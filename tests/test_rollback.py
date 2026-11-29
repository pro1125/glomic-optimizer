from backend.rollback import ChangeTracker


def test_changes_persist_across_restart(tmp_path):
    t = ChangeTracker(tmp_path / "c.json")
    cid = t.add("power_plan", "x", {"a": 1}, {"a": 2}, owner_plan="gaming", session_id="s")
    t2 = ChangeTracker(tmp_path / "c.json")
    assert t2.get(cid)["owner_plan"] == "gaming" and t2.get(cid)["status"] == "applied"


def test_irreversible_flagged_and_status_validated(tmp_path):
    t = ChangeTracker(tmp_path / "c.json")
    cid = t.add("close_process", "x", {}, {}, reversible=False)
    assert t.get(cid)["status"] == "irreversible"
    import pytest
    with pytest.raises(ValueError):
        t.update(cid, status="hacked")


def test_corrupt_file_is_set_aside(tmp_path):
    p = tmp_path / "c.json"; p.write_text("{not json")
    t = ChangeTracker(p)
    assert t.list() == [] and (tmp_path / "c.corrupt").exists()
