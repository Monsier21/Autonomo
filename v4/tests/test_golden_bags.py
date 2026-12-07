"""Эталонные кадры сумки алхимии (снято с живых прогонов 29.11): геометрия клеток, метки +N, цветность, стопки.
Читаем КАК В ИГРЕ (метки и цвет - с кадра), подменяем только OCR и подсказку (названия из expected.json)."""
import plugins.l2m.alchemy_rules as AR   # noqa: E402  (правила алхимии L2M - в плагине)
import json
import os
import tempfile

import numpy as np
from PIL import Image

from core import collector as C

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GD = os.path.join(BASE, "tests", "data", "golden")
EXP = json.load(open(os.path.join(GD, "expected.json"), encoding="utf-8"))


def run(name):
    e = EXP[name]
    frame = np.asarray(Image.open(os.path.join(GD, name + ".png")).convert("RGB"))
    c = C.Collector.__new__(C.Collector)
    c.mem_path = os.path.join(tempfile.mkdtemp(), "collector_memory.json")
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None,
                           "check_stop": lambda s: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: frame})()})()
    from core.itemcat import MarkDigits
    c._marks = MarkDigits(BASE)                                              # эталоны меток - боевые
    c.words = lambda g, h, region=None, scale=None, fast=False: []          # OCR не нужен: метки - по эталонам
    cells = [(rx, ry) for ry in AR.ALCH["rows"] for rx in AR.ALCH["cols"]]
    asked = []

    def tip(h, cx, cy):
        i = cells.index((round(cx), round(cy)))
        asked.append(i)
        c._last_rank = e.get("ranks", {}).get(str(i), "blue")
        return e["names"].get(str(i), "")
    c._alch_cell_name = tip
    c._cell_plus = lambda h, cx, cy, scale=4: 0
    plan = c._alch_plan(1, "X")
    return c, plan, cells, asked


def test_golden_bags():
    for name, e in EXP.items():
        c, plan, cells, asked = run(name)
        if plan is None:
            assert e.get("allow_none"), name                                # бижутерии +1 нет - отказ, а не чужие предметы
            continue
        idx = [cells.index((round(cx), round(cy))) for cx, cy, _ in plan]
        assert set(idx[:2]) <= set(e["jewel_cells"]), (name, idx)          # круги 1-2: только бижутерия +1
        assert not set(idx) & set(e["never"]), (name, idx)                  # +6/+4.. в круги 3-5 не берём без нужды
        assert max(asked + idx) <= e["last_scanned"], (name, asked, idx)    # за первую стопку материалов не лезем


def test_bag_grid_from_frame():
    for name in EXP:
        a = np.asarray(Image.open(os.path.join(GD, name + ".png")).convert("RGB"))
        cols, rows = C.Collector.bag_grid(a)
        assert all(abs(x - y) <= 3 for x, y in zip(cols, AR.ALCH["cols"])), cols
        assert all(abs(x - y) <= 3 for x, y in zip(rows, AR.ALCH["rows"])), rows
    # окно сдвинулось вниз на 30 px - сетка следует за кадром
    a = np.asarray(Image.open(os.path.join(GD, "bag_155905.png")).convert("RGB"))
    b = np.zeros_like(a)
    b[30:] = a[:-30]
    cols, rows = C.Collector.bag_grid(b)
    assert abs(rows[0] - (AR.ALCH["rows"][0] + 30)) <= 3
    assert C.Collector.bag_grid(np.zeros((1080, 1920, 3), np.uint8)) is None
