"""01.12 08:30: Лушпайка - после «Сезонного пропуска» раздел остался открытым, значок сумки не сработал, «Карта» печаталась
в пустоту. Теперь после настоящей неудачи (слово не ввелось) - закрыть разделы, нажать значок сумки ещё раз, одна попытка.
Сумку НЕ перенажимаем только из-за нечитаемого счётчика мест (читается не всегда - закрыли бы открытую сумку)."""
import types

from core.col_l2m import L2MMixin


class Log:
    def __init__(self): self.msgs = []
    def __call__(self, m, **k): self.msgs.append(m)
    def sleep(self, s): pass
    def check_stop(self): pass


def make(word_results):
    o = types.SimpleNamespace()
    o.log, o.events = Log(), []
    res = iter(word_results)
    o._at = lambda h, pos: pos
    o.click = lambda *a, **k: o.events.append("click") or True
    o.back = lambda g, h, n=3, **k: o.events.append("back")
    o._bag_count = lambda h: None                    # счётчик нечитаем - на решение не влияет
    o._bag_shown = lambda h: False                   # 01.12: сумки на экране нет - значок жмём
    o._open_word = lambda h, nick, word, what: o.events.append("word") or next(res)
    o._word_empty = False
    o._bag_free = None
    o.packs_mark = lambda *a: None
    o._bag_state_put = lambda *a, **k: None
    o.nap = lambda s: None
    o._verify = lambda *a, **k: None                 # проверка итога (07.12) - здесь не проверяется
    return o


def run(o):
    return L2MMixin.l2m_cards(o, 1, "Лушпайка", items=(("Карта", "карт"),))


def test_failed_typing_retries_once_after_closing_sections():
    o = make([None, 3])                              # первый раз не ввелось, после повтора - открыла 3 карты
    assert run(o) == 3
    assert o.events[:5] == ["click", "word", "back", "click", "word"], o.events
    assert any("не ввелось" in m for m in o.log.msgs)


def test_unreadable_counter_alone_does_not_trigger_retry():
    o = make([2])                                    # слово ввелось, счётчик не читается
    assert run(o) == 2
    assert "back" not in o.events and o.events.count("word") == 1


def test_gives_up_after_second_failure():
    o = make([None, None])
    assert run(o) == 0
    assert o.events.count("word") == 2 and o.events.count("back") == 1
