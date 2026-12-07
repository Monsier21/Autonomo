"""06.12: «Получить» на аукционе сработал, но фон из кэша (с шумного экрана) поднял порог - «не отреагировала».
Кадры - из журнала шагов (shots/steps_20261206_115459, шаг 4)."""
import os

import numpy as np
from PIL import Image

from core import pace as P

FX = os.path.join(os.path.dirname(__file__), "fixtures")


class _Scr:
    def __init__(self, a):
        self.a = a

    def crop(self, x, y, w, h):
        return self.a


def _img(name):
    return np.asarray(Image.open(os.path.join(FX, name)).convert("RGB")).astype(np.int16)


def _pace(seq):
    it = iter(seq)
    last = [None]

    def grab():
        try:
            last[0] = next(it)
        except StopIteration:
            pass
        return _Scr(last[0])
    p = P.Pace(grab, sleep=lambda s: None)
    return p


def test_real_reaction_with_stale_noisy_cache_is_accepted():
    a, b = _img("react_auction_before.jpg"), _img("react_auction_after.jpg")
    p = _pace([b] * 400)
    before = P.sig(a)
    secs = p.after_click(1, (0, 0, 960, 540), before, base=29.7)     # порог 53.4, как в прогоне
    assert secs is not None


def test_no_change_still_no_reaction():
    a = _img("react_auction_before.jpg")
    p = _pace([a] * 400)
    assert p.after_click(1, (0, 0, 960, 540), P.sig(a), base=29.7) is None


def test_recheck_does_not_crash_on_noisy_screen():
    rng = np.random.default_rng(0)
    a = _img("react_auction_before.jpg")
    frames = [np.clip(a + rng.integers(-60, 60, a.shape, dtype=np.int16), 0, 255).astype(np.int16) for _ in range(12)] * 40   # шумный экран, фон высокий
    p = _pace(frames)
    p.after_click(1, (0, 0, 960, 540), P.sig(a), base=200.0)
    # фон этого экрана сейчас не ниже кэша - пересчёт не вмешивается (поведение как раньше)
    cur, fresh = p.noise((0, 0, 960, 540), n=3)
    assert fresh >= 0
