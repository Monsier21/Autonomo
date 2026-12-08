"""08.12 20:08, L2M 06aHa: после «Выход» с длинной анимацией призыва экран ещё ~10 с был тёмным. Агент не дождался
сумки: решил «карт больше нет» (одна осталась), напечатал «Душ» в пустоту, при повторе значком закрыл уже открытую сумку
и кликом «в строку поиска» попал в квест - персонаж убежал к Бакалейщику (кадры 0096, 0101, 0107, ctrace_200904)."""
import time
import types

from core.col_l2m import L2MMixin
from core.collector import Collector


def W(text, x, y, h=20):
    ws, cx = [], x
    for t in text.split():
        ws.append(dict(t=t.lower(), x=cx, y=y, w=len(t) * 10, h=h))
        cx += len(t) * 10 + 8
    return (text.lower(), ws)


class VLog:
    def __init__(self, clock):
        self.clock, self.lines = clock, []

    def __call__(self, m, **k):
        self.lines.append(str(m))

    def sleep(self, s):
        self.clock[0] += s

    def check_stop(self):
        pass


BAG = [W("все 107/128", 760, 140), W("карта", 800, 150)]


def _col(clock, screen):
    c = Collector.__new__(Collector)
    c.log = VLog(clock)
    c.clicks = []
    c.rect = lambda h: (0, 0, 1000, 800)
    c.words = lambda g, h, region=None, scale=None, fast=False: screen()
    c._orange_span = lambda *a, **k: None
    c.click = lambda x, y, why, *a, **k: (c.clicks.append(why), True)[1]
    c.nap = lambda s: None
    c.trace = lambda *a, **k: None
    c._bag_words = ("карта", "душ")
    return c


def test_exit_waits_until_the_bag_is_back(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    st = {"exit_at": None}

    def screen():
        if st["exit_at"] is None:
            return [W("выход", 480, 750)]
        return BAG if clock[0] >= st["exit_at"] + 8 else []       # тёмный экран 8 с

    c = _col(clock, screen)
    click0 = c.click
    c.click = lambda x, y, why, *a, **k: (st.__setitem__("exit_at", clock[0]) if "Выход" in why else None,
                                         click0(x, y, why, *a, **k))[1]
    assert c._cards_result("l2m", 1, "06aHa") is True
    assert clock[0] >= st["exit_at"] + 8                         # дождался сумки, а не ушёл через 1 с
    assert c._bag_back is True


def test_bag_never_back_no_search_click(monkeypatch):
    """Сумка так и не вернулась: в «строку поиска» не жмём (там квесты), «пусто» по тёмному кадру не решаем."""
    clock = [1000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    c = _col(clock, lambda: [])
    c._bag_back = False
    assert c._open_word(1, "06aHa", "Душ", "душ") is None
    assert not any("строка поиска" in w for w in c.clicks), c.clicks


def _retry_obj(bag_shown):
    o = types.SimpleNamespace()
    o.log, o.events = VLog([0.0]), []
    res = iter([None, 1])
    o._at = lambda h, pos: pos
    o.click = lambda *a, **k: o.events.append("click") or True
    o.back = lambda g, h, n=3, **k: o.events.append("back")
    o._bag_count = lambda h: None
    o._bag_shown = lambda h: bag_shown
    o._open_word = lambda h, nick, word, what: o.events.append("word") or next(res)
    o._word_empty = False
    o._bag_free = None
    o.packs_mark = lambda *a: None
    o._bag_state_put = lambda *a, **k: None
    o.nap = lambda s: None
    o._verify = lambda *a, **k: None
    return o


def test_retry_does_not_close_an_open_bag():
    o = _retry_obj(bag_shown=True)
    assert L2MMixin.l2m_cards(o, 1, "06aHa", items=(("Душ", "душ"),)) == 1
    assert o.events[:4] == ["click", "word", "back", "word"], o.events   # значок сумки повторно не нажат


def test_retry_reopens_a_closed_bag():
    o = _retry_obj(bag_shown=False)
    assert L2MMixin.l2m_cards(o, 1, "06aHa", items=(("Душ", "душ"),)) == 1
    assert o.events[:5] == ["click", "word", "back", "click", "word"], o.events


def test_bag_gone_no_close_click():
    """Сумка не вернулась: «закрыть сумку» по координатам ушёл бы в мир - не жмём."""
    o = _retry_obj(bag_shown=False)
    o._open_word = lambda h, nick, word, what: (o.events.append("word"), setattr(o, "_bag_back", False), 1)[2]
    assert L2MMixin.l2m_cards(o, 1, "06aHa", items=(("Карта", "карт"),)) == 1
    assert o.events == ["click", "word"], o.events                       # только значок сумки
