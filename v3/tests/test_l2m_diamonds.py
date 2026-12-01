"""Алмазы L2M: число из верхней панели читается по шаблонам цифр на реальных снимках (в т.ч. короткие 0/56/81)."""
import glob
import os
import sys
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import l2m_diamonds as L2   # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "l2m_bar")


class TestL2mDiamonds(unittest.TestCase):
    def test_real_bars(self):
        files = sorted(glob.glob(os.path.join(DATA, "*.png")))
        self.assertGreaterEqual(len(files), 9)
        for p in files:
            want = os.path.basename(p).split("_")[0]
            val, why = L2.read_strip(np.array(Image.open(p).convert("RGB")))
            if want == "none":
                self.assertIsNone(val, p)
            else:
                self.assertEqual(val, int(want), f"{p}: {why}")

    def test_full_window_offsets(self):
        bar = np.array(Image.open(glob.glob(os.path.join(DATA, "56_*.png"))[0]).convert("RGB"))
        img = np.zeros((1080, 1920, 3), dtype=np.int16)
        img[0:64, 760:1000] = bar
        self.assertEqual(L2.read_image(img), (56, "ок"))
        self.assertTrue(L2.asleep(img))

    def test_covered_digit_rejected(self):
        bar = np.array(Image.open(glob.glob(os.path.join(DATA, "154_*.png"))[0]).convert("RGB"))
        bar[20:45, 145:160] = 255      # первая цифра закрыта белым - число не должно стать «54»
        self.assertIsNone(L2.read_strip(bar)[0])


if __name__ == "__main__":
    unittest.main()


def test_runner_reads_wakes_and_sends(tmp_path):
    """Окно спит -> протяжка -> число читается дважды одинаково -> PUT только количества; прошлое значение в UTF-16."""
    from core.cycle import Runner
    from core.vision import Screen
    bar = np.array(Image.open(glob.glob(os.path.join(DATA, "81_*.png"))[0]).convert("RGB"))
    awake = np.full((1080, 1920, 3), 90, dtype=np.int16)
    awake[0:64, 760:1000] = bar
    state = {"img": np.zeros((1080, 1920, 3), dtype=np.int16)}
    calls = []
    (tmp_path / "v3").mkdir()
    (tmp_path / "diamonds_last.ini").write_text("[last]\nt5=374\n", encoding="utf-16")
    r = Runner.__new__(Runner)
    r.base = str(tmp_path / "v3")
    r.log = type("L", (), {"__call__": lambda s, *a, **k: calls.append(("log", a[0])), "sleep": lambda s, x: None})()
    r.games = {"l2m": type("G", (), {"normalize": lambda s, w, h: None})()}
    r.win = type("W", (), {"activate": staticmethod(lambda h: None), "is_min": staticmethod(lambda h: False), "rect": staticmethod(lambda h: (0, 0, 1920, 1080))})()
    inp = type("I", (), {"swipe": staticmethod(lambda *a, **k: (calls.append(("swipe",)), state.update(img=awake)))})()
    r.ctx = type("C", (), {"grab": staticmethod(lambda: Screen(state["img"])), "inp": inp})()
    r._v1_settings = lambda: {"DiamondsDryRun": "0", "DiamondsToken": "x"}
    r._diamond_http = lambda m, p, b: (calls.append((m, p, b)), (200, "{}"))[1]
    line = r.read_l2m_diamond(5, "L2m", "Brinisbar", 1)
    # падение 374 -> 81 сомнительно: первое такое чтение держим (LESSONS R4), отправляем при подтверждении в следующем прогоне
    assert "не отправлено до подтверждения" in line and not [c for c in calls if c[0] == "PUT"]
    state["img"] = np.zeros((1080, 1920, 3), dtype=np.int16)
    line = r.read_l2m_diamond(5, "L2m", "Brinisbar", 1)
    assert line.startswith("алмазы L2m / Brinisbar: отправлено: 81")
    assert ("swipe",) in calls
    assert ("PUT", "/api/diamonds", {"game": "L2m", "nickname": "Brinisbar", "amount": 81}) in calls
    assert "t5=81" in (tmp_path / "diamonds_last.ini").read_text(encoding="utf-16")


def test_dark_grass_is_not_sleep():
    """29.11 Lakemoredi: тёмная трава на переднем плане попала на 9 из 12 точек - это не сон."""
    import numpy as np
    from core import l2m_diamonds as L2
    a = np.full((1080, 1920, 3), 150, np.uint8)
    h, w = a.shape[:2]
    for j in range(3):
        for i in range(4):
            if j * 4 + i < 10:
                cy, cx = int(h * (j + 0.5) / 3), int(w * (i + 0.5) / 4)
                a[cy - 60:cy + 60, cx - 60:cx + 60] = 10   # тёмные стебли ровно в точках проверки
    assert not L2.asleep(a)
    assert L2.asleep(np.full((1080, 1920, 3), 8, np.uint8))
