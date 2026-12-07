"""Алмазы RF/Vampir внутри агента: шаблоны цифр RF (перенос ocr.ps1) и поток чтения с отправкой только количества."""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import diamond_ocr as DO   # noqa: E402

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rv")
TPL = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "rf_digits.txt")


def test_rf_templates_real_crops():
    for v in (1030, 403):
        a = np.array(Image.open(os.path.join(D, f"rf_{v}.png")).convert("RGB"))
        assert DO.rf_tpl(a, TPL) == str(v)


def test_parsers():
    assert DO.parse_digits("обычный алмаз\n360") == "360"
    assert DO.parse_digits("Обычный алмаз 1 257") == "1257"
    assert DO.alt_digits_line("Diamonds\n1 030") == "1030"
    assert not DO.valid("0123") and DO.valid("0") and not DO.valid("12345678")
    b = DO.binarize(np.array(Image.open(os.path.join(D, "vampir_360.png")).convert("RGB")), thr=190, scale=3)
    assert b.size == (517 * 3 + 24, 60 * 3 + 24)


def _runner(tmp_path, kind, crop, at, ocr_text=None):
    from core.cycle import Runner
    from core.vision import Screen
    scr = np.full((1408, 2576, 3), 80, dtype=np.int16)
    a = np.array(Image.open(crop).convert("RGB"))
    scr[at[1]:at[1] + a.shape[0], at[0]:at[0] + a.shape[1]] = a
    calls = []
    (tmp_path / "v3").mkdir(exist_ok=True)
    r = Runner.__new__(Runner)
    r.base = str(tmp_path / "v3")
    import shutil
    shutil.copy(TPL, tmp_path / "rf_digits.txt")
    r.log = type("L", (), {"__call__": lambda s, *a, **k: calls.append(("log", a[0])), "sleep": lambda s, x: None})()
    r.games = {kind: type("G", (), {"normalize": lambda s, w, h: None})()}
    r.win = type("W", (), {"activate": staticmethod(lambda h: None), "is_min": staticmethod(lambda h: False),
                           "rect": staticmethod(lambda h: (0, 0, 2576, 1408))})()
    inp = type("I", (), {"swipe": staticmethod(lambda *a, **k: calls.append(("swipe",))),
                         "click": staticmethod(lambda x, y: calls.append(("click", x, y)))})()
    ocr = type("O", (), {"available": True, "lang": "ru-RU",
                         "read": staticmethod(lambda pil: [{"text": t} for t in (ocr_text or "").split("\n")])})()
    r.ctx = type("C", (), {"grab": staticmethod(lambda: Screen(scr)), "inp": inp, "ocr": ocr})()
    r._v1_settings = lambda: {"DiamondsDryRun": "0", "DiamondsToken": "x"}
    r._diamond_http = lambda m, p, b: (calls.append((m, p, b)), (200, "{}"))[1]
    return r, calls


def test_rf_reads_top_row_and_sends(tmp_path):
    r, calls = _runner(tmp_path, "rf", os.path.join(D, "rf_1030.png"), (923, 88))
    line = r.read_rv_diamond(1, "RF online", "Brinisbar", "rf", 1)
    assert line.startswith("алмазы RF online / Brinisbar: отправлено: 1030"), line
    assert ("PUT", "/api/diamonds", {"game": "RF online", "nickname": "Brinisbar", "amount": 1030}) in calls


def test_vampir_opens_list_and_reads(tmp_path):
    r, calls = _runner(tmp_path, "vampir", os.path.join(D, "vampir_360.png"), (1060, 288), "Обычный алмаз\n360")
    line = r.read_rv_diamond(3, "Vampir", "Brinisbar", "vampir", 1)
    assert line.startswith("алмазы Vampir / Brinisbar: отправлено: 360"), line
    assert ("click", 1486, 80) in calls


def test_vampir_label_only_then_value_from_right_crop(tmp_path):
    """01.12 13:57 Hanniba: «Обычный алмаз 1 871» - OCR всей строки отдаёт только подпись; число читается из правой вырезки."""
    r, calls = _runner(tmp_path, "vampir", os.path.join(D, "vampir_360.png"), (1060, 288), "Обычный алмаз")
    seen = []

    def read(pil):
        seen.append(pil.size)
        # широкая вырезка (вся строка) - только подпись; узкая правая (число) - «1 871»
        return [{"text": "Обычный алмаз"}] if pil.size[0] > 1000 else [{"text": "1 871"}]
    r.ctx.ocr.read = staticmethod(read)
    line = r.read_rv_diamond(3, "Vampir", "Hanniba", "vampir", 1)
    assert line.startswith("алмазы Vampir / Hanniba: отправлено: 1871"), line
    assert ("PUT", "/api/diamonds", {"game": "Vampir", "nickname": "Hanniba", "amount": 1871}) in calls


def test_vampir_label_only_and_no_value_still_fails_not_guesses(tmp_path):
    r, calls = _runner(tmp_path, "vampir", os.path.join(D, "vampir_360.png"), (1060, 288), "Обычный алмаз")
    r.ctx.ocr.read = staticmethod(lambda pil: [{"text": "Обычный алмаз"}] if pil.size[0] > 1000 else [])
    line = r.read_rv_diamond(3, "Vampir", "Hanniba", "vampir", 1)
    assert "НЕ РАСПОЗНАНО" in line


def test_fog_ring_split_plus_still_reads_number():
    """06.12 Hanniba: в тумане кольцо «+» рвётся на куски - раньше «панель не видна», число 219 не читалось."""
    import os
    import numpy as np
    from PIL import Image
    from core import l2m_diamonds as D
    p = os.path.join(os.path.dirname(__file__), "fixtures", "diamond_fog_219.png")
    assert D.read_strip(np.asarray(Image.open(p).convert("RGB")))[0] == 219
