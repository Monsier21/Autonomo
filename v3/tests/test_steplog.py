import json
import os
import time

from core.steplog import StepLog


def _wait(path, n, t=3.0):
    t0 = time.time()
    while time.time() - t0 < t:
        if os.path.exists(path) and len(open(path, encoding="utf-8").read().splitlines()) >= n:
            return
        time.sleep(0.05)


def test_step_writes_record_and_frames(tmp_path):
    os.makedirs(tmp_path / "shots")
    sl = StepLog(str(tmp_path))
    sl.step({"game": "l2m", "why": "x"}, b"BEFORE", b"AFTER")
    sl.step({"game": "l2m", "why": "y"})
    p = os.path.join(sl.dir, "steps.jsonl")
    _wait(p, 2)
    rows = [json.loads(l) for l in open(p, encoding="utf-8")]
    assert [r["n"] for r in rows] == [1, 2]
    assert open(os.path.join(sl.dir, rows[0]["before"]), "rb").read() == b"BEFORE"
    assert "after" not in rows[1]


def test_off_switch_and_reset(tmp_path):
    os.makedirs(tmp_path / "shots")
    (tmp_path / "steplog.off").write_text("")
    sl = StepLog(str(tmp_path))
    sl.step({"a": 1})
    assert sl.dir is None
    (tmp_path / "steplog.off").unlink()
    sl = StepLog(str(tmp_path))
    sl.step({"a": 1})
    d1 = sl.dir
    sl.reset()
    time.sleep(1.1)
    sl.step({"a": 2})
    assert sl.dir != d1 and sl.n == 1


def test_never_raises_on_bad_input(tmp_path):
    os.makedirs(tmp_path / "shots")
    sl = StepLog(str(tmp_path))
    sl.step({"x": object()}, 5, 6)          # не сериализуется / не байты - молча
    assert sl.grab_small(object(), (0, 0, 10, 10)) is None
