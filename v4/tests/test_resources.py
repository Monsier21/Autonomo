"""Запуск с оглядкой на видеопамять."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.resources import VramGate   # noqa: E402


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, msg, level="info", **k):
        self.lines.append(msg)

    def sleep(self, s):
        pass


def test_waits_until_memory_frees():
    seq = iter([600, 900, 2200])
    said = []
    g = VramGate(Log(), said.append, 1500, 180, probe=lambda: next(seq))
    assert g.ok("L2M Thyone") and not said


def test_skips_and_reports_when_memory_never_frees(monkeypatch):
    import core.resources as R
    t = iter(range(0, 1000, 60))
    monkeypatch.setattr(R.time, "time", lambda: next(t))
    said = []
    g = VramGate(Log(), said.append, 1500, 180, probe=lambda: 400)
    assert not g.ok("L2M Thyone") and "не запустил" in said[0]


def test_no_nvidia_does_not_block():
    assert VramGate(Log(), None, 1500, 180, probe=lambda: None).ok("x")
