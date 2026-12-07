"""Autonomo этап RF: сценарии прогона окна RF (проверка навыка, событие выкл., сбой инвентаря, расписание кончилось) -
по плагину и по-старому вызовы должны совпасть один в один."""
import pytest

from core.collector_common import SectionStop
from plugins.rf.plugin import PLUGIN
from tests.test_autonomo_scenarios import _make


def _js(o):
    """Для сравнения с эталоном: множество - отсортированным списком (порядок set меняется от запуска к запуску)."""
    return sorted(o) if isinstance(o, (set, frozenset)) else repr(o)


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
    """07.12: старый Collector._one удалён; эталон - его вызовы в этих сценариях (tests/data/autonomo_golden_scenarios.json)."""
    import json
    import os
    gold = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "autonomo_golden_scenarios.json"),
                          encoding="utf-8"))["rf|" + name]
    sc = SCENARIOS[name]
    new = []
    c = _make_rf(new, sc)
    c._one("rf", 1, "n")
    assert json.loads(json.dumps(new, ensure_ascii=False, default=_js)) == gold["calls"]
    assert json.loads(json.dumps(c.stats, ensure_ascii=False, default=_js)) == gold["stats"]
    assert new
