"""Алхимия L2M: выбор предметов по правилам (кадр записи 29.11): круги 1-2 - бижутерия +1, 3-5 - без заточки,
+8 и выше и материалы - никогда."""
import plugins.l2m.alchemy_rules as AR   # noqa: E402  (правила алхимии L2M - в плагине)
import json
import re
import os

import numpy as np
from PIL import Image

from core import collector as C
from core.rehearsal import group_lines

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REC = os.path.join(BASE, "training", "recordings", "l2m_alchemy_20261129_112514")


def mk(names, base=None, ranks=None, plus_at=None):
    plus_at = plus_at or {}
    import tempfile
    st = {s["n"]: s for s in json.load(open(os.path.join(REC, "steps.json"), encoding="utf-8"))["steps"]}
    frame = np.asarray(Image.open(os.path.join(REC, st[3]["image"])).convert("RGB"))
    c = C.Collector.__new__(C.Collector)
    c.mem_path = os.path.join(base or tempfile.mkdtemp(), "collector_memory.json")   # справочник - во временной папке
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: frame})()})()
    ocr = group_lines(st[3]["ocr"])
    c.words = lambda g, h, region=None, scale=None, fast=False: ocr
    asked = []
    ranks = ranks or {}

    def tip(h, cx, cy):
        k = (round(cx), round(cy))
        asked.append(k)
        c._last_rank = ranks.get(k, "blue")
        return names.get(k, "")
    c._alch_cell_name = tip
    c._cell_mark_off = True
    def real_plus(h, cx, cy, scale=4):
        k = (round(cx), round(cy))
        if k in plus_at:
            return plus_at[k]
        m = re.match(r"^\+(\d+)\s", names.get(k, ""))      # как в игре: заточка видна в углу клетки
        return int(m.group(1)) if m else 0
    c._cell_plus = real_plus
    return c, asked


def test_plan_rules():
    names = {(1475, 296): "+1 Бирюзовое Ожерелье", (1585, 296): "+8 Перчатки Зубея",      # +8 - никогда
             (1695, 296): "+1 Бирюзовый Браслет", (1805, 296): "+1 Меч Ветра",            # +1 не бижутерия
             (1475, 406): "Плащ Святого Духа", (1585, 406): "Кости Каим Ванула",
             (1695, 406): "+1 Кольцо Силы", (1805, 406): "Кулеврина Василиска"}
    c, asked = mk(names)
    plan = c._alch_plan(1, "X")
    got = [n for _, _, n in plan]
    assert set(got[:2]) <= {"+1 Бирюзовое Ожерелье", "+1 Бирюзовый Браслет", "+1 Кольцо Силы"}   # бижутерия +1
    assert set(got[2:]) == {"Плащ Святого Духа", "Кости Каим Ванула", "Кулеврина Василиска"}
    assert not any(n.startswith("+8") for n in got)


def test_not_enough_items():
    c, _ = mk({(1475, 296): "+1 Бирюзовое Ожерелье", (1475, 406): "Плащ Святого Духа"})
    assert c._alch_plan(1, "X") is None


def test_materials_and_enchanted_not_even_clicked():
    """Клетки с количеством (2.2B, 4.5M, 885…) и с «+6»/«+5» - агент по ним даже не щёлкает."""
    c, asked = mk({})
    c._alch_plan(1, "X")
    assert (1475, 736) not in asked and (1585, 736) not in asked        # 2.2B, 4.5M
    assert (1695, 846) not in asked and (1805, 846) not in asked        # +6, +5


def test_tip_name_ignores_chat():
    """29.11: в подсказку попал чат - берём только строку-название рядом с подсказкой."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.click = lambda *a, **k: True
    W = lambda t, x, y: {"t": t, "x": x, "y": y, "w": 60, "h": 20}
    lines = [("иквии 066ta (ћри< з.) (библи", [W("иквии", 1460, 500)]),
             ("+1 пояс цербера", [W("+1", 1470, 520), W("пояс", 1520, 520), W("цербера", 1590, 520)])]
    c.words = lambda g, h, region=None, scale=None, fast=False: lines
    assert c._alch_cell_name(1, 1585, 626) == "+1 пояс цербера"


def test_tip_name_capital_letter():
    """29.11 12:15 (кадр): «Плащ Святого Духа» - плашка над клеткой 508, на y≈412; «Добавить» в клетке игнорируем."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.click = lambda *a, **k: True
    W = lambda t, x, y: {"t": t, "x": x, "y": y, "w": 60, "h": 20}
    lines = [("плащ святого духа", [W("плащ", 1500, 412), W("святого", 1560, 412), W("духа", 1630, 412)]),
             ("добавить", [W("добавить", 1560, 500)])]          # кнопка в самой клетке - не название
    c.words = lambda g, h, region=None, scale=None, fast=False: lines
    assert c._alch_cell_name(1, 1585, 516) == "плащ святого духа"


def test_clear_double_click_only_placed():
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    dc = []
    c.ctx = type("X", (), {"inp": type("I", (), {"dclick": lambda s, x, y: dc.append((x, y))})()})()
    c._alch_placed = 2
    c._alch_close_dialogs = lambda h: None
    c._alch_clear(1, "X")
    assert dc == [(819, 849), (708, 771)]        # круги 2 и 1, двойным щелчком


def test_gold_by_color():
    """29.11: «Священная аура» - тоже золото (по цвету), белое свечение - нет."""
    c = C.Collector.__new__(C.Collector)
    c.rect = lambda h: (0, 0, 1920, 1080)
    for f, want in (("alch_gold_sacred.jpg", True), ("alch_white.jpg", False)):
        fr = np.asarray(Image.open(os.path.join(BASE, "tests", "data", f)).convert("RGB").resize((1920, 1080)))
        c.ctx = type("X", (), {"grab": lambda s, fr=fr: type("S", (), {"crop": lambda s, *a: fr})()})()
        assert (c._alch_gold(1) >= 0.2) == want, f



def test_catalog_second_time_no_clicks():
    """Справочник: во второй раз те же предметы узнаются по значкам - ни одного щелчка (ваша идея 29.11)."""
    import tempfile
    base = tempfile.mkdtemp()
    names = {(1475, 296): "+1 Бирюзовое Ожерелье", (1695, 296): "+1 Бирюзовый Браслет",
             (1475, 406): "Плащ Святого Духа", (1585, 406): "Кости Каим Ванула", (1805, 406): "Кулеврина Василиска"}
    c, asked = mk(names, base)
    first = c._alch_plan(1, "X")
    assert first and asked
    c2, asked2 = mk({}, base, plus_at={(1475, 296): 1, (1695, 296): 1})   # заточка - из клетки, не из справочника
    second = c2._alch_plan(1, "X")
    assert asked2 == [] and second and {n.lower() for _, _, n in second} <= {v.lower().lstrip('+0123456789 ') for v in names.values()} | {v.lower() for v in names.values()}


def _left(words_bottom, gold, top_text):
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c._at = lambda h, p: p
    clicks = []
    c.click = lambda x, y, *a, **k: clicks.append((x, y)) or True
    c._alch_gold = lambda h: gold
    W = lambda t: [(t.lower(), [{"t": q, "x": 0, "y": 0, "w": 9, "h": 9} for q in t.lower().split()])]
    c.words = lambda g, h, region=None, scale=None, fast=False: W(words_bottom) if region and region[1] >= 0.85 else W(top_text)
    return c, clicks


def test_leftover_none_when_circles_empty():
    c, clicks = _left("автоматический прогноз", 0.3, "")
    assert c._alch_leftover(1, "X") is None and not clicks


def test_leftover_gold_target_starts():
    c, clicks = _left("Повторить прогноз", 0.28, "+8 Сапоги Авадона")
    assert c._alch_leftover(1, "X") == "start" and (960, 225) in clicks


def test_leftover_not_gold_or_wrong_item_reprognosis():
    c, clicks = _left("Повторить прогноз", 0.0, "+8 Сапоги Авадона")
    assert c._alch_leftover(1, "X") == "prog" and not clicks          # не золото - даже не щёлкаем
    c, _ = _left("Повторить прогноз", 0.3, "+8 Плащ Святого Духа")
    assert c._alch_leftover(1, "X") == "prog"


def test_leftover_gold_name_unreadable_keeps_set():
    c, clicks = _left("Повторить прогноз", 0.3, "")
    assert c._alch_leftover(1, "X") == "unknown"
    assert len([k for k in clicks if k == (960, 225)]) == 3          # 3 попытки прочитать, сброса нет


def test_stuck_on_result_confirms_only_lone_button():
    c, clicks = _left("x", 0, "x")
    W = lambda t, x, y: (t, [{"t": q, "x": x + i * 80, "y": y, "w": 70, "h": 20} for i, q in enumerate(t.split())])
    c.words = lambda g, h, region=None, scale=None, fast=False: [W("подтвердить", 925, 1010)]
    c.full_text = lambda lines: " ".join(t for t, _ in lines)
    assert c._alch_stuck(1) and clicks
    clicks.clear()
    c.words = lambda g, h, region=None, scale=None, fast=False: [W("отмена", 700, 1010), W("подтвердить", 925, 1010)]
    assert not c._alch_stuck(1) and not clicks


def test_books_ok_scrolls_not():
    c = C.Collector.__new__(C.Collector)
    assert c._alch_kind("записи жреца (взрывная", [], []) == "g"        # книги - можно в 3-5
    assert c._alch_kind("свиток телепорта", [], []) is None
    assert c._alch_kind("плащ святого духа", [], []) == "g"
    assert c._alch_kind("+1 бирюзовое ожерелье", [], []) == "j"


def test_slots_345_only_plus0_rule():
    c = C.Collector.__new__(C.Collector)
    assert c._alch_kind("+3 плащ", [], []) is None and c._alch_kind("+4 сапоги", [], []) is None   # 01.12: в 3-5 только +0
    assert c._alch_kind("+1 меч ветра", [], []) is None
    assert c._alch_kind("+3 бирюзовое кольцо", [], []) is None
    assert c._alch_kind("+7 меч ветра", [], []) == "a" and c._alch_kind("+1 элдарейк", [], []) == "j"
    assert c._alch_kind("+1 символ тайн", [], []) == "j"


def test_guide_kind_and_rank():
    from core import guide
    assert guide.lookup("Символ тайн")[0] == "s"
    assert guide.lookup("+5 Диадема тайн")[0] == "a"
    assert guide.lookup("совсем неизвестная вещь") is None


def test_spare_up_to_4_lowest_first_no_jewel():
    c = C.Collector.__new__(C.Collector)
    assert c._alch_kind("+5 сапоги", [], []) == "a"                          # вещь +5 - замена бижутерии
    assert c._alch_kind("+6 сапоги", [], []) is None
    assert c._alch_kind("+2 бирюзовое ожерелье", [], []) is None              # точёная бижу в 3-5 - никогда
    assert c._alch_kind("+1 кольцо силы", [1, 2], []) is None                # лишняя бижу +1 - нельзя
    assert c._alch_kind("пояс духовного пламени", [], []) == "f"             # бижу/пояс +0 - запас (14:13)


def test_plan_spare_when_no_plain():
    names = {(1475, 296): "+1 Бирюзовое Ожерелье", (1695, 296): "+1 Бирюзовый Браслет",
             (1805, 296): "+1 Меч Ветра", (1475, 406): "Плащ Святого Духа", (1585, 406): "Кости Каим Ванула"}
    c, asked = mk(names)
    plan = c._alch_plan(1, "X")
    got = [n for _, _, n in plan] if plan else []
    assert not any("Меч Ветра" in n for n in got[2:])        # 01.12: +1 оружие в 3-5 - никогда (нужны только +0)


def test_locked_cells_detected():
    """Кадр 29.11 12:39: красные «E» с замком - (1805,720), (1475/1695/1805, 846); обычные вещи - нет."""
    c = C.Collector.__new__(C.Collector)
    a = np.asarray(Image.open(os.path.join(BASE, "tests", "data", "alch_locked_bag.jpg")).convert("RGB"))
    got = {(x, y) for y in AR.ALCH["rows"] for x in AR.ALCH["cols"] if c._cell_locked(a, (x, y))}
    assert {(1805, 736), (1475, 846), (1695, 846), (1805, 846)} <= got
    assert not got & {(1475, 296), (1585, 406), (1475, 626), (1475, 516)}


def test_tip_two_lines_keeps_enchant():
    """29.11 12:55: подсказка в 2 строки - берём обе, «+4» не теряется."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.click = lambda *a, **k: True
    W = lambda t, x, y: {"t": t, "x": x, "y": y, "w": 60, "h": 20}
    lines = [("+4 перчатки", [W("+4", 1500, 395), W("перчатки", 1560, 395)]),
             ("правосудия (привяз.)", [W("правосудия", 1500, 418), W("(привяз.)", 1600, 418)]),
             ("добавить", [W("добавить", 1560, 500)])]
    c.words = lambda g, h, region=None, scale=None, fast=False: lines
    n = c._alch_cell_name(1, 1585, 516)
    assert n == "+4 перчатки правосудия (привяз.)"
    assert c._alch_kind(n, [], []) is None                # 01.12: в 3-5 только +0, +4 - никогда


def test_only_blue_rank():
    """29.11: в алхимию только синие; красные - НИКОГДА; белые/серые и прочие - нет."""
    names = {(1475, 296): "+1 Бирюзовое Ожерелье", (1695, 296): "+1 Бирюзовый Браслет",
             (1805, 296): "+1 Кольцо Силы",
             (1475, 406): "Плащ Святого Духа", (1585, 406): "Кости Каим Ванула",
             (1695, 406): "Росток Развития (Ивент)", (1805, 406): "Кулеврина Василиска"}
    c, _ = mk(names, ranks={(1475, 296): "red", (1805, 406): "purple", (1695, 406): "grey"})
    plan = c._alch_plan(1, "X")
    got = [n for _, _, n in plan] if plan else []
    assert "+1 Бирюзовое Ожерелье" not in got and "Кулеврина Василиска" not in got
    assert "Росток Развития (Ивент)" not in got


def test_rank_by_text_colour():
    c = C.Collector.__new__(C.Collector)
    c.rect = lambda h: (0, 0, 200, 40)
    img = np.zeros((40, 200, 3), np.uint8)
    img[10:20, 0:100] = (55, 92, 122)      # синие буквы (кадр 29.11)
    img[10:20, 100:200] = (230, 60, 60)    # красные
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: img})()})()
    q = lambda x: [{"t": "a", "x": x, "y": 10, "w": 90, "h": 9}]
    assert c._tip_rank(1, [q(0)]) == "blue"          # как на кадре 29.11
    img[10:20, 0:100] = (90, 160, 235)
    assert c._tip_rank(1, [q(0)]) == "blue"
    assert c._tip_rank(1, [q(100)]) == "red"
    img[10:20, 0:100] = (220, 220, 220)
    assert c._tip_rank(1, [q(0)]) == "grey"


def test_hidden_plus_goes_to_spare():
    """29.11 13:14: подсказка дала «хранителя (привяз.)» без «+6» - крупное чтение угла клетки ловит заточку."""
    names = {(1475, 296): "+1 Бирюзовое Ожерелье", (1695, 296): "+1 Бирюзовый Браслет",
             (1585, 296): "хранителя (привяз.)",
             (1475, 406): "Плащ Святого Духа", (1585, 406): "Кости Каим Ванула", (1805, 406): "Кулеврина Василиска"}
    c, _ = mk(names, plus_at={(1585, 296): 6})
    got = [n for _, _, n in c._alch_plan(1, "X")]
    assert "хранителя (привяз.)" not in got


def test_catalog_plus_not_trusted():
    """29.11 13:35: справочник знает «+1 бирюзовое кольцо», а в клетке кольцо БЕЗ заточки - в круг 1-2 не идёт."""
    import tempfile
    base = tempfile.mkdtemp()
    names = {(1475, 296): "+1 Бирюзовое Ожерелье", (1695, 296): "+1 Бирюзовый Браслет",
             (1475, 406): "Плащ Святого Духа", (1585, 406): "Кости Каим Ванула", (1805, 406): "Кулеврина Василиска"}
    c, _ = mk(names, base)
    c._alch_plan(1, "X")
    c2, _ = mk({}, base, plus_at={(1475, 296): 1})          # браслет теперь +0
    plan = c2._alch_plan(1, "X")
    assert plan is None or "+1 Бирюзовый Браслет" not in [n for _, _, n in plan]


def test_place_reflow_and_verify():
    """Сумка не сдвигается (кадр 13:54); заточка в клетке сверяется перед каждым щелчком."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c._at = lambda h, p: p
    cells = [(x, y) for y in AR.ALCH["rows"] for x in AR.ALCH["cols"]]
    c._alch_cells = cells
    c._alch_meta = {cells[0]: {"idx": 0, "plus": 1, "base": "кольцо"}, cells[2]: {"idx": 2, "plus": 1, "base": "серьга"},
                    cells[5]: {"idx": 5, "plus": 0, "base": "плащ"}}
    bag = {cells[0]: 1, cells[2]: 1, cells[5]: 0}
    c._cell_plus = lambda h, x, y, scale=4: bag.get((x, y), 9)
    got = []
    c.dclick = lambda x, y, *a, **k: got.append((x, y)) or True
    assert c._alch_place(1, "X", [(*cells[0], "+1 кольцо"), (*cells[2], "+1 серьга"), (*cells[5], "плащ")])
    assert got == [cells[0], cells[2], cells[5]]
    bag[cells[2]] = 0                                        # заточка не та - не кладём
    got.clear()
    assert not c._alch_place(1, "X", [(*cells[0], "+1 кольцо"), (*cells[2], "+1 серьга"), (*cells[5], "плащ")])
    assert got == [cells[0]]


def test_result_screen_taps_until_confirm(monkeypatch):
    """29.11 14:25: на «Коснитесь экрана…» агент 3,5 мин не тапал. Теперь тапает сам, пока не появится «Подтвердить»."""
    clock = [0.0]
    monkeypatch.setattr(C.time, "time", lambda: clock[0])
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "check_stop": lambda s: None,
                           "sleep": lambda s, t: clock.__setitem__(0, clock[0] + t)})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c._at = lambda h, p: p
    taps, clicks = [], []
    c.ctx = type("X", (), {"inp": type("I", (), {"click": lambda s, x, y, **k: taps.append((x, y))})()})()
    c.click = lambda x, y, *a, **k: clicks.append(a[0] if a else "") or True
    c.confirm_paid = lambda *a, **k: True
    W = lambda t: [(t, [{"t": q, "x": 900, "y": 940, "w": 60, "h": 20} for q in t.split()])]
    seq = {"n": 0}

    def words(g, h, region=None, scale=None, fast=False):
        if region == (0.5, 0.85, 1.0, 1.0):
            return W("начать")
        seq["n"] += 1
        if seq["n"] == 1:
            return W("начать процесс алхимии")             # окно подтверждения (30.11: ждём его явно)
        return W("подтвердить") if len(taps) >= 2 else W("коснитесь экрана, чтобы увидеть результаты")
    c.words = words
    assert c._alch_start(1, "X")
    assert len(taps) >= 2 and any("Подтвердить" in x for x in clicks)
    assert clock[0] < 30


def test_plus_mismatch_skips_cell():
    """29.11 14:45: подпись сумки +1, угол клетки пуст (кольцо +0) - клетку не берём в круги 1-2."""
    names = {(1475, 296): "Бирюзовое Ожерелье", (1695, 296): "+1 Бирюзовый Браслет", (1805, 296): "+1 Кольцо Силы",
             (1475, 406): "Плащ Святого Духа", (1585, 406): "Кости Каим Ванула", (1805, 406): "Кулеврина Василиска"}
    c, _ = mk(names)
    c._cell_plus = lambda h, cx, cy, scale=4: 0
    c.words = lambda g, h, region=None, scale=None, fast=False: [("+1", [{"t": "+1", "x": 1500, "y": 330, "w": 30, "h": 14}])]
    plan = c._alch_plan(1, "X")
    assert plan is None or all(n.startswith("+1") is False or "Ожерелье" not in n for _, _, n in plan[:2])


def test_circle_marks_on_real_frame():
    """Полноразмерный снимок 29.11: в кругах 1-2 метка «+1», в 3-5 нет (барьер против +1 0 0 0 0)."""
    a = np.asarray(Image.open(os.path.join(BASE, "tests", "data", "alch_circles_full.png")).convert("RGB"))
    m = [C.Collector._mark_in_circle(a, cx, cy) for cx, cy in AR.ALCH["circles"]]
    assert m[0] >= 0.04 and m[1] >= 0.04 and max(m[2:]) < 0.04


def test_verify_circles_blocks_missing_mark():
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    img = np.asarray(Image.open(os.path.join(BASE, "tests", "data", "alch_circles_full.png")).convert("RGB"))
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: img})()})()
    c._alch_want_plus = {}
    assert c._alch_verify_circles(1, "X", [0, 0])                 # +1 +1 - верно
    assert c._alch_verify_circles(1, "X", [0, 0, 0])              # 3-й без заточки - метки нет, верно
    c2 = C.Collector.__new__(C.Collector)
    c2.log = c.log; c2.rect = c.rect; c2.ctx = c.ctx
    c2._alch_want_plus = {2: True}                                # ждём точёную в 3-м, а метки нет
    assert not c2._alch_verify_circles(1, "X", [0, 0, 0])


def test_mark_digits_from_real_bag_screenshot():
    """Эталоны сняты со скрина пользователя 29.11; метки +1/+3/+4/+5/+6 узнаются, «+4» не путается с «+5»."""
    from core.itemcat import MarkDigits
    md = MarkDigits(BASE)
    assert {d for d, _ in md.t} >= {1, 3, 4, 5, 6}
    for d in (1, 3, 4, 5, 6):
        ref = next(a for dd, a in md.t if dd == d)
        assert md.read(ref) in (d, None)
    ref1 = next(a for dd, a in md.t if dd == 1)
    assert md.read(ref1) == 1


def test_mark_digits_on_real_screens():
    """Полноразмерные снимки 29.11: «+1», «+4», «+5», «+6» узнаются по эталонам (OCR цифру не видел)."""
    from core.itemcat import MarkDigits
    md = MarkDigits(BASE)
    a = np.asarray(Image.open(os.path.join(BASE, "tests", "data", "alch_circles_full.png")).convert("RGB"))
    assert md.read(md.mask(a, 1475, 516)) == 5                    # сапоги +5
    assert md.read(md.mask(a, 1695, 296)) in (4, None)            # +4: в сомнении - отказ, не чужая цифра


def test_pil_none_crop_not_crash():
    import numpy as np
    from core.vision import Screen
    sc = Screen(np.zeros((100, 100, 3), dtype=np.int16), 0, 0)
    im = sc.pil(5000, 5000, 50, 50)      # окно вне экрана
    assert im.size == (8, 8)




def test_mark_plus8_and_wide_marks():
    import numpy as np
    from PIL import Image
    from core.itemcat import MarkDigits
    a = np.asarray(Image.open(os.path.join(BASE, "tests", "data", "alch_bag_plus8.png")).convert("RGB")).astype(np.int16)
    md = MarkDigits(BASE)
    assert md.read(md.mask(a, 1695, 516)) == 8              # +8 перчатки авадона не путаем с +3
    assert md.read(md.mask(a, 1585, 296)) == 7
    b = a.copy()
    b[296 + 16:296 + 48, 1475 + 15:1475 + 48] = a[296 + 16:296 + 48, 1475 + 15:1475 + 48]
    wide = a[296 + 16:296 + 48, 1475 + 15:1475 + 48].copy()
    b[296 + 16:296 + 48, 1475 + 26:1475 + 48] = wide[:, :22]      # второй «знак» рядом - метка шире одной цифры
    assert md.read(md.mask(b, 1475, 296)) is None


def test_lower_rows_plus1_read():
    import numpy as np
    from PIL import Image
    from core.itemcat import MarkDigits
    from plugins.l2m.alchemy_rules import ALCH
    a = np.asarray(Image.open(os.path.join(BASE, "tests", "data", "alch_bag_ones.png")).convert("RGB")).astype(np.int16)
    md = MarkDigits(BASE)
    got = [md.read(md.mask(a, cx, ry)) for ry in ALCH["rows"][4:] for cx in ALCH["cols"][:4]]
    assert got[:4] == [1, 1, 1, 1] and got[4:6] == [1, 1]


def test_cell_color_rings_vs_stacks():
    import numpy as np
    from PIL import Image
    from core.collector import Collector
    a = np.asarray(Image.open(os.path.join(BASE, "tests", "data", "alch_bag_ring_stack.png")).convert("RGB")).astype(np.int16)
    assert Collector._cell_color(a, 1695, 296) >= 0.03 and Collector._cell_color(a, 1805, 296) >= 0.03   # кольца
    assert Collector._cell_color(a, 1585, 626) < 0.03 and Collector._cell_color(a, 1695, 626) < 0.03      # материалы


def test_auction_claim_presses_only_poluchit():
    """Запись 29.11: вкладка «Продано», внизу справа «Получить» (доход 98). Жмём только её."""
    rec = os.path.join(BASE, "training", "recordings", "l2m_auction_20261129_163709")
    st = json.load(open(os.path.join(rec, "steps.json"), encoding="utf-8"))["steps"][4]
    ocr = group_lines(st["ocr"])
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.k = lambda h: 1
    c.words = lambda g, h, region=None, scale=None, fast=False: ocr
    c.handle_popup = lambda *a, **k: None
    c.active = lambda box: True
    clicks = []
    c.click = lambda x, y, why, *a, **k: clicks.append(why) or True
    got = c.auction_claim("l2m", 1, "L2M аукцион")
    assert any("«Получить»" in w for w in clicks) and any("вкладка" in w for w in clicks)
    assert not any(bad in w.lower() for w in clicks for bad in ("продажа", "история", "поиск", "заново"))
    assert got >= 1


def test_plus6_boots_and_cloak_replace_missing_jewelry():
    """29.11 (ваше правило): сапоги Кронвиста и плащ Гермункуса +6 = бижутерия +1 (если её нет)."""
    from core.collector import Collector as K
    c = K.__new__(K)
    assert c._alch_kind("Сапоги Кронвиста", [], [], 6) == "a"
    assert c._alch_kind("+6 Плащ Гермункуса", [], [], 0) == "a"
    assert c._alch_kind("Сапоги Кронвиста", [], [], 7) is None        # +7 - только оружие
    assert c._alch_kind("Сапоги Кронвиста", [], [], 8) is None
    assert c._alch_kind("Перчатки Аса", [], [], 6) is None            # другие вещи +6 - нет
    assert c._alch_kind("Сапоги Кронвиста", [], [], 0) == "g"         # без заточки - обычная вещь для кругов 3-5


def test_plus5_gear_and_plus7_weapon_replace_missing_jewelry():
    """29.11 (ваше правило): вещь +5 и оружие +7 тоже равны бижутерии +1 для кругов 1-2."""
    from core.collector import Collector as K
    c = K.__new__(K)
    assert c._alch_kind("Перчатки Аса", [], [], 5) == "a"
    assert c._alch_kind("+5 Доспех правосудия", [], [], 0) == "a"
    assert c._alch_kind("Двуручный меч хранителя", [], [], 7) == "a"
    assert c._alch_kind("Кинжал бури", [], [], 7) == "a"
    assert c._alch_kind("Перчатки Аса", [], [], 7) is None            # вещь +7 - нет
    assert c._alch_kind("Двуручный меч хранителя", [], [], 5) is None  # оружие +5 - нет
    assert c._alch_kind("Бирюзовое кольцо", [], [], 5) is None        # бижу +5 - нет
    assert c._alch_kind("Кинжал бури", [], [], 8) is None
    assert K._alch_sub_rank("сапоги кронвиста", 6) == 0 and K._alch_sub_rank("перчатки аса", 5) == 1


def test_symbol_plus1_is_jewelry():
    """29.11 (ваше правило): «Символ Алчности» +1 - бижутерия +1, круги 1-2."""
    from core.collector import Collector as K
    c = K.__new__(K)
    assert c._alch_kind("символ алчности", [], [], 1) == "j"
    assert c._alch_kind("символ алчности", [1, 2], [], 1) is None
    assert c._alch_kind("символ алчности", [], [], 0) == "f"
    assert c._alch_kind("символ алчности", [], [], 3) is None


def test_alch_reset_clicks_reset_button_then_clears_if_left():
    c = C.Collector.__new__(C.Collector)
    log = []
    c.log = type("L", (), {"__call__": lambda s, *a, **k: log.append(a[0] if a else ""), "sleep": lambda s, t: None,
                           "check_stop": lambda s: None})()
    c._at = lambda h, p: p
    clicks = []
    c.click = lambda x, y, why, *a, **k: clicks.append(((x, y), why)) or True
    c._alch_close_dialogs = lambda h: None
    c.words = lambda *a, **k: []
    c.full_text = lambda lines: ""
    cleared = []
    c._alch_clear = lambda h, n: cleared.append(1)
    c.phrase = lambda lines, ph, **k: []                   # «повторить прогноз» исчез - сброс удался
    c._alch_reset(1, "X")
    assert clicks[0][0] == AR.ALCH["reset"] and "сброс" in clicks[0][1] and not cleared
    c.phrase = lambda lines, ph, **k: [("повторить прогноз", 1, 1, "повторить прогноз", [])] if "повторить прогноз" in ph else []
    c._alch_reset(1, "X")
    assert cleared


def test_alch_reset_confirms_with_orange_button_not_title():
    """29.11 22:00: окно «Сбросить ячейки ингредиентов?» - жмём кнопку «Сбросить» внизу, а не слово в заголовке."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c._at = lambda h, p: p
    clicks = []
    c.click = lambda x, y, why, *a, **k: clicks.append(((x, y), why)) or True
    c._alch_close_dialogs = lambda h: None
    regions = []

    def words(g, h, region=None, **k):
        regions.append(region)
        return []
    c.words = words

    def phrase(lines, ph, **k):
        if "отмена" in ph and regions[-1] and regions[-1][1] >= 0.5:
            return [("отмена", 800, 709, "отмена", [])]
        if "сбросить" in ph:
            return [("сбросить", 1117, 709, "сбросить", [])]
        return []
    c.phrase = phrase
    c._alch_clear = lambda h, n: None
    c._alch_reset(1, "X")
    assert clicks[1][0] == (1117, 709) and "Сбросить" in clicks[1][1]


def test_start_without_confirm_dialog_keeps_golden_set(monkeypatch):
    """30.11: окно «Начать процесс алхимии?» не появилось - не Esc и не очистка кругов: золотой набор оставляем,
    «Начать» жмём повторно один раз."""
    clock = [0.0]
    monkeypatch.setattr(C.time, "time", lambda: clock[0])
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "check_stop": lambda s: None, "shot": lambda s, *a, **k: None,
                           "sleep": lambda s, t: clock.__setitem__(0, clock[0] + t)})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.ctx = type("X", (), {"grab": lambda s: None})()
    clicks, esc = [], []
    c.click = lambda x, y, *a, **k: clicks.append(a[0]) or True
    c.esc = lambda: esc.append(1)
    c.confirm_paid = lambda *a, **k: (_ for _ in ()).throw(AssertionError("не должно вызываться без окна"))
    W = lambda t: [(t, [{"t": q, "x": 900, "y": 940, "w": 60, "h": 20} for q in t.split()])]
    c.words = lambda g, h, region=None, scale=None, fast=False: W("начать") if region else W("прогноз сотворения")
    assert c._alch_start(1, "X") is False
    assert c._alch_keep is True and not esc
    assert len(clicks) == 2 and "ещё раз" in clicks[1]


def test_alch_result_read_and_tally():
    """01.12: результат алхимии -> «Название +N🟦» по справочнику; не прочитали - None, не выдумываем."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None,
                           "shot": lambda s, *a, **k: None})()
    c.stats = {}
    c.ctx = type("X", (), {"grab": lambda s: None})()
    W = lambda t: {"t": t, "x": 0, "y": 0, "w": 10, "h": 10}
    c.words = lambda g, h, region=None, scale=None, fast=False: [("+8 Символ тайн", [W("+8")]), ("Подтвердить", [W("x")])]
    c._alch_read_won(1, "X")
    c._alch_tally("X")
    assert c.stats["alch"]["X"]["tries"] == 1
    assert c.stats["alch"]["X"]["won"][0].startswith("Символ тайн +8")
    c.words = lambda g, h, region=None, scale=None, fast=False: []
    c._alch_read_won(1, "X")
    c._alch_tally("X")
    assert c.stats["alch"]["X"]["tries"] == 2 and c.stats["alch"]["X"]["won"][1] is None


def test_alch_result_non_gear_item_read_from_title_band():
    """06.12 Brinisbar: выиграли «Кристалл (привяз.)» - без «+N», не из справочника; раньше «не прочитан»."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None,
                           "shot": lambda s, *a, **k: None})()
    c.stats = {}
    c.ctx = type("X", (), {"grab": lambda s: None})()
    W = lambda t: {"t": t, "x": 0, "y": 0, "w": 10, "h": 10}

    def words(g, h, region=None, scale=None, fast=False):
        if region and region[1] < 0.25:                      # узкая полоса под заголовком
            return [("Преследование остановлено из-за смены или отмены цели", [W("x")]), ("• Кристалл (привяз.) •", [W("x")])]
        return [("Алхимический процесс успешно завершен, получен предмет", [W("x")]), ("47,559", [W("x")]), ("Подтвердить", [W("x")])]
    c.words = words
    c._alch_read_won(1, "X")
    c._alch_tally("X")
    assert c.stats["alch"]["X"]["won"][0].startswith("Кристалл (привяз.)")


def test_rank_by_color_measured_07_12():
    from core.collector import Collector
    f = Collector.rank_by_color
    for rgb in ([42, 118, 171], [41, 118, 173], [43, 117, 170], [43, 119, 172]):
        assert f(rgb) == "blue"
    for rgb in ([45, 149, 92], [46, 148, 94]):
        assert f(rgb) == "green"
    assert f([152, 47, 77]) == "red"                  # «Ледяной Укус», кадр 20261203-080809
    for rgb in ([233, 212, 81], [214, 198, 99], [183, 186, 190], None):
        assert f(rgb) is None                       # жёлтые эффекты, белёсый «Кристалл» - не угадываем


def test_alch_result_book_right_under_item_received_line():
    """07.12 22:02 Thyone: won a red book "Magic technique manual (Barrage Master)" - no "+N", not in the reference, visible
    only in the first frame; it was dropped and the result came out "not read". The line right under "item received" is the item."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None,
                           "shot": lambda s, *a, **k: None})()
    c.stats = {}
    c.ctx = type("X", (), {"grab": lambda s: None})()
    W = lambda t: {"t": t, "x": 0, "y": 0, "w": 10, "h": 10}
    c.words = lambda g, h, region=None, scale=None, fast=False: [
        ("\\лхимический процесс успешно завершен, получен предме-", [W("x")]),
        ("инструкция к магической технике (мастер обстрела)", [W("x")]), ("+8", [W("x")])]
    c._alch_read_won(1, "X")
    c._alch_tally("X")
    assert c.stats["alch"]["X"]["won"][0].startswith("инструкция к магической технике (мастер обстрела)")


def test_alch_result_yellow_note_between_title_and_item():
    """07.12 23:22 Lushpayka: under "item received" there is a yellow note "Pursuit stopped..." and only then the item
    "• Kolishmard •". The note must not be taken for the item."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None,
                           "shot": lambda s, *a, **k: None})()
    c.stats = {}
    c.ctx = type("X", (), {"grab": lambda s: None})()
    W = lambda t: {"t": t, "x": 0, "y": 0, "w": 10, "h": 10}
    c.words = lambda g, h, region=None, scale=None, fast=False: [
        ("\\лхимический процесс успешно завершен, получен предме-", [W("x")]),
        ("преследование остановлено из-за смены или отмены цели.", [W("x")]),
        ("• колишмард •", [W("x")]), ("+9", [W("x")])]
    c._alch_read_won(1, "X")
    c._alch_tally("X")
    assert c.stats["alch"]["X"]["won"][0].startswith("колишмард")


def _won_reader(frames):
    """_alch_read_won over successive OCR frames (each reading takes the next frame, the last one repeats)."""
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None,
                           "shot": lambda s, *a, **k: None})()
    c.stats = {}
    c.ctx = type("X", (), {"grab": lambda s: None})()
    W = lambda t: {"t": t, "x": 0, "y": 0, "w": 10, "h": 10}
    n = [0]

    def words(g, h, region=None, scale=None, fast=False):
        f = frames[min(n[0], len(frames) - 1)]
        n[0] += 1
        return [(t, [W("x")]) for t in f]
    c.words = words
    c._alch_read_won(1, "X")
    c._alch_tally("X")
    return c.stats["alch"]["X"]["won"][0]


HEAD = "\лхимический процесс успешно завершен, получен предме-"
ANNOUNCE = "демонический меч .$#раледрираааекс.я в локации гиран."


def test_alch_result_server_announcement_is_not_the_item():
    """08.12 20:17 06aHa: поверх имени шло фиолетовое объявление сервера «Демонический Меч Зарич призывается в локации
    Гиран.», а сам предмет «+7 Кеншанберк» ещё проявлялся. В Telegram ушло объявление вместо предмета."""
    won = _won_reader([[HEAD, ANNOUNCE, "+9"], [HEAD, ANNOUNCE, "• +7 кеншанберк •", "+9"]])
    assert won.startswith("кеншанберк +7"), won


def test_alch_result_only_announcement_is_not_read_not_guessed():
    won = _won_reader([[HEAD, ANNOUNCE, "+9"]])
    assert won is None, won
