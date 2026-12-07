from core.collector import Collector


def W(text, x, y, w=60, h=20):
    """строка OCR: слова через пробел подряд по x"""
    ws, cx = [], x
    for t in text.split():
        ws.append(dict(t=t.lower(), x=cx, y=y, w=len(t) * 10, h=h))
        cx += len(t) * 10 + 8
    return (text.lower(), ws)


class Log:
    def __call__(self, *a, **k):
        pass

    def sleep(self, s):
        pass

    def check_stop(self):
        pass

    def shot(self, *a):
        return None


def _c(lines_seq, allow=("buy",)):
    c = Collector.__new__(Collector)
    c.log, c.stats, c.allow = Log(), {}, set(allow)
    c.clicks = []
    seq = list(lines_seq)
    c.words = lambda g, h, region=None, scale=None: seq.pop(0) if len(seq) > 1 else seq[0]
    c.click = lambda x, y, why, *a, **k: (c.clicks.append((round(x), round(y), why)), True)[1]
    c.esc = lambda: c.clicks.append(("esc",))
    return c


def test_menu_words_in_one_line_click_by_word():
    lines = [W("Событие Акция Магазин Инвентарь", 1000, 100)]
    hits = Collector.phrase(lines, ("магазин",), exact=True)
    assert len(hits) == 1 and 1100 < hits[0][1] < 1200        # по слову, а не центр всей строки


def test_safe_question_confirmed_unknown_cancelled():
    q = [W("Вы пытаетесь получить награды основным персонажем Brinisbar", 500, 300),
         W("Отмена", 450, 400), W("Подтвердить", 650, 400)]
    c = _c([q])
    assert c.handle_popup("vampir", 1, q) is True and "подтверждаю" in c.clicks[0][2]
    q2 = [W("Вы уверены что хотите удалить письма", 500, 300), W("Отмена", 450, 400), W("Подтвердить", 650, 400)]
    c = _c([q2])
    c.handle_popup("vampir", 1, q2)
    assert "Отмена" in c.clicks[0][2]


def test_einhasad_overflow_always_confirmed():
    q = [W("Вы превысили макс. Энергии Эйнхасад и получите лишь часть. Продолжить?", 500, 300),
         W("Отмена", 450, 400), W("OK", 650, 400)]
    c = _c([q])
    assert c.handle_popup("l2m", 1, q) is True and "ОК" in c.clicks[0][2]      # 29.11 22:43: почту забираем всю


def test_paid_uses_price_line_not_balance():
    dlg = [W("7,920,395,706", 900, 50), W("Цена 75 000", 600, 700), W("Отмена", 500, 760), W("Купить", 700, 760)]
    c = _c([dlg])
    assert c.confirm_paid("l2m", 1, "L2M: покупка", 1_000_000, "купить", ("цена",)) is False   # мала (не баланс)
    dlg = [W("7,920,395,706", 900, 50), W("Цена 7,363,200", 600, 700), W("Отмена", 500, 760), W("Купить", 700, 760)]
    c = _c([dlg])
    assert c.confirm_paid("l2m", 1, "L2M: покупка", 1_000_000, "купить", ("цена",)) is True
    dlg = [W("UAH 43,99", 600, 600), W("Цена 7,363,200", 600, 700), W("Отмена", 500, 760), W("Купить", 700, 760)]
    c = _c([dlg])
    assert c.confirm_paid("l2m", 1, "x", 1_000_000, "купить", ("цена",)) is False             # реальные деньги


def test_claim_phrase_does_not_match_sentences():
    lines = [W("Получите ящики за истребление", 300, 300), W("Получить", 900, 500), W("Получено", 900, 600)]
    hits = Collector.phrase(lines, ("получить",))
    assert [round(h[2]) for h in hits] == [510]


def test_gate_learns_after_two_yes_and_never_blocks(tmp_path):
    c = _c([[]])
    c.mem_path = str(tmp_path / "m.json")
    c.mode = "learn"
    asked = []
    c.ask = lambda *a: (asked.append(a[5]), True)[1]
    c.rect = lambda h: (0, 0, 2560, 1440)
    k = "rf|«Событие»|получить"
    assert c.gate("rf", 1, 10, 10, "x", k, "claim") and asked          # спросил
    c.mem_put(k, "click"); c.mem_put(k, "click")
    asked.clear()
    assert c.gate("rf", 1, 10, 10, "x", k, "claim") and not asked      # выучено - без вопроса
    c.mem_put(k, "never")
    assert not c.gate("rf", 1, 10, 10, "x", k, "claim")


def test_auto_mode_skips_unlearned_paid(tmp_path):
    c = _c([[]])
    c.mem_path = str(tmp_path / "m.json")
    c.mode = "auto"
    assert c.gate("l2m", 1, 0, 0, "покупка", "l2m|платное|покупка", "paid") is False
    assert c.gate("l2m", 1, 0, 0, "получить", "l2m|почта|получить", "claim") is True


def test_einhasad_in_bonuses_is_ok():
    q = [W("Вы превысили макс. Энергии Эйнхасад и получите лишь часть. Продолжить?", 500, 300),
         W("Отмена", 450, 400), W("ОК", 650, 400)]
    c = _c([q])
    assert c.handle_popup("l2m", 1, q, einhasad_ok=True) is True and "всё равно забираю" in c.clicks[0][2]


def test_l2m_bonus_tabs_claim_then_swipe_then_stop():
    import numpy as np
    from core import reddots
    title = [W("Ежедневная помощь", 1300, 40)]
    bonus = title + [W("Получить бонус", 1300, 480)]
    c = _c([title, bonus, title, bonus, title, title, title])
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.handle_popup = lambda *a, **k: False
    c.active = lambda box: True
    shots = {"n": 0}
    frame = np.zeros((1080, 1920, 3), np.uint8)
    c.ctx = type("C", (), {"grab": staticmethod(lambda: type("S", (), {"crop": staticmethod(lambda *a: frame)})()),
                           "inp": type("I", (), {"swipe": staticmethod(lambda *a, **k: c.clicks.append(("swipe",)))})()})()
    dots = [[(1900, 283, 14)], [], [], [], []]
    orig = reddots.find_dots
    reddots.find_dots = lambda *a, **k: dots.pop(0) if dots else []
    try:
        got = c.side_tabs_claim("l2m", 1, "L2M «бонусы»")
    finally:
        reddots.find_dots = orig
    kinds = [x[2] if len(x) > 2 else x[0] for x in c.clicks]
    assert got == 2
    assert kinds[0].endswith("«Получить бонус»") and "вкладка с красной точкой" in kinds[1]
    assert kinds[2].endswith("«Получить бонус»") and kinds.count("swipe") == 1   # список не сдвинулся - второй раз не листаем


def test_only_one_skill_enabled_in_test_mode():
    c = Collector.__new__(Collector)
    c.enabled = {"l2m.bonuses": False, "l2m.mail": True}
    c.only = ("l2m", "bonuses", "Отто")
    assert c.on("l2m", "bonuses") and not c.on("l2m", "mail") and not c.on("rf", "mail")
    c.only = None
    assert c.on("l2m", "mail") and not c.on("l2m", "bonuses")


def test_bonus_panel_not_open_touches_nothing():
    c = _c([[W("Магазин Почта Бонусы", 1300, 300)]])
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.ctx = type("C", (), {"inp": type("I", (), {"swipe": staticmethod(lambda *a, **k: c.clicks.append(("swipe",)))})()})()
    import time as _t
    t = _t.time
    seq = iter(range(0, 1000, 10))
    __import__("core.collector", fromlist=["x"]).time.time = lambda: next(seq)
    try:
        assert c.side_tabs_claim("l2m", 1, "L2M «бонусы»") == 0
    finally:
        __import__("core.collector", fromlist=["x"]).time.time = t
    assert c.clicks == []                                     # ни нажатий, ни листаний


def test_claim_not_reacting_is_pressed_again_not_tab():
    import numpy as np
    from core import reddots
    title = [W("Ежедневная помощь", 1300, 40)]
    bonus = title + [W("Получить бонус", 1300, 480)]
    c = _c([title, bonus, bonus, bonus, bonus, title, title])
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.handle_popup = lambda *a, **k: False
    c.active = lambda box: True                   # кнопка всё ещё активна - лаг
    frame = np.zeros((1080, 1920, 3), np.uint8)
    c.ctx = type("C", (), {"grab": staticmethod(lambda: type("S", (), {"crop": staticmethod(lambda *a: frame)})()),
                           "inp": type("I", (), {"swipe": staticmethod(lambda *a, **k: None)})()})()
    orig = reddots.find_dots
    reddots.find_dots = lambda *a, **k: []
    try:
        got = c.side_tabs_claim("l2m", 1, "L2M «бонусы»")
    finally:
        reddots.find_dots = orig
    whys = [x[2] for x in c.clicks if len(x) > 2]
    assert got == 1 and len(whys) == 3                     # одна награда, нажата «Получить» 3 раза, точка не трогалась
    assert "ещё раз, 1" in whys[1] and all("Получить бонус" in w for w in whys)


def test_mail_stops_when_get_all_takes_nothing():
    title = [W("Почта", 1635, 36)]
    def page(n):
        return title + [W(f"Полученные письма: {n} шт.", 300, 120), W("Получить все", 1614, 967)]
    # 3 письма -> 1 -> дальше «Получить все» активна, но письма не уходят
    c = _c([title, page(3), page(1), page(1), page(1), page(1), page(1)])
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.handle_popup = lambda *a, **k: False
    c.active = lambda box: True
    got = c.claim_all_button("l2m", 1, "L2M «почта»", "почта")
    assert got == 3                                   # 2 с толком + 1, после которого стало ясно, что пусто
    assert "осталось 1 писем" in c.stats["notes"][0]


def test_split_word_from_ocr_is_matched():
    lines = [W("почт а сезонный помощь настройки", 1861, 840)]
    hits = Collector.phrase(lines, ("почта",), exact=True)
    assert len(hits) == 1 and hits[0][3] == "почта"


def test_button_split_into_two_ocr_lines_is_merged():
    from core.collector import merge_rows
    # настоящие координаты из почты L2M: «Получить» (1614, ширина 166) и «все» (1793) - разными строками
    w = lambda t, x, y, ww, hh: (t, [dict(t=t, x=x, y=y, w=ww, h=hh)])
    lines = [("удалить все", [dict(t="удалить", x=1032, y=966, w=147, h=32), dict(t="все", x=1192, y=972, w=54, h=19)]),
             w("получить", 1614, 967, 166, 33), w("все", 1793, 972, 54, 20)]
    m = merge_rows(lines)
    assert any(t == "получить все" for t, _ in m)
    assert Collector.phrase(m, ("получить все",))
    assert any(t == "удалить все" for t, _ in m)            # далеко стоящие надписи не склеиваются


def test_morning_run_enables_all_skills():
    from core import collector as C
    c = C.Collector.__new__(C.Collector)
    c.enabled = {}
    c.only = ("l2m", "morning", "Hanniba")
    assert c.on("l2m", "alchemy") and c.on("l2m", "mail") and c.on("l2m", "cards")
    assert c.on("l2m", "auction") and not c.on("rf", "chests")   # аукцион записан; без записи - не включается
    c.only = ("l2m", "mail", "Hanniba")
    assert c.on("l2m", "mail") and not c.on("l2m", "alchemy")


def test_fuzzy_menu_label_pochta():
    """29.11 16:51: «Почта» на ярком фоне прочиталась как «пои“ та» - почту пропустили."""
    from core import collector as C
    ws = [dict(t="пои“", x=1830, y=838, w=20, h=14), dict(t="та", x=1860, y=838, w=18, h=14),
          dict(t="сезонный", x=1960, y=838, w=60, h=14), dict(t="помощь", x=2050, y=838, w=50, h=14)]
    lines = [("пои“ та сезонный помощь", ws)]
    hit = C.Collector.fuzzy_label(lines, "почта")
    assert hit and 1820 < hit[0][1] < 1890
    assert C.Collector.fuzzy_label(lines, "выход") == []


def test_claim_again_after_space_freed():
    """Сумка кончилась на почте -> карты/души/алхимия освободили место -> почту добираем."""
    from core import collector as C
    c = C.Collector.__new__(C.Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None,
                           "check_stop": lambda s: None})()
    c.stats = {"notes": ["🎒 Lineage2M Thyone: сумка переполнена - освободите место", "другое"]}
    c._bag_full = True
    c.back = lambda *a, **k: None
    c.open_menu = lambda g, h: [("меню", [])]
    c.menu_open = lambda g, h: [("меню", [])]
    called = []
    c._claim_section = lambda g, h, nick, label, lines: called.append(label) or 3
    got = c._claim_again("l2m", 1, "Thyone", ["почта", "сезонный"])
    assert called == ["почта", "сезонный"] and got == 6
    assert c.stats["notes"] == ["другое"] and not c._bag_full


def test_diamonds_after_collect_sends_for_the_window(tmp_path):
    from core import cycle as CY
    r = CY.Runner.__new__(CY.Runner)
    r.diamond_targets = lambda: [(1, "L2M", "Hanniba", "x", "m", "l2m"), (2, "L2M", "Brinisbar", "x", "m", "l2m")]
    r.is_off = lambda k, n: False
    got = []
    r.read_l2m_diamond = lambda idx, game, nick, h: got.append((idx, nick, h)) or "алмазы L2M / Brinisbar: отправлено: 179"
    assert "отправлено" in r.read_diamond_for("l2m", 77, "Brinisbar")
    assert got == [(2, "Brinisbar", 77)]
    assert r.read_diamond_for("l2m", 5, "Чужой") is None
    r.is_off = lambda k, n: True
    assert r.read_diamond_for("l2m", 77, "Brinisbar") is None


def test_diamonds_after_retries_when_panel_not_visible():
    c = Collector.__new__(Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    seq = ["алмазы L2m / Thyone: не прочитано (панель не видна)", "алмазы L2m / Thyone: отправлено: 65 200"]
    backs = []
    c.back = lambda *a, **k: backs.append(a)
    c.r = type("R", (), {"read_diamond_for": lambda s, g, h, n: seq.pop(0)})()
    c._diamonds_after("l2m", 1, "Thyone")
    assert not seq and len(backs) == 1


def test_open_packs_respects_skill_switches():
    c = Collector.__new__(Collector)
    calls = []
    c.close_menu = lambda *a: calls.append("menu")
    c.back = lambda *a, **k: calls.append("back")
    c._cards_safe = lambda h, nick, items: calls.append(items) or 2
    c.on = lambda g, sk: sk == "souls"
    assert c._open_packs("l2m", 1, "A") == 2 and calls[-1] == (Collector.SOULS,)
    c.on = lambda g, sk: False
    calls.clear()
    assert c._open_packs("l2m", 1, "A") == 0 and not calls


def test_alchemy_ignores_stale_bag_full_flag():
    """29.11 18:56: флаг «сумка переполнена» от прежнего экрана пропускал алхимию, хотя она освобождает место."""
    c = Collector.__new__(Collector)
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.stats = {}
    planned = []
    c.go = lambda *a, **k: True
    c._alch_leftover = lambda h, nick: None
    c._alch_plan = lambda h, nick: planned.append(1) or None
    c.back = lambda *a, **k: None
    c._alch_close_dialogs = lambda h: None
    c._bag_full = True
    c.l2m_alchemy(1, "A")
    assert planned


def test_souls_skip_red_orbs_and_soulshots():
    """29.11 21:54 (ваше правило): красные шары и «соски» в поиске «Душ» не открываем - берём кристалл во 2-й строке."""
    import os
    import numpy as np
    from PIL import Image
    from core.collector import Collector
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    c = Collector.__new__(Collector)
    c.mem_path = os.path.join(base, "collector_memory.json")
    Collector._SOULSHOT = None
    a = np.asarray(Image.open(os.path.join(base, "tests", "data", "l2m_souls_redorbs.png")).convert("RGB"))
    assert [c._is_soulshot(a, k) or c._is_redorb(a, k) for k in range(5)] == [True, True, True, True, False]
    assert [c._is_redorb(a, k) for k in range(5)] == [True, True, False, False, False]
    assert c._first_not_soulshot(a) == 4


def _bagc(tmp_path):
    c = Collector.__new__(Collector)
    c.mem_path = str(tmp_path / "collector_memory.json")
    return c


def test_bag_count_reads_used_and_capacity(tmp_path):
    c = _bagc(tmp_path)
    c.words = lambda *a, **k: [W("128/128", 1500, 214)]
    c.full_text = lambda lines: " ".join(t for t, _ in lines)
    assert c._bag_count(1) == (128, 128)
    c.words = lambda *a, **k: [W("97 / 128", 1500, 214)]
    assert c._bag_count(1) == (97, 128)
    c.words = lambda *a, **k: [W("Все", 1500, 214)]
    assert c._bag_count(1) is None


def test_bag_tight_from_last_state(tmp_path):
    c = _bagc(tmp_path)
    assert not c._bag_tight("A")
    c._bag_state_put("A", used=100, cap=128)
    assert not c._bag_tight("A")
    c._bag_state_put("A", used=126, cap=128)
    assert c._bag_tight("A")
    c._bag_state_put("B", used=10, cap=128, full_hit=True)
    assert c._bag_tight("B")


def test_alchemy_skipped_when_bag_full(tmp_path):
    c = _bagc(tmp_path)
    c.go = lambda *a, **k: True
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    backs = []
    c.back = lambda *a, **k: backs.append(a)
    c._bag_free = 0
    c._alch_leftover = lambda *a, **k: (_ for _ in ()).throw(AssertionError("не должен заходить в алхимию"))
    assert c.l2m_alchemy(1, "A") == 0 and backs


def test_day_done_and_pick_run(tmp_path):
    import time
    c = _c([W("x", 0, 0)])
    c._days_path = lambda: str(tmp_path / "days.json")
    c._shop_reset_ts = lambda: time.time() - 3600
    assert c.day_done("l2m", "Ник") is None
    c.day_mark("l2m", "Ник")
    assert c.day_done("l2m", "Ник")                      # в эти игровые сутки уже был
    c._shop_reset_ts = lambda: time.time() + 60          # игровые сутки сменились
    assert c.day_done("l2m", "Ник") is None


def test_packs_memory(tmp_path):
    import time
    c = _c([W("x", 0, 0)])
    c.mem_path = str(tmp_path / "collector_memory.json")
    c._shop_reset_ts = lambda: time.time() - 3600
    c._nick = "Ник"
    c._packs_dirty = False
    w = ("карта", "душа")
    assert not c.packs_clean("Ник", w)                    # ещё не искали
    c.packs_mark("Ник", ("карта",))
    assert not c.packs_clean("Ник", w)                    # души не искали
    c.packs_mark("Ник", ("душа",))
    assert c.packs_clean("Ник", w)                        # всё пусто - не ищем
    c.packs_touch()                                       # получили награду - снова ищем
    assert not c.packs_clean("Ник", w)
    c._packs_dirty = False
    assert not c.packs_clean("Ник", w)                    # и в файле отметка снята
    c.packs_mark("Ник", w)
    c._shop_reset_ts = lambda: time.time() + 60           # новые игровые сутки
    assert not c.packs_clean("Ник", w)


def test_packs_memory_works_in_morning_run(tmp_path):
    import time
    c = _c([W("x", 0, 0)])
    c.mem_path = str(tmp_path / "collector_memory.json")
    c._shop_reset_ts = lambda: time.time() - 3600
    c._nick, c._packs_dirty = "Ник", False
    c.packs_mark("Ник", ("карта",))
    c.only = ("l2m", "morning", "Ник")
    assert c.packs_clean("Ник", ("карта",))               # утренний прогон помнит
    c.only = ("l2m", "cards", "Ник")
    assert not c.packs_clean("Ник", ("карта",))           # проверка навыка из трея - всегда ищет


def test_alchemy_short_memory(tmp_path):
    import time
    c = _c([W("x", 0, 0)])
    c.ALCH_SHORT_MEMORY = True                            # механизм цел, но в работе выключен (предметы падают с мобов)
    c.mem_path = str(tmp_path / "collector_memory.json")
    c._shop_reset_ts = lambda: time.time() - 3600
    c._nick, c._packs_dirty = "Ник", False
    assert not c.alch_skip("Ник")
    c.alch_short_mark("Ник")
    assert c.alch_skip("Ник")                             # материала не хватало, нового нет - не заходим
    c.packs_mark("Ник", ("карта",))
    assert c.alch_skip("Ник")                             # поиск карт отметку не трогает
    c.packs_touch()                                       # получили награду
    c._packs_dirty = False
    assert not c.alch_skip("Ник")
    c.alch_short_mark("Ник")
    c._alch_short_clear("Ник")
    assert not c.alch_skip("Ник")
    c.alch_short_mark("Ник")
    c.only = ("l2m", "alchemy", "Ник")                    # проверка навыка из трея - всегда заходит
    assert not c.alch_skip("Ник")


def test_alchemy_short_memory_off_by_default():
    assert Collector.ALCH_SHORT_MEMORY is False


def test_auto_mode_alchemy_ingredient_by_rules(tmp_path):
    c = _c([W("x", 0, 0)])
    c.mode = "auto"
    mem = {"l2m|алхимия|ингредиент пояс цербера": {"yes": 0, "no": 1, "never": False},
           "l2m|алхимия|ингредиент кинжал маны": {"yes": 1, "no": 0, "never": False},
           "l2m|алхимия|ингредиент мусор": {"yes": 0, "no": 0, "never": False, "wrong": 1}}
    c.mem = lambda: mem
    c.rect = lambda h: (0, 0, 1920, 1080)
    ok = lambda key, kind="paid": c.gate("l2m", None, 10, 10, "x", key, kind)
    assert ok("l2m|алхимия|ингредиент сапоги правосудия")        # новое название, прошло правила - кладём
    assert ok("l2m|алхимия|ингредиент кинжал маны")              # было одно «да»
    assert not ok("l2m|алхимия|ингредиент пояс цербера")         # ваше «нет» в силе
    assert not ok("l2m|алхимия|ингредиент мусор")                # помечено «неверно»
    assert not ok("l2m|магазин|купить за алмазы")                # прочие платные - только выученные


def _vc(words_seq, allow=("chests", "dismantle"), skills=("chests", "dismantle")):
    c = _c(words_seq)
    seq = list(words_seq)
    c.words = lambda g, h, region=None, scale=None, fast=False: seq.pop(0) if len(seq) > 1 else seq[0]
    c.allow = set(allow)
    c.on = lambda g, sk: sk in skills
    c.rect = lambda h: (0, 0, 2560, 1408)
    c._vp = lambda h, pt: (pt[0] * 2560, pt[1] * 1408)
    c.back = lambda *a, **k: None
    c.stats = {}
    return c


def test_vampir_load_parse():
    c = _vc([[W("84.79% 139/168", 2100, 1180)]])
    assert c._vamp_load(None) == (84.79, 139, 168)
    c = _vc([[W("97,53% 167/168", 2100, 1180)]])
    assert c._vamp_load(None) == (97.53, 167, 168)
    c = _vc([[W("мусор", 2100, 1180)]])
    assert c._vamp_load(None) is None


def test_vampir_bag_skills_off_or_not_allowed():
    c = _vc([[W("x", 0, 0)]], skills=())
    assert c.vampir_bag(None, "Ник") == 0 and not c.clicks
    c = _vc([[W("x", 0, 0)]], allow=())
    assert c.vampir_bag(None, "Ник") == 0 and not c.clicks


def test_vampir_bag_dismantle_always():
    """30.11 13:03: разбор делаем всегда, не зависит от прочитанного заполнения (и от того, что оно не прочиталось)."""
    for text, expect_called in (("84.79% 139/168", True), ("97.53% 167/168", True), ("мусор", True)):
        c = _vc([[W(text, 2100, 1180)]], skills=("dismantle",))
        c.cfg = None
        c.quick_world = lambda g, h: True               # мир виден - раздел закрывать не нужно (тест про разбор)
        called = []
        c._vamp_mass_dismantle = lambda *a, called=called: called.append(1) or 1
        c.vampir_bag(None, "Ник")
        assert bool(called) == expect_called


def test_auto_mode_vampir_bag_nav_open():
    c = _c([W("x", 0, 0)])
    c.mode = "auto"
    c.mem = lambda: {}
    c.rect = lambda h: (0, 0, 2560, 1408)
    assert c.gate("vampir", None, 10, 10, "x", "vampir|сумка|значок сумки", "nav")
    assert not c.gate("vampir", None, 10, 10, "x", "vampir|сумка|разбор", "paid")      # сам разбор - только выученный
    assert not c.gate("vampir", None, 10, 10, "x", "vampir|рынок|вкладка", "nav")


def test_skill_modes_off_learn_auto():
    """Режим на каждый навык: off/learn/auto. Игра: нет включённых - off; все «Сам» - auto; иначе learn.
    По расписанию (unattended) идут только навыки в «Сам»."""
    c = _c([W("x", 0, 0)])
    c.enabled = {"l2m.mail": "auto", "l2m.shop": "learn", "rf.events": "off", "rf.board": "off",
                 "rf.achievements": "off", "rf.mail": "off", "rf.auction_pay": "off", "rf.auction_relist": "off",
                 "rf.chests": "off", "rf.dismantle": "off", "l2m.offline": "auto"}
    assert c.skill_mode("l2m", "mail") == "auto" and c.skill_mode("rf", "events") == "off"
    assert c.skill_mode("vampir", "mail") == "learn"           # не задан - учится
    assert c.level("l2m") == "auto" and c.level("rf") == "learn" and c.level() == "learn"   # уход в офлайн
    lv = c.game_levels()
    assert lv["rf"] == "off" and lv["l2m"] == "learn" and lv["vampir"] == "learn"
    assert c.has_auto()
    c.unattended = True
    assert c.on("l2m", "mail") and not c.on("l2m", "shop")
    assert c.game_levels()["l2m"] == "auto" and c.game_levels()["vampir"] == "off"
    c.unattended = False
    c.enabled = {k: ("off" if k.endswith(".offline") is False else v) for k, v in c.enabled.items()}
    assert c.skill_mode("l2m", "x") == "learn"


def test_rf_count_and_dismantle_gate():
    c = _vc([[W("184/160+", 2400, 150)]])
    assert c._rf_count(None) == (184, 160)
    c = _vc([[W("мусор", 2400, 150)]])
    assert c._rf_count(None) is None
    c = _vc([[W("x", 0, 0)]], skills=())
    assert c.rf_dismantle(None, "Ник") == 0 and not c.clicks
    # ниже порога - разбор не нажимаем (только открыли и закрыли инвентарь)
    c = _vc([[W("100/160", 2400, 150)]], skills=("dismantle",))
    c.cfg = None
    c.k = lambda h: 1.0
    c.only = None
    c.rf_dismantle(None, "Ник")
    assert not any("переработка" in str(x).lower() for x in c.clicks[1:])


def test_vampir_mail_screen_is_not_menu():
    c = _vc([[W("Почта", 2000, 40), W("Клан", 700, 150), W("Учетная запись", 430, 190), W("Удалить все", 150, 1340)]])
    assert c.menu_open("vampir", None) is None
    c = _vc([[W("Событие", 1550, 100), W("Сумка", 1850, 100), W("Почта", 1985, 1360)]])
    assert c.menu_open("vampir", None) is not None


def test_standalone_button_vs_sentence_word():
    from core.collector import Collector
    def ws(*items):
        return [{"t": t, "x": x, "y": 100, "w": w, "h": 20} for t, x, w in items]
    # слово «забрать» внутри предложения - вплотную к соседям
    sent = ws(("можно", 100, 60), ("забрать", 168, 80), ("награду", 256, 80))
    line = ("можно забрать награду", sent)
    hit = ("можно забрать награду", 208, 110, "забрать", (168, 100, 248, 120))
    assert not Collector.standalone(hit, [line])
    # кнопка «Забрать» рядом с кнопкой «Удалить» - большой зазор
    btn = ws(("Удалить", 100, 80), ("Забрать", 400, 80))
    line2 = ("Удалить Забрать", btn)
    hit2 = ("Удалить Забрать", 440, 110, "забрать", (400, 100, 480, 120))
    assert Collector.standalone(hit2, [line2])
    # кнопка одна на строке
    one = ws(("Забрать", 400, 80))
    assert Collector.standalone(("Забрать", 440, 110, "забрать", (400, 100, 480, 120)), [("Забрать", one)])


def test_rf_header_garbled_digits():
    c = _vc([[W("ИНВЕНТАРЬ В4/1Б0+", 2400, 150)]])
    assert c._rf_header(None) == (True, (84, 160))
    c = _vc([[W("ИНВЕНТАРЬ", 2400, 150)]])
    assert c._rf_header(None) == (True, None)
    c = _vc([[W("мусор", 2400, 150)]])
    assert c._rf_header(None) == (False, None)


def test_rf_auction_pay_stops_when_nothing_to_pay():
    c = _vc([[W("Оплата", 770, 180), W("Нет неоплаченных предметов.", 1100, 600)]])
    c.handle_popup = lambda *a, **k: None
    c.tab = lambda g, h, label: True
    c.log.check_stop = lambda: None
    c._rf_auc_dots = lambda h, a, b: [(0.22, 0.04)] if b < 0.1 else [(0.8, 0.1)]
    c.rect = lambda h: (0, 0, 2560, 1440)
    c._rf_auc_open_usual = lambda h, n: True            # 05.12: обычный аукцион проверяем всегда, даже без точки в шапке
    c.nap = lambda *a, **k: None
    assert c._rf_auction_pay(None, "Ник") == 0 and not c.clicks


def test_rf_auction_dots_on_screenshot():
    """Точки: «Мировой рынок», «Обычный аукцион» (тусклая) и «Продажи»; на «Оплате» точки нет - платить нечего."""
    import os
    import numpy as np
    from PIL import Image
    from core.collector import rf_auc_dots
    img = np.asarray(Image.open(os.path.join(os.path.dirname(__file__), "fixtures", "shots", "rf_auction_dots.jpg")).convert("RGB"))[32:]
    sec = rf_auc_dots(img, 0, 0.075)
    tabs = rf_auc_dots(img, 0.075, 0.19)
    assert [x < 0.31 for x, _ in sec] == [True, False]
    assert len(tabs) == 1 and 0.2 < tabs[0][0] < 0.25      # у «Продаж», не у «Оплаты» (~0.29)


def test_rf_auction_active_section():
    import os
    import numpy as np
    from PIL import Image
    from core.collector import rf_auc_active
    d = os.path.join(os.path.dirname(__file__), "fixtures", "shots")
    world = np.asarray(Image.open(os.path.join(d, "rf_auction_dots.jpg")).convert("RGB"))[32:]
    usual = np.asarray(Image.open(os.path.join(d, "rf_auction_usual_active.jpg")).convert("RGB"))
    assert rf_auc_active(world) == "world"
    assert rf_auc_active(usual) == "usual"


def test_rf_auction_pay_dot_position():
    """Кадр плёнки Hanniba 13:14: красная точка на вкладке «Оплата» (х~0.34), а не «Продажи» (х~0.225)."""
    import os
    import numpy as np
    from PIL import Image
    from core.collector import rf_auc_dots
    p = os.path.join(os.path.dirname(__file__), "fixtures", "shots", "rf_auction_pay_dot.jpg")
    img = np.asarray(Image.open(p).convert("RGB"))[int(Image.open(p).size[1] * 0.0222):]
    tabs = rf_auc_dots(img, 0.075, 0.19)
    assert any(0.32 <= x <= 0.37 for x, _ in tabs), tabs


def test_auto_mode_allows_tab_switch_but_not_paid(tmp_path):
    """30.11: вкладка аукциона «Оплата» стояла «не выучено» - переключение вкладки только просмотр."""
    c = _c([[]])
    c.mem_path = str(tmp_path / "m.json")
    c.mode = "auto"
    assert c.gate("rf", 1, 0, 0, "вкладка «оплата»", "rf|вкладка|оплата", "nav") is True
    assert c.gate("rf", 1, 0, 0, "покупка", "rf|аукцион|купить", "paid") is False
    c.mem_put("rf|вкладка|продажи", "no")
    assert c.gate("rf", 1, 0, 0, "x", "rf|вкладка|продажи", "nav") is False   # ваше «нет» в силе


def test_vampir_sleep_screen_is_woken_even_if_it_counts_as_world(tmp_path):
    """30.11: экран «Проведите по центру…» (якорь economy) входит в «мир» - раньше окно не будили, меню не открывалось."""
    class Gd:
        anchors = {"v_sleep": 1, "economy": 1}
        calls = 0

        def detect(self, *a):
            Gd.calls += 1
            return ("economy", 1) if Gd.calls == 1 else (None, 0)

    class R:
        games = {"vampir": Gd()}
        forced = []

        def wake(self, g, h, force=False):
            if force:
                R.forced.append(h)
            return force

    c = _c([[]])
    c.r = R()
    c.ctx = type("X", (), {"grab": lambda s: None})()
    c.win = None
    c.quick_world = lambda g, h: True          # «мир» виден - но это экран сна
    c.asleep_text = lambda g, h: False
    c.wake("vampir", 7)
    assert R.forced == [7]


def test_open_packs_keeps_menu_when_nothing_to_open():
    """30.11: карты/души уже открыты - меню не закрываем: алхимия открыла бы его заново (лишний круг)."""
    c = _c([[]])
    calls = []
    c.on = lambda g, sk: sk in ("cards", "souls")
    c.close_menu = lambda g, h: calls.append("close")
    c.back = lambda g, h, n=3, to_menu=False: calls.append("back")
    c.packs_clean = lambda nick, words: True
    assert c._open_packs("l2m", 1, "Ник") == 0
    assert calls == []
    c.packs_clean = lambda nick, words: False
    c._cards_safe = lambda h, nick, items: 0
    c._alch_short_clear = lambda nick: None
    c._open_packs("l2m", 1, "Ник")
    assert calls[:2] == ["close", "back"]


def test_tip_rank_uses_the_ocr_frame_not_a_fresh_one():
    """30.11: подсказка «Символ Фатальности» (синяя) гаснет, на свежем кадре под буквами красные штаны +5 - ранг был red."""
    import numpy as np

    class Fr:
        def __init__(self, arr):
            self.arr = arr

        def crop(self, x, y, w, hh):
            return self.arr[y:y + hh, x:x + w]

    tip = np.zeros((200, 400, 3), np.uint8)
    tip[80:100, 100:260] = (60, 140, 230)                  # синие буквы (оттенок ~210)
    faded = np.zeros((200, 400, 3), np.uint8)
    faded[80:100, 100:260] = (190, 40, 50)                 # то же место после исчезновения подсказки: красное
    c = _c([[]])
    c.rect = lambda h: (0, 0, 400, 200)
    c.ctx = type("X", (), {"grab": lambda s: Fr(faded)})()
    ws = [[dict(t="Символ", x=100, y=80, w=160, h=20)]]
    assert c._tip_rank(1, ws, Fr(tip)) == "blue"
    assert c._tip_rank(1, ws) == "red"                      # без кадра - старое поведение (свежий кадр)


def test_catalog_does_not_overwrite_known_rank(tmp_path):
    """30.11: известный ранг предмета одним (возможно ошибочным) чтением не перезаписывается."""
    import numpy as np
    from core.itemcat import ItemCatalog
    cat = ItemCatalog(str(tmp_path), "l2m")
    ic = (np.random.RandomState(1).rand(64, 64, 3) * 255).astype(np.uint8)
    cat.add(ic, "Символ Фатальности", "blue")
    assert cat.rank("символ фатальности") == "blue"
    cat.add(ic, "Символ Фатальности", "red")             # тот же значок, ошибочное чтение цвета
    assert cat.rank("символ фатальности") == "blue"
    cat.items[0]["rank"] = "other"
    cat.add(ic, "Символ Фатальности", "blue")            # сбой замера («other») - можно исправить
    assert cat.rank("символ фатальности") == "blue"


def test_open_menu_reuses_menu_left_open():
    """30.11: меню оставлено открытым нарочно - ≡ второй раз не жмём (в L2M quick_world при открытом меню видит «мир»)."""
    c = _c([[]])
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.quick_world = lambda g, h: True
    c._menu_up = True
    c.menu_open = lambda g, h: [W("Почта Бонусы", 100, 100)]
    assert c.open_menu("l2m", 1) is not None
    assert c.clicks == []                                   # ни одного нажатия


def test_auto_mode_enters_enabled_menu_section():
    """30.11: Vampir «рынок» с красной точкой: в режиме «сам» переход в включённый раздел меню - просмотр."""
    c = _c([[]])
    c.mem_path = "/nonexistent/m.json"
    c.mode = "auto"
    c.on = lambda g, sk: True
    assert c.gate("vampir", 1, 0, 0, "раздел рынок", "vampir|меню|рынок", "nav") is True
    c.on = lambda g, sk: False
    assert c.gate("vampir", 1, 0, 0, "раздел рынок", "vampir|меню|рынок", "nav") is False


def test_market_screen_is_not_menu():
    """30.11: экран рынка Vampir (заголовок «Рынок» + вкладки) принимался за открытое меню -> второй клик по рынку."""
    c = _c([[]])
    c.rect = lambda h: (0, 0, 2560, 1408)
    mk = [W("Рынок", 2230, 70), W("Клан", 1230, 180), W("Налоговая ставка:", 1790, 160), W("Поиск предметов", 2100, 180)]
    c.words = lambda g, h, region=None, scale=None: mk
    assert c.menu_open("vampir", 1) is None


def test_back_stuck_screen_logs_and_stops_after_two_exit_clicks():
    """30.11 21:17: в back() вызывали несуществующий log.write -> агент падал; выход вслепую - не более 2 раз, Esc не нажимается."""
    c = _c([[]])
    c.rect = lambda h: (0, 0, 2560, 1408)
    c.words = lambda g, h, region=None, scale=None: [W("Какое-то окно", 800, 400)]
    c.quick_world = lambda g, h: False
    c.in_world = lambda g, h, lines=None: False
    c.handle_popup = lambda *a, **k: False
    c.close_news = lambda *a, **k: False
    c.trace = lambda *a, **k: None
    clicks = []
    c.click = lambda x, y, why, *a, **k: clicks.append(why) or True
    c.back("rf", 1, 6)
    assert len(clicks) == 2


def test_world_icon_found_by_shape_not_exact_colors():
    """30.11 21:19: значок меню RF с красным ромбом/другой яркостью не совпал по цветам -> «не мир», выход жал вслепую."""
    import numpy as np
    from core.vision import Anchor, from_file
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    a = Anchor("rf_world", 2442, 40, 65, 43, os.path.join(root, "plugins", "rf", "anchors", "rf_world.png"))
    img = np.full((140, 2560, 3), 60, np.int16)
    rng = np.random.default_rng(3)
    img += rng.integers(-8, 8, img.shape).astype(np.int16)                     # «живой» фон
    ic = np.array(__import__("PIL.Image", fromlist=["Image"]).open(a.path).convert("RGB")).astype(np.int16)
    m = ic.sum(axis=2) > 0
    patch = img[60:60 + a.h, 2442:2442 + a.w]
    patch[m] = np.clip(ic[m] + 55, 0, 255)                                      # ярче, чем на якоре
    from core.vision import Screen
    s = Screen(img, 0, 0)
    assert a.find(s, 2442, 40) is None                                          # точное сравнение цветов - мимо
    assert a.find_ncc(s, 2442, 40) == (2442, 60)
    assert a.find_ncc(Screen(img * 0 + 60, 0, 0), 2442, 40) is None


def test_detect_finds_rf_world_by_shape():
    """30.11 21:46: раннер (укладка в сон) не узнавал мир RF 2 минуты - тот же точный поиск цветов; detect() теперь с запасным путём по форме."""
    import os
    import numpy as np
    from PIL import Image
    from core.vision import Anchor, Screen
    from core.engine import GameDef as Game
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    a = Anchor("rf_world", 2442, 40, 65, 43, os.path.join(root, "plugins", "rf", "anchors", "rf_world.png"))
    img = np.full((140, 2560, 3), 60, np.int16)
    img += np.random.default_rng(3).integers(-8, 8, img.shape).astype(np.int16)
    ic = np.array(Image.open(a.path).convert("RGB")).astype(np.int16)
    m = ic.sum(axis=2) > 0
    img[60:60 + a.h, 2442:2442 + a.w][m] = np.clip(ic[m] + 55, 0, 255)
    g = Game.__new__(Game)
    g.anchors, g.order = {"rf_world": a}, ["rf_world"]
    g.frame = lambda win, h, calib=(0, 0): ((lambda an: (an.x, an.y)), None)
    assert g.detect(Screen(img, 0, 0), None, 1) == ("rf_world", (2442, 60))
    assert g.detect(Screen(img * 0 + 60, 0, 0), None, 1) == (None, None)


def test_paid_dialog_without_buy_button_is_closed_by_cancel_not_esc():
    """30.11 22:01: L2M «Купить все» с серой «Купить» закрывали Esc; Esc убран -> окно висело, дальше «меню не открылось»."""
    dlg = [W("Купить все", 600, 300), W("Цена 7,363,200", 600, 700), W("Отмена", 500, 760)]
    c = _c([dlg])
    assert c.confirm_paid("l2m", 1, "x", 1_000_000, "купить", ("цена",)) is False
    assert any("Отмена" in cl[2] for cl in c.clicks)


def test_back_cancels_stale_buy_all_window():
    """30.11 22:13: после остановки прогона осталось окно «Купить все» - у Мухи не открывались магазин и меню."""
    dlg = [W("Купить все", 600, 300), W("Цена 0", 600, 700), W("Отмена", 500, 760), W("Купить", 700, 760)]
    c = _c([dlg])
    c.rect = lambda h: (0, 0, 2560, 1408)
    c.quick_world = lambda g, h: False
    c.in_world = lambda g, h, lines=None: bool(c.clicks)       # после «Отмены» - мир
    c.close_news = lambda *a, **k: False
    c.back("l2m", 1, 3)
    assert c.clicks and "Отмена" in c.clicks[0][2]


def test_noreact_frame_saved_once_per_press_and_capped(monkeypatch):
    """Каждое «не отреагировала» - в набор реальных случаев, но не чаще раза в 6 ч на нажатие и не больше 12 в сутки."""
    import time as _t
    c = _c([[]])
    saved = []
    c.trace = lambda tag, lines=None, lossless=False: saved.append(tag)
    c._trace_noreact("закрываю сумку")
    c._trace_noreact("закрываю сумку")                       # то же нажатие - повторно не пишем
    assert len(saved) == 1
    for i in range(20):
        c._trace_noreact(f"нажатие {i}")
    assert len(saved) == 12                                   # суточный потолок


def test_alchemy_name_peek_is_not_reported_as_no_reaction():
    """01.12: клик «смотрю название предмета» показывает подсказку, гаснущую быстрее секунды - детектор реакции её не видит;
    ложное «не отреагировала» было хроническим (5 из 8 прогонов). Такой клик - короткая проверка без предупреждения."""
    import types
    c = _c([W("x", 0, 0)])
    seen = {}
    pace = types.SimpleNamespace(click=lambda h, rect, do, retries=0, why="", quick=False, pos=None: seen.setdefault("quick", quick) or False,
                                 last_miss={"diff": 1, "thr": 9, "base": 0, "wait": 1})
    c.ctx = types.SimpleNamespace(pace=pace, inp=types.SimpleNamespace(click=lambda *a, **k: None))
    c.rect = lambda h: (0, 0, 100, 100)
    import contextlib
    c.log.phase = lambda *a, **k: contextlib.nullcontext()
    Collector.click(c, 5, 5, "алхимия: смотрю название предмета", None, 1)
    assert seen["quick"] is True
    assert not any("не отреагировала" in str(m) for m in getattr(c.log, "msgs", []))


def test_packs_memory_lasts_until_day_reset(tmp_path):
    """01.12 (ваше правило): «карты/души открыты» помнится до обновления суток, а не 4 часа."""
    import time
    c = _c([W("x", 0, 0)])
    c.mem_path = str(tmp_path / "collector_memory.json")
    c._shop_reset_ts = lambda: time.time() - 20 * 3600
    c._nick = "Ник"
    c._packs_dirty = False
    c.packs_mark("Ник", ("карта", "душа"))
    d = c._packs_load()
    d["Ник"]["done"] = time.time() - 10 * 3600           # 10 часов назад, но после обновления суток
    import json
    open(c._packs_path(), "w", encoding="utf-8").write(json.dumps(d))
    assert c.packs_clean("Ник", ("карта", "душа"))


def test_scenario_constructor_turns_off_game_and_skill():
    """Конструктор сценариев: выключенная игра/навык для режима не запускается; для ручного сбора - свой набор."""
    c = _c([W("x", 0, 0)])
    c.enabled = {"vampir.mail": "auto", "vampir.market": "auto", "rf.mail": "auto"}
    c.only = None
    c.scen = {"morning": {"games_off": ["vampir"], "skills_off": ["rf.mail"]},
              "collect": {"games_off": [], "skills_off": ["vampir.market"]}}
    c.unattended = True                                   # по расписанию - набор «morning»
    assert not c.on("vampir", "mail") and not c.on("rf", "mail")
    c.unattended = False                                  # ручной сбор - набор «collect»
    assert c.on("vampir", "mail") and not c.on("vampir", "market") and c.on("rf", "mail")
    c.only = ("rf", "mail", "Ник")                        # проверка из трея - сценарии не мешают
    assert c.on("rf", "mail")


def test_scenario_game_order():
    """Конструктор сценариев: L2M можно поставить первым; недостающие игры - в конце, лишнее игнорируется."""
    c = _c([W("x", 0, 0)])
    c.only = None
    c.unattended = True
    assert c.scen_order() == ["rf", "vampir", "l2m"]
    c.scen = {"morning": {"game_order": ["l2m", "xxx"]}}
    assert c.scen_order() == ["l2m", "rf", "vampir"]
    c.unattended = False                                  # у ручного сбора свой порядок (не задан - обычный)
    assert c.scen_order() == ["rf", "vampir", "l2m"]


def test_go_rereads_menu_and_falls_back_to_remembered_spot():
    """06.12 Lakemoredi: подпись «почта» один раз не прочиталась - почту не собрали. Перечитываем, потом жмём по прошлому месту."""
    c = _c([[]])
    c.rect = lambda h: (0, 0, 1000, 500)
    menus = iter([[W("Почта", 800, 400)], [], [], [], [], [], []])
    c.menu_open = lambda g, h: next(menus, [W("Аукцион", 100, 100)])
    c.open_menu = lambda g, h: c.menu_open(g, h)
    c.k = lambda h: 1.0
    c._menu_up = True
    state = {"open": True}
    # меню «пропадает» после клика: проверка «раздел открылся» видит пустой список
    calls = []
    orig_click = c.click
    c.click = lambda *a, **k: (calls.append(a[:2]), state.update(open=False), True)[2]
    c.trace = lambda *a, **k: None
    assert c.go("l2m", 1, "почта", lines=[W("Почта", 800, 400)]) in (True, False)
    first = calls[0]
    calls.clear()
    c.menu_open = lambda g, h: [W("Бонусы", 100, 100)] if not calls else []     # подписи «почта» нет, меню открыто
    c.go("l2m", 1, "почта", lines=[W("Бонусы", 100, 100)])
    assert calls and abs(calls[0][0] - first[0]) < 1 and abs(calls[0][1] - first[1]) < 1


def test_rf_results_popup_over_sleep_wakes_window():
    from core.collector import Collector
    c = Collector.__new__(Collector)
    c.stats = {}
    clicks, woke = [], []
    c.log = lambda *a, **k: None
    c.click = lambda x, y, why, *a, **k: clicks.append(why) or True
    c.phrase = lambda lines, words, exact=False, region=None: [("проверка", 10, 20, "проверка", (0, 0, 1, 1))] if "проверка" in words else []
    c.full_text = lambda lines: "итоги расписания развед."
    c.asleep_text = lambda g, h: True
    c.wake = lambda g, h: woke.append(h)
    assert c.handle_popup("rf", 7, []) is True
    assert clicks and woke == [7]
    assert 7 in c._rf_sched_over              # при укладке окно пойдёт запуском расписания, а не «уже спит»
