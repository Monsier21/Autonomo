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


def test_vram_gate_measures_before_and_after_launch():
    """07.12: перед каждым разрешённым запуском - «до», через after_sec - «после» и сколько заняло окно."""
    from core.resources import VramGate
    logs, vals = [], [3000, 2100]
    g = VramGate(lambda m, **k: logs.append(m), None, min_free=1500, probe=lambda: vals.pop(0))
    g.after_sec = 0                       # без таймера: «после» вызываем сами
    assert g.ok("L2M Brinisbar") is True
    assert any("перед запуском L2M Brinisbar свободно видеопамяти 3000" in m for m in logs)
    g._after(g.launches[0])
    assert g.launches[0]["took"] == 900 and any("окно заняло примерно 900 МБ" in m for m in logs)


def test_vram_gate_no_probe_no_tracking():
    from core.resources import VramGate
    logs = []
    g = VramGate(lambda m, **k: logs.append(m), None, probe=lambda: None)
    assert g.ok("x") is True and g.launches == [] and logs == []
