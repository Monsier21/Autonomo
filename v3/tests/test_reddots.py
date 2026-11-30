"""Красные точки-уведомления на реальных снимках ваших игр (найдены ровно те, что видны глазом)."""
import os
import sys

import numpy as np
import pytest
from PIL import Image

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from core.reddots import find_dots  # noqa: E402

CASES = [
    # снимок, игра, ожидаемые центры точек (x, y)
    ("shots/ref_rf_sched_on.png", "rf", [(2043, 57), (2390, 57), (2503, 55)]),
    ("shots/ref_vampir_support_toast.png", "vampir", [(2387, 21), (2515, 21)]),
    ("../run_shots/20261124-074627-015.png", "l2m", [(1586, 15), (1656, 15), (1874, 22)]),
    # меню RF: 8 точек на пунктах меню + 1 ложная на нике монстра в центре (центр мира Сборщик исключает зоной)
    ("../run_shots/20261124-073533-826.png", "rf", [(2043, 45), (2159, 45), (2390, 45), (1928, 472), (2043, 471),
                                                    (2043, 615), (1928, 760), (2043, 903)]),
]


@pytest.mark.parametrize("path,game,expect", CASES)
def test_real_screens(path, game, expect):
    p = os.path.join(BASE, path)
    if not os.path.exists(p):
        pytest.skip("нет снимка")
    a = np.array(Image.open(p).convert("RGB"))
    dots = find_dots(a, scale=a.shape[1] / 2560, game=game, exclude=[(0.35, 0.25, 0.7, 0.7)])
    got = [(x, y) for x, y, _ in dots]
    for ex, ey in expect:
        assert any(abs(x - ex) <= 4 and abs(y - ey) <= 4 for x, y in got), f"не найдена точка {ex, ey}: {got}"
    assert len(got) == len(expect), f"лишние точки: {got}"
