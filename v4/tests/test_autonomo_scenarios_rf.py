"""Autonomo этап RF: сценарии прогона окна RF (проверка навыка, событие выкл., сбой инвентаря, расписание кончилось) -
по плагину и по-старому вызовы должны совпасть один в один."""
import pytest

from core.collector_common import SectionStop
from plugins.rf.plugin import PLUGIN
from tests.test_autonomo_scenarios import _make


def _make_rf(rec, sc):
    c = _make(rec, dict(sc, todo=sc.get("todo", ["аукцион", "событие", "награды"])))
    c.on = lambda g, s: s in sc.get("skills", ("events", "dismantle"))

    def rf_dismantle(h, nick):
        rec.append(("rf_dismantle", h, nick))
        err = sc.get("dismantle_raises")
        if err:
            raise err
        return 3
    c.rf_dismantle = rf_dismantle
    c.rf_event_bar = lambda h, nick: rec.append(("rf_event_bar", h, nick)) or 2
    c._verify = lambda *a: rec.append(("verify",) + a)
    if sc.get("sched_over"):
        c._rf_sched_over = {1}
    c.r.run_client = lambda g, h, n: rec.append(("run_client", g, h, n)) or (True, None)
    c.r.settle_window = lambda g, h: rec.append(("settle", g, h)) or True
    return c


SCENARIOS = {
    "обычный": {},
    "событие выключено": {"skills": ("dismantle",)},
    "расписание кончилось (было окно итогов)": {"sched_over": True},
    "инвентарь: закончили по ответу": {"dismantle_raises": SectionStop()},
    "инвентарь: сбой": {"dismantle_raises": RuntimeError("x")},
    "ошибка в разделе": {"raise_on": ("аукцион",)},
    "проверка навыка: разбор": {"only": ("rf", "dismantle", "n")},
    "проверка навыка: событие": {"only": ("rf", "events", "n")},
    "проверка навыка: аукцион": {"only": ("rf", "auction", "n")},
    "утренний прогон": {"only": ("rf", "morning", "n")},
}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_rf_scenario_same_calls(name):
    sc = SCENARIOS[name]
    old, new = [], []
    c1 = _make_rf(old, sc)
    c1._hooks_for = lambda g: None
    c1._one("rf", 1, "n")
    c2 = _make_rf(new, sc)
    c2._hooks_for = lambda g: PLUGIN
    c2._one("rf", 1, "n")
    assert new == old
    assert c1.stats == c2.stats
    assert old                                          # сценарий реально что-то сделал
