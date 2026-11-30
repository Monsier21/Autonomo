import json
import os
import threading

import pytest

from core import store


def test_atomic_write_roundtrip(tmp_path):
    p = tmp_path / "a.json"
    store.atomic_write_json(str(p), {"к": 1})
    assert json.loads(p.read_text(encoding="utf-8")) == {"к": 1}
    assert [x.name for x in tmp_path.iterdir()] == ["a.json"]


def test_failed_write_keeps_old_file(tmp_path):
    p = tmp_path / "a.json"
    store.atomic_write_json(str(p), {"ok": 1})
    with pytest.raises(TypeError):
        store.atomic_write_json(str(p), {"bad": object()})
    assert json.loads(p.read_text()) == {"ok": 1}
    assert [x.name for x in tmp_path.iterdir()] == ["a.json"]


def test_read_json_tolerates_missing_empty_broken(tmp_path):
    assert store.read_json(str(tmp_path / "no.json"), 5) == 5
    (tmp_path / "e.json").write_text("")
    assert store.read_json(str(tmp_path / "e.json"), []) == []
    (tmp_path / "b.json").write_text("{\"a\": ")
    assert store.read_json(str(tmp_path / "b.json"), {}) == {}


def test_old_file_without_schema_is_read_as_is(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"x": 1}))
    s = store.JsonStore(str(p), version=1)
    assert s.load()["x"] == 1


def test_migration_chain(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"old": 1}))

    def m0(d):
        d["new"] = d.pop("old")
        return d

    def m1(d):
        d["new"] += 1
        return d

    s = store.JsonStore(str(p), version=2, migrations={0: m0, 1: m1})
    d = s.load()
    assert d["new"] == 2 and d[store.SCHEMA_KEY] == 2 and "old" not in d
    # без записи файл на диске не меняется
    assert json.loads(p.read_text()) == {"old": 1}


def test_save_adds_schema_and_lock_removed(tmp_path):
    p = tmp_path / "s.json"
    s = store.JsonStore(str(p), version=3)
    s.save({"a": 1})
    assert json.loads(p.read_text())[store.SCHEMA_KEY] == 3
    assert not os.path.exists(str(p) + ".lock")


def test_update_is_serialized_between_threads(tmp_path):
    p = tmp_path / "c.json"
    s = store.JsonStore(str(p))
    s.save({"n": 0})

    def work():
        for _ in range(20):
            s.update(lambda d: d.__setitem__("n", d["n"] + 1))

    ts = [threading.Thread(target=work) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert s.load()["n"] == 100


def test_stale_lock_is_taken_over(tmp_path):
    p = tmp_path / "l.json"
    lock = str(p) + ".lock"
    open(lock, "w").close()
    old = os.path.getmtime(lock) - 100
    os.utime(lock, (old, old))
    s = store.JsonStore(str(p))
    s.save({"a": 1})
    assert s.load()["a"] == 1


def test_live_lock_times_out(tmp_path):
    p = tmp_path / "l.json"
    open(str(p) + ".lock", "w").close()
    lk = store._FileLock(str(p), timeout=0.2)
    with pytest.raises(TimeoutError):
        lk.acquire()
