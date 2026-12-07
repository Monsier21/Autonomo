"""Сумка переполнена (L2M 29.11): агент понимает сообщение игры и больше не жмёт «получить» в этом окне."""
import numpy as np

from core import collector as C


def mk():
    c = C.Collector.__new__(C.Collector)
    c.stats, c._nick = {}, "Hanniba"
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    return c


def test_bag_messages():
    for t in ("невозможно использовать, так как сумка переполнена. освободите место в сумке.",
              "задание больше не действует из-за нехватки места в сумке или перегруза."):
        c = mk()
        c._bag_check("l2m", [(t, [])])
        assert c._bag_full and "сумка переполнена" in c.stats["notes"][0]
    c = mk()
    c._bag_check("l2m", [("получить награду", [])])
    assert not getattr(c, "_bag_full", False)


def test_no_claim_when_full():
    c = mk()
    c._bag_full = True
    assert c.click(10, 10, "«Получить»", "l2m", 1, "сезонный", "получить", "claim") is False


def test_stuck_task_stops():
    """Кнопка «Получить» вверху есть, но задание не уходит - после 2 повторов агент перестаёт жать."""
    c = mk()
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[280:325, 1240:1410] = (240, 130, 20)                 # оранжевая кнопка
    frame[285:320, 200:900] = (200, 200, 200)                  # название задания
    scr = type("S", (), {"crop": lambda s, x, y, w, h: frame})()
    c.ctx = type("X", (), {"grab": lambda s: scr})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.words = lambda g, h, region=None, scale=None: []
    clicks = []
    c.click = lambda *a, **k: clicks.append(a[2]) or True
    c.phrase = lambda *a, **k: []
    c.season_claim("l2m", 1, "L2M «сезонный»")
    assert 1 <= len([x for x in clicks if "задание" in x]) <= 3      # не 15 раз подряд
