"""Autonomo этап 2: сценарии прогона окна L2M, которых нет в записях показом (сумка полна, второй заход в почту,
расписание кончилось, ошибка в разделе) - по плагину и по-старому вызовы должны совпасть один в один."""
import pytest

from core.collector import Collector
from plugins.l2m.plugin import PLUGIN


def _js(o):
    """Для сравнения с эталоном: множество - отсортированным списком (порядок set меняется от запуска к запуску)."""
    return sorted(o) if isinstance(o, (set, frozenset)) else repr(o)


class _Log:
    def __init__(self, rec):
        self.rec = rec

    def __call__(self, msg, level="info", **k):
        self.rec.append(("log", msg))

    def check_stop(self):
        pass

    def shot(self, *a, **k):
        return None


def _make(rec, sc):
    c = Collector.__new__(Collector)
    c.stats, c.mode, c.only = {}, "auto", sc.get("only")
    c.log = _Log(rec)

    def stub(name, ret=None, side=None):
        def f(*a, **k):
            rec.append((name, a[1:] if a and a[0] == "l2m" else a))
            if side:
                side(*a, **k)
            return ret(*a, **k) if callable(ret) else ret
        return f
    todo = sc.get("todo", ["почта", "бонусы", "сезонный"])

    def claim(g, h, nick, label, lines):
        if label in sc.get("fill_bag_on", ()):
            c._bag_full = True
        if label in sc.get("raise_on", ()):
            raise RuntimeError("сбой раздела")
        return 1
    for name, ret in {"wake": None, "back": None, "menu_open": [("m", [])], "open_menu": [("m", [])],
                      "close_menu": None, "_open_packs": 2, "l2m_alchemy": 1, "l2m_shop": 1, "_claim_again": 1,
                      "_mail_again": 1, "_bag_state_put": None, "_diamonds_after": None, "day_mark": None,
                      "_verify_sleep": None, "trace": None, "l2m_restart_schedule": True,
                      "_cards_safe": 1}.items():
        setattr(c, name, stub(name, ret))
    c.dotted = stub("dotted", lambda *a: list(todo))
    c._claim_section = stub("_claim_section", side=None, ret=claim)
    c._verify_menu = stub("_verify_menu", side=lambda g, h, nick, todo_, done, starved: setattr(
        c, "_mail_retry", sc.get("mail_retry", False)))
    c._alch_stuck = lambda h: False
    c._bag_tight = lambda nick: sc.get("tight", False)
    c.on = lambda g, s: s in sc.get("skills", ("cards", "souls", "alchemy", "shop"))
    c.shop_done = lambda nick: sc.get("shop_done", False)
    c.label_on = lambda g, l: True
    c.rect = lambda h: (0, 0, 100, 100)
    c.phrase = lambda *a, **k: []
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: None})()})()

    class R:
        def __init__(self):
            self._l2m_lost = {1: sc.get("lost", False)}
        def l2m_sleep_if_awake(self, h, resched=None):
            rec.append(("sleep", h))
        def park(self, g, h):
            rec.append(("park", h))
        def settle_window(self, g, h):
            return True
    c.r = R()
    return c


SCENARIOS = {
    "обычный": {},
    "сумка полна на бонусах": {"fill_bag_on": ("бонусы",)},
    "сумка полна, магазин не сделан": {"fill_bag_on": ("почта",), "shop_done": False},
    "второй заход в почту": {"mail_retry": True},
    "сумка была почти полна": {"tight": True},
    "расписание кончилось": {"lost": True},
    "ошибка в разделе": {"raise_on": ("бонусы",)},
    "проверка навыка: магазин": {"only": ("l2m", "shop", "n")},
    "проверка навыка: алхимия": {"only": ("l2m", "alchemy", "n")},
    "проверка навыка: карты": {"only": ("l2m", "cards", "n")},
    "проверка навыка: почта": {"only": ("l2m", "mail", "n")},
    "без навыков сумки": {"skills": ("shop",), "fill_bag_on": ("почта",)},
}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_scenario_same_calls(name):
    """07.12: старый Collector._one удалён; эталон - его вызовы в этих сценариях (tests/data/autonomo_golden_scenarios.json)."""
    import json
    import os
    gold = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "autonomo_golden_scenarios.json"),
                          encoding="utf-8"))["l2m|" + name]
    sc = SCENARIOS[name]
    new = []
    c = _make(new, sc)
    c._one("l2m", 1, "n")
    assert json.loads(json.dumps(new, ensure_ascii=False, default=_js)) == gold["calls"]
    assert json.loads(json.dumps(c.stats, ensure_ascii=False, default=_js)) == gold["stats"]
    assert new
