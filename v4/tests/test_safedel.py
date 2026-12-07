import os

import pytest

from core import safedel


@pytest.fixture(autouse=True)
def _reset():
    safedel.configure()
    yield
    safedel.configure()


def _mk(tmp_path):
    root = tmp_path / "a" / "b" / "agent"
    (root / "shots").mkdir(parents=True)
    f = root / "shots" / "x.png"
    f.write_bytes(b"123")
    return root, f


def test_remove_inside_within(tmp_path):
    root, f = _mk(tmp_path)
    assert safedel.remove_file(str(f), str(root / "shots"), "t") is True
    assert not f.exists()


def test_refuses_outside_within(tmp_path):
    root, f = _mk(tmp_path)
    other = tmp_path / "a" / "b" / "mine.txt"
    other.write_text("x")
    assert safedel.remove_file(str(other), str(root / "shots")) is False
    assert other.exists()
    # выход через ..
    sneaky = str(root / "shots" / ".." / ".." / "mine.txt")
    assert safedel.remove_file(sneaky, str(root / "shots")) is False
    assert other.exists()


def test_refuses_empty_and_within_itself(tmp_path):
    root, f = _mk(tmp_path)
    assert safedel.remove_file("", str(root)) is False
    assert safedel.remove_tree(str(root / "shots"), str(root / "shots")) is False
    assert (root / "shots").exists()


def test_refuses_high_or_home_within(tmp_path, monkeypatch):
    p = tmp_path / "f.txt"
    p.write_text("x")
    assert safedel.remove_file(str(p), str(tmp_path.anchor or "/")) is False
    monkeypatch.setenv("HOME", str(tmp_path / "a" / "b"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "a" / "b"))
    root, f = _mk(tmp_path)
    assert safedel.remove_file(str(f), str(tmp_path / "a" / "b")) is False
    assert f.exists()


def test_protected_path_and_its_parent(tmp_path):
    root, f = _mk(tmp_path)
    safedel.configure(protected=[str(root / "shots")])
    assert safedel.remove_tree(str(root / "shots"), str(root)) is False     # сам защищён
    assert (root / "shots").exists()
    safedel.configure(protected=[str(f)])
    assert safedel.remove_tree(str(root / "shots"), str(root)) is False     # родитель защищённого
    assert f.exists()


def test_tree_and_empty_dir(tmp_path):
    root, f = _mk(tmp_path)
    assert safedel.remove_tree(str(root / "shots"), str(root), "t") is True
    assert not (root / "shots").exists()
    (root / "e").mkdir()
    assert safedel.remove_empty_dir(str(root / "e"), str(root)) is True
    (root / "n").mkdir()
    (root / "n" / "k").write_text("x")
    with pytest.raises(OSError):
        safedel.remove_empty_dir(str(root / "n"), str(root))


def test_audit_log_written_and_refusals_callback(tmp_path):
    root, f = _mk(tmp_path)
    log = tmp_path / "deleted_log.txt"
    seen = []
    safedel.configure(audit_path=str(log), on_refuse=seen.append)
    safedel.remove_file(str(f), str(root), "тест")
    safedel.remove_file(str(tmp_path / "zzz"), str(root))
    txt = log.read_text(encoding="utf-8")
    assert "\tfile\t" in txt and "тест" in txt and "REFUSED" in txt
    assert seen and "отклонено" in seen[0]


def test_kill_switch(tmp_path):
    root, f = _mk(tmp_path)
    safedel.configure(enabled=False)
    assert safedel.remove_file(str(f), str(root)) is False
    assert f.exists()


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="нет symlink")
def test_symlink_dir_not_removed_recursively(tmp_path):
    root, f = _mk(tmp_path)
    link = root / "lnk"
    try:
        os.symlink(str(tmp_path), str(link), target_is_directory=True)
    except OSError:
        pytest.skip("нельзя создать ссылку")
    assert safedel.remove_tree(str(link), str(root)) is False
    assert f.exists()
