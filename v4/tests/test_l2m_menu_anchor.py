"""07.12: when the L2M schedule ends, the "Schedule" icon in the menu gets coloured dots on its rings. The old anchor
compared the rings too, so the open menu was not recognised; the agent kept pressing the menu button (which closes it)
and failed with "the screen does not change after 6 attempts". The rings are now transparent in the anchor."""
import os

import numpy as np
from PIL import Image

from autonomo.platform.vision import Anchor, Screen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "plugins", "l2m", "anchors", "l2m_menu.png")


def _screen(dots):
    a = Anchor("l2m_menu", 0, 0, 0, 0, PATH)
    img = np.array(Image.open(PATH).convert("RGB")).astype(np.int16)
    rng = np.random.default_rng(1)
    s = rng.integers(10, 45, (200, 300, 3)).astype(np.int16)         # dark, semi-transparent menu background
    X, Y = 100, 70
    mask = img.sum(axis=2) > 0
    s[Y:Y + a.h, X:X + a.w][mask] = img[mask]
    if dots:                                                           # coloured dots on the rings (schedule ended)
        for i, col in enumerate(((220, 40, 40), (40, 200, 90), (60, 120, 230))):
            s[Y - 2:Y + 4, X + 18 + i * 12:X + 24 + i * 12] = col
    return a, Screen(s, 0, 0), (X, Y)


def test_menu_found_with_and_without_badge_dots():
    for dots in (False, True):
        a, scr, (X, Y) = _screen(dots)
        assert a.find(scr, X, Y, 20) == (X, Y), dots


def test_rings_are_transparent_in_anchor():
    img = np.array(Image.open(PATH).convert("RGB"))
    assert img[0:6].sum() == 0


def test_check_does_not_count_awake_world_or_unknown_as_working():
    """07.12 21:31: 4 L2M windows were counted "working" without a look: awake in the world (schedule not running) and
    unknown screens were silently ready. Now the world is a repair case and an unknown screen is reported."""
    from plugins.l2m.plugin import L2MPlugin as p
    assert "l2m_world" in p.bad_screens and "l2m_world2" in p.bad_screens
    assert "l2m_done" in p.good_screens and p.report_unknown_check
    assert p.why["l2m_world"]
