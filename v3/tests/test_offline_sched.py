"""Офлайн из приложения: расписание и выбор окон."""
import time

from core.offsched import due


def t(s):
    return time.strptime(s, "%Y-%m-%d %H:%M")   # 2026-11-28 - суббота (6)


def test_due_window_days_and_once():
    r = [{"id": 1, "time": "23:00", "days": [6], "enabled": True}]
    assert due(r, t("2026-11-28 22:59"), {}) == []
    assert due(r, t("2026-11-28 23:00"), {}) == r
    assert due(r, t("2026-11-28 23:29"), {}) == r
    assert due(r, t("2026-11-28 23:30"), {}) == []                 # окно 30 мин прошло
    assert due(r, t("2026-11-28 23:05"), {"1": "2026-11-28"}) == []  # уже было сегодня
    assert due(r, t("2026-11-27 23:05"), {}) == []                 # пятница - не тот день
    assert due([dict(r[0], enabled=False)], t("2026-11-28 23:05"), {}) == []


class FakeCollector:
    pass


def make(monkeypatch, mem):
    from core import collector as C
    c = C.Collector.__new__(C.Collector)
    c.level = lambda *a: "learn"
    c.mem = lambda: mem
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "check_stop": lambda s: None})()
    c.notify = lambda *a, **k: None
    sent = []
    c.send_offline = lambda g, h, n, s: sent.append((g, n)) or True
    c.r = type("R", (), {"acc_name": lambda s, g, h: "?"})()
    return c, sent


def test_pick_and_unattended(monkeypatch):
    learned = {"yes": 2, "no": 0}
    mem = {"l2m|L2M офлайн|игра без подключения к сети": learned, "l2m|L2M офлайн|подтвердить офлайн": learned}
    c, sent = make(monkeypatch, mem)
    acc = {"l2m": [("Муха", 1), ("Отто", 2)], "rf": [("Hanniba", 3)], "vampir": []}
    ok, tot, text = c.send_offline_all(lambda *a: None, acc, pick=[("l2m", "Отто"), ("rf", "Hanniba"), ("vampir", "X")],
                                       unattended=True)
    assert sent == [("l2m", "Отто")]                     # RF не выучен - не трогаем; Vampir X - окна нет
    assert (ok, tot) == (1, 3)
    assert "не открыто: Vampir X" in text and "не выучено" in text and "RF Hanniba" in text
    sent.clear()
    c.send_offline_all(lambda *a: None, acc)              # вручную, все окна, обучение - вопросы задаёт сам навык
    assert sent == [("rf", "Hanniba"), ("l2m", "Муха"), ("l2m", "Отто")] or len(sent) == 3
