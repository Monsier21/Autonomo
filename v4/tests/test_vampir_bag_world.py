"""01.12 08:02: Vampir Hanniba - после рынка раздел остался открытым, значок сумки не сработал, «Массовый разбор» не открылся.
Перед сумкой агент должен убедиться, что он в мире, и закрыть раздел, если нет."""
import types

from core.col_vampir import VampirMixin


class Log:
    def __call__(self, m, **k): pass
    def sleep(self, s): pass


def make(in_world, menu_up=False):
    o = types.SimpleNamespace()
    o.log, o.ev, o._menu_up = Log(), [], menu_up
    o.on = lambda g, sk: True
    o.allow = {"chests", "dismantle"}
    o.quick_world = lambda g, h: o.ev.append("quick_world") or in_world
    o.back = lambda g, h, n=3, **k: o.ev.append("back")
    o._vp = lambda h, pos: pos
    o.click = lambda *a, **k: o.ev.append("click:" + a[2]) or False     # False - сумку не открываем, дальше не идём
    return o


def test_section_left_open_is_closed_before_bag_icon():
    o = make(in_world=False)
    VampirMixin.vampir_bag(o, 1, "Hanniba")
    assert o.ev[:3] == ["quick_world", "back", "click:Vampir Hanniba: сумка (значок вверху)"], o.ev


def test_already_in_world_no_extra_back():
    o = make(in_world=True)
    VampirMixin.vampir_bag(o, 1, "Hanniba")
    assert "back" not in o.ev and o.ev[-1].startswith("click:")


def test_menu_up_still_handled_as_before():
    o = make(in_world=True, menu_up=True)
    VampirMixin.vampir_bag(o, 1, "Hanniba")
    assert o.ev[0] == "back" and o._menu_up is False
