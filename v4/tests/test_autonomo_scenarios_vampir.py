"""Autonomo этап Vampir: сценарии прогона окна RF (проверка навыка, событие выкл., сбой инвентаря, расписание кончилось) -
по плагину и по-старому вызовы должны совпасть один в один."""
import pytest

from core.collector_common import SectionStop
from plugins.vampir.plugin import PLUGIN
from tests.test_autonomo_scenarios import _make


def _js(o):
    """Для сравнения с эталоном: множество - отсортированным списком (порядок set меняется от запуска к запуску)."""
    return sorted(o) if isinstance(o, (set, frozenset)) else repr(o)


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
    """07.12: старый Collector._one удалён; эталон - его вызовы в этих сценариях (tests/data/autonomo_golden_scenarios.json)."""
    import json
    import os
    gold = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "autonomo_golden_scenarios.json"),
                          encoding="utf-8"))["vampir|" + name]
    sc = SCENARIOS[name]
    new = []
    c = _make_v(new, sc)
    c._one("vampir", 1, "n")
    assert json.loads(json.dumps(new, ensure_ascii=False, default=_js)) == gold["calls"]
    assert json.loads(json.dumps(c.stats, ensure_ascii=False, default=_js)) == gold["stats"]
    assert new
