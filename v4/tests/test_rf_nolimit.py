"""30.11 21:29: у RF кончилось время расписания («Нельзя установить расписание», остаток 00:00:00) - агент крутился
экран расписания <-> диалог запуска. Должен: «Отмена», назад из расписания, закрыть меню, в сон (кнопка энергосбережения)."""
import os

import yaml

from core.engine import ClientRun

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ST = yaml.safe_load(open(os.path.join(ROOT, "plugins", "rf", "game.yaml"), encoding="utf-8"))["states"]


def _run():
    c = ClientRun.__new__(ClientRun)
    c.flags, c.marks, c.timers, c.counters, c.once = set(), {}, {}, {}, set()
    c.clicks = []
    c.click = lambda x, y: c.clicks.append((x, y))
    c.log = type("L", (), {"sleep": staticmethod(lambda s: None)})()
    c.wait_gone = lambda *a, **k: True
    return c


def _step(c, state):
    for s in ST[state]["steps"]:
        if c.cond_ok(s, 0, state):
            c.do_step(s, state, None)
            return


def test_second_start_dialog_cancels_and_leaves_to_sleep():
    c = _run()
    _step(c, "rf_dialog")                       # первый диалог: «Проверка»
    assert c.clicks[-1] == (1471, 964) and "dlg1" in c.flags
    _step(c, "rf_dialog")                       # снова диалог - запуск не вышел
    assert c.clicks[-1] == (1120, 989) and {"nolimit", "post"} <= c.flags
    _step(c, "rf_sched")                        # экран расписания: больше не жмём «Начать», выходим назад
    assert c.clicks[-1] == (78, 99)
    _step(c, "rf_menu")                         # меню: закрыть, а не открывать расписание снова
    assert c.clicks[-1] == (2481, 81)
    _step(c, "rf_world")                        # мир: кнопка энергосбережения (сон), а не меню
    assert c.clicks[-1] == (79, 867)


def test_normal_start_still_clicks_start_and_menu():
    c = _run()
    _step(c, "rf_menu")
    assert c.clicks[-1] == (2356, 639)
    _step(c, "rf_sched")
    assert c.clicks[-1] == (2263, 1310)


def test_red_warning_with_time_left_is_not_nolimit():
    """05.12: «Время доб. | Нельзя установить расписание» при «Осталось 10:00:00» - расписание запускается
    (в т.ч. когда значок песочных часов читается как лишний символ перед временем)."""
    import re
    ov = ST["rf_sched"]["text_override"]
    nolimit = next(o["re"] for o in ov if o["state"] == "rf_sched_nolimit")
    for t_ in ("время доб. нельзя установить расписание | осталось | 10:00:00 | начать развед.",
               "осталось 10:00:00 | время доб. нельзя установить расписание",
               "время доб. нельзя установить расписание | осталось | x 10:00:00",
               "время доб. нельзя установить расписание | осталось | ъ | z 10:00:00",
               "время доб. нельзя установить расписание | осталось | 1:30:00",
               "время доб. нельзя установить расписание | осталось | 0:30:00"):
        assert not re.search(nolimit, t_), t_
    assert re.search(nolimit, "время доб. нельзя установить расписание | осталось | 00:00:00")
    assert re.search(nolimit, "время доб. нельзя установить расписание | осталось | x 0:00:00")
    assert re.search(nolimit, "недостаточно времени | осталось 10:00:00")
