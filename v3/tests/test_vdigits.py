import glob, os
import numpy as np
import pytest
from PIL import Image
from core import vdigits as V

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _frame(stamp):
    return np.asarray(Image.open(os.path.join(BASE, "tests", "data", f"vampir_diamonds_{stamp}.png")).convert("RGB"))


def _crop(a, r):
    s = a.shape[1] / 2576
    x, y, w, h = [round(v * s) for v in r]
    return a[y:y + h, x:x + w]


def test_value_with_thousands_space():
    assert V.read(_crop(_frame("150105"), (1380, 288, 200, 60))) == "1871"


def test_other_row_not_in_training():
    assert V.read(_crop(_frame("150123"), (1380, 225, 200, 50))) == "3353"


def test_blank_region_is_empty_not_guess():
    assert V.read(_crop(_frame("150123"), (1100, 380, 200, 50))) == ""


def _img(name):
    return np.asarray(Image.open(os.path.join(BASE, "tests", "data", name)).convert("RGB"))


def test_digits_6_and_9_are_read():
    """05.12: в шаблонах не было 6 и 9 - число с ними не читалось (Hanniba на 79 вот-вот перейдёт на 90+)."""
    assert V.read(_img("vampir_gold_62710379.png"), max_len=8) == "62710379"


def test_single_zero_is_read():
    """05.12: «Обычный алмаз 0» (Brinisbar) не читался: требовалось минимум 2 знака."""
    assert V.read(_img("vampir_zero.png")) == "0"


def test_single_noise_glyph_is_not_a_digit():
    blank = np.zeros((50, 200, 3), dtype=np.uint8)
    assert V.read(blank) == ""
