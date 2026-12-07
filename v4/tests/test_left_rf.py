"""06.12: остаток офлайна RF - окно «Выйти из игры?» с «Нет / Да / Режим вне игры» (кадр пользователя). Жмём только «Нет»."""
import pytest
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


def test_time_read_by_white_digits_when_ocr_sees_only_game_clock():
    """07.12 (ваш кадр «Время режима вне игры ⧗06:09:16»): обычное чтение видело только часы игры «3:47» -
    остаток берём по белым цифрам справа от подписи (бинаризация + английский OCR). Часы игры не годятся."""
    import numpy as np
    import tests.test_left_rf as T
    T.DLG = [_w("Выйти из игры? 3:47", 1280, 550), _w("Время режима вне игры", 1000, 830),
             _w("Нет", 950, 963), _w("Да", 1280, 963), _w("Режим вне игры", 1608, 963)]
    try:
        c = _c(dlg_after=[_w("8", 1420, 830)])                    # крупное обычное чтение тоже мимо
        c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: np.full((30, 200, 3), 255, np.uint8)})()})()
        seen = []
        c.r = type("R", (), {"_ocr_text": lambda s, pil, lang=None: seen.append(lang) or "O6:09:16"})()
        assert c._left_rf(1, "Brinisbar") == 369
        assert seen == ["en"]
        assert any("остаток прочитан" in w for _, _, w in c.clicks)
    finally:
        T.DLG = DLG


def test_unread_time_says_not_read_and_saves_frame():
    import numpy as np
    import tests.test_left_rf as T
    T.DLG = [_w("Выйти из игры?", 1280, 550), _w("Время режима вне игры", 1000, 830),
             _w("Нет", 950, 963), _w("Да", 1280, 963), _w("Режим вне игры", 1608, 963)]
    try:
        c = _c(dlg_after=[_w("8", 1420, 830)])
        c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: np.zeros((30, 200, 3), np.uint8)})()})()
        c.r = type("R", (), {"_ocr_text": lambda s, pil, lang=None: ""})()
        shots = []
        c.log.shot = lambda img, tag: shots.append(tag) or "shot.png"
        assert c._left_rf(1, "Brinisbar") is None
        assert shots == ["rf_offline_left"]
        assert any("остаток не прочитан" in w for _, _, w in c.clicks)
    finally:
        T.DLG = DLG


def test_white_digits_region_starts_after_word_igry_not_after_ocr_junk():
    """07.12 13:57: строка OCR «время режима вне игры 8 нет» захватывала мусор и «Нет» - конец строки уезжал за цифры.
    Ищем справа от слова «игры»; не вышло - постоянное место в окне."""
    import numpy as np
    from core.collector import Collector
    c = Collector.__new__(Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None})()
    c.rect = lambda h: (0, 0, 2560, 1440)
    crops = []
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {
        "crop": lambda s, *a: crops.append(a) or np.zeros((20, 50, 3), np.uint8)})()})()
    c.r = type("R", (), {"_ocr_text": lambda s, pil, lang=None: ""})()
    line = _w("Время режима вне игры 8 нет", 1000, 830)
    assert c._left_rf_white(1, "n", [line]) is None
    igry = next(wd for wd in line[1] if wd["t"] == "игры")
    x0 = crops[0][0]
    assert igry["x"] + igry["w"] <= x0 < igry["x"] + igry["w"] + 40      # сразу за «игры», а не за «нет»
    assert crops[-1][:2] == (int(2560 * 0.535), int(1440 * 0.553))         # запасное постоянное место


@pytest.mark.parametrize("name,want", [("rf_offline_left_060916.png", "06:09:16"), ("rf_offline_left_062535.png", "06:25:35")])
def test_lcd_digits_real_frames(name, want):
    """07.12: кадры окна «Выйти из игры?» (Brinisbar 06:09:16, Hanniba 06:25:35) - цифры остатка по сегментам."""
    import os
    import numpy as np
    from PIL import Image
    from plugins.rf import lcd_digits
    a = np.asarray(Image.open(os.path.join(os.path.dirname(__file__), "data", name)).convert("RGB"))
    for thr in (200, 215, 230):
        assert lcd_digits.read(a, thr) == want


def test_left_rf_white_uses_segments_before_ocr():
    import os
    import numpy as np
    from PIL import Image
    from core.collector import Collector
    a = np.asarray(Image.open(os.path.join(os.path.dirname(__file__), "data", "rf_offline_left_062535.png")).convert("RGB"))
    c = Collector.__new__(Collector)
    logs = []
    c.log = lambda m, **k: logs.append(m)
    c.rect = lambda h: (0, 0, 2560, 1440)
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a_: a})()})()
    c.r = type("R", (), {"_ocr_text": lambda s, *a_, **k: (_ for _ in ()).throw(AssertionError("OCR не нужен"))})()
    assert c._left_rf_white(1, "Hanniba", []) == 6 * 60 + 25
    assert any("по сегментам цифр: 06:25:35" in m for m in logs)
