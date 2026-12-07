"""01.12: окна, прошедшие все навыки и ушедшие в сон, сворачиваются в панель задач (видеопамять), а при обращении
разворачиваются и ждут спокойную картинку. Вся логика на подставных окнах."""
import types

from core.cycle import Runner
from core.resources import VramGate


class FakeWin:
    def __init__(self, hs):
        self.min = {h: False for h in hs}
        self.log = []

    def exists(self, h):
        return h in self.min

    def is_min(self, h):
        return self.min[h]

    def minimize(self, h):
        self.min[h] = True
        self.log.append(("min", h))

    def activate(self, h):
        was = self.min[h]
        self.min[h] = False
        self.log.append(("activate", h, was))
        return True

    def rect(self, h):
        return (0, 0, 100, 100)


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, m, **k):
        self.lines.append(m)

    def sleep(self, s):
        pass


def _runner(games="rf,vampir", hs=(1, 2, 3)):
    r = Runner.__new__(Runner)
    r.cfg = types.SimpleNamespace(get=lambda sec, key, fallback="": games)
    r.win = FakeWin(hs)
    r.log = Log()
    r.games = {"rf": 0, "vampir": 0, "l2m": 0}
    r.raw_clients = lambda g: list(hs) if g == "rf" else []
    return r


def test_park_only_configured_games_and_only_visible_windows():
    r = _runner("rf")
    assert r.park("rf", 1) is True and r.win.min[1]
    assert r.park("rf", 1) is False                 # уже свёрнуто
    assert r.park("l2m", 2) is False and not r.win.min[2]      # игра не в списке - не трогаем
    assert _runner("").park("rf", 1) is False       # пусто = выключено (как раньше)


def test_park_idle_parks_all_windows_of_park_games_even_after_agent_restart():
    r = _runner("rf")                               # после перезапуска агента список «отработавших» пуст - всё равно сворачиваем
    r._done_wins = set()
    assert r.park_idle() == 3 and all(r.win.min.get(h) for h in (1, 2, 3))
    assert r.park_idle() == 0                       # повтор - ничего лишнего
    r2 = _runner("")
    assert r2.park_idle() == 0                      # игра не в списке - не трогаем


def test_wake_waits_for_calm_only_if_window_was_minimized(monkeypatch):
    r = _runner("rf")
    calls = []
    r.settle_restored = lambda h: calls.append(h)
    r.ctx = types.SimpleNamespace(grab=lambda: types.SimpleNamespace(crop=lambda *a: None),
                                  pace=None, inp=None)
    r.games = {"rf": types.SimpleNamespace(normalize=lambda w, h: None)}
    r.wake("rf", 1)                                 # развёрнуто - ожидание не нужно
    assert calls == []
    r.win.min[1] = True
    r.wake("rf", 1)                                 # было свёрнуто - ждём успокоения
    assert calls == [1]


def test_vram_gate_parks_idle_windows_before_waiting():
    free = iter([900, 2500])                        # после сворачивания памяти хватает
    parked = []
    g = VramGate(Log(), None, min_free=1500, wait_sec=30, probe=lambda: next(free), park=lambda: parked.append(1) or 2)
    assert g.ok("L2M Thyone") is True
    assert parked == [1]


def test_vram_gate_without_park_behaves_as_before():
    g = VramGate(Log(), lambda m: None, min_free=1500, wait_sec=0, probe=lambda: 900)
    assert g.ok("L2M Thyone") is False
