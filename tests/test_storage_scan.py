import os, time
import pytest
from backend import storage_scan as ss


def make(tmp_path, n=3, age_h=48):
    root = tmp_path / "data" / "Temp"; root.mkdir(parents=True)
    old = time.time() - age_h * 3600
    for i in range(n):
        f = root / f"f{i}.tmp"; f.write_bytes(b"x" * 100)
        os.utime(f, (old, old))
    return root


def scanner(root):
    return ss.StorageScanner({"user_temp": [str(root)]})


def test_scan_never_deletes_and_counts_bytes(tmp_path):
    root = make(tmp_path)
    r = scanner(root).scan()
    c = r["categories"]["user_temp"]
    assert c["files"] == 3 and c["bytes"] == 300 and len(list(root.iterdir())) == 3


def test_recent_files_are_skipped(tmp_path):
    root = make(tmp_path, age_h=1)
    assert scanner(root).scan()["categories"]["user_temp"]["files"] == 0


def test_cleanup_reports_real_bytes(tmp_path):
    root = make(tmp_path)
    s = scanner(root); sc = s.scan()
    r = s.cleanup(sc["scan_id"], ["user_temp"])
    assert r["bytes_freed"] == 300 and r["categories"]["user_temp"]["deleted"] == 3 and r["status"] == "success"
    assert list(root.iterdir()) == []


def test_file_changed_after_scan_is_skipped(tmp_path):
    root = make(tmp_path)
    s = scanner(root); sc = s.scan()
    (root / "f0.tmp").write_bytes(b"changed and longer")
    r = s.cleanup(sc["scan_id"], ["user_temp"])
    assert (root / "f0.tmp").exists() and r["status"] == "partial" and r["bytes_freed"] == 200


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_symlink_escape_is_never_followed_or_deleted(tmp_path):
    root = make(tmp_path, n=1)
    outside = tmp_path / "precious"; outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    os.symlink(outside, root / "link_dir")
    os.symlink(outside / "keep.txt", root / "link_file")
    s = scanner(root); sc = s.scan()
    s.cleanup(sc["scan_id"], ["user_temp"])
    assert (outside / "keep.txt").read_text() == "keep"


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_swap_to_symlink_after_scan_is_blocked(tmp_path):
    root = make(tmp_path, n=1)
    victim = tmp_path / "victim.txt"; victim.write_text("data")
    s = scanner(root); sc = s.scan()
    f = root / "f0.tmp"; f.unlink(); os.symlink(victim, f)
    s.cleanup(sc["scan_id"], ["user_temp"])
    assert victim.read_text() == "data"


def test_dangerous_roots_rejected(tmp_path, monkeypatch):
    assert not ss.valid_root("/")
    assert not ss.valid_root(os.path.expanduser("~"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert not ss.valid_root(str(tmp_path))
    assert not ss.valid_root(str(tmp_path / "missing"))
    r = ss.StorageScanner({"user_temp": ["/"]}).scan()
    assert r["categories"]["user_temp"]["available"] is False


def test_invalid_scan_id_and_categories(tmp_path):
    s = scanner(make(tmp_path))
    assert s.cleanup("nope", ["user_temp"])["status"] == "failed"
    sc = s.scan()
    assert s.cleanup(sc["scan_id"], ["../../etc"])["status"] == "failed"
    assert s.cleanup(sc["scan_id"], [])["status"] == "failed"


def test_concurrent_cleanup_blocked(tmp_path):
    s = scanner(make(tmp_path)); sc = s.scan()
    s._busy.acquire()
    assert s.cleanup(sc["scan_id"], ["user_temp"])["status"] == "failed"
