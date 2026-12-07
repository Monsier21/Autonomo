"""L2M: экономия энергии. Окно экономии, открывшееся с опозданием, не закрываем вторым кликом по молнии,
и затемнение от этого окна не считаем сном."""
import numpy as np
from core.cycle import Runner


class Scr:
    def __init__(self, st): self.st = st
    def crop(self, *a):
        v = 5 if self.st["state"] in ("panel", "sleep") else 120
        return np.full((60, 80, 3), v, dtype=np.uint8)
    def pil(self, *a): return self.st["state"]


def mk(start):
    st = {"state": start, "clicks": []}
    r = Runner.__new__(Runner)
    r.log = type("L", (), {"__call__": lambda s, *a, **k: st.setdefault("log", []).append(a[0]),
                           "check_stop": lambda s: None, "sleep": lambda s, x: None, "shot": lambda s, *a: None})()
    r.win = type("W", (), {"activate": staticmethod(lambda h: None),
                           "rect": staticmethod(lambda h: (0, 0, 1920, 1080))})()
    # в мире по центру тоже есть «Автоматическое расписание в процессе» - это не признак сна
    texts = {"panel": "включить режим экономии энергии игра без подключения к сети", "sleep": "игра без подключения к сети осталось 9 ч",
             "world": "автоматическое расписание в процессе"}
    ocr = type("O", (), {"available": True,
                         "read": staticmethod(lambda pil, *a: [{"text": texts[pil]}])})()

    def click(x, y, **k):
        st["clicks"].append((x, y))
        if (x, y) == (54, 484):
            st["state"] = "panel" if st["state"] == "world" else "world"     # молния открывает/закрывает окно
        elif (x, y) == (960, 545) and st["state"] == "panel":
            st["state"] = "sleep"
    r.ctx = type("C", (), {"grab": staticmethod(lambda: Scr(st)), "ocr": ocr,
                           "inp": type("I", (), {"click": staticmethod(click)})(), "on_unknown": lambda *a: None})()
    r.games = {"l2m": type("G", (), {"frame": staticmethod(lambda win, h: (None, lambda x, y: (x, y)))})()}
    r.read_offline_left = lambda g, h: None
    return r, st


def test_panel_already_open_presses_battery_not_bolt():
    r, st = mk("panel")
    assert r.l2m_to_sleep(1)
    assert st["clicks"] == [(960, 545)] and st["state"] == "sleep"


def test_world_bolt_then_battery():
    r, st = mk("world")
    assert r.l2m_to_sleep(1)
    assert st["clicks"] == [(54, 484), (960, 545)]


def test_already_asleep_no_clicks():
    r, st = mk("sleep")
    assert r.l2m_to_sleep(1) and st["clicks"] == []
