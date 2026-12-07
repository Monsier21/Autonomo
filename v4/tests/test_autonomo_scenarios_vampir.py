"""Autonomo этап Vampir: сценарии прогона окна RF (проверка навыка, событие выкл., сбой инвентаря, расписание кончилось) -
по плагину и по-старому вызовы должны совпасть один в один."""
import pytest

from core.collector_common import SectionStop
from plugins.vampir.plugin import PLUGIN
from tests.test_autonomo_scenarios import _make


def _make_v(rec, sc):
    c = _make(rec, dict(sc, todo=sc.get("todo", ["достижения", "портреты", "почта"])))
    c.on = lambda g, s: s in sc.get("skills", ("chests", "dismantle"))

    def vampir_bag(h, nick):
        rec.append(("vampir_bag", h, nick))
        err = sc.get("bag_raises")
        if err:
            raise err
        return 3
    c.vampir_bag = vampir_bag
    c.r.settle_window = lambda g, h: rec.append(("settle", g, h)) or True
    return c


SCENARIOS = {
    "обычный": {},
    "сумка: закончили по ответу": {"bag_raises": SectionStop()},
    "сумка: сбой": {"bag_raises": RuntimeError("x")},
    "ошибка в разделе": {"raise_on": ("достижения",)},
    "проверка навыка: сундуки": {"only": ("vampir", "chests", "n")},
    "проверка навыка: разбор": {"only": ("vampir", "dismantle", "n")},
    "проверка навыка: почта": {"only": ("vampir", "mail", "n")},
    "утренний прогон": {"only": ("vampir", "morning", "n")},
}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_vampir_scenario_same_calls(name):
    sc = SCENARIOS[name]
    old, new = [], []
    c1 = _make_v(old, sc)
    c1._hooks_for = lambda g: None
    c1._one("vampir", 1, "n")
    c2 = _make_v(new, sc)
    c2._hooks_for = lambda g: PLUGIN
    c2._one("vampir", 1, "n")
    assert new == old
    assert c1.stats == c2.stats
    assert old                                          # сценарий реально что-то сделал
