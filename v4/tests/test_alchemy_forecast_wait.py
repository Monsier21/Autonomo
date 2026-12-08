"""08.12 18:28: прогноз алхимии L2M ждал золотую цель без единой строки в журнале - сторож тишины
через 900 с принял это за зависание и перезапустил агента. Долгое ожидание должно быть видно в журнале."""
import types

from core import collector as C
from core.log import Log
from plugins.l2m import skills


def run_forecast(monkeypatch, gold_after):
    """Прогон ожидания на поддельных часах: возвращает (результат, времена строк журнала от клика до конца)."""
    now = [0.0]
    monkeypatch.setattr(skills, "time", types.SimpleNamespace(time=lambda: now[0]))
    lines = []

    class FakeLog:
        def __call__(self, msg, *a, **k):
            lines.append(now[0])

        def sleep(self, sec):
            now[0] += sec

    c = C.Collector.__new__(C.Collector)
    c.log = FakeLog()
    c.nap = lambda s: None
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.words = lambda *a, **k: []
    c.phrase = lambda *a, **k: [("кнопка", 1700, 950)]
    c.click = lambda *a, **k: True
    c.full_text = lambda w: "происходит остановка" if now[0] >= gold_after else "идет автоматический прогноз"
    c._alch_gold = lambda h: 0.3
    res = c._alch_prognosis(1, "X")
    return res, lines


def longest_silence(lines):
    return max(b - a for a, b in zip(lines, lines[1:]))


def test_long_forecast_is_not_silent(monkeypatch):
    res, lines = run_forecast(monkeypatch, gold_after=40 * 60)
    assert res is True
    assert longest_silence(lines) < Log.SILENCE_STEPS[-1] / 2


def test_short_forecast_adds_no_lines(monkeypatch):
    res, lines = run_forecast(monkeypatch, gold_after=30)
    assert res is True
    assert len(lines) == 2                      # «крутится» и «золотая цель выпала»
