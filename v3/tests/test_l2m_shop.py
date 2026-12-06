"""Магазин L2M: окно новостей подгружается позже самого магазина - агент его закрывает, а не жмёт мимо."""
import os
import tempfile
import time

from core import collector as C


def W(t, x, y):
    return {"t": t, "x": x, "y": y, "w": 80, "h": 20}


SHOP = [("магазин алмазов", [W("магазин", 1700, 20), W("алмазов", 1790, 20)])]
NEWS = SHOP + [("сегодня больше не показывать", [W("сегодня", 400, 775), W("больше", 490, 775), W("не", 580, 775),
                                                  W("показывать", 620, 775)])]
ADENY = SHOP + [("адены", [W("адены", 1000, 78)])]


def test_late_news_popup_closed_then_tab():
    c = C.Collector.__new__(C.Collector)
    c.mem_path = os.path.join(tempfile.mkdtemp(), "collector_memory.json")
    seq = [SHOP, NEWS, ADENY, ADENY]                        # магазин -> потом новости -> после закрытия вкладки
    reads, clicks = [0], []

    def words(g, h, region=None, scale=None):
        i = min(reads[0], len(seq) - 1)
        reads[0] += 1
        return seq[i]
    c.words = words
    c.rect = lambda h: (0, 0, 1920, 1080)
    c._k = lambda h: 1.0
    c.ctx = type("X", (), {})()
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.click = lambda x, y, why, *a, **k: clicks.append(why) or True
    c.back = lambda *a, **k: clicks.append("back")
    c.trace = lambda *a, **k: None
    c.stats = {}
    c.l2m_shop(1, "Hanniba")
    assert any("значок магазина" in w for w in clicks)
    assert any("Сегодня больше не показывать" in w for w in clicks)
    assert any("вкладка «адены»" in w for w in clicks)


def test_cards_after_bonuses_and_season():
    """Карты - последними: их дают в бонусах и сезонном пропуске (29.11)."""
    c = C.Collector.__new__(C.Collector)
    order = []
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.stats, c.only, c.mode, c.enabled = {}, None, "auto", {}
    c.r = type("R", (), {"l2m_sleep_if_awake": lambda s, h, resched=None: None})()
    c.on = lambda g, sk: sk in ("shop", "cards", "souls", "bonuses", "season")
    c.wake = lambda *a: None
    c.back = lambda *a, **k: None
    c._alch_stuck = lambda h: False
    c.close_menu = lambda *a: None
    c.open_menu = lambda g, h: [("x", [])]
    c.menu_open = lambda g, h: [("x", [])]
    c.dotted = lambda g, h, lines: ["бонусы", "сезонный"]
    c.go = lambda *a, **k: True
    c.l2m_shop = lambda h, n: order.append("магазин")
    c.side_tabs_claim = lambda *a: order.append("бонусы") or 1
    c.season_claim = lambda *a: order.append("сезонный") or 1
    c.l2m_cards = lambda h, n, items=(): order.append("+".join(w for w, _ in items)) or 2
    c.zero_in_dotted = lambda *a: None
    c.one("l2m", 1, "Thyone")
    assert order == ["магазин", "бонусы", "сезонный", "Карта+Душ"]   # карты и души - одним заходом в сумку


def test_cards_and_souls_one_bag():
    """Карты и души - один заход в сумку: значок сумки 1 раз, поиск «Карта», потом «Душ», закрыть 1 раз."""
    c = C.Collector.__new__(C.Collector)
    ev = []
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.rect = lambda h: (0, 0, 1920, 1080)
    c.click = lambda x, y, why, *a, **k: ev.append(why) or True
    c._open_word = lambda h, n, word, what: ev.append(f"поиск {word}") or 1
    assert c.l2m_cards(1, "X", (c.CARDS, c.SOULS)) == 2
    assert ev == ["L2M X: сумка (значок вверху)", "поиск Карта", "поиск Душ", "закрываю сумку"]


def test_soulshots_skipped():
    """Поиск «Душ»: в первой клетке «соски» (заряды души) - агент берёт вторую клетку (кристалл души)."""
    import os
    import numpy as np
    from PIL import Image
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    c = C.Collector.__new__(C.Collector)
    c.mem_path = os.path.join(base, "collector_memory.json")
    C.Collector._SOULSHOT = None
    bag = np.asarray(Image.open(os.path.join(base, "tests", "data", "l2m_souls_bag.png")).convert("RGB"))
    assert c._is_soulshot(bag, 0)
    assert not c._is_soulshot(bag, 1) and not c._is_soulshot(bag, 2)
    assert c._first_not_soulshot(bag) == 1


def test_soulshots_real_purple_and_gold():
    """Снимок игры 29.11 (Thyone): фиолетовые 139K и золотые 3000 «соски», третья клетка - кристалл души."""
    import os
    import numpy as np
    from PIL import Image
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    c = C.Collector.__new__(C.Collector)
    c.mem_path = os.path.join(base, "collector_memory.json")
    C.Collector._SOULSHOT = None
    crop = np.asarray(Image.open(os.path.join(base, "tests", "data", "l2m_souls_real.png")).convert("RGB"))
    bag = np.full((1080, 1920, 3), 20, np.uint8)            # клетки снимка на место клеток окна 1920x1080
    for k in range(3):
        cx, cy = 58 + 82 * k, 435
        tx, ty = 1590 + 82 * k, 262
        bag[ty - 40:ty + 40, tx - 40:tx + 40] = crop[cy - 40:cy + 40, cx - 40:cx + 40]
    assert [c._is_soulshot(bag, k) for k in range(3)] == [True, True, False]
    assert c._first_not_soulshot(bag) == 2


def _mem_collector():
    c = C.Collector.__new__(C.Collector)
    c.mem_path = os.path.join(tempfile.mkdtemp(), "collector_memory.json")
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    return c


def test_shop_memory_resets_at_0600_utc():
    c = _mem_collector()
    day = 86400 * 20000
    c.shop_mark("Thyone", 3)
    d = c._shop_load()
    d["Thyone"]["done"] = day + 7 * 3600                       # куплено в 07:00 UTC
    import json
    json.dump(d, open(c._shop_path(), "w"))
    assert c.shop_done("Thyone", now=day + 20 * 3600)          # в тот же игровой день - не открываем
    assert c.shop_done("Thyone", now=day + 86400 + 5 * 3600)   # 05:00 следующего дня - ещё не обновилось
    assert not c.shop_done("Thyone", now=day + 86400 + 6 * 3600 + 60)   # после 06:00 - новый день
    assert not c.shop_done("Other", now=day)


def test_shop_skipped_when_done_and_marked_only_when_complete():
    c = _mem_collector()
    opened = []
    c._l2m_shop = lambda h, nick: opened.append(nick) or 2
    c._shop_complete = False
    assert c.l2m_shop(1, "A") == 2 and not c.shop_done("A")    # не дошли до конца - не отмечаем
    c._l2m_shop = lambda h, nick: (setattr(c, "_shop_complete", True), 2)[1]
    c.l2m_shop(1, "A")
    assert c.shop_done("A")
    c._l2m_shop = lambda h, nick: opened.append("again") or 0
    assert c.l2m_shop(1, "A") == 0 and "again" not in opened   # отмечено - магазин не открывается


def test_shop_feeds_timekeeper_and_uses_its_reset():
    from core.crew import Crew
    c = _mem_collector()
    base = os.path.dirname(c.mem_path)
    c.crew = Crew(base, lambda *a, **k: None, lambda *a: None)
    c._l2m_shop = lambda h, nick: (setattr(c, "_shop_complete", True), 3)[1]
    c.l2m_shop(1, "A")
    obs = c.crew.time._path if False else None
    import json as _j
    d = _j.load(open(os.path.join(base, "shop_times.json"), encoding="utf-8"))
    assert d["obs"][-1]["nick"] == "A" and d["obs"][-1]["kind"] == "bought"
    c.crew.time.reset_utc = lambda: (12, 30)                   # сверщик вычислил другое время - память магазина берёт его
    day = 86400 * 20000
    assert c._shop_reset_ts(now=day + 13 * 3600) == day + 12 * 3600 + 1800
    assert c._shop_reset_ts(now=day + 11 * 3600) == day - 86400 + 12 * 3600 + 1800


def test_buy_button_greyed_means_everything_bought():
    c = _mem_collector()
    box = (700, 600, 800, 640)
    c.words = lambda g, h, region=None, scale=None, fast=False: [("купить", [dict(t="купить", x=700, y=600, w=100, h=40)])]
    c.active = lambda b: False
    assert c._buy_disabled("l2m", 1)
    c.active = lambda b: True
    assert not c._buy_disabled("l2m", 1)
    c.words = lambda *a, **k: [("купить все", [dict(t="купить", x=1, y=1, w=9, h=9), dict(t="все", x=9, y=1, w=9, h=9)])]
    assert not c._buy_disabled("l2m", 1)             # «Купить все» на странице за окном - не кнопка окна


def test_window_parked_right_after_it_sleeps():
    """05.12: сборщик сворачивает окно сразу после укладки в сон, а не держит все развёрнутыми до конца прогона."""
    c = C.Collector.__new__(C.Collector)
    ev = []
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.stats, c.only, c.mode, c.enabled = {}, None, "auto", {}
    c.r = type("R", (), {"l2m_sleep_if_awake": lambda s, h, resched=None: ev.append(("sleep", h)),
                         "park": lambda s, g, h: ev.append(("park", g, h))})()
    c.on = lambda g, sk: False
    c.wake = lambda *a: None
    c.back = lambda *a, **k: None
    c._alch_stuck = lambda h: False
    c.close_menu = lambda *a: None
    c._open_packs = lambda *a: 0
    c.open_menu = lambda g, h: [("x", [])]
    c.menu_open = lambda g, h: [("x", [])]
    c.dotted = lambda g, h, lines: []
    c.zero_in_dotted = lambda *a: None
    c._bag_state_put = lambda *a, **k: None
    c._diamonds_after = lambda *a: None
    c.open_menu = lambda *a: []
    c.day_mark = lambda *a: None
    c.one("l2m", 5, "Thyone")
    assert ev == [("sleep", 5), ("park", "l2m", 5)]


def _wl(*texts):
    """строки как у words(): (текст, [слова с рамками])"""
    texts = [t.lower() for t in texts]                 # words() отдаёт нижний регистр
    return [(t, [{"t": w, "x": 10 + 60 * i, "y": 10 + 20 * k, "w": 50, "h": 12} for i, w in enumerate(t.split())])
            for k, t in enumerate(texts)]


def test_drop_reason_kick_and_char_select():
    """05.12: окно «Не удалось переместиться… перезапустите клиент» и выбор персонажа Vampir - вылет клиента."""
    c = C.Collector.__new__(C.Collector)
    ln = _wl
    assert c.drop_reason("vampir", ln("не удалось переместиться в другой мир.", "сеанс будет завершен.", "подтвердить"))
    assert c.drop_reason("vampir", ln("выбор персонажа", "создать персонажа", "brinisbar"))
    assert not c.drop_reason("l2m", ln("выбор персонажа", "создать персонажа"))         # только для Vampir
    assert not c.drop_reason("vampir", ln("сумка", "магазин", "подтвердить"))


def test_dropped_client_skips_account_and_is_queued():
    c = C.Collector.__new__(C.Collector)
    ev = []
    c.log = type("L", (), {"__call__": lambda s, *a, **k: ev.append(a[0]), "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.stats, c.only, c.mode, c.enabled, c.dropped = {}, None, "auto", {}, []
    c.r = type("R", (), {"settle_window": lambda s, g, h: ev.append("settle"), "park": lambda s, g, h: ev.append("park")})()
    c.on = lambda g, sk: True
    c.wake = lambda *a: None
    c.close_menu = lambda *a: ev.append("close_menu")
    c.back = lambda g, h, n=3, **k: c.check_dropped(g, h, _wl("не удалось переместиться", "перезапустите клиент", "подтвердить"))
    c.click = lambda x, y, why, *a, **k: ev.append("click:" + why) or True
    c.day_mark = lambda *a: ev.append("day_mark")
    c.one("vampir", 9, "Hanniba")
    assert c.dropped == [("vampir", "Hanniba")]
    assert any(e.startswith("click:") and "Подтвердить" in e for e in ev)
    assert "settle" not in ev and "park" not in ev and "day_mark" not in ev       # клиента выбило: ничего не укладываем
    assert any("вылет клиента" in n for n in c.stats["notes"])


def test_rf_schedule_results_window_closed_by_check_button():
    """05.12: «Нет смертей» принималось за кнопку «Нет» (7 нажатий впустую). Окно итогов закрываем кнопкой «Проверка»."""
    c = C.Collector.__new__(C.Collector)
    clicks = []
    c.click = lambda x, y, why, *a, **k: clicks.append(why) or True
    c.stats = {}
    lines = _wl("Итоги расписания развед.", "Инфо о смерти", "Нет смертей", "Проверка")
    assert c.handle_popup("rf", 1, lines) is True
    assert clicks == ["RF: окно итогов расписания - «Проверка»"]


def test_word_inside_phrase_is_not_a_button():
    c = C.Collector.__new__(C.Collector)
    clicks = []
    c.click = lambda x, y, why, *a, **k: clicks.append(why) or True
    c.stats = {}
    assert c.handle_popup("l2m", 1, _wl("Нет смертей", "Проверка")) is False and not clicks   # «Нет» - часть фразы
    assert c.handle_popup("l2m", 1, _wl("Продолжить?", "Отмена", "ОК")) is True and clicks     # настоящие кнопки


def _charsel_collector(run_ok):
    c = C.Collector.__new__(C.Collector)
    ev, calls = [], {"back": 0}
    c.log = type("L", (), {"__call__": lambda s, *a, **k: ev.append(a[0]), "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.stats, c.only, c.mode, c.enabled, c.dropped = {}, None, "auto", {}, []
    c.r = type("R", (), {"settle_window": lambda s, g, h: None, "park": lambda s, g, h: None,
                         "run_client": lambda s, g, h, n: ev.append("run_client") or (run_ok, "")})()
    c.on = lambda g, sk: False
    c.wake = lambda *a: None
    c.close_menu = lambda *a: None
    c.click = lambda *a, **k: True
    c.day_mark = lambda *a: ev.append("day_mark")
    c.on = lambda g, sk: False
    c.vampir_bag = lambda *a: 0
    c._diamonds_after = lambda *a: None
    c.open_menu = lambda *a: []

    def back(g, h, n=3, **k):                      # первый заход - выбор персонажа; после входа экран нормальный
        calls["back"] += 1
        if calls["back"] == 1 or not run_ok:
            c.check_dropped(g, h, _wl("выбор персонажа", "создать персонажа", "hanniba"))
    c.back = back
    return c, ev


def test_vampir_char_select_enters_game_and_collects_again():
    """05.12: Vampir Hanniba выбило на выбор персонажа - сборщик заходит сам и собирает аккаунт, а не бросает."""
    c, ev = _charsel_collector(True)
    c.one("vampir", 9, "Hanniba")
    assert "run_client" in ev and c.dropped == []
    assert c.stats["vampir"]["all"] == 1 and c.stats["vampir"]["ok"] == 1
    assert "day_mark" in ev


def test_vampir_char_select_not_entered_skips_account():
    c, ev = _charsel_collector(False)
    c.one("vampir", 9, "Hanniba")
    assert c.dropped == [("vampir", "Hanniba")] and ev.count("run_client") == 1
    assert any("вылет клиента" in n for n in c.stats["notes"])


def test_morning_read_left_vampir_and_rf():
    """05.12: остаток офлайна RF/Vampir читаем раз в утро: Vampir - с экрана экономии, RF - из окна крестика с «Отмена»."""
    c = C.Collector.__new__(C.Collector)
    ev = []
    c.log = type("L", (), {"__call__": lambda s, *a, **k: ev.append(a[0]), "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    c.r = type("R", (), {"park": lambda s, g, h: ev.append(f"park{h}")})()
    c.win = type("W", (), {"activate": lambda s, h: True, "exists": lambda s, h: True})()
    c.rect = lambda h: (0, 0, 1000, 600)
    c._k = lambda h: 1.0
    c.click = lambda x, y, why, *a, **k: ev.append("click:" + why) or True
    c.back = lambda *a, **k: ev.append("back")
    screens = {"vampir": _wl("режим спящего режима", "осталось 7 ч. 12 мин."),
               "rf": _wl("выйти из игры?", "время режима вне игры 05:30:10", "режим вне игры", "отмена")}
    c.words = lambda g, h: screens[g]
    saved = {}
    n = c.read_left_all({"rf": [("Hanniba", 1)], "vampir": [("Brinisbar", 2)]}, lambda g, nick, m: saved.update({(g, nick): m}))
    assert n == 2 and saved == {("vampir", "Brinisbar"): 432, ("rf", "Hanniba"): 330}
    assert any("«Отмена»" in e for e in ev if e.startswith("click:"))
    assert not any("Выйти" in e or "Режим вне игры»" in e for e in ev if e.startswith("click:"))


def test_alch_result_slot_detected_from_frames():
    """05.12: в отчёт - слот, который выпал в алхимии (ромб обведён голубым): кадры результата 04.12."""
    import os

    import numpy as np
    from PIL import Image
    d = os.path.join(os.path.dirname(__file__), "data")
    for name, want in (("alch_result_slot1.jpg", 1), ("alch_result_slot3.jpg", 3)):
        a = np.array(Image.open(os.path.join(d, name)).convert("RGB"))
        x, y, w, h = [int(v * 1.28) for v in (250, 110, 1543, 875)]       # окно эмулятора в кадре
        assert C.Collector.alch_slot_from(a[y:y + h, x:x + w]) == want
    assert C.Collector.alch_slot_from(np.zeros((100, 100, 3), np.uint8)) is None


def test_first_not_soulshot_skips_book_slots():
    from core.collector import Collector
    c = Collector.__new__(Collector)
    c._is_soulshot = lambda a, k: False
    c._is_redorb = lambda a, k: False
    assert c._first_not_soulshot(None) == 0
    assert c._first_not_soulshot(None, {0, 1}) == 2
