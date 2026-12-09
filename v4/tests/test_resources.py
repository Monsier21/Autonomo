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


def test_need_is_per_game_from_measurements(tmp_path):
    """09.12 13:16: L2M 1715 ждал 1500 МБ при 1255 свободных, а окно L2M берёт ~450 МБ (9 замеров)."""
    import json
    f = tmp_path / "vram_took.json"
    f.write_text(json.dumps({"l2m": [443, 498, 225, 509, 450, 485, 437, 431, 443], "vampir": [1312, 1481, 1490]}))
    g = VramGate(Log(), lambda m: None, 1500, 0, probe=lambda: 1255)
    g.took_file = str(f)
    assert g.need("L2M 1715") < 1255 and g.ok("L2M 1715")
    assert g.need("Vampir Hanniba") == 1500 and not g.ok("Vampir Hanniba")     # тяжёлое окно - как раньше
    assert g.need("RF Brinisbar") == 1500                                        # нет замеров - как раньше


def test_measurement_with_other_launch_is_not_learned(tmp_path):
    g = VramGate(Log(), None, 1500, 0, probe=lambda: 1000)
    g.took_file = str(tmp_path / "t.json")
    a = {"what": "L2M A", "before": 2000, "t": 1.0}
    b = {"what": "L2M B", "before": 1800, "t": 2.0}
    g.launches = [a, b]
    g._after(a)                                         # B запускался в эти 2 мин - число общее
    assert g.took().get("l2m", []) == []
