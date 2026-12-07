import json
import os

import numpy as np

from core import vision
from core.recorder import Recorder


class Win:
    def rect(self, h):
        return (0, 0, 800, 450)

    def title(self, h):
        return "RF ONLINE NEXT"


class R:
    win = Win()

    def win_nick(self, g, h):
        return ""


class Log:
    def __call__(self, *a, **k):
        pass


def test_step_saved_with_button_crop_and_fraction(tmp_path):
    rec = Recorder(R(), type("C", (), {"ocr": None})(), Log(), lambda t: None, str(tmp_path))
    rec.game, rec.dir, rec.steps, rec.t0 = "rf", str(tmp_path), [], 0
    scr = vision.Screen(np.full((450, 800, 3), 40, np.int16), 0, 0)
    rec._save({"kind": "click", "x": 400, "y": 225, "x2": 401, "y2": 226, "h": 1, "t": 1.5, "scr": scr})
    rec._analyse(rec.steps[0])
    rec._dump()
    d = json.load(open(os.path.join(str(tmp_path), "steps.json"), encoding="utf-8"))
    s = d["steps"][0]
    assert s["frac"] == [0.5, 0.5] and os.path.exists(os.path.join(str(tmp_path), s["btn"]))


def _rec(tmp_path):
    notes = []
    rec = Recorder(R(), type("C", (), {"ocr": None})(), Log(), notes.append, str(tmp_path))
    rec.game, rec.dir, rec.steps, rec.t0 = "vampir", str(tmp_path), [], 0
    rec.lock_h, rec.other_told = None, False
    return rec, notes


def test_hold_and_key_steps(tmp_path):
    rec, _ = _rec(tmp_path)
    scr = vision.Screen(np.full((450, 800, 3), 40, np.int16), 0, 0)
    rec._save({"kind": "hold", "x": 100, "y": 100, "x2": 100, "y2": 100, "h": 1, "t": 2, "scr": scr, "dur": 1.8})
    rec._save({"kind": "key", "key": "I", "x": 0, "y": 0, "x2": 0, "y2": 0, "h": 1, "t": 3, "scr": scr})
    for s in rec.steps:
        rec._analyse(s)
    a, b = rec.steps
    assert a["kind"] == "hold" and a["dur"] == 1.8 and "btn" in a
    assert b["kind"] == "key" and b["key"] == "I" and "px" not in b


def test_only_first_window_recorded(tmp_path):
    rec, notes = _rec(tmp_path)
    assert rec._mine(10, {10, 20}) and rec._mine(10, {10, 20})
    assert not rec._mine(20, {10, 20}) and len(notes) == 1
    assert not rec._mine(20, {10, 20}) and len(notes) == 1          # предупреждение один раз
    assert not rec._mine(99, {10, 20})                               # не окно игры


def test_key_names():
    from core.recorder import key_name
    assert key_name(0x49) == "I" and key_name(0x0D) == "Enter" and key_name(0x71) == "F2"
