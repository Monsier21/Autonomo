"""Поведенческие замены текстовых проверок исходника (см. tests/AUDIT.md)."""
import time

from core.collector import Collector
from plugins.l2m.alchemy_rules import ALCH_TARGETS


def W(text, x, y, h=20):
    ws, cx = [], x
    for t in text.split():
        ws.append(dict(t=t.lower(), x=cx, y=y, w=len(t) * 10, h=h))
        cx += len(t) * 10 + 8
    return (text.lower(), ws)


class VLog:
    """Журнал с виртуальными часами: log.sleep двигает время, а не ждёт."""
    def __init__(self, clock):
        self.clock, self.lines = clock, []

    def __call__(self, m, **k):
        self.lines.append(m)

    def sleep(self, s):
        self.clock[0] += s

    def check_stop(self):
        pass


def _col(clock, words):
    c = Collector.__new__(Collector)
    c.log = VLog(clock)
    c.clicks = []
    c.rect = lambda h: (0, 0, 1000, 800)
    c.words = lambda g, h, region=None, scale=None, fast=False: words()
    c._orange_span = lambda *a, **k: None
    c.click = lambda x, y, why, *a, **k: (c.clicks.append(why), True)[1]
    c.nap = lambda s: None
    c.ctx = type("X", (), {"inp": type("I", (), {"type_text": lambda s, t: None})()})()
    return c


def test_summon_screen_without_buttons_waits_about_15_seconds_then_leaves(monkeypatch):
    """Экран призыва без кнопок: анимация до ~15 с. Раньше выходили по числу кругов (лаг растягивал/сжимал ожидание)."""
    clock = [1000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    c = _col(clock, lambda: [])
    assert c._cards_result("l2m", 1, "Муха") is False
    waited = clock[0] - 1000.0
    assert 15 <= waited <= 25, waited


def test_summon_screen_patience_is_time_not_loop_count(monkeypatch):
    """Игра тормозит: каждый круг дольше - ждём всё равно ~15 с, а не 25 кругов."""
    clock = [1000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    c = _col(clock, lambda: (clock.__setitem__(0, clock[0] + 3), [])[1])      # чтение экрана занимает 3 с
    assert c._cards_result("l2m", 1, "Муха") is False
    assert clock[0] - 1000.0 < 40


def test_alch_targets_already_in_list_are_not_added_again(monkeypatch):
    """29.11 15:16: цели остаются в окне после «крестика» - второй раз их не добавляем."""
    clock = [1000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    lines = [W("автоматический прогноз", 100, 760)] + [W(name, 60, 100 + 40 * i) for i, (_, name) in enumerate(ALCH_TARGETS)]
    c = _col(clock, lambda: lines)
    c._alch_targets(1, "Муха")
    assert not any("добавить цель" in w for w in c.clicks), c.clicks
    assert sum("уже в списке" in m for m in c.log.lines) == len(ALCH_TARGETS)


def test_alch_targets_missing_are_added(monkeypatch):
    """Обратное: если в списке пусто и есть «Нажмите здесь…», цель добавляется (иначе тест выше ничего не значит)."""
    clock = [1000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    lines = [W("автоматический прогноз", 100, 760), W("Нажмите здесь чтобы добавить целевой предмет", 60, 200)]
    c = _col(clock, lambda: lines)
    c._alch_targets(1, "Муха")
    assert any("добавить цель" in w for w in c.clicks)


def test_purple_main_in_offline_does_not_block_gear_accounts():
    """01.12: остальные аккаунты открываются из шестерёнки и без запущенного основного; основной в офлайне не запускаем."""
    import types
    from core import launchers as L
    cls = next(v for v in vars(L).values() if isinstance(v, type) and hasattr(v, "pu_main_running"))
    lc = cls.__new__(cls)
    lc.log = VLog([0.0])
    lc.win = types.SimpleNamespace(activate=lambda ph: None)
    lc._pu_gear_open = lambda ph: False
    lc.pu_state = lambda ph: ("play", False)           # страница игры, основной не запущен
    lc.main_off = lambda: True
    lc.lclick = lambda *a, **k: (_ for _ in ()).throw(AssertionError("основной в офлайне нельзя запускать"))
    assert lc.pu_main_running(1, lambda: [], timeout=5) is True


def test_summon_animation_taps_by_its_own_clock(monkeypatch):
    """09.12: после «Повтор» новая анимация считается заново: тапы примерно через 2 и 4 с, не сразу."""
    clock = [1000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    frames = [[W("Повтор", 500, 760)]] + [[]] * 40 + [[W("Выход", 500, 760)]]
    c = _col(clock, lambda: frames.pop(0) if len(frames) > 1 else frames[0])
    c.key = lambda *a: "k"
    c._bag_wait = lambda *a, **k: True
    t_press = []
    orig = c.click
    c.click = lambda x, y, why, *a, **k: (t_press.append((round(clock[0] - 1000.0, 1), why)), orig(x, y, why))[1]
    assert c._cards_result("l2m", 1, "Муха") is True
    taps = [t for t, why in t_press if "тап" in why]
    assert len(taps) == 2 and 1.5 <= taps[0] <= 3 and taps[1] >= 3.5, t_press
