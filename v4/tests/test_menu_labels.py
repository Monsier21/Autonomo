"""07.12: подпись пункта меню не прочиталась («почта» -> «пои“ та», строка «задания/магазин» - мусор) - красная точка
у её значка не терялась бы: сначала похожая подпись, иначе место, где пункт стоял раньше (меню в игре не двигается)."""
import json

import numpy as np

from core import collector as C
from core.collector import Collector


def _w(t, x, y):
    ws = t.lower().split()
    return (t.lower(), [{"t": wd, "x": x + 60 * i, "y": y, "w": 50, "h": 20} for i, wd in enumerate(ws)])


def _c(tmp_path, dots):
    c = Collector.__new__(Collector)
    logs = []
    c.log = type("L", (), {"__call__": lambda s, m, **k: logs.append(m), "sleep": lambda s, t: None})()
    c.logs = logs
    c.mem_path = str(tmp_path / "collector_memory.json")
    c.rect = lambda h: (0, 0, 2560, 1440)
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: np.zeros((10, 10, 3), np.uint8)})()})()
    c.label_on = lambda g, l: True
    c.menu_case = lambda *a: None
    C.reddots.find_dots, old = (lambda a, scale=1, game=None: list(dots)), C.reddots.find_dots
    return c, old


def _dot_for(cx, cy, g="l2m"):
    bx0, bx1, by0, by1 = C.DOT_BOX[g]
    return (cx + (bx0 + bx1) / 2 * 2560, cy + (by0 + by1) / 2 * 1440, 1)


def test_unread_label_dot_found_by_remembered_place(tmp_path):
    mail = (1985, 1312)                                          # центр подписи «почта» (кадр 2560x1440)
    c, old = _c(tmp_path, [_dot_for(*mail)])
    try:
        icon_y = (mail[1] - C.ICON_DY["l2m"] * 1440) / 1440
        (tmp_path / "menu_labels.json").write_text(json.dumps({"l2m|почта": [mail[0] / 2560, icon_y]}), encoding="utf-8")
        lines = [_w("ж7 сезонный помощь", 1940, 1302)]          # «почта» не читается совсем
        assert c.dotted("l2m", 1, lines) == ["почта"]
        assert any("где пункт стоял раньше" in m for m in c.logs)
    finally:
        C.reddots.find_dots = old


def test_read_label_remembered_for_next_time(tmp_path):
    c, old = _c(tmp_path, [])
    try:
        c.dotted("l2m", 1, [_w("почта сезонный помощь", 1960, 1302)])
        d = json.loads((tmp_path / "menu_labels.json").read_text(encoding="utf-8"))
        assert "l2m|почта" in d and "l2m|сезонный" in d
    finally:
        C.reddots.find_dots = old


def test_no_dot_no_section(tmp_path):
    c, old = _c(tmp_path, [])
    try:
        (tmp_path / "menu_labels.json").write_text(json.dumps({"l2m|почта": [0.775, 0.88]}), encoding="utf-8")
        assert c.dotted("l2m", 1, [_w("пои“ та1", 1940, 1302)]) == []
    finally:
        C.reddots.find_dots = old


def test_mangled_label_found_by_similarity(tmp_path):
    mail = (1985, 1312)
    c, old = _c(tmp_path, [_dot_for(*mail)])
    try:
        assert c.dotted("l2m", 1, [_w("пои“ та", 1960, 1302)]) == ["почта"]     # кадр 07.12 15:49: «пои“ та»
    finally:
        C.reddots.find_dots = old
