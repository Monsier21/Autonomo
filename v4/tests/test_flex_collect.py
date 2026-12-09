"""09.12 после патча: новая вкладка сезонного пропуска («Экспериментальная Лаборатория Мимира») держала красную точку
на 8 из 8 аккаунтов - агент ходил только по списку вкладок. Новые меню могут ставить точку у покупки за алмазы/ключи -
нажатие «Получить»/по точке рядом с тратой запрещено везде. Карты/души: открываем все, без старых пределов 30 и 25."""
import types

from core.collector import Collector


def W(text, x, y, h=20):
    ws, cx = [], x
    for t in text.split():
        ws.append(dict(t=t.lower(), x=cx, y=y, w=len(t) * 10, h=h))
        cx += len(t) * 10 + 8
    return (text.lower(), ws)


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, m, **k):
        self.lines.append(str(m))

    def sleep(self, s):
        pass

    def check_stop(self):
        pass


def _col(row_text):
    c = Collector.__new__(Collector)
    c.log = Log()
    c.stats = {}
    c.ctx = types.SimpleNamespace(ocr=True)
    c.rect = lambda h: (0, 0, 1000, 800)
    c.words = lambda g, h, region=None, scale=None, fast=False: [W(row_text, 100, 400)]
    c.mode = "auto"
    c.mem = lambda: {}
    c.learned = lambda e: True                                   # даже выученная кнопка
    return c


def test_spend_row_blocks_receive_even_learned():
    for row in ("исследование 1 раз за 300 алмазов получить", "цена: 500 получить", "набор новичка за 990 красных алмазов",
                "стоимость 2 ключа получить"):
        c = _col(row)
        assert c.gate("l2m", 1, 500, 400, "«Получить»", "l2m|x|получить", "claim") is False, row
        assert c.stats["notes"] and "не нажал" in c.stats["notes"][0]


def test_free_receive_still_pressed():
    for row in ("убийство 1000 любых монстров 1,000/1,000 получить", "награда: красный алмаз x10 получить",
                "бесценная находка получить",
                "купить предмет в магазине 1 раз 1/1 получить", "потратить 1000 адены 1/1 получить"):
        c = _col(row)
        assert c.gate("l2m", 1, 500, 400, "«Получить»", "l2m|x|получить", "claim") is True, row


def test_nav_and_paid_not_touched_by_guard():
    c = _col("купить все")
    assert c.gate("l2m", 1, 500, 400, "магазин", "l2m|x|купить все", "nav") is True   # покупки за адены - свой путь (confirm_paid)


def _season(tab_rows, dots):
    from plugins.l2m.sections import L2MSectionsMixin as S
    c = Collector.__new__(Collector)
    for k in ("_season_tabs_seq", "SEASON_TABS", "SEASON_KNOWN"):
        setattr(c, k, getattr(S, k).__get__(c) if callable(getattr(S, k)) else getattr(S, k))
    c.words = lambda g, h, region=None, **k: tab_rows
    c._dot_near = lambda g, h, box, right=120: any(box[0] <= dx <= box[2] + right for dx in dots)
    return c


def test_season_visits_unknown_tab_with_dot():
    rows = [W("Сезонный пропуск 5-й годовщины", 30, 75), W("Памятный миг", 240, 75),
            W("Экспериментальная Лаборатория Мимира", 400, 75)]
    c = _season(rows, dots=[560])
    seq = list(c._season_tabs_seq("l2m", 1, "сезонный", set()))
    extra = [t for t in seq if isinstance(t, tuple)]
    assert len(extra) == 1 and "мимира" in extra[0][0]
    assert not any(k in extra[0][0] for k in c.SEASON_KNOWN)          # незнакомая: строгий режим


def test_season_no_extra_tab_without_dot():
    rows = [W("Памятный миг", 240, 75), W("Экспериментальная Лаборатория Мимира", 400, 75)]
    c = _season(rows, dots=[])
    assert not [t for t in c._season_tabs_seq("l2m", 1, "сезонный", set()) if isinstance(t, tuple)]


def test_cards_limits_removed():
    import inspect
    from plugins.l2m import skills
    src = inspect.getsource(skills)
    assert "for n in range(30)" not in src and "for _ in range(25)" not in src


def test_mimir_tab_never_presses_reward_track():
    """Кадр 11:22 (0012): в «Лаборатории Мимира» «Получить» есть только на дорожке наград справа («Обычный»/«Премиум»,
    очки 0/3000) - агент жал её 15 раз. Задания жмутся только в своей колонке; дорожку - только «Получить награду»."""
    from plugins.l2m.sections import L2MSectionsMixin as S
    c = Collector.__new__(Collector)
    c.log = Log()
    c.stats = {}
    c.ctx = types.SimpleNamespace(pace=None)
    c.rect = lambda h: (0, 0, 1920, 1080)
    tabs = [W("Сезонный пропуск 5-й годовщины", 60, 150), W("Памятный миг", 470, 150),
            W("Экспериментальная Лаборатория Мимира", 780, 150)]
    screen = tabs + [W("Получить", 1490, 494), W("Получить", 1730, 494),             # дорожка наград (x > 0.76)
                     W("Прохождение Экспериментальной Лаборатории Мимира 0/1", 200, 270)]
    c.words = lambda g, h, region=None, **k: screen
    c._orange_buttons = lambda *a, **k: []
    c._dot_near = lambda g, h, box, right=120: box[0] >= 700 and box[1] < 200      # точка только у новой вкладки
    c._season_subtab = lambda *a, **k: False
    c._bag_full = False
    clicks = []
    c.click = lambda x, y, why, *a, **k: (clicks.append((round(x), why)), True)[1]
    for k in ("SEASON_TABS", "SEASON_KNOWN"):
        setattr(c, k, getattr(S, k))
    c._season_tabs_seq = S._season_tabs_seq.__get__(c)
    S.season_claim(c, "l2m", 1, "сезонный")
    assert not [x for x, why in clicks if "задание" in why], clicks
    assert any("мимира" in why for _, why in clicks)                          # во вкладку зашёл
