"""06.12: остаток офлайна RF - окно «Выйти из игры?» с «Нет / Да / Режим вне игры» (кадр пользователя). Жмём только «Нет»."""
from core.collector import Collector


def _w(t, x, y):
    ws = t.lower().split()
    return (t.lower(), [{"t": wd, "x": x + 50 * i, "y": y, "w": 40, "h": 20} for i, wd in enumerate(ws)])


DLG = [_w("Выйти из игры?", 1280, 550), _w("Время режима вне игры 06:33:45", 1280, 830),
       _w("Нет", 950, 963), _w("Да", 1280, 963), _w("Пробел", 1280, 1012), _w("Режим вне игры", 1608, 963)]


def _c(dlg_after=()):
    c = Collector.__new__(Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    c.ctx = None
    c.stats = {}
    W = type("W", (), {"activate": lambda s, h: True, "exists": lambda s, h: True})
    c.win = W()
    c.rect = lambda h: (0, 0, 2560, 1440)
    c._k = lambda h: 1.0
    import tests.test_left_rf as T
    seq = [T.DLG, list(dlg_after)]
    c.words = lambda g, h, *a, **k: seq.pop(0) if seq else []
    c.clicks = []
    c.click = lambda x, y, why, *a, **k: c.clicks.append((int(x), int(y), why)) or True
    return c


def test_reads_left_and_presses_no_never_yes():
    c = _c()
    assert c._left_rf(1, "Brinisbar") == 393
    whys = [w for _, _, w in c.clicks]
    assert any("«Нет»" in w for w in whys)
    assert not any("«Да»" in w or "Режим вне игры»" in w.split(":")[-1] for w in whys[1:])
    assert c.clicks[-1][0] == 970


def test_without_no_button_closes_dialog_cross_not_yes():
    import tests.test_left_rf as T
    T.DLG = [d for d in DLG if d[0] != "нет"]
    try:
        c = _c()
        c._left_rf(1, "Hanniba")
        assert "крестик окна «Выйти из игры?»" in c.clicks[-1][2]
        assert c.clicks[-1][0] == int(2560 * 0.676)
    finally:
        T.DLG = DLG


def test_vampir_left_ignores_dungeon_timer():
    from core.offline import OfflineWatch as O
    t = "угасшее наследие (осталось 44 мин. 36 с.) 12 мин. 35 с. режим поддержки осталось 4 ч. 25 мин. автономный режим"
    assert O.parse_left(O, t) == 265
    assert O.parse_left(O, "осталось 57 мин. автономный режим") == 57


def test_time_reread_separately_when_dialog_text_misses_it():
    import tests.test_left_rf as T
    T.DLG = [_w("Выйти из игры?", 1280, 550), _w("Время режима вне игры 8", 1000, 830),
             _w("Нет", 950, 963), _w("Да", 1280, 963), _w("Режим вне игры", 1608, 963)]
    try:
        c = _c(dlg_after=[_w("06:27:11", 1420, 830)])
        assert c._left_rf(1, "Hanniba") == 387
        assert not any("«Да»" in w for _, _, w in c.clicks)
    finally:
        T.DLG = DLG
