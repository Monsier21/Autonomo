"""RF события (запись 30.11 19:47): календари - награда в ячейке со светлой рамкой, а не с красной точкой."""
import numpy as np

from core.rf_calendar import ready_cells
from core.collector import Collector
from tests.test_collector import W, _c


def _frame(avail_cols=(1,), gold_cols=(3,)):
    """Окно 2560x1408: 4 ячейки в ряд с подписями «День N» (k = 1.28); у доступных рамка светло-серая."""
    a = np.full((1408, 2560, 3), 60, dtype=np.uint8)
    k = 1.28
    words = []
    for i in range(4):
        cx = int((410 + 145 * i) * k)
        ly = int(683 * k)
        top = int(ly - 143 * k)
        if i in avail_cols:
            a[top:top + 5, cx - 70:cx + 70] = (215, 215, 205)
        if i in gold_cols:
            a[top:top + 5, cx - 70:cx + 70] = (160, 140, 90)
        words.append(dict(t="день", x=int(cx - 38 * k), y=ly - 10, w=50, h=22))
    return a, words


def test_ready_cell_found_by_light_frame():
    a, words = _frame()
    cells = ready_cells(a, words, 2560)
    assert len(cells) == 1
    assert abs(cells[0][0] - int(555 * 1.28)) < 6               # вторая ячейка


def test_gold_future_and_dark_cells_are_not_ready():
    a, words = _frame(avail_cols=())
    assert ready_cells(a, words, 2560) == []


def test_not_a_calendar_without_day_labels():
    a, words = _frame()
    assert ready_cells(a, words[:2], 2560) == []


def test_list_column_words_are_ignored():
    a, words = _frame(avail_cols=())
    words += [dict(t="день", x=2100, y=700, w=50, h=22)] * 5     # «поручения за день» в списке справа
    assert ready_cells(a, words, 2560) == []


def test_event_content_claims_ready_cell_once():
    a, words = _frame()
    ws = [dict(t=q["t"], x=q["x"], y=q["y"], w=q["w"], h=q["h"]) for q in words]
    lines = [("день", [q]) for q in ws]
    c = _c([lines])
    c.rect = lambda h: (0, 0, 2560, 1408)
    c.ctx = type("Ctx", (), {"grab": lambda s: type("G", (), {"crop": lambda s2, *a: a_})()})()
    a_ = a
    c.handle_popup = lambda g, h, lines: False
    c.rf_draw = lambda *a, **k: False
    c.standalone = lambda b, l: True
    c.nap = lambda *a, **k: None
    c.log.sleep = lambda *a, **k: None
    c.log.check_stop = lambda: None
    n = c.rf_event_content("rf", 1, "RF «событие»")
    assert n == 1
    assert len([x for x in c.clicks if "награда дня" in str(x)]) == 1   # второй раз ту же ячейку не жмём


def test_walk_opens_item_with_diamond_then_stops_when_list_ends():
    c = _c([[]])
    c.rect = lambda h: (0, 0, 2560, 1408)
    seq = [[(2172, 796)], [], [], []]                            # ромб есть -> после обхода нет -> дальше пусто
    c.rf_list_dots = lambda h: seq.pop(0) if len(seq) > 1 else seq[0]
    c.handle_popup = lambda g, h, lines: False
    c.rf_event_content = lambda g, h, where: 2
    c.in_world = lambda g, h: False
    c.log.sleep = lambda *a, **k: None
    c.log.check_stop = lambda: None
    c.k = lambda h: 0
    c.ctx = type("Ctx", (), {"grab": lambda s: type("G", (), {"crop": lambda s2, *a: np.zeros((50, 50, 3), np.uint8)})(),
                             "inp": type("I", (), {"swipe": lambda s, *a, **k: None})()})()
    got, items = c.rf_events_walk("rf", 1)
    assert (got, items) == (2, 1)
    assert any("пункт списка" in str(x) for x in c.clicks)


def _seven_day(claimed_upto=6, gold_ready=True):
    """«Особая 7-дневная отметка»: 7 ячеек, дни 1..claimed_upto забраны (тёмные), день 7 - золотая рамка и цветная иконка."""
    a = np.full((1408, 2560, 3), 60, dtype=np.uint8)
    k = 1.28
    words = []
    for i in range(7):
        cx = int((410 + 145 * i) * k)
        ly = int(683 * k)
        top = int(ly - 143 * k)
        icon = (slice(int(top + 14 * k), int(top + 100 * k)), slice(cx - 40, cx + 40))
        if i < claimed_upto:
            a[icon] = 35
        else:
            a[icon] = 120
        if i == 6:
            a[top:top + 5, cx - 70:cx + 70] = (170, 140, 80)       # золотая рамка (разброс каналов > 30)
        words.append(dict(t="день", x=int(cx - 38 * k), y=ly - 10, w=50, h=22))
    return a, words


def test_gold_day_ready_when_all_before_claimed():
    a, words = _seven_day()
    cells = ready_cells(a, words, 2560)
    assert len(cells) == 1 and abs(cells[0][0] - int((410 + 145 * 6) * 1.28)) < 6


def test_gold_day_not_ready_when_earlier_day_unclaimed():
    a, words = _seven_day(claimed_upto=3)
    assert ready_cells(a, words, 2560) == []


def test_unlabeled_last_day_found_after_claimed_row():
    """20:37: OCR не прочитал подпись «День 7» (6 из 7) - ячейка справа от последней забранной находится по иконке и рамке."""
    a, words = _seven_day()
    k = 1.28
    a[:, :, :] = a                                                        # тот же кадр, подпись дня 7 убираем
    cx7 = int((410 + 145 * 6) * k)
    ly = int(683 * k)
    top = int(ly - 143 * k)
    a[top:top + 5, cx7 - 70:cx7 + 70] = (215, 215, 205)                  # рамка дня 7 светлая
    cells = ready_cells(a, words[:6], 2560)
    assert len(cells) == 1 and abs(cells[0][0] - cx7) < 40 * k
