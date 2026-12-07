import os
import time

from autonomo.platform.statesync import StateSync, state_files, sync


def _w(p, txt, age=0):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(txt)
    t = time.time() - age
    os.utime(p, (t, t))


def test_sync_copies_only_newer_state_and_never_code_or_logs(tmp_path):
    v3, v4 = tmp_path / "v3", tmp_path / "v4"
    _w(str(v3 / "collector_memory.json"), "new")
    _w(str(v4 / "collector_memory.json"), "old", age=100)
    _w(str(v3 / "shop_memory.json"), "v3", age=100)
    _w(str(v4 / "shop_memory.json"), "v4 newer")
    _w(str(v3 / "v3_log.txt"), "log")
    _w(str(v3 / "deploy_request.json"), "{}")
    _w(str(v3 / "agent.py"), "code")
    _w(str(v3 / "training" / "items" / "l2m" / "index.json"), "[]")
    got = sorted(sync(str(v3), str(v4)))
    assert got == ["collector_memory.json", os.path.join("training", "items", "l2m", "index.json")]
    assert open(v4 / "collector_memory.json").read() == "new"
    assert open(v4 / "shop_memory.json").read() == "v4 newer"
    assert not (v4 / "agent_log.txt").exists() and not (v4 / "agent.py").exists()


def test_push_back_on_stop(tmp_path):
    v3, v4 = tmp_path / "v3", tmp_path / "v4"
    _w(str(v3 / "offline_left.json"), "a", age=100)
    s = StateSync(str(v4), str(v3))
    assert s.start()
    _w(str(v4 / "offline_left.json"), "b")
    s.stop()
    assert open(v3 / "offline_left.json").read() == "b"


def test_no_other_dir_no_sync(tmp_path):
    assert StateSync(str(tmp_path), str(tmp_path / "nope")).start() is False
    assert list(state_files(str(tmp_path / "nope"))) == []
