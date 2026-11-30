"""Сборщик наград: раз в день проходит окна RF, Vampir и Lineage2M и забирает награды так, как это делаете вы
(видео «Прогон для сборщика 3 игры»): события, почта, достижения, сезонный пропуск; плюс разрешённые вами
платные действия (покупки за золото/адены, пожертвование клану, рынок, аукцион).

Как устроен:
  * окна - по одному: разбудить -> открыть меню -> зайти в раздел -> забирать, пока есть что -> назад -> ...
    -> уложить окно спать (обычным путём агента) -> следующее окно;
  * кнопки ищутся по ТЕКСТУ (OCR Windows, по словам) и по красным точкам-уведомлениям;
  * безопасность: никогда не жмёт кнопки со словами из BLOCK (удалить, выход, премиум, реальные деньги...);
    в окне-вопросе жмёт «Подтвердить/OK» только если вопрос из известных безопасных, иначе «Отмена»;
    покупки - только в своих сценариях и только если цена в игровой валюте не меньше порога
    (цены за алмазы/реальные деньги маленькие - такие покупки отменяются).
Каждое нажатие пишется в журнал прогона; непонятный экран - снимок и переход к следующему разделу.
"""
import ctypes
import json
import os
import re
import time

import numpy as np

from . import reddots
from .shared import nick_key, NickMap, is_sleep_text, TUNING

GAMES_ORDER = ("rf", "vampir", "l2m")
TITLE = {"rf": "RF", "vampir": "Vampir", "l2m": "L2M"}

# кнопка меню (≡) - доля ширины/высоты окна (с видео; проверяется по подписям меню, мимо - снимок в журнал)
MENU_BTN = {"rf": (0.963, 0.058), "vampir": (0.973, 0.053), "l2m": (0.9625, 0.107)}
# подписи, по которым видно, что меню открыто
MENU_WORDS = {
    "rf": ("событие", "инвентарь", "достижения", "почта", "аукцион", "магазин"),
    "vampir": ("событие", "сумка", "достижения", "почта", "рынок", "портреты", "клан"),
    "l2m": ("магазин", "почта", "аукцион", "клан", "бонусы", "задания"),
}
# разделы, куда заходим всегда (бесплатные награды)
VISIT = {
    "rf": ("событие", "достижения", "почта"),
    "vampir": ("событие", "особое", "достижения", "почта", "портреты"),
    "l2m": ("почта", "сезонный", "бонусы", "аукцион"),
}
OCR_SCALE = {"rf": 1, "vampir": 1, "l2m": 2}
# где на экране меню (доли окна): читаем текст только там - быстрее в 2-3 раза (L2M: правая колонка значков)
MENU_REGION = {"l2m": (0.70, 0.0, 1.0, 1.0)}

# ---------- НАВЫКИ Сборщика: каждый включается/выключается в приложении галочкой ----------
# status: ready - работает; learn - собран, учится на ваших ответах; record - нужна запись показом под этот навык
# label - подпись раздела в меню игры (по ней агент заходит, если на значке красная точка)
SKILLS = [
    # уход окна в офлайн-кач после запуска (по одному на игру; режим как у остальных навыков)
    {"game": "rf", "id": "offline", "title": "Уход в офлайн-кач (после запуска)", "status": "learn", "label": None, "rehearse": False, "system": True},
    {"game": "vampir", "id": "offline", "title": "Уход в офлайн-кач (после запуска)", "status": "learn", "label": None, "rehearse": False, "system": True},
    {"game": "l2m", "id": "offline", "title": "Уход в офлайн-кач (после запуска)", "status": "learn", "label": None, "rehearse": False, "system": True},
    # RF
    {"game": "rf", "id": "events", "title": "События (значок вверху)", "status": "ready", "label": None},
    {"game": "rf", "id": "board", "title": "Розыгрыш благодарности: купоны на доску", "status": "ready", "label": None},
    {"game": "rf", "id": "achievements", "title": "Достижения", "status": "learn", "label": "достижения"},
    {"game": "rf", "id": "mail", "title": "Почта", "status": "learn", "label": "почта"},
    {"game": "rf", "id": "auction_pay", "title": "Аукцион: «Оплатить» (алмазы за продажи)", "status": "ready", "label": "аукцион"},
    {"game": "rf", "id": "auction_relist", "title": "Аукцион: «Все заново» (перевыставить, комиссия)", "status": "learn", "label": "аукцион"},
    {"game": "rf", "id": "chests", "title": "Инвентарь: открыть сундуки", "status": "record", "label": None},
    {"game": "rf", "id": "dismantle", "title": "Инвентарь: разбор предметов", "status": "learn", "label": None},
    # Vampir
    {"game": "vampir", "id": "events", "title": "События и «Особое»", "status": "learn", "label": "событие"},
    {"game": "vampir", "id": "achievements", "title": "Достижения: «Забрать всё» по вкладкам", "status": "learn", "label": "достижения"},
    {"game": "vampir", "id": "mail", "title": "Почта", "status": "learn", "label": "почта"},
    {"game": "vampir", "id": "portraits", "title": "Портреты", "status": "learn", "label": "портреты"},
    {"game": "vampir", "id": "market", "title": "Рынок: «Забрать всю выручку»", "status": "learn", "label": "рынок"},
    {"game": "vampir", "id": "clan", "title": "Клан: пожертвование золотом", "status": "learn", "label": "клан"},
    {"game": "vampir", "id": "shop", "title": "Магазин: оптовая покупка за золото", "status": "ready", "label": "магазин"},
    {"game": "vampir", "id": "chests", "title": "Сумка: массовое открытие сундуков", "status": "learn", "label": None},
    {"game": "vampir", "id": "dismantle", "title": "Сумка: массовый разбор", "status": "learn", "label": None},
    {"game": "vampir", "id": "death", "title": "Бесплатное восстановление штрафа за смерть", "status": "record", "label": None},
    # L2M
    {"game": "l2m", "id": "mail", "title": "Почта: «Получить всё»", "status": "ready", "label": "почта"},
    {"game": "l2m", "id": "season", "title": "Сезонный пропуск", "status": "learn", "label": "сезонный"},
    {"game": "l2m", "id": "bonuses", "title": "Бонусы («Ежедневная помощь»)", "status": "learn", "label": "бонусы"},
    {"game": "l2m", "id": "shop", "title": "Магазин: «Купить все» за адены", "status": "learn", "label": "магазин"},
    {"game": "l2m", "id": "cards", "title": "Открытие карт", "status": "learn", "label": None},
    {"game": "l2m", "id": "souls", "title": "Открытие душ", "status": "learn", "label": None},
    {"game": "l2m", "id": "alchemy", "title": "Алхимия", "status": "learn", "label": None, "rehearse": False},
    {"game": "l2m", "id": "auction", "title": "Аукцион «Продано»: получить алмазы", "status": "learn", "label": "аукцион"},
]
# «особое» в Vampir - тот же навык «События»
EXTRA_LABELS = {("vampir", "особое"): "events"}
# платные разделы (заходим, только если вы разрешили и на значке есть красная точка)
PAID = {"rf": ("аукцион",), "vampir": ("рынок", "клан", "магазин"), "l2m": ()}   # магазин L2M - значком вверху (l2m_shop)
L2M_BAG = {"icon": (1636, 30), "search": (1599, 186), "first": (1590, 262), "close": (1855, 110),  # запись 29.11
           "pitch": 82, "cols": 4}                                  # клетки сумки: шаг 82 px, 4 в ряд
L2M_SHOP_ICON = (1565, 39)
# Алхимия L2M (записи 29.11, окно 1920x1080): сумка справа 4x6 клеток, подсказка с названием - на ~90 px выше клетки
ALCH = {
    "cols": (1475, 1585, 1695, 1805), "rows": (296, 406, 516, 626, 736, 846),
    "circles": ((708, 771), (819, 849), (960, 870), (1092, 849), (1200, 771)),   # круги 1..5
    "target_col3_x": 740,          # 3-я «возможная ячейка» в списке поиска целей
    "tap": (1100, 800),            # «Коснитесь экрана, чтобы увидеть результаты алхимии»
    "dlg_close": (1838, 125),      # крестик окна «Автоматический прогноз сотворения»
    "reset_ok": (1117, 709),       # оранжевая «Сбросить» в окне подтверждения
    "reset": (220, 983),           # кружок-стрелка слева от «Автоматический прогноз» - сброс положенного набора
    "run_btn": (1640, 918), "top": (960, 225),        # оранжевая кнопка «Автоматический прогноз сотворения» (внизу справа окна)
}
# цели прогноза (каждый раз заново): (слово поиска, точное название) - все в 3-й ячейке, только золотое свечение
ALCH_TARGETS = (("Ава", "+8 перчатки авадона"), ("Ава", "+8 сапоги авадона"), ("Зуб", "+8 перчатки зубея"),
                ("Зуб", "+8 сапоги зубея"), ("Мол", "+8 кожаные перчатки молнии"))
# 29.11 (ваше правило): эти вещи, заточенные ровно на +6, равны бижутерии +1 - годятся в круги 1-2, если бижутерии +1 нет
ALCH_RESET_LEFTOVER = True      # старый набор в кругах при заходе - всегда сбрасываем
ALCH_PLUS6_AS_JEWEL = ("сапоги кронвиста", "плащ гермункуса")
# 29.11 (ваше правило): вещь +5 и оружие +7 тоже равны бижутерии +1 (круги 1-2, если бижутерии +1 нет)
WEAPON_RX = re.compile(r"меч|мечи|кинжал|клинок|рапир|шпаг|сабл|лук\b|арбалет|посох|жезл|скипетр|булав|молот|топор|секир|"
                       r"копь|алебард|коса\b|когт|кастет|кулачн|парн|клешн|дробящ|двуруч|катан|глеф|цеп\b")
JEWEL_RX = re.compile(r"ожерель|кольц|серьг|пояс|браслет|амулет|подвеск|перстен|талисман|символ")
L2M_SHOP_SUBS = (("пандоры", "Магазин Пандоры"), ("святилище", "Святилище Леи"))   # подразделы «Адены» из записи
# иконка раздела - над подписью: насколько выше (доля высоты окна). Подпись саму не жмём - в Vampir она не кнопка
ICON_DY = {"rf": 0.032, "vampir": 0.034, "l2m": 0.030}
# Сумка Vampir (запись 30.11, окно 2560x1408, доли ширины/высоты окна)
VB = {"icon": (0.9238, 0.056),        # значок сумки вверху
      "chest_btn": (0.8047, 0.8281),  # внизу сумки: «Массовое использование»
      "dis_btn": (0.7805, 0.831),     # внизу сумки: «Массовый разбор»
      "use": (0.9199, 0.8281),        # в окне массового использования: «Использовать»
      "dis_go": (0.9129, 0.8239),     # в окне массового разбора: «Разбор»
      "tab_ticket": (0.6465, 0.1868),  # вкладка «Билет призыва»
      "dlg_close": (0.7238, 0.1342),  # крестик окна массового действия
      "tap": (0.582, 0.4773),         # тап по экрану итогов («Коснитесь, чтобы закрыть»)
      "close": (0.9754, 0.1271),      # крестик сумки
      "load": (0.74, 0.735, 0.97, 0.80),   # «84.79%  139/168»
      "sel": (0.74, 0.80, 0.83, 0.86)}     # «4/4» - сколько выбрано в окне

# Инвентарь RF (запись 30.11, окно 2560x1408): «ИНВЕНТАРЬ 184/160+», внизу значок переработки -> окно «Ручной разбор»
RB = {"icon": (0.9204, 0.0597),       # значок инвентаря вверху
      "count": (0.74, 0.10, 0.97, 0.15),    # шапка «ИНВЕНТАРЬ   184/160+»
      "recycle": (0.9216, 0.9588),    # внизу инвентаря: значок переработки
      "go": (0.9099, 0.9531),         # в окне разбора: «Переработка»
      "confirm": (0.5873, 0.701),     # «Предмет R класса или выше выбран... Переработка»
      "tap": (0.6871, 0.6051),        # «Разборка завершена. Нажмите, чтобы закрыть»
      "dlg_close": (0.723, 0.131),    # крестик окна разбора
      "close": (0.9814, 0.1151)}      # крестик инвентаря
# где красная точка значка относительно центра его подписи (доли ширины/высоты окна), снято с кадров видео
DOT_BOX = {"rf": (-0.004, 0.03, -0.062, -0.028), "vampir": (0.0, 0.026, -0.075, -0.038),
           "l2m": (-0.006, 0.022, -0.062, -0.024)}
# экраны «в мире» (картинки из games/*.yaml): дошли сюда - Esc больше не жмём (иначе открывается «выйти из игры?»)
WORLD = {"rf": ["rf_world", "rf_sched_on", "rf_sched_on2", "rf_sleep", "rf_done"],
         "vampir": ["world_menu", "v_support_toast", "v_sleep", "economy"],
         "l2m": ["l2m_world", "l2m_world2", "l2m_done", "l2m_sched"]}
# кнопка «выход» полноэкранного раздела (Esc в Vampir/RF такие окна не закрывает): доли окна; L2M - координаты игры
EXIT_BTN = {"rf": (0.9755, 0.0618), "vampir": (0.974, 0.055)}     # RF - из вашей записи (стрелка «выход»)
# RF, из вашей записи показом: значок «Событие» в верхней панели, его красная точка, крестик окна события
RF_EVENT_ICON = (0.790, 0.062)
RF_EVENT_DOT = (0.793, 0.046)
RF_EVENT_CLOSE = (0.849, 0.1825)
# доска «Розыгрыш благодарности» 5x5 (центры полей по вашему снимку, доли окна)
RF_BOARD = (0.190, 0.0539, 0.3494, 0.0987)
L2M_EXIT = (1840, 53)
EXIT_Q = ("выход из игры", "завершить игру", "выйти из игры", "закрыть игру")

CLAIM = ("получить все", "получить всё", "забрать все", "забрать всё", "получить награды", "получить награду",
         "получить бонус", "получить портрет", "получить", "забрать")
TAP_CLOSE = ("нажмите, чтобы закрыть", "коснитесь, чтобы закрыть", "нажмите чтобы закрыть", "коснитесь чтобы закрыть",
             "коснитесь экрана")
# кнопки, которые не нажимаются никогда (даже если рядом красная точка)
BLOCK = ("удалить", "выход", "выйти", "смена героя", "выбор персонажа", "офлайн-режим", "вне сети", "премиум",
         "активировать", "uah", "грн", "₴", "$", "€", "пополн", "оплат", "разбор", "улучш", "усилен", "продать",
         "написать", "черный список", "настройки", "сменить", "отвяз")
# безопасные вопросы, на которые отвечаем «Подтвердить/OK» (как вы на видео)
SAFE_QUESTIONS = ("повторно выставить", "основным персонажем", "это письмо персонажем", "получить это письмо", "восстановить выбранный опыт",
                  "получить награды?")
CONFIRM = ("подтвердить", "ок", "ok", "да", "проверка")
CANCEL = ("отмена", "нет", "закрыть")


def merge_rows(lines):
    """Распознавание иногда разносит одну надпись по разным строкам («Получить» | «все»). Строки на одной высоте,
    стоящие вплотную друг за другом, склеиваем в одну (как одна кнопка)."""
    rows = []
    for t, ws in sorted(lines, key=lambda l: (min(w["y"] for w in l[1]) if l[1] else 0)):
        if not ws:
            rows.append((t, ws))
            continue
        cy = sum(w["y"] + w["h"] / 2 for w in ws) / len(ws)
        hh = max(w["h"] for w in ws)
        x0 = min(w["x"] for w in ws)
        x1 = max(w["x"] + w["w"] for w in ws)
        for i, (t2, ws2) in enumerate(rows):
            if not ws2:
                continue
            cy2 = sum(w["y"] + w["h"] / 2 for w in ws2) / len(ws2)
            h2 = max(w["h"] for w in ws2)
            a0, a1 = min(w["x"] for w in ws2), max(w["x"] + w["w"] for w in ws2)
            near = 0 <= x0 - a1 <= 1.2 * max(hh, h2) or 0 <= a0 - x1 <= 1.2 * max(hh, h2)
            if abs(cy - cy2) <= 0.5 * max(hh, h2) and near:
                m = sorted(ws2 + ws, key=lambda w: w["x"])
                rows[i] = (" ".join(w["t"] for w in m), m)
                break
        else:
            rows.append((t, ws))
    return rows


def _n(s):
    return (s or "").lower().replace("ё", "е").strip()


NOT_GEAR_RX = re.compile(r"свит|карт|душ|сундук|ящик|мешок|кристалл|камень|эссенц|осколок|фрагмент|"
                         r"зель|эликсир|руда|пыль|печать|сертификат")


class SectionStop(Exception):
    """Вы ответили «Закончить раздел» - выходим из текущего раздела."""


def _num(s):
    d = re.sub(r"[^\d]", "", s or "")
    return int(d) if d else 0



def rf_auc_dots(arr, y0, y1, xmax=0.55):
    """Красные точки в полосе [y0, y1) по высоте и до xmax по ширине: [(x, y)] в долях. Мягкая маска красного."""
    import numpy as np
    H, W = arr.shape[:2]
    s = W / 2560.0
    r, g, b = (arr[..., i].astype(int) for i in range(3))
    m = (r - g > 60) & (r - b > 40)
    m[:int(H * y0)] = False
    m[int(H * y1):] = False
    m[:, int(W * xmax):] = False
    out = []
    seen = np.zeros_like(m)
    ys, xs = np.nonzero(m)
    for y0_, x0_ in zip(ys, xs):
        if seen[y0_, x0_]:
            continue
        stack, pts = [(y0_, x0_)], []
        seen[y0_, x0_] = True
        while stack:
            cy, cx = stack.pop()
            pts.append((cy, cx))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        py = [q[0] for q in pts]
        px = [q[1] for q in pts]
        bh, bw = max(py) - min(py) + 1, max(px) - min(px) + 1
        if len(pts) >= 20 * s * s and 5 * s <= bh <= 40 * s and 4 * s <= bw <= 40 * s:
            out.append(((min(px) + bw / 2) / W, (min(py) + bh / 2) / H))
    return sorted(out)



def rf_auc_active(arr):
    """Какой раздел аукциона открыт по шапке: у активного заголовок белый, у неактивного серый. 'world' / 'usual' / None."""
    import numpy as np
    H, W = arr.shape[:2]

    def white(x0, x1):
        r = arr[int(H * .05):int(H * .09), int(W * x0):int(W * x1)].astype(int)
        return int((r.min(axis=2) > 215).sum())
    wo, us = white(.075, .22), white(.26, .40)
    if max(wo, us) < 20 * (W / 2560.0) ** 2:
        return None
    return "usual" if us > wo else "world"

class Collector:
    ASK_TIMEOUT = 15 * 60          # сколько ждать вашего ответа в приложении на один вопрос

    def __init__(self, runner, log, notify, allow, api=None, base="."):
        self.r, self.log, self.notify = runner, log, notify
        self.ctx, self.win = runner.ctx, runner.win
        self.allow = allow          # {"chests", "dismantle", "buy", "market"} - что вы разрешили
        self.api = api
        self.enabled = {}            # {"rf.mail": True, ...} - галочки из приложения
        self.mem_path = os.path.join(base, "collector_memory.json")
        self.mode = "learn"
        self.stats = {}
        self.crew = None             # помощники команды (core/crew.py): кладовщик, сверщик времени, разборщик логов

    # ---------- навыки ----------
    def load_skills(self):
        """Галочки из приложения; заодно сообщаем приложению список навыков (новые появятся там сами)."""
        if not self.api:
            return
        self.api._req("POST", "/api/agent/collector/catalog", {"skills": [
            {k: v for k, v in sk.items() if k != "label"} for sk in SKILLS]})
        r = self.api._req("GET", "/api/agent/collector/skills")
        if isinstance(r, dict):
            self.enabled = r

    def on(self, g, skill):
        """Навык включён: галочка в приложении; по умолчанию - всё, что не требует записи."""
        sk = next((x for x in SKILLS if x["game"] == g and x["id"] == skill), None)
        if sk is None:
            return False
        only = getattr(self, "only", None)
        if only and only[1] != "morning":          # проверка одного навыка: только он (даже если галочка снята)
            return (g, skill) == only[:2] and sk["status"] != "record"
        # only[1] == "morning": утренний прогон одного окна - ВСЕ навыки, как в обычном сборе (по галочкам в приложении)
        if sk["status"] == "record":
            return False
        m = self.skill_mode(g, skill)
        return m == "auto" if getattr(self, "unattended", False) else m != "off"      # по расписанию - только «Сам»

    def skill_mode(self, g, skill):
        """off - выключен, learn - учится (спрашивает), auto - делает сам. Режим задаётся в приложении на каждый навык."""
        v = getattr(self, "enabled", {}).get(f"{g}.{skill}")
        if v in ("off", "learn", "auto"):
            return v
        if v is False:                       # старый формат (галочка)
            return "off"
        return "learn"

    def auto_games(self):
        """Игры, у которых есть хотя бы один навык в режиме «Сам» (только они собираются без вас)."""
        return {g for g in GAMES_ORDER if any(
            self.skill_mode(sk["game"], sk["id"]) == "auto" for sk in SKILLS
            if sk["game"] == g and sk["status"] != "record" and not sk.get("system"))}

    def day_start_ts(self):
        """Начало текущих игровых суток (с обновления игры, как у магазина)."""
        return self._shop_reset_ts()

    def has_auto(self):
        """Есть ли навыки в режиме «Сам» (только они идут по расписанию без вас)."""
        return any(self.skill_mode(sk["game"], sk["id"]) == "auto" for sk in SKILLS
                   if sk["status"] != "record" and not sk.get("system"))

    def label_skill(self, g, label):
        if (g, label) in EXTRA_LABELS:
            return EXTRA_LABELS[(g, label)]
        ids = [x["id"] for x in SKILLS if x["game"] == g and x["label"] == label]
        return ids[0] if ids else None

    def label_on(self, g, label):
        if label == "аукцион" and g == "rf":
            return self.on(g, "auction_pay") or self.on(g, "auction_relist")
        sk = self.label_skill(g, label)
        return bool(sk) and self.on(g, sk)

    # ---------- обучение: каждое нажатие - на ваше одобрение, пока не выучено ----------
    def level(self, g=None):
        """Уход в офлайн-кач: режим навыка «offline» этой игры (off/learn/auto). Без игры - «learn»."""
        return self.skill_mode(g, "offline") if g else "learn"

    def game_levels(self):
        """{игра: off/learn/auto} по режимам включённых навыков: нет включённых - off; все «Сам» - auto; иначе learn."""
        out = {}
        unatt = getattr(self, "unattended", False)
        for g in GAMES_ORDER:
            ms = [self.skill_mode(g, sk["id"]) for sk in SKILLS
                  if sk["game"] == g and sk["status"] != "record" and not sk.get("system")]
            ms = [m for m in ms if (m == "auto" if unatt else m != "off")]
            out[g] = "off" if not ms else ("auto" if all(m == "auto" for m in ms) else "learn")
        return out

    def mem(self):
        try:
            with open(self.mem_path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def mem_put(self, key, ans):
        m = self.mem()
        e = m.setdefault(key, {"yes": 0, "no": 0, "never": False})
        if ans == "click":
            e["yes"] += 1
        elif ans == "never":
            e["never"] = True
        elif ans == "wrong":                # не та кнопка: агент промахнулся - обучение этого действия заново
            e["yes"] = 0                    # (не запрет навсегда: само действие нужное, неверным было место;
            e["wrong"] = e.get("wrong", 0) + 1   # запрет навсегда - «✗ Лишнее»)
        elif ans in ("empty", "early", "skip"):
            # «нечего забирать» / «рано» / старое «пропустить» - НЕ ошибка: обучение не ломаем, только считаем
            e[ans] = e.get(ans, 0) + 1
        else:
            e["no"] += 1
        with open(self.mem_path, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)

    @staticmethod
    def learned(e):
        """Выучено «жать»: 2 ваших «да» и ни одного «нет»/«никогда»."""
        return bool(e) and e.get("yes", 0) >= 2 and not e.get("no") and not e.get("never")

    def key(self, g, h, where, label, x, y):
        wx, wy, w, hh = self.rect(h)
        if label:
            return f"{g}|{where}|{label}"
        return f"{g}|{where}|точка@{int((x - wx) / w * 20)},{int((y - wy) / hh * 20)}"   # красная точка - по месту

    def gate(self, g, h, x, y, why, key, kind):
        """Можно ли нажать. Выучено - да; «никогда» - нет; режим «сам» - только выученное и бесплатное «получить»;
        режим обучения - вопрос в приложении со снимком и отметкой, ждём ответа."""
        e = self.mem().get(key)
        if e and e.get("never"):
            return False
        if self.learned(e):
            return True
        if self.mode == "auto":
            if kind == "claim" and not (e and e.get("no")):
                return True
            if kind == "nav" and ((g == "vampir" and key.startswith("vampir|сумка|")) or (g == "rf" and key.startswith("rf|инвентарь|"))) and not (e and (e.get("no") or e.get("wrong"))):
                return True                 # 30.11: открыть сумку/окно массового действия - только просмотр, ничего не тратит
            if kind == "paid" and key.startswith(f"{g}|алхимия|ингредиент ") and not (e and (e.get("no") or e.get("wrong"))):
                # 30.11 (ваше решение «сам»): предмет уже прошёл правила алхимии (синий, нужная заточка, не бижутерия сверх
                # меры, не замок) - название отдельно не спрашиваем; ваши «нет» и «неверно» по предмету остаются в силе
                self.log(f"сборщик: «{why}» - предмет подходит по правилам алхимии, в режиме «сам» кладу")
                return True
            self.log(f"сборщик: «{why}» ещё не выучено - в режиме «сам» пропускаю")
            self.stats.setdefault("skipped", []).append(why)
            return False
        return self.ask(g, h, x, y, why, key, kind)

    def ask(self, g, h, x, y, why, key, kind):
        from PIL import ImageDraw
        from .ai import thumb_b64
        wx, wy, w, hh = self.rect(h)
        img = self.ctx.grab().pil(wx, wy, w, hh).convert("RGB")
        d = ImageDraw.Draw(img)
        r = max(18, w // 60)
        cx, cy = x - wx, y - wy
        for k in range(4):
            d.ellipse((cx - r - k, cy - r - k, cx + r + k, cy + r + k), outline=(255, 40, 40))
        opts = [{"id": "click", "label": "✓ Нажать", "action": "click", "args": {}},
                {"id": "empty", "label": "💤 Нечего забирать / уже собрано", "action": "empty", "args": {}},
                {"id": "early", "label": "⏳ Рано, экран не готов", "action": "early", "args": {}},
                {"id": "wrong", "label": "🎯 Не та кнопка / не туда", "action": "wrong", "args": {}},
                {"id": "never", "label": "✗ Лишнее - здесь не делать никогда", "action": "never", "args": {}},
                {"id": "stop", "label": "⏹ Закончить раздел", "action": "stop", "args": {}}]
        paid = kind == "paid"
        r = self.api._req("POST", "/api/agent/ai/decisions", {
            "agent": "collector", "key": key[:80], "mode": "suggest",
            "question": ("💰 ПЛАТНОЕ: " if paid else "") + f"{why}. Нажать в красном круге?",
            "answer": {"action": "click", "args": {}, "why": "так было на вашем видео" if kind != "dot"
                       else "красная точка - тут есть награда", "options": opts,
                       "suggested": "skip" if paid else "click", "ask": True},
            "image": thumb_b64(img, 900)}, timeout=20) if self.api else None
        rid = r.get("id") if isinstance(r, dict) else None
        if not rid:
            self.log(f"сборщик: не смог задать вопрос в приложении - «{why}» не нажимаю", level="warn")
            return False
        self.log(f"сборщик: жду вашего ответа в приложении - «{why}»")
        t0, pinged = time.time(), False
        while time.time() - t0 < self.ASK_TIMEOUT:
            self.log.sleep(3)                    # check_stop внутри: Стоп работает и во время ожидания
            if not pinged and time.time() - t0 > 30:  # вопрос висит - напомнить в Telegram, иначе похоже на зависание
                pinged = True
                try:
                    self.notify(f"❓ Сборщик ждёт ответа в приложении (ПК → Пульт): «{why}»")
                except Exception:
                    pass
            dd = self.api._req("GET", f"/api/agent/ai/decisions/{rid}")
            if isinstance(dd, dict) and dd.get("status") in ("right", "fixed", "wrong"):
                if dd["status"] == "right":
                    ans = "skip" if paid else "click"
                else:
                    ans = (dd.get("correction") or {}).get("action") or "skip"
                note = str(dd.get("note") or "").strip()[:200]
                self.mem_put(key, ans)
                self.log(f"сборщик: ваш ответ на «{why}» - {ans}" + (f" («{note}»)" if note else ""))
                return self._answer(g, h, x, y, why, key, kind, ans, note, img)
        self.log(f"сборщик: ответа нет {self.ASK_TIMEOUT // 60} мин - «{why}» пропускаю", level="warn")
        self.stats.setdefault("notes", []).append(f"без ответа: {why}")
        return False

    ANS_TEXT = {"click": "✓ нажать", "empty": "💤 нечего забирать", "early": "⏳ рано", "wrong": "🎯 не та кнопка",
                "never": "✗ лишнее", "stop": "⏹ закончить", "skip": "пропустить"}

    def _answer(self, g, h, x, y, why, key, kind, ans, note, img):
        """Что делать с ответом. Причина - в журнал, сводку и (для «не та кнопка») в список ошибок на разбор."""
        st = self.stats.setdefault("answers", {})
        st[ans] = st.get(ans, 0) + 1
        tail = f" - «{note}»" if note else ""
        if ans == "wrong":
            # ошибка агента: снимок с кругом + вопрос + комментарий -> training/mistakes (разбираем и чиним навык)
            try:
                d = os.path.join(os.path.dirname(self.mem_path), "training", "mistakes")
                os.makedirs(d, exist_ok=True)
                name = time.strftime("%Y%m%d_%H%M%S") + "_" + re.sub(r"[^\w]+", "_", key)[:60]
                img.save(os.path.join(d, name + ".png"))
                with open(os.path.join(d, "mistakes.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "game": g, "key": key, "why": why,
                                        "note": note, "image": name + ".png"}, ensure_ascii=False) + "\n")
            except Exception as e:
                self.log(f"сборщик: снимок ошибки не сохранил ({e!r})", level="warn")
            self.log(f"сборщик: ошибка агента - не та кнопка: «{why}»{tail} (снимок в training/mistakes)", level="warn")
            self.stats.setdefault("notes", []).append(f"🎯 не та кнопка: {why}{tail}")
            return False
        if ans == "early":
            n = self._early.get(key, 0) if hasattr(self, "_early") else 0
            self._early = getattr(self, "_early", {})
            if n < 2:                              # подождать и спросить ещё раз по свежему экрану
                self._early[key] = n + 1
                pace = getattr(self.ctx, "pace", None)
                if pace and h:
                    pace.stable(self.rect(h), h)
                self.log.sleep(2.0)
                self.log(f"сборщик: «{why}» - рано, жду и спрашиваю снова")
                return self.ask(g, h, x, y, why, key, kind)
            self._early.pop(key, None)
            self.stats.setdefault("notes", []).append(f"⏳ экран так и не был готов: {why}{tail}")
            return False
        if ans == "stop":
            if note:
                self.stats.setdefault("notes", []).append(f"⏹ {why}{tail}")
            raise SectionStop()
        if note:
            self.stats.setdefault("notes", []).append(f"{self.ANS_TEXT.get(ans, ans)}: {why}{tail}")
        return ans == "click"

    # ---------- экран ----------
    def rect(self, h):
        return self.win.rect(h)

    def _ocr(self, ocr, pil, scale):
        """Распознавание текста в фоне: под нагрузкой ПК оно идёт десятки секунд, а «Стоп» должен срабатывать сразу -
        ждём результат короткими паузами (в них проверяется Стоп)."""
        import threading
        box, t0 = {}, time.time()

        def run():
            try:
                box["r"] = ocr.read(pil, scale)
            except Exception as e:
                box["e"] = e
        th = threading.Thread(target=run, daemon=True)
        th.start()
        with self.log.phase("чтение текста (OCR)"):
            while th.is_alive():
                self.log.sleep(0.1)
        secs = time.time() - t0
        if secs > 6 and time.time() - getattr(self, "_ocr_told", 0) > 300:
            self._ocr_told = time.time()
            self.log(f"сборщик: чтение текста на экране заняло {secs:.0f} с - ПК перегружен, всё идёт медленнее",
                     level="warn")
        if "e" in box:
            raise box["e"]
        return box.get("r") or []

    def words(self, g, h, region=None, scale=None, fast=False):
        """[(фраза-строка, [слова с экранными координатами])] - текст окна.
        region = (x0, y0, x1, y1) в долях окна - читать только эту часть (быстрее в разы)."""
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return []
        x, y, w, hh = self.rect(h)
        pace = getattr(self.ctx, "pace", None)
        if pace and not fast and not pace.fresh(h):   # fast - подсказки живут <1 с (алхимия 29.11)
            with self.log.phase("ожидание покоя перед чтением"):
                pace.stable((x, y, w, hh), h)        # не читаем экран посреди перехода
        if region:
            x, y, w, hh = (x + int(w * region[0]), y + int(hh * region[1]),
                           int(w * (region[2] - region[0])), int(hh * (region[3] - region[1])))
        pil = self.ctx.grab().pil(x, y, w, hh)
        out = []
        for ln in self._ocr(ocr, pil, scale or OCR_SCALE[g]):
            ws = [dict(t=_n(wd["text"]), x=x + wd["x"], y=y + wd["y"], w=wd["w"], h=wd["h"])
                  for wd in ln.get("words") or [{"text": ln["text"], "x": ln["x"], "y": ln["y"], "w": ln["w"],
                                                  "h": ln["h"]}]]
            out.append((_n(ln["text"]), ws))
        out = merge_rows(out)
        self._last_lines = out
        self._bag_check(g, out)
        return out

    BAG_FULL_RX = re.compile(r"сумка (пере)?полн|сумка заполнен|инвентарь (пере)?полн|инвентарь заполнен|"
                             r"освободите место|нехватк\w* места|перегруз")

    def _bag_check(self, g, lines):
        """Игра сказала «сумка переполнена» (29.11 L2M Hanniba): в этом окне больше ничего не забираем - нажатия
        «получить» впустую; в сводку - чтобы вы освободили место."""
        if getattr(self, "_bag_full", False) or not lines:
            return
        mt = self.BAG_FULL_RX.search(self.full_text(lines))
        if mt:
            self._bag_full = True
            nick = getattr(self, "_nick", "")
            ft = self.full_text(lines)
            ctx = ft[max(0, mt.start() - 30):mt.end() + 30].replace("\n", " ")
            self.log(f"сборщик: {TITLE.get(g, g)} {nick} - сумка переполнена: награды в этом окне больше не забираю "
                     f"(по тексту «{ctx}»)",
                     level="warn")
            self.stats.setdefault("notes", []).append(
                f"🎒 {TITLE.get(g, g)} {nick}: сумка переполнена - часть наград не забрана, освободите место")

    @staticmethod
    def phrase(lines, words, exact=False, region=None):
        """Где на экране фраза: [(текст строки, cx, cy)] - по словам строки (подписи меню в одной строке не путаются)."""
        hits = []
        for text, ws in lines:
            for ph in words:
                pw = ph.split()
                for i in range(len(ws) - len(pw) + 1):
                    seg = ws[i:i + len(pw)]
                    joined = " ".join(s["t"] for s in seg)
                    ok = joined == ph if exact else (joined.startswith(ph) and len(joined) <= len(ph) + 3)
                    if not ok:
                        continue
                    x0 = min(s["x"] for s in seg)
                    x1 = max(s["x"] + s["w"] for s in seg)
                    y0 = min(s["y"] for s in seg)
                    y1 = max(s["y"] + s["h"] for s in seg)
                    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                    if region and not (region[0] <= cx <= region[2] and region[1] <= cy <= region[3]):
                        continue
                    hits.append((text, cx, cy, ph, (x0, y0, x1, y1)))
                # распознавание рвёт слово пробелом («почт а», «ком поненты»): склеиваем соседние слова без пробела
                if not any(hh[3] == ph and hh[0] == text for hh in hits):
                    target = ph.replace(" ", "")
                    for k in (len(pw) + 1, len(pw) + 2):
                        for i in range(len(ws) - k + 1):
                            seg = ws[i:i + k]
                            if "".join(s["t"] for s in seg) != target:
                                continue
                            x0 = min(s["x"] for s in seg)
                            x1 = max(s["x"] + s["w"] for s in seg)
                            y0 = min(s["y"] for s in seg)
                            y1 = max(s["y"] + s["h"] for s in seg)
                            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                            if region and not (region[0] <= cx <= region[2] and region[1] <= cy <= region[3]):
                                continue
                            hits.append((text, cx, cy, ph, (x0, y0, x1, y1)))
        return hits

    def full_text(self, lines):
        return " ".join(t for t, _ in lines)

    def trace(self, tag, lines=None, lossless=False):
        """Подробный след прогона: снимок экрана + распознанный текст (shots/ctrace_*). Чистится вместе со снимками."""
        if not getattr(self, "tracing", False) and not lossless:
            return
        try:
            self._tn = getattr(self, "_tn", 0) + 1
            stamp = time.strftime("%H%M%S")
            base = getattr(self.log, "shotdir", "shots")
            os.makedirs(base, exist_ok=True)
            safe = re.sub(r"[^\w]+", "_", tag)[:40]
            name = f"ctrace_{stamp}_{self._tn:03d}_{safe}"
            img = self.ctx.grab().pil().convert("RGB")
            if lossless:                                # разбор: мелкие красные точки в JPG пропадают
                img.save(os.path.join(base, name + ".png"))
            else:
                img.save(os.path.join(base, name + ".jpg"), quality=70)
            if lines is not None:
                with open(os.path.join(base, name + ".json"), "w", encoding="utf-8") as f:
                    json.dump([[t, [[w["t"], int(w["x"]), int(w["y"]), int(w["w"]), int(w["h"])] for w in ws]]
                               for t, ws in lines], f, ensure_ascii=False)
        except Exception as e:
            self.log(f"сборщик: след не записан ({e!r})", level="warn")

    def click(self, x, y, why, g=None, h=None, where="", label="", kind="safe"):
        """kind: safe (закрыть/отмена - без вопроса), nav, claim, dot, confirm, paid - через gate."""
        if kind in ("claim", "dot") and getattr(self, "_bag_full", False):
            self.log(f"сборщик: сумка переполнена - «{why}» не нажимаю")
            return False
        if kind != "safe" and g is not None:
            if not self.gate(g, h, x, y, why, self.key(g, h, where, label, x, y), kind):
                return False
        self.log(f"сборщик: {why}")
        if g is not None and getattr(self, "tracing", False):
            # текст «до» - тот, по которому решили нажать (только что прочитан); новое распознавание не нужно
            self.trace(f"до_{why}", getattr(self, "_last_lines", None))
        h = h or getattr(self, "cur_h", None)
        btn_case = self._btn_case_prepare(g, h, x, y, label, kind)   # снимок кнопки ДО нажатия
        film = getattr(self, "film", None)
        if film:
            film.mark(x, y, why)
        pace = getattr(self.ctx, "pace", None)
        if not (h and pace):
            self.ctx.inp.click(int(x), int(y), hover=True, after=0.08, quick_hover=True)
            self.log.sleep(0.9)
            return True
        # нажал -> убедился: ждём реакцию игры (дольше, если тормозит). Сами НЕ повторяем: многие кнопки -
        # переключатели (≡ открывает и закрывает меню), и запоздавшее первое нажатие + повтор = снова закрыто.
        # Нужно ли нажать ещё раз, решает следующий шаг по свежему (спокойному) снимку экрана.
        # переходы (меню, раздел): нужный экран дальше ждёт сам вызывающий - здесь только короткая проверка
        quick = kind == "nav" and "меню" not in why
        with self.log.phase("проверка нажатия (ждём реакцию)"):
            ok = pace.click(h, self.rect(h), lambda: self.ctx.inp.click(int(x), int(y), hover=True, after=0.08, quick_hover=True),
                            retries=0, why=why, quick=quick)
        self._last_react = ok
        if ok and btn_case:
            self._btn_case_save(btn_case)
        if not ok and not quick:
            self.log(f"сборщик: «{why}» - игра не отреагировала", level="warn")
            self.stats.setdefault("noreact", 0)
            self.stats["noreact"] += 1
        return True

    def nap(self, sec):
        """Пауза СРАЗУ после нажатия, когда игра уже ответила (pace проверил смену картинки и покой): берём 60%, не меньше
        0.4 с. В циклах ожидания (анимации, поиск кнопки) не используется - там нужно полное время."""
        if sec >= 0.8 and getattr(self, "_last_react", False) and getattr(self.ctx, "pace", None):
            sec = max(TUNING["nap_min"], sec * TUNING["nap_factor"])
        self.log.sleep(sec)

    def esc(self):
        ctypes.windll.user32.keybd_event(0x1B, 0, 0, 0)
        time.sleep(0.05)
        ctypes.windll.user32.keybd_event(0x1B, 0, 2, 0)
        self.log.sleep(1.0)

    # ---------- окна-вопросы и «коснитесь, чтобы закрыть» ----------
    def handle_popup(self, g, h, lines, paid_ok=False, einhasad_ok=True):
        """True - что-то нажали. Вопрос: безопасный - «Подтвердить», иначе «Отмена». Платные - только в сценариях."""
        txt = self.full_text(lines)
        tap = self.phrase(lines, TAP_CLOSE)
        if tap:
            self.click(tap[0][1], tap[0][2], "закрываю окно наград («коснитесь, чтобы закрыть»)")
            return True
        cancel = self.phrase(lines, CANCEL, exact=True)
        conf = self.phrase(lines, CONFIRM, exact=True)
        if not (cancel and conf):
            return False
        if "эйнхасад" in txt and einhasad_ok:      # 29.11 22:43 (ваше правило): почту и бонусы забираем ВСЕ - «ОК» всегда
            self.click(conf[0][1], conf[0][2], "L2M: энергия Эйнхасад переполнена - всё равно забираю («ОК», как в записи)")
            return True
        if "эйнхасад" in txt:                       # L2M: «превысили макс. энергии… получите лишь часть» - не теряем
            self.click(cancel[0][1], cancel[0][2], "L2M: энергия Эйнхасад переполнена - «Отмена» (письмо подождёт)")
            self.stats.setdefault("notes", []).append("L2M: почта с энергией Эйнхасад не забрана (переполнение)")
            return "stop"
        if any(q in txt for q in SAFE_QUESTIONS) and not paid_ok:
            q = next((q for q in SAFE_QUESTIONS if q in txt), "вопрос")
            if not self.click(conf[0][1], conf[0][2], f"вопрос «{txt[:60]}» - подтверждаю", g, h, "вопрос", q, "confirm"):
                self.click(cancel[0][1], cancel[0][2], "вы не одобрили - «Отмена»")
            return True
        if paid_ok:
            return False                              # решает платный сценарий
        self.click(cancel[0][1], cancel[0][2], f"незнакомый вопрос «{txt[:80]}» - «Отмена»")
        return True

    # ---------- раздел: забирать, пока есть что ----------
    def active(self, box):
        """Кнопка активна (яркий текст), а не серая «уже забрано»: 90-й процентиль яркости текста."""
        import numpy as np
        x0, y0, x1, y1 = [int(v) for v in box]
        a = self.ctx.grab().crop(x0, y0, max(4, x1 - x0), max(4, y1 - y0))
        if a is None:
            return True
        lum = a[..., :3].astype(int).max(axis=2)
        return float(np.percentile(lum, 90)) >= 150

    # RF «Розыгрыш благодарности»: «Имеется N» - число шрифтом игры OCR не читает (проверено по записи),
    # поэтому так: жмём закрытое серое поле; поле открылось - купон был, повторяем; не открылось - купонов нет.
    def rf_grey_cells(self, h):
        import numpy as np
        x, y, w, hh = self.rect(h)
        scr = self.ctx.grab()
        x0, dx, y0, dy = RF_BOARD
        out = []
        for j in range(5):
            for i in range(5):
                cx, cy = x + w * (x0 + dx * i), y + hh * (y0 + dy * j)
                r = int(w * 0.018)
                a = scr.crop(int(cx - r), int(cy - r), 2 * r, 2 * r)
                if a is None:
                    continue
                a = a[..., :3].astype(int)
                sat = float((a.max(axis=2) - a.min(axis=2)).mean())
                bright = float(np.percentile(a.max(axis=2), 99))
                mean = float(a.mean())
                if sat < 35 and bright < 215 and mean > 70:     # серое закрытое поле (не тёмное открытое с галочкой)
                    out.append((cx, cy))
        return out

    def rf_draw(self, g, h, lines, where):
        txt = self.full_text(lines)
        if g != "rf" or not self.on("rf", "board") or "благодарности" not in txt or "имеется" not in txt \
                or getattr(self, "_draw_done", False):
            return False
        cells = self.rf_grey_cells(h)
        if not cells:
            return False
        cx, cy = cells[0]
        if not self.click(cx, cy, f"{where}: открываю поле доски розыгрыша (тратит купон, если есть)", g, h, where,
                          "поле доски", "claim"):
            self._draw_done = True
            return False
        self.log.sleep(1.5)
        self.handle_popup(g, h, self.words(g, h))
        if len(self.rf_grey_cells(h)) >= len(cells):
            self.log(f"{where}: поле не открылось - купонов больше нет")
            self._draw_done = True
            return False
        return True

    def tabs_claim_all(self, g, h, where, limit=12):
        """Vampir «Достижения» (как вы показали): вкладка с красной точкой вверху -> «Забрать всё» -> следующая,
        пока вверху есть точки. Отдельные «Получить награды» не трогаем."""
        x, y, w, hh = self.rect(h)
        got, tried = 0, set()
        for _ in range(limit):
            self.log.check_stop()
            lines = self.words(g, h)
            if self.handle_popup(g, h, lines):
                continue
            b = self.phrase(lines, ("забрать все", "забрать всё"))
            if b and ("all", round(b[0][2] / 25)) not in tried:
                tried.add(("all", round(b[0][2] / 25)))
                if self.click(b[0][1], b[0][2], f"{where}: «Забрать всё»", g, h, where, "забрать все", "claim"):
                    got += 1
                    self.log.sleep(1.2)
                    self.handle_popup(g, h, self.words(g, h))
                continue
            a = self.ctx.grab().crop(x, y, w, hh)
            dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
            top = [(x + d[0], y + d[1]) for d in dots if d[1] < hh * 0.14 and d[0] < w * 0.9
                   and (round((x + d[0]) / 25), round((y + d[1]) / 25)) not in tried]
            if not top:
                break
            dx, dy = top[0]
            tried.add((round(dx / 25), round(dy / 25)))
            tried = {t for t in tried if t[0] != "all"}        # на новой вкладке «Забрать всё» снова доступно
            # точка - справа от названия вкладки: жмём левее, в саму надпись
            if self.click(dx - 0.05 * w, dy + 0.015 * hh, f"{where}: вкладка с красной точкой", g, h, where,
                          "вкладка с точкой", "dot"):
                self.log.sleep(1.0)
        return got

    def k(self, h):
        p = getattr(self.ctx, "pace", None)
        return p.factor(h) if p else 1.0

    def zero_in_dotted(self, g, h, nick, label):
        """Зашли в раздел из-за красной точки, а нажать «Получить/Забрать» не смогли ни разу - возможно, игра
        поменяла раздел (кнопку, вкладки, заголовок) и навык его больше не узнаёт. Сообщаем со снимком."""
        shot = self.log.shot(self.ctx.grab(), f"collector_zero_{g}")
        text = (f"🔎 {TITLE[g]} {nick}: в «{label}» была красная точка, но я ничего не нашёл, что забрать - "
                "возможно, игра что-то поменяла в разделе. Снимок приложен; если так и есть - нужна новая запись навыка.")
        self.log(f"сборщик: {TITLE[g]} {nick} «{label}» - была красная точка, но забрать нечего (игра изменилась?)",
                 level="warn", shot=shot)
        self.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick} «{label}»: точка была, забрать не смог")
        try:
            self.notify(text, shot)
        except TypeError:
            self.notify(text)

    def claim_all_button(self, g, h, where, title, button=("получить все", "получить всё"), limit=8,
                         box=(0.7, 0.85, 1.0, 1.0)):
        """Раздел с одной кнопкой «Получить все» (почта L2M - как вы показали): убедиться, что раздел открыт
        (заголовок сверху), жать «Получить все», пока она активна, на вопросе про энергию Эйнхасад - «ОК»
        (так в записи). Письма по одному не открываем."""
        x, y, w, hh = self.rect(h)
        t0 = time.time()
        while title not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(f"сборщик: {where} - раздел «{title}» не открылся, ничего не нажимаю", level="warn")
                return 0
            self.log.sleep(0.5)
        got, presses, idle, last_n, asked = 0, 0, 0, None, False
        count = lambda ls: next((int(m.group(1)) for m in (re.search(r"письма:?\s*(\d+)", self.full_text(ls)),) if m), None)
        for _ in range(limit * 2):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines, einhasad_ok=True)
            if p == "stop":
                break
            if p:
                asked = True
                continue
            n = count(lines)
            if presses and not asked and n is not None and n == last_n:
                idle += 1                                # нажали, вопроса не было, писем столько же
                if idle >= 2:
                    self.log(f"сборщик: {where} - «Получить все» больше ничего не забирает, осталось писем: {n}",
                             level="warn")
                    self.stats.setdefault("notes", []).append(
                        f"{TITLE[g]} почта: осталось {n} писем, которые не забираются - посмотрите (лишнее можно удалить)")
                    break
            else:
                idle = 0
            last_n, asked = n, False
            b = [q for q in self.phrase(lines, button)
                 if x + w * box[0] <= q[1] <= x + w * box[2] and y + hh * box[1] <= q[2] <= y + hh * box[3]]
            if not b or presses >= limit or not self.active(b[0][4]):
                break                                   # кнопки нет / серая - всё забрано
            presses += 1
            if self.click(b[0][1], b[0][2], f"{where}: «Получить все»" + (f" ({presses})" if presses > 1 else ""),
                          g, h, where, "получить все", "claim"):
                got += 1
        return got

    def auction_claim(self, g, h, where):
        """L2M «Аукцион» (как вы показали 29.11): вкладка «Продано» (красная точка) -> внизу справа «Получить» -
        алмазы за проданное приходят сразу. Только эта кнопка: «Продажа», «Поиск», «История», перевыставление - нет."""
        x, y, w, hh = self.rect(h)
        t0 = time.time()
        while "аукцион" not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(f"сборщик: {where} - раздел не открылся, ничего не нажимаю", level="warn")
                return 0
            self.log.sleep(0.5)
        tab = []
        t1 = time.time()
        while True:                                          # экран грузится («Поиск информации…», затемнён) - ждём вкладку
            tab = [q for q in self.phrase(self.words(g, h, (0.0, 0.08, 0.9, 0.22)), ("продано",), exact=True)]
            if tab or time.time() - t1 > 8 * self.k(h):
                break
            self.log.check_stop()
            self.log.sleep(1.0)
        if not tab:
            self.log(f"сборщик: {where} - вкладки «Продано» нет, ничего не нажимаю", level="warn")
            return 0
        self.click(tab[0][1], tab[0][2], f"{where}: вкладка «Продано»", g, h, where, "продано", "nav")
        self.nap(1.0)
        got = 0
        for _ in range(3):                                   # пачками: после «Получить» может остаться ещё
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            if "ничего не продано" in self.full_text(lines).lower():
                self.log(f"сборщик: {where} - «Ничего не продано», забирать нечего")
                break
            txt = self.full_text(self.words(g, h, (0.0, 0.85, 1.0, 1.0))).lower()
            m = re.search(r"продано\s*(\d+)", txt)
            if m and int(m.group(1)) == 0:
                self.log(f"сборщик: {where} - продано 0, забирать нечего")
                break
            b = [q for q in self.phrase(self.words(g, h, (0.7, 0.85, 1.0, 1.0)), ("получить",))
                 if x + w * 0.7 <= q[1] and y + hh * 0.85 <= q[2]]
            if b and not self.active(b[0][4]):
                break                                       # кнопка серая - всё забрано
            if b:
                bx, by = b[0][1], b[0][2]
            elif "общий доход" in txt and (m is None or int(m.group(1)) > 0):
                bx, by = x + w * 0.8875, y + hh * 0.9019    # подпись не прочиталась (курсор сверху) - место из записи
            else:
                break                                       # кнопки нет - забирать нечего
            inc = re.search(r"доход\D{0,6}(\d[\d ,.]*)", txt)
            if self.click(bx, by, f"{where}: «Получить» (доход {inc.group(1).strip() if inc else '?'})",
                          g, h, where, "получить", "claim"):
                got += 1
            self.log.sleep(1.2)
        return got

    def side_tabs_claim(self, g, h, where, limit=24):
        """L2M «Ежедневная помощь» (как вы показали в записи): справа список вкладок, у вкладки с наградой красная
        точка. Вкладка -> «Получить бонус» -> «ОК» на вопросе про энергию Эйнхасад (бонус дневной: не забрать -
        пропадёт) -> следующая. Видимых точек нет - список листается вверх (до 2 раз), потом выход."""
        x, y, w, hh = self.rect(h)
        # это точно «Ежедневная помощь»? Нет заголовка - ничего не трогаем (не листать и не жать в мире/меню)
        t0 = time.time()
        while "ежедневная помощь" not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(f"сборщик: {where} - «Ежедневная помощь» не открылась, ничего не нажимаю", level="warn")
                return 0
            self.log.sleep(0.8)
        got, tried, presses, swipes, cur, revealed = 0, {}, {}, 0, "первая", False
        CENTER = (0.2, 0.22, 0.86, 0.8)                 # кнопка «Получить бонус» и всплывающие окна - здесь
        for _ in range(limit):
            self.log.check_stop()
            lines = self.words(g, h, CENTER)
            p = self.handle_popup(g, h, lines, einhasad_ok=True)
            if p == "stop":
                break
            if p:
                self.log.sleep(0.8)
                continue
            b = [q for q in self.phrase(lines, ("получить бонус", "бонус получить")) if q[1] < x + w * 0.86]
            n = presses.get(cur, 0)
            if b and n < 3 and self.active(b[0][4]):
                # кнопка ещё активна: из-за лага прошлое нажатие не прошло - жмём её же снова (до 3 раз),
                # а не возвращаемся к красной точке вкладки
                presses[cur] = n + 1
                if self.click(b[0][1], b[0][2], f"{where}: «Получить бонус»" + (f" (ещё раз, {n})" if n else ""),
                              g, h, where, "получить бонус", "claim") and n == 0:
                    got += 1
                continue
            a = self.ctx.grab().crop(x, y, w, hh)
            dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
            # вкладка засчитана, только когда её точка пропала; осталась - вернёмся (до 2 заходов на вкладку)
            side = [(x + d[0], y + d[1]) for d in dots if d[0] > w * 0.95 and hh * 0.12 < d[1] < hh * 0.98
                    and tried.get((round(d[0] / 25), round(d[1] / 25)), 0) < 2]
            if side:
                dx, dy = side[0]
                key = (round((dx - x) / 25), round((dy - y) / 25))
                tried[key] = tried.get(key, 0) + 1
                presses.pop(key, None)
                revealed = swipes > 0
                # точка - справа у края, название вкладки левее: жмём в название
                if self.click(x + w * 0.909, dy + hh * 0.012, f"{where}: вкладка с красной точкой", g, h, where,
                              "вкладка с точкой", "dot"):
                    cur = key
                    self.log.sleep(1.0)
                continue
            if swipes < 2 and (swipes == 0 or revealed):  # вкладки ниже - листаем, как в записи; ещё раз - если открылись новые
                swipes += 1
                tried.clear()                           # после прокрутки точки на других местах
                sx = x + w * 0.89
                self.log(f"сборщик: {where} - листаю список вкладок ({swipes})")
                if getattr(self, "film", None):
                    self.film.mark(sx, y + hh * 0.78, f"протяжка вверх ({swipes})")
                from .pace import local_diff, sig
                col = lambda: sig(self.ctx.grab().crop(int(x + w * 0.85), y, int(w * 0.15), hh))
                before = col()
                self.ctx.inp.swipe(int(sx), int(y + hh * 0.78), int(sx), int(y + hh * 0.29), steps=30, dur=0.5)
                self.log.sleep(1.0 * self.k(h))
                if local_diff(before, col()) < 6:            # список не сдвинулся - он кончился, дальше не листаем
                    break
                continue
            break
        return got

    @staticmethod
    def standalone(c, lines):
        """Это кнопка, а не слово в тексте. Подпись кнопки стоит отдельно: до соседних слов строки - зазор заметно больше
        высоты букв. В предложении («...можно забрать награду...») слова идут вплотную - такое не нажимаем (30.11, почта Vampir)."""
        x0, y0, x1, y1 = c[4]
        hgt = max(1.0, y1 - y0)
        for text, ws in lines:
            if text != c[0]:
                continue
            for q in ws:
                qx0, qx1 = q["x"], q["x"] + q["w"]
                if qx1 <= x0 + 1 or qx0 >= x1 - 1:       # слово вне найденной подписи
                    if abs((q["y"] + q["h"] / 2) - (y0 + y1) / 2) > hgt * 0.8:
                        continue                          # другая строка текста
                    gap = (x0 - qx1) if qx1 <= x0 + 1 else (qx0 - x1)
                    if gap < hgt * 1.3:
                        return False
            return True
        return True

    def crawl(self, g, h, where, limit=30, extra=()):
        x, y, w, hh = self.rect(h)
        seen = {}
        got = 0
        menu_x0 = x + w * 0.93                       # колонка кнопки закрытия/меню справа сверху - не трогаем
        words = tuple(extra) + CLAIM
        for _ in range(limit):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            if self.rf_draw(g, h, lines, where):
                got += 1
                continue
            hits = [c for c in self.phrase(lines, words) if c[2] > y + hh * 0.08]
            hits = [c for c in hits if self.standalone(c, lines)]   # кнопка стоит одна, а не слово внутри предложения
            hits = [c for c in hits if seen.get((round(c[1] / 25), round(c[2] / 25)), 0) < 1]
            # серые («уже забрано») не трогаем и не спрашиваем
            fresh = []
            for c in hits:
                if self.active(c[4]):
                    fresh.append(c)
                else:
                    seen[(round(c[1] / 25), round(c[2] / 25))] = 9
            if fresh:
                c = sorted(fresh, key=lambda c: (-len(c[3]), c[2]))[0]      # сначала «получить все»
                k = (round(c[1] / 25), round(c[2] / 25))
                seen[k] = 1                                 # «пропустить» - в этом разделе больше не спрашиваем
                if self.click(c[1], c[2], f"{where}: «{c[3]}»", g, h, where, c[3], "claim"):
                    got += 1
                    seen[k] = 0 if c[3] in ("получить все", "получить всё", "забрать все", "забрать всё") else 1
                continue
            # красные точки: вкладки/строки/дни, где ещё есть награда
            a = self.ctx.grab().crop(x, y, w, hh)
            dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
            dots = [(x + d[0], y + d[1]) for d in dots
                    if x + d[0] < menu_x0 and y + d[1] > y + hh * 0.08
                    and seen.get((round((x + d[0]) / 25), round((y + d[1]) / 25)), 0) < 1]
            if not dots:
                break
            dx, dy = dots[0]
            seen[(round(dx / 25), round(dy / 25))] = 1
            # точка - в правом верхнем углу кнопки: жмём чуть левее и ниже, в саму кнопку
            self.click(dx - 18 * w / 2560, dy + 14 * w / 2560, f"{where}: красная точка", g, h, where, "", "dot")
        return got

    # ---------- меню ----------
    # признаки открытого РАЗДЕЛА (не меню): на экране почты Vampir есть «Почта» и «Клан» - два слова меню; без этой проверки
    # открывшийся раздел принимался за «меню всё ещё открыто» и значок жали второй раз (30.11, Brinisbar)
    NOT_MENU = {"vampir": ("учетная запись", "учётная запись", "удалить все", "забрать все", "забрать всё")}

    def menu_open(self, g, h):
        lines = self.words(g, h, MENU_REGION.get(g))
        if g in self.NOT_MENU and self.phrase(lines, self.NOT_MENU[g]):
            return None
        return lines if len(self.phrase(lines, MENU_WORDS[g], exact=True)) >= 2 else None

    def menu_settled(self, g, h):
        """Меню выезжает: подписи, прочитанные в движении, не совпадут с красными точками (и нажатие уйдёт мимо).
        Ждём, пока меню встанет на место, и читаем подписи заново."""
        p = getattr(self.ctx, "pace", None)
        if p:
            x, y, w, hh = self.rect(h)
            r = MENU_REGION.get(g, (0, 0, 1, 1))
            p.stable((x + int(w * r[0]), y, int(w * (r[2] - r[0])), hh), h, timeout=1.5)
        self._menu_up = True
        return self.menu_open(g, h)

    def close_menu(self, g, h):
        """Меню открыли сами, а заходить некуда - закрываем тем же значком (≡ стал ×), иначе меню мешает дальше
        (например, молнии экономии энергии)."""
        if not getattr(self, "_menu_up", False):
            return
        self._menu_up = False
        if g == "l2m":
            _, cpos = self.r.games[g].frame(self.win, h)
            self.click(*cpos(1852, 38), f"{TITLE[g]}: закрываю меню (заходить некуда)")

    def open_menu(self, g, h):
        x, y, w, hh = self.rect(h)
        lines = None if self.quick_world(g, h) else self.menu_open(g, h)   # в мире меню точно закрыто
        if lines:
            self._menu_up = True
            return lines
        for att in range(2):
            if att == 1:                              # 29.11 22:36: поверх раздела висело окно «Энергия Эйнхасад... Продолжить?» -
                try:                                  # ≡ под ним не нажимался; сначала закрываем окно по правилам
                    self.handle_popup(g, h, self.words(g, h))
                except Exception as e:
                    if e.__class__.__name__ == "Stopped":
                        raise
            fx, fy = MENU_BTN[g]
            mx, my = x + w * fx, y + hh * fy
            if g == "l2m":                            # красный круг с ≡ справа сверху игровой области (1852, 38)
                _, cpos = self.r.games[g].frame(self.win, h)
                mx, my = cpos(1852, 38)
            if not self.click(mx, my, f"{TITLE[g]}: открываю меню (≡)", g, h, "меню", "≡", "nav"):
                return None
            # «≡» - переключатель: повторять его, не проверив по подписям, что меню нет, нельзя (на бегущем фоне
            # появление меню не всегда видно как «реакция» - повтор закрыл бы открытое меню)
            t0 = time.time()
            while time.time() - t0 < min(3.0, 1.5 * self.k(h)):  # меню выезжает не сразу
                self.log.sleep(0.6)
                lines = self.menu_open(g, h)
                if lines:
                    return self.menu_settled(g, h)
        shot = self.log.shot(self.ctx.grab(), f"collector_menu_{g}")
        self.log(f"сборщик: {TITLE[g]} - меню не открылось (кнопка ≡ не там?) - снимок", level="warn", shot=shot)
        return None

    BTN_CASE_DAYS = 7

    def _btn_case_prepare(self, g, h, x, y, label, kind):
        """Удачные нажатия - новые проверки для Тестировщика: область вокруг подписи кнопки (без сжатия) и
        прочитанный там текст. Раз в 7 дней на кнопку; только если подпись реально видна в тексте экрана."""
        try:
            if not (g and h and label) or kind in ("safe", "dot") or "точка@" in label:
                return None
            from . import ocrcases
            lines = getattr(self, "_last_lines", None) or []
            if label.replace(" ", "") not in ocrcases.nospace(lines).lower():
                return None
            seen = self._btn_seen()
            k = f"{g}|{label}"
            if time.time() - seen.get(k, 0) < self.BTN_CASE_DAYS * 86400:
                return None
            wx, wy, w, hh = self.rect(h)
            bw, bh = int(w * 0.30), int(hh * 0.12)
            ox, oy = max(wx, int(x - bw / 2)), max(wy, int(y - bh / 2))
            img = self.ctx.grab().pil(ox, oy, bw, bh).convert("RGB")
            sub = []
            for t, ws in lines:
                ws2 = [q for q in ws if ox <= q["x"] and q["x"] + q["w"] <= ox + bw and oy <= q["y"] and q["y"] + q["h"] <= oy + bh]
                if ws2:
                    sub.append((" ".join(q["t"] for q in ws2), ws2))
            return (g, label, img, sub, (ox, oy), k)
        except Exception:
            return None

    def _btn_seen(self):
        from . import ocrcases
        try:
            with open(os.path.join(ocrcases.root(os.path.dirname(self.mem_path)), "_btn_seen.state"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _btn_case_save(self, case):
        try:
            from . import ocrcases
            g, label, img, sub, off, k = case
            ocrcases.save_case(os.path.dirname(self.mem_path), g, "btn", img, sub, off, [label], OCR_SCALE[g],
                               why="удачное нажатие")
            seen = self._btn_seen()
            seen[k] = time.time()
            with open(os.path.join(ocrcases.root(os.path.dirname(self.mem_path)), "_btn_seen.state"), "w",
                      encoding="utf-8") as f:
                json.dump(seen, f, ensure_ascii=False)
        except Exception as e:
            self.log(f"сборщик: проверка кнопки для Тестировщика не сохранена ({e!r})", level="warn")

    def menu_case(self, g, h, lines):
        """Подписи меню, которые точно есть в этой игре, но не прочитались (или прочитались «почт а») - сохранить
        снимок меню без сжатия как случай для Тестировщика (раз за прогон на подпись)."""
        try:
            from . import ocrcases
            expect = sorted(set(MENU_WORDS[g]) | set(VISIT[g]) | set(PAID[g]))
            found = {c[3] for c in self.phrase(lines, tuple(expect), exact=True)}
            miss = [e for e in expect if e not in found]
            told = getattr(self, "_case_told", set())
            if not miss or set(miss) <= told:
                return
            self._case_told = told | set(miss)
            x, y, w, hh = self.rect(h)
            r = MENU_REGION.get(g, (0, 0, 1, 1))
            ox, oy = x + int(w * r[0]), y + int(hh * r[1])
            img = self.ctx.grab().pil(ox, oy, int(w * (r[2] - r[0])), int(hh * (r[3] - r[1]))).convert("RGB")
            name = ocrcases.save_case(os.path.dirname(self.mem_path), g, "menu", img, lines, (ox, oy), expect,
                                      OCR_SCALE[g], why="не прочитаны: " + ", ".join(miss))
            self.log(f"сборщик: в меню не прочитаны подписи {miss} - снимок сохранён для Тестировщика ({name})",
                     level="warn")
        except Exception as e:
            self.log(f"сборщик: случай распознавания не сохранён ({e!r})", level="warn")

    def dotted(self, g, h, lines):
        """Разделы меню с красной точкой на значке: [подпись]. Без точки - там забирать нечего, не заходим."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        want = tuple(l for l in VISIT[g] + PAID[g] if self.label_on(g, l))
        self.menu_case(g, h, lines)
        out = []
        for c in self.phrase(lines, want):
            lx, ly = c[1] - x, c[2] - y
            # точка - у правого верхнего угла значка над подписью
            bx0, bx1, by0, by1 = DOT_BOX[g]
            if any(bx0 * w <= dx - lx <= bx1 * w and by0 * hh <= dy - ly <= by1 * hh for dx, dy, _ in dots):
                if c[3] not in out:
                    out.append(c[3])
        return out

    @staticmethod
    def fuzzy_label(lines, label, ratio=0.75):
        """Подпись меню, исковерканная фоном («Почта» -> «пои“ та», 29.11 16:51: из-за этого почту пропустили).
        Склеиваем 1-3 соседних слова строки (только буквы) и сравниваем с нужной подписью по сходству."""
        import difflib
        if len(label) < 4:
            return []
        letters = lambda t: re.sub(r"[^a-zа-яё]", "", t.lower())
        best = None
        for text, ws in lines:
            for k in (1, 2, 3):
                for i in range(len(ws) - k + 1):
                    seg = ws[i:i + k]
                    r = difflib.SequenceMatcher(None, letters("".join(sg["t"] for sg in seg)), label).ratio()
                    if r >= ratio and (best is None or r > best[0]):
                        x0 = min(sg["x"] for sg in seg)
                        x1 = max(sg["x"] + sg["w"] for sg in seg)
                        y0 = min(sg["y"] for sg in seg)
                        y1 = max(sg["y"] + sg["h"] for sg in seg)
                        best = (r, (text, (x0 + x1) / 2, (y0 + y1) / 2, label, (x0, y0, x1, y1)))
        return [best[1]] if best else []

    def go(self, g, h, label, lines=None):
        """Меню -> раздел: жмём ЗНАЧОК над подписью (подпись в Vampir не кнопка). True - зашли."""
        lines = lines or self.open_menu(g, h)
        if lines is None:
            return False
        hit = self.phrase(lines, (label,), exact=True) or self.phrase(lines, (label,)) or self.fuzzy_label(lines, label)
        if not hit:
            self.trace(f"нет_подписи_{label}", lines)
            self.log(f"сборщик: {TITLE[g]} - подпись «{label}» в меню не прочиталась (след сохранён)", level="warn")
            return False
        _x, _y, _w, hh = self.rect(h)
        for att in range(2):
            if not self.click(hit[0][1], hit[0][2] - ICON_DY[g] * hh,
                              f"{TITLE[g]}: раздел «{label}»" + (" (ещё раз: меню всё ещё открыто)" if att else ""),
                              g, h, "меню", label, "nav"):
                return False
            # убедиться, что раздел открылся: меню ушло с экрана (проверка по подписям меню, а не по «картинка
            # изменилась» - персонаж бегает всегда). Не ушло - игра тормозит: значок раздела не переключатель,
            # жмём его ещё раз (меню при этом не закроется)
            t0 = time.time()
            while time.time() - t0 < min(8.0, 4 * self.k(h)):
                if not self.menu_open(g, h):
                    self._menu_up = False
                    return True
                self.log.sleep(0.3)
        self.log(f"сборщик: {TITLE[g]} - раздел «{label}» не открылся за 2 нажатия (игра не отреагировала), иду дальше",
                 level="warn")
        return False

    @staticmethod
    def _similar(a, b):
        import difflib
        return difflib.SequenceMatcher(None, a[:600], b[:600]).ratio() > 0.85

    def quick_world(self, g, h):
        """Мир виден по картинке-якорю - быстро, без распознавания текста (2-3 с под нагрузкой).
        Тёмный кадр L2M так не решаем (сон или тёмный раздел) - тогда False, дальше обычная проверка с текстом."""
        from . import l2m_diamonds as L2
        scr = self.ctx.grab()
        x, y, w, hh = self.rect(h)
        a = scr.crop(x, y, w, hh)
        if a is None or (g == "l2m" and L2.asleep(a)):
            return False
        gd = self.r.games[g]
        names = [n for n in WORLD[g] if n in gd.anchors]
        n, _ = gd.detect(scr, self.win, h, names) if names else (None, 0)
        return bool(n)

    def in_world(self, g, h, lines=None):
        """В мире или спит (тёмный экран сна) - дальше Esc не нужен (он открыл бы «выйти из игры?»).
        Тёмное ≠ сон: тёмные разделы (L2M «Ежедневная помощь») полны текста, а на экране сна - пара надписей."""
        from . import l2m_diamonds as L2
        scr = self.ctx.grab()
        x, y, w, hh = self.rect(h)
        a = scr.crop(x, y, w, hh)
        busy_text = lines is not None and sum(len(ws) for _, ws in lines) > 14
        if g == "l2m" and a is not None and L2.asleep(a) and not busy_text:
            return True
        if g != "l2m" and self.asleep_text(g, h):
            return True
        gd = self.r.games[g]
        names = [n for n in WORLD[g] if n in gd.anchors]
        n, _ = gd.detect(scr, self.win, h, names) if names else (None, 0)
        return bool(n)

    def back(self, g, h, n=3, to_menu=False):
        """Закрыть окна раздела. Esc - по одному и с проверкой: в мире (или в меню, если to_menu) - стоп.
        Так «выйти из игры?» больше не открывается; если всё же открылось - «Отмена» и стоп."""
        for _ in range(n):
            if not to_menu and not getattr(self, "_menu_up", False) and self.quick_world(g, h):
                return                                      # уже в мире - текст не читаем
            lines = self.words(g, h)
            if self.phrase(lines, EXIT_Q):
                c = self.phrase(lines, CANCEL, exact=True)
                if c:
                    self.click(c[0][1], c[0][2], "вопрос о выходе из игры - «Отмена»")
                return
            if self.handle_popup(g, h, lines):
                continue
            if self.close_news(g, h, lines):                # окно новостей магазина перекрывает и стрелку выхода
                continue
            if to_menu and len(self.phrase(lines, MENU_WORDS[g], exact=True)) >= 2:
                return
            if self.in_world(g, h, lines):
                return
            if g == "l2m":
                # L2M: как вы показали - стрелка выхода справа сверху (Esc в мире открывает «выйти из игры?»)
                _, cpos = self.r.games[g].frame(self.win, h)
                self.click(*cpos(*L2M_EXIT), f"{TITLE[g]}: закрываю раздел (стрелка выхода)")
                continue
            self.esc()
            lines2 = self.words(g, h)
            if self.in_world(g, h, lines2) or (to_menu and len(self.phrase(lines2, MENU_WORDS[g], exact=True)) >= 2):
                return
            if self.phrase(lines2, EXIT_Q) or self.handle_popup(g, h, lines2):
                continue
            if True:
                # Esc не закрыл (полноэкранный раздел) - жмём кнопку выхода справа вверху
                x, y, w, hh = self.rect(h)
                if g == "l2m":
                    _, cpos = self.r.games[g].frame(self.win, h)
                    ex, ey = cpos(*L2M_EXIT)
                else:
                    ex, ey = x + w * EXIT_BTN[g][0], y + hh * EXIT_BTN[g][1]
                self.click(ex, ey, f"{TITLE[g]}: Esc не закрыл раздел - кнопка выхода")

    def tab(self, g, h, label):
        hit = self.phrase(self.words(g, h), (label,), exact=True)
        if hit:
            if self.click(hit[0][1], hit[0][2], f"вкладка «{label}»", g, h, "вкладка", label, "nav"):
                self.log.sleep(1.0)
                return True
        return False

    # ---------- платные сценарии (разрешены вами) ----------
    def confirm_paid(self, g, h, what, min_price, button, price_words, need=()):
        """Окно покупки: цена (число в строке с price_words: «цена», «комиссия»...) в игровой валюте >= порога
        и нигде нет реальных денег -> кнопка; цену не нашли / мала / реальные деньги -> «Отмена».
        (Баланс в шапке не считается: берём только строку цены.)"""
        self._paid_why = ""
        lines = self.words(g, h)
        txt = self.full_text(lines)
        nums = [_num(m) for t, _ in lines if any(p in t for p in price_words)
                for m in re.findall(r"\d[\d\s.,]*", t)]
        price = max(nums) if nums else 0
        if not price and price_words:
            # цифры цены бывают не распознаны (L2M: золото на тёмном) - читаем строку цены крупнее
            row = self.phrase(lines, price_words)
            if row:
                x0, y0, x1, y1 = row[0][4]
                wx, wy, ww, wh = self.rect(h)
                zl = self.words(g, h, region=((x1 - wx) / ww, (y0 - wy - 10) / wh, min(1.0, (x1 - wx + ww * 0.25) / ww),
                                              (y1 - wy + 10) / wh), scale=3)
                zn = [_num(m) for t, _ in zl for m in re.findall(r"\d[\d\s.,]*", t)]
                price = max(zn) if zn else 0
        cancel = self.phrase(lines, CANCEL, exact=True)
        bad = any(b in txt for b in ("uah", "грн", "₴", "$", "€"))
        miss = [n for n in need if n not in txt]
        if bad or price < min_price or miss:
            why = ("реальные деньги/алмазы" if bad else f"это не окно покупки (нет {miss})" if miss
                   else f"цена {price} меньше порога {min_price}")
            if cancel:
                self.click(cancel[0][1], cancel[0][2], f"{what}: {why} - «Отмена»")
            else:
                self.esc()
            return False
        # «Купить» в окне, а не «Купить все» на странице за ним (та ниже и тоже начинается с «купить»)
        b = [c for c in self.phrase(lines, (button,), exact=True) if not re.search(button + r"\s+вс[её]", c[0])]
        if not b:
            self._paid_why = "no_button"                       # окно есть, «Купить» не читается (серая): покупать нечего
            self.log(f"{what}: в окне нет кнопки «Купить»")
            self.esc()
            return False
        b = sorted(b, key=lambda c: -c[2])[0]                  # кнопка внизу окна, а не заголовок
        if not self.click(b[1], b[2], (f"{what}: подтверждаю ({price:,})".replace(",", " ") if price else f"{what}: подтверждаю"),
                          g, h, "платное", what.split(":")[-1].strip(), "paid"):
            if cancel:
                self.click(cancel[0][1], cancel[0][2], f"{what}: вы не одобрили - «Отмена»")
            else:
                self.esc()
            return False
        self.stats.setdefault("paid", []).append((f"{what} ({price:,})".replace(",", " ")) if price
                                                 else f"{what} (цена не прочитана)")
        self.log.sleep(1.5)
        self.handle_popup(g, h, self.words(g, h))
        return True

    def rf_event_bar(self, h, nick):
        """RF: значок «Событие» в верхней панели - если у него красная точка: зайти, забрать (точки/кнопки/доска),
        закрыть крестиком окна (Esc в RF такие окна не закрывает)."""
        g = "rf"
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        ex, ey = RF_EVENT_DOT
        if not any(abs(dx / w - ex) < 0.012 and abs(dy / hh - ey) < 0.02 for dx, dy, _ in dots):
            self.log(f"сборщик: RF {nick} - у значка «Событие» красной точки нет")
            return 0
        if not self.click(x + w * RF_EVENT_ICON[0], y + hh * RF_EVENT_ICON[1], "RF: значок «Событие» (верхняя панель)",
                          g, h, "панель", "событие", "nav"):
            return 0
        self.log.sleep(1.5)
        got = 0
        try:
            got = self.crawl(g, h, "RF «событие»")
        except SectionStop:
            pass
        if not self.in_world(g, h):
            self.click(x + w * RF_EVENT_CLOSE[0], y + hh * RF_EVENT_CLOSE[1], "RF: закрываю окно события (крестик)")
            self.nap(1.0)
        return got

    def paid_rf(self, h, nick, only=None, lines=None):
        """Аукцион: вкладка «Оплата» -> «Оплатить» (алмазы за проданные вещи, запись 30.11); «Все заново» - перевыставить
        непроданное (комиссия)."""
        pay, relist = self.on("rf", "auction_pay"), self.on("rf", "auction_relist")
        if not (pay or relist) or only not in (None, "аукцион") or not self.go("rf", h, "аукцион", lines=lines if only else None):
            return
        try:
            if pay:
                self._rf_auction_pay(h, nick)
            if relist:
                self.crawl("rf", h, f"RF {nick} аукцион", extra=("все заново",))
        finally:
            self.back("rf", h, 3)

    def _rf_auction_pay(self, h, nick):
        """Вкладка «Оплата» по подписи (точка красная только рядом - жать по ней вслепую нельзя), кнопка «Оплатить» -
        внизу справа, пока есть неоплаченные предметы («Нет неоплаченных предметов» - готово)."""
        # у «Мирового рынка» и «Обычного аукциона» своя вкладка «Оплата»; жмём только там, где красная точка (запись 30.11)
        total = 0
        sec_dots = self._rf_auc_dots(h, 0.0, 0.075)
        worlds = [d for d in sec_dots if d[0] < 0.31]
        usual = [d for d in sec_dots if d[0] >= 0.31]
        self.log(f"сборщик: RF {nick} - аукцион, точки в шапке: мировой рынок={'да' if worlds else 'нет'}, "
                 f"обычный аукцион={'да' if usual else 'нет'}")
        for sec, has in (("мировой рынок", worlds), ("обычный аукцион", usual)):
            self.log.check_stop()
            if not has:
                continue
            if sec == "обычный аукцион" and not self._rf_auc_open_usual(h, nick):
                self.log(f"сборщик: RF {nick} - раздел «{sec}» в аукционе не открылся", level="warn")
                continue
            if sec == "обычный аукцион":
                self.nap(0.8)
            total += self._rf_auction_pay_tab(h, nick, sec)
        return total

    def _rf_auc_open_usual(self, h, nick):
        """Переход в «Обычный аукцион». Макет шапки постоянный: заголовок левее своей точки, по высоте на уровне
        значка (30.11 13:05: клик «от точки» попадал ниже надписи). Перешли - красная точка «Мирового рынка» гаснет
        (точка активного раздела не рисуется); не перешли - второй клик по слову «обычный» из OCR."""
        x, y, w, hh = self.rect(h)
        import numpy as np
        for att in range(3):
            img = self.ctx.grab().crop(x, y, w, hh)
            if img is not None and rf_auc_active(np.asarray(img)) == "usual":
                return True                     # уже в обычном аукционе - больше не жмём (30.11 13:11: лишние клики)
            if att == 0:
                cx, cy = x + w * 0.34, y + hh * 0.07
            else:
                hit = self.phrase(self.words("rf", h, region=(0.2, 0.0, 0.6, 0.12)), ("обычный",))
                if not hit:
                    cx, cy = x + w * 0.34, y + hh * (0.06 + 0.01 * att)
                else:
                    cx, cy = hit[0][1], hit[0][2]
            if not self.click(cx, cy, "вкладка «обычный аукцион»" + (" (ещё раз)" if att else ""),
                              "rf", h, "вкладка", "обычный аукцион", "nav"):
                continue
            self.log.sleep(1.0)
        img = self.ctx.grab().crop(x, y, w, hh)
        return img is not None and rf_auc_active(np.asarray(img)) == "usual"

    def _rf_auc_dots(self, h, y0, y1):
        """Красные точки аукциона в полосе по высоте окна [y0, y1): [(x в долях ширины, y в долях высоты)].
        Точка неактивного раздела тусклая и наполовину под текстом - обычный поиск кругов её не видит, поэтому
        мягкая маска красного + размер пятна; правее 55% ширины не смотрим (там оранжевый налог «3%»)."""
        import numpy as np
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return []
        return rf_auc_dots(np.asarray(a), y0, y1)

    def _rf_auction_pay_tab(self, h, nick, sec):
        g = "rf"
        x, y, w, hh = self.rect(h)
        # точка должна стоять именно на «Оплате» (ближайшая вкладка слева от точки), иначе платить нечего
        lines = self.words(g, h)
        centers = {}
        for lab in ("покупки", "продажи", "оплата", "история"):
            hit = self.phrase(lines, (lab,), exact=True)
            if hit:
                centers[lab] = (hit[0][1] - x) / w
        tab_dots = [d for d in self._rf_auc_dots(h, 0.075, 0.19)]
        owners = set()
        for dx, _dy in tab_dots:
            left = [(c, lab) for lab, c in centers.items() if c <= dx + 0.01]
            if left:
                owners.add(max(left)[1])
        self.log(f"сборщик: RF {nick} - «{sec}»: точки на вкладках: {', '.join(sorted(owners)) or 'нет'}")
        if "оплата" not in owners:
            return 0
        if not self.tab(g, h, "оплата"):
            self.log(f"сборщик: RF {nick} - вкладка «Оплата» в разделе «{sec}» не найдена", level="warn")
            return 0
        n = 0
        for _ in range(6):
            self.log.check_stop()
            lines = self.words(g, h)
            if "нет неоплаченных" in self.full_text(lines).lower():
                break
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            reg = (x + w * 0.55, y + hh * 0.85, x + w, y + hh)
            hits = [c for c in self.phrase(lines, ("оплатить",), region=reg) if self.standalone(c, lines) and self.active(c[4])]
            if not hits:
                break
            c = hits[0]
            if not self.click(c[1], c[2], f"RF {nick} аукцион ({sec}): «Оплатить»", g, h, "аукцион", "оплатить", "claim"):
                break
            n += 1
            self.log.sleep(1.5)
        return n

    # ---------- Vampir «Портреты» (запись 30.11): «Восстановить» (прокачка) и «Получить» (награда за сборку) ----------
    def _vp_button(self, h, nick, name):
        """Нижняя правая кнопка окна портрета: «Получить» (награда за сборку) - сначала; «Восстановить» - прокачка за
        имеющиеся предметы, пока кнопка активна (не больше 10 раз на портрет). Сколько нажатий."""
        g = "vampir"
        x, y, w, hh = self.rect(h)
        n = 0
        miss = 0
        for _ in range(16):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            reg = (x + w * 0.74, y + hh * 0.90, x + w * 0.96, y + hh * 0.995)
            hits = [c for c in self.phrase(lines, ("получить", "восстановить"), region=reg)
                    if self.standalone(c, lines) and self.active(c[4])]
            if not hits:
                # после нажатия кнопка гаснет на время анимации прокачки - ждём, а не уходим к следующему портрету
                miss += 1
                if n == 0 or miss > 3:
                    break
                self.log.sleep(1.5)
                continue
            miss = 0
            if n >= 10:
                break
            hits.sort(key=lambda c: c[3] != "получить")
            c = hits[0]
            kind = "claim" if c[3] == "получить" else "confirm"
            if not self.click(c[1], c[2], f"Vampir {nick} портрет «{name}»: «{c[3]}»", g, h, "портреты", c[3], kind):
                break
            n += 1
            self.log.sleep(1.8)
        return n

    def _vp_dots(self, h, g="vampir"):
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        ds = reddots.find_dots(a, scale=w / 2560.0, game=g) if a is not None else []
        return [d for d in ds if d[0] < w * 0.25 and hh * 0.12 < d[1] < hh * 0.96]

    def _vp_ranks(self, h, nick, name):
        """Ранг портрета прокачан до максимума - красная точка загорается на вкладке следующего ранга того же
        портрета. Жмём только вкладки с точкой, пока они появляются (не больше 5)."""
        g = "vampir"
        x, y, w, hh = self.rect(h)
        s = w / 2560.0
        got = 0
        for _ in range(5):
            self.log.check_stop()
            tabs = [d for d in self._vp_dots(h) if d[0] >= w * 0.1]
            if not tabs:
                break
            d = tabs[0]
            if not self.click(x + d[0] - 155 * s, y + d[1] + 40 * s, f"Vampir {nick} портрет «{name}»: вкладка ранга с красной точкой",
                              g, h, "портреты", "вкладка редкости", "nav"):
                break
            self.log.sleep(1.2)
            n = self._vp_button(h, nick, f"{name}, след. ранг")
            got += n
            if not n:
                break
        return got

    def vampir_portraits(self, h, nick):
        """Окно «Портреты»: текущий портрет, затем аватары с красной точкой; у каждого - все вкладки ранга подряд."""
        g = "vampir"
        x, y, w, hh = self.rect(h)
        s = w / 2560.0

        def dots():
            return [d for d in self._vp_dots(h) if d[0] < w * 0.1]

        got = self._vp_button(h, nick, "текущий") + self._vp_ranks(h, nick, "текущий")
        seen = set()
        for _ in range(8):
            self.log.check_stop()
            cand = [d for d in dots() if (round(d[0] / 25), round(d[1] / 25)) not in seen]
            if not cand:
                break
            d = cand[0]
            seen.add((round(d[0] / 25), round(d[1] / 25)))
            if not self.click(x + d[0] - 49 * s, y + d[1] + 47 * s, f"Vampir {nick} портреты: портрет с красной точкой",
                              g, h, "портреты", "портрет", "nav"):
                continue
            self.log.sleep(1.2)
            got += self._vp_button(h, nick, "портрет") + self._vp_ranks(h, nick, "портрет")
        return got

    # ---------- сумка Vampir: массовое открытие сундуков/билетов и массовый разбор (запись 30.11) ----------
    def _vp(self, h, pt):
        x, y, w, hh = self.rect(h)
        return x + w * pt[0], y + hh * pt[1]

    def _vamp_load(self, h):
        """(процент, занято, ёмкость) под сеткой сумки или None."""
        try:
            lines = self.words("vampir", h, region=VB["load"], fast=True)
            txt = self.full_text(lines)
            pm = re.search(r"(\d{1,3}(?:[.,]\d{1,2})?)\s*%", txt)
            nm = re.search(r"(\d{1,3})\s*/\s*(\d{2,3})", txt)
            if pm and nm:
                return float(pm.group(1).replace(",", ".")), int(nm.group(1)), int(nm.group(2))
        except Exception as e:
            if e.__class__.__name__ == "Stopped":
                raise
        return None

    def _vamp_sel(self, h):
        """(выбрано, всего) в окне массового действия («4/4», «32/61») или None."""
        try:
            lines = self.words("vampir", h, region=VB["sel"], fast=True)
            m = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})", self.full_text(lines))
            if m:
                return int(m.group(1)), int(m.group(2))
        except Exception as e:
            if e.__class__.__name__ == "Stopped":
                raise
        return None

    def _vamp_close_results(self, h):
        """Экран итогов («Коснитесь, чтобы закрыть») - тапаем, пока не уйдёт (до 6 раз). Сколько тапов сделали."""
        g = "vampir"
        n = 0
        for _ in range(6):
            self.log.sleep(1.2)
            lines = self.words(g, h)
            if not self.phrase(lines, TAP_CLOSE):
                break
            self.click(*self._vp(h, VB["tap"]), "закрываю экран итогов (тап)")
            n += 1
        return n

    def _vamp_dialog_open(self, h, title):
        return bool(self.phrase(self.words("vampir", h), (title,)))

    def _vamp_close_dialog(self, h, title):
        if self._vamp_dialog_open(h, title):
            self.click(*self._vp(h, VB["dlg_close"]), "закрываю окно массового действия")
            self.nap(0.8)

    def vampir_bag(self, h, nick):
        """Сумка Vampir: массовое открытие сундуков и билетов призыва (бесплатно) и массовый разбор (всегда, без порога заполнения;
        ваш набор галочек рангов в окне НЕ меняем). Сколько действий сделано."""
        g = "vampir"
        chests = self.on(g, "chests") and "chests" in self.allow
        dis = self.on(g, "dismantle") and "dismantle" in self.allow
        if not (chests or dis):
            return 0
        if not self.click(*self._vp(h, VB["icon"]), f"Vampir {nick}: сумка (значок вверху)", g, h, "сумка", "значок сумки", "nav"):
            return 0
        self.log.sleep(1.2)
        load = self._vamp_load(h)
        if load is None:                                      # сумка не открылась (или текст не прочитан): один повтор
            self.log.sleep(1.5)
            load = self._vamp_load(h)
        if load is None:
            # 30.11 13:21: заполнение не читается - не повод пропускать (как в RF): окна массовых действий сами проверяют
            # свои подписи, число нужно только для лога
            self.log(f"сборщик: Vampir {nick} - заполнение сумки не прочитано, продолжаю без числа", level="warn")
            load = (0.0, 0, 0)
        else:
            self.log(f"сборщик: Vampir {nick} - сумка заполнена на {load[0]:g}% ({load[1]}/{load[2]})")
        got = 0
        try:
            if chests:
                got += self._vamp_mass_use(h, nick)
                load = self._vamp_load(h) or load
            if dis:
                got += self._vamp_mass_dismantle(h, nick, load)       # разбор всегда, без порога (решение 30.11 13:03)
        finally:
            try:
                self.click(*self._vp(h, VB["close"]), "закрываю сумку")
                self.nap(1.0)
                self.back(g, h, 2)
            except Exception as e:
                if e.__class__.__name__ == "Stopped":
                    raise
        return got

    def _vamp_mass_use(self, h, nick):
        """Окно «Массовое использование»: вкладки «Сундук» и «Билет призыва»; кнопка «Использовать» - бесплатное действие."""
        g = "vampir"
        TITLE_D = "массовое использование"
        got = 0
        for tab in ("сундук", "билет призыва"):
            if not self.click(*self._vp(h, VB["chest_btn"]), f"Vampir {nick}: сумка - «Массовое использование»", g, h, "сумка", "массовое использование", "nav"):
                break
            self.log.sleep(1.2)
            if not self._vamp_dialog_open(h, TITLE_D):
                self.log(f"сборщик: Vampir {nick} - окно массового использования не открылось", level="warn")
                break
            if tab == "билет призыва":
                self.click(*self._vp(h, VB["tab_ticket"]), "вкладка «Билет призыва»")
                self.nap(0.8)
            sel = self._vamp_sel(h)
            txt = self.full_text(self.words(g, h)).lower()
            if "нет предметов" in txt or (sel is not None and sel[1] == 0):
                self.log(f"сборщик: Vampir {nick} - вкладка «{tab}»: предметов нет")
                self._vamp_close_dialog(h, TITLE_D)
                continue
            if self.click(*self._vp(h, VB["use"]), f"Vampir {nick}: «Использовать» ({tab})", g, h, "сумка", "использовать", "claim"):
                got += 1
                self._vamp_close_results(h)
            self._vamp_close_dialog(h, TITLE_D)
        return got

    def _vamp_mass_dismantle(self, h, nick, load):
        """Окно «Массовый разбор»: ваши галочки рангов не трогаем, жмём «Разбор» (шаг платный по правилам - только выученный)."""
        g = "vampir"
        TITLE_D = "массовый разбор"
        if not self.click(*self._vp(h, VB["dis_btn"]), f"Vampir {nick}: сумка - «Массовый разбор»", g, h, "сумка", "массовый разбор", "nav"):
            return 0
        self.log.sleep(1.2)
        if not self._vamp_dialog_open(h, TITLE_D):
            self.log(f"сборщик: Vampir {nick} - окно массового разбора не открылось", level="warn")
            return 0
        sel = self._vamp_sel(h)
        if sel is not None and sel[0] == 0:
            self.log(f"сборщик: Vampir {nick} - разбирать нечего (выбрано 0)")
            self._vamp_close_dialog(h, TITLE_D)
            return 0
        got = 0
        if self.click(*self._vp(h, VB["dis_go"]), f"Vampir {nick}: «Разбор» (сумка {load[0]:g}%)", g, h, "сумка", "разбор", "paid"):
            got = 1
            self._vamp_close_results(h)
        self._vamp_close_dialog(h, TITLE_D)
        return got

    # ---------- инвентарь RF: ручной разбор (запись 30.11) ----------
    RF_DIG = str.maketrans({"В": "8", "Б": "6", "О": "0", "З": "3", "о": "0", "в": "8", "б": "6", "з": "3", "Ь": "", "ь": "",
                            "l": "1", "I": "1", "|": "1", "O": "0", "S": "5", "B": "8"})

    def _rf_header(self, h, scale=3, fast=True):
        """(открыт ли инвентарь, (занято, ёмкость) или None) по шапке «ИНВЕНТАРЬ 184/160+». Шрифт RF распознаётся с
        ошибками («В4/1Б0+» вместо «184/160+», 30.11 запись) - похожие буквы переводим в цифры."""
        try:
            lines = self.words("rf", h, region=RB["count"], fast=fast, scale=scale)
            txt = self.full_text(lines)
            opened = "инвентар" in txt.lower()
            t = txt.translate(self.RF_DIG)
            m = re.search(r"(\d{2,3})\s*/\s*(\d{2,3})", t)
            if m and int(m.group(2)) >= 40 and int(m.group(1)) <= 999:
                return True, (int(m.group(1)), int(m.group(2)))
            return opened, None
        except Exception as e:
            if e.__class__.__name__ == "Stopped":
                raise
        return False, None

    def _rf_count(self, h):
        """(занято, ёмкость) из «ИНВЕНТАРЬ 184/160+» или None."""
        return self._rf_header(h)[1]

    def rf_dismantle(self, h, nick):
        """Инвентарь RF: «Переработка» в окне «Ручной разбор» - ваши фильтры ранга/типа не меняем. Только когда инвентарь
        заполнен - всегда, без порога (решение 30.11). Сколько действий сделано."""
        g = "rf"
        if not (self.on(g, "dismantle") and "dismantle" in self.allow):
            return 0
        if not self.click(*self._vp(h, RB["icon"]), f"RF {nick}: инвентарь (значок вверху)", g, h, "инвентарь", "значок инвентаря", "nav"):
            return 0
        cnt, opened = None, False
        t0 = time.time()
        only = getattr(self, "only", None)
        test = bool(only) and len(only) > 1 and only[1] == "dismantle"
        # 30.11 13:05: инвентарь открылся (в плёнке «149/160+»), а шапку OCR не прочитал на выезде - разбор пропустили.
        # Теперь не ждём чтения: пауза на выезд, число читаем «если получится» (для лога), дальше сразу к переработке;
        # открылось ли окно «Ручной разбор» - проверяется ниже по его подписи.
        self.log.sleep(min(2.5, 1.2 * self.k(h)))
        for sc, fast in ((3, True), (2, False)):
            opened, cnt = self._rf_header(h, scale=sc, fast=fast)
            if cnt:
                break
        cnt = cnt or (0, 0)
        pct = 100.0 * cnt[0] / cnt[1] if cnt[1] else 100.0
        self.log(f"сборщик: RF {nick} - инвентарь " + (f"{cnt[0]}/{cnt[1]} ({pct:.0f}%)" if cnt[1] else "заполнение не прочитано (проверка навыка)"))
        got = 0
        try:
            if self.click(*self._vp(h, RB["recycle"]), f"RF {nick}: инвентарь - значок переработки", g, h, "инвентарь", "значок переработки", "nav"):
                self.log.sleep(1.2)
                if not self.phrase(self.words(g, h), ("ручной разбор",)):
                    # инвентарь мог ещё выезжать - ещё раз нажимаем переработку после паузы
                    self.log.sleep(2.0)
                    self.click(*self._vp(h, RB["recycle"]), f"RF {nick}: инвентарь - значок переработки (ещё раз)", g, h, "инвентарь", "значок переработки", "nav")
                    self.log.sleep(1.2)
                if not self.phrase(self.words(g, h), ("ручной разбор",)):
                    self.log(f"сборщик: RF {nick} - окно разбора не открылось", level="warn")
                elif self.click(*self._vp(h, RB["go"]), f"RF {nick}: «Переработка» (инвентарь {cnt[0]}/{cnt[1]})" if cnt[1] else f"RF {nick}: «Переработка»", g, h, "инвентарь", "переработка", "paid"):
                    got = 1
                    self.log.sleep(1.2)
                    if self.phrase(self.words(g, h), ("переработка предмета",)):     # «Предмет R класса или выше выбран...»
                        self.click(*self._vp(h, RB["confirm"]), f"RF {nick}: подтверждаю переработку", g, h, "инвентарь", "подтвердить переработку", "paid")
                    for _ in range(6):
                        self.log.sleep(1.2)
                        if not self.phrase(self.words(g, h), TAP_CLOSE):
                            break
                        self.click(*self._vp(h, RB["tap"]), "закрываю итог разбора (тап)")
                    if self.phrase(self.words(g, h), ("ручной разбор",)):
                        self.click(*self._vp(h, RB["dlg_close"]), "закрываю окно разбора")
                        self.nap(0.8)
        finally:
            try:
                self.click(*self._vp(h, RB["close"]), "закрываю инвентарь")
                self.nap(1.0)
                self.back(g, h, 2)
            except Exception as e:
                if e.__class__.__name__ == "Stopped":
                    raise
        return got

    def paid_vampir(self, h, nick, only=None, lines=None):
        g = "vampir"
        if self.on(g, "market") and only in (None, "рынок") and self.go(g, h, "рынок", lines=lines if only else None):
            if self.tab(g, h, "продать"):
                c = self.phrase(self.words(g, h), ("забрать всю выручку",))
                if c:
                    if self.click(c[0][1], c[0][2], f"Vampir {nick} рынок: «Забрать всю выручку»", g, h, "рынок", "забрать всю выручку", "claim"):
                        self.handle_popup(g, h, self.words(g, h))
            self.back(g, h, 2)
        if self.on(g, "clan") and only in (None, "клан") and self.go(g, h, "клан", lines=lines if only else None):
            c = self.phrase(self.words(g, h), ("пожертвовать",), exact=True)
            if c:
                if not self.click(c[0][1], c[0][2], f"Vampir {nick} клан: открыть «Пожертвовать»", g, h, "клан", "пожертвовать", "nav"):
                    c = None
            if c:
                lines = self.words(g, h)
                btns = sorted(self.phrase(lines, ("пожертвовать",)), key=lambda c: c[1])
                txt = self.full_text(lines)
                if btns and "пожертвование золота" in txt and "осталось пожертвований: 0" not in txt:
                    if self.click(btns[0][1], btns[0][2], f"Vampir {nick} клан: пожертвовать 10 000 золота", g, h,
                                  "клан", "пожертвование золота", "paid"):
                        self.stats.setdefault("paid", []).append(f"Vampir {nick}: пожертвование клану золотом")
                        self.handle_popup(g, h, self.words(g, h))
            self.back(g, h, 3)
        if self.on(g, "shop") and only in (None, "магазин") and self.go(g, h, "магазин", lines=lines if only else None):
            c = self.phrase(self.words(g, h), ("оптовая покупка",))
            if c:
                c = sorted(c, key=lambda c: -c[2])[0]
                if not self.click(c[1], c[2], f"Vampir {nick} магазин: открыть «Оптовая покупка»", g, h, "магазин", "оптовая покупка", "nav"):
                    c = None
            if c:
                lines = self.words(g, h)
                if "нет товаров" in self.full_text(lines):
                    self.log(f"сборщик: Vampir {nick} - оптовая покупка: «нет товаров» - на сегодня всё уже куплено")
                    self.stats.setdefault("paid", []).append(f"Vampir {nick}: оптовая покупка - уже всё куплено")
                    cc = self.phrase(lines, CANCEL, exact=True)
                    if cc:
                        self.click(cc[0][1], cc[0][2], "закрываю «Оптовая покупка»")
                    self.back(g, h, 2)
                    return
                if not self.phrase(lines, ("оптовая покупка",)) or "выбрать все" not in self.full_text(lines):
                    shot = self.log.shot(self.ctx.grab(), "collector_bulk")
                    self.log(f"сборщик: Vampir {nick} - окно «Оптовая покупка» не открылось - снимок", level="warn", shot=shot)
                ack = self.phrase(lines, ("я подтверждаю",))
                if ack:
                    self.click(ack[0][1] - 20, ack[0][2], "Vampir магазин: галочка «я подтверждаю»", g, h, "магазин", "я подтверждаю", "nav")
                self.confirm_paid(g, h, f"Vampir {nick}: оптовая покупка за золото", 100_000, "оптовая покупка", ("выбрать все", "итого", "всего"))
            self.back(g, h, 2)

    def _at(self, h, pt):
        x, y, w, hh = self.rect(h)
        return x + w * pt[0] / 1920, y + hh * pt[1] / 1080

    def dclick(self, x, y, why, g, h, where, label, kind):
        """Двойной щелчок (использовать предмет) - с одобрением, как обычное нажатие."""
        if kind != "safe" and not self.gate(g, h, x, y, why, self.key(g, h, where, label, x, y), kind):
            return False
        self.log(f"сборщик: {why}")
        film = getattr(self, "film", None)
        if film:
            film.mark(x, y, why)
        self.ctx.inp.dclick(int(x), int(y))
        self.log.sleep(1.0)
        return True

    CARDS = ("Карта", "карт")
    SOULS = ("Душ", "душ")

    def _cards_safe(self, h, nick, items=(CARDS,)):
        try:
            return self.l2m_cards(h, nick, items)
        except SectionStop:
            self.log(f"сборщик: L2M {nick} открытие карт - закончили по вашему ответу")
            self.back("l2m", h, 3)
            return 0

    def l2m_cards(self, h, nick, items=(CARDS,)):
        """Открытие карт и душ L2M (записи 29.11) за ОДИН заход в сумку: значок сумки -> поиск «Карта» (остаются
        только карты, где бы они ни лежали) -> первая клетка двойным щелчком -> экраны призыва до «Выход» -> пока
        не кончатся -> в том же поле «Душ» -> души (пропуская «соски») -> сумка закрывается один раз."""
        g = "l2m"
        where0 = f"открытие {items[0][1]}"
        if not self.click(*self._at(h, L2M_BAG["icon"]), f"L2M {nick}: сумка (значок вверху)", g, h, where0, "сумка", "nav"):
            return 0
        self.log.sleep(1.0)
        cnt = self._bag_count(h)
        if cnt:
            self._bag_free = cnt[1] - cnt[0]
        total = 0
        empties = 0
        for word, what in items:
            self.log.check_stop()
            if getattr(self, "_bag_full", False):
                break
            self._word_empty = False
            n = self._open_word(h, nick, word, what)
            if n is None:                                   # поиск не ввёлся - дальше не идём
                break
            empties += 1 if self._word_empty else 0
            total += n
        if empties == len(items) and not getattr(self, "_bag_full", False):
            self.packs_mark(nick, tuple(w for w, _ in items))   # карт/душ в сумке больше нет - запоминаем
        cnt = self._bag_count(h) or cnt
        if cnt:
            self._bag_free = cnt[1] - cnt[0]
            self.log(f"сборщик: L2M {nick} - в сумке занято {cnt[0]} из {cnt[1]} (свободно {self._bag_free})")
            self._bag_state_put(nick, used=cnt[0], cap=cnt[1])
        self.click(*self._at(h, L2M_BAG["close"]), "закрываю сумку")
        self.nap(1.0)
        return total

    def _bag_settle(self, h, timeout=None):
        """Ждать, пока список предметов сумки перестанет меняться (два кадра подряд почти одинаковы). Обычно 0.3-0.5 с."""
        timeout = timeout or TUNING["settle_timeout"]
        try:
            x, y, w, hh = self.rect(h)
            rect = (x, y + int(hh * 0.2), int(w * 0.75), int(hh * 0.7))
            pace = getattr(self.ctx, "pace", None)
            if not pace:
                self.log.sleep(1.0)
                return
            t0, prev = time.time(), pace.frame(rect)
            with self.log.phase("ожидание списка сумки"):
                while time.time() - t0 < timeout:
                    self.log.sleep(0.3)
                    cur = pace.frame(rect)
                    from .pace import diff
                    if diff(prev, cur) < 2.0:
                        return
                    prev = cur
        except Exception:
            self.log.sleep(1.0)

    def _open_word(self, h, nick, word, what):
        """В открытой сумке: поиск word и открыть все найденные (по первой клетке; у душ - первой без «сосок»).
        None - слово в поиск не ввелось."""
        g = "l2m"
        x, y, w, hh = self.rect(h)
        where = f"открытие {what}"
        lw = word.lower()
        field = (0.78, 0.13, 0.86, 0.21)                     # строка поиска сумки (доли окна)
        txt = self.full_text(self.words(g, h, region=field))
        if lw not in txt.replace(" ", ""):
            if not self.click(*self._at(h, L2M_BAG["search"]), f"L2M {nick}: строка поиска в сумке", g, h, where,
                              "строка поиска", "nav"):
                return None
            if True:        # стираем ВСЕГДА: прочитанный текст поля может быть пустым, а слово прошлого поиска («Карта») там
                # там другой текст (например, «Карта»). 29.11 16:47: щелчок ставит курсор ВНУТРИ слова, одни Backspace
                # стирали только левую часть («Душта») - сначала в конец, потом стираем назад и вперёд
                self.ctx.inp.key_vk(0x23, 1)                 # End
                self.ctx.inp.key_vk(0x08, 20)                # Backspace
                self.ctx.inp.key_vk(0x2E, 10)                # Delete - на случай остатка справа
            self.ctx.inp.type_text(word)
            ok_ = False
            for _ in range(3):                              # поле обновляется не сразу; курсор мешает чтению кусочка
                self.log.sleep(0.8)
                if lw in self.full_text(self.words(g, h, region=field)).replace(" ", ""):
                    ok_ = True
                    break
                bag_lines = [t for t, ws in self.words(g, h) if ws and ws[0]["x"] > x + w * 0.74 and ws[0]["y"] < y + hh * 0.3]
                if any(lw in t.replace(" ", "") for t in bag_lines):
                    ok_ = True
                    break
            if not ok_:
                self.log(f"сборщик: L2M {nick} - «{word}» в поиск сумки не ввелось - {what} не открываю", level="warn")
                self.trace(f"поиск_{lw}", self.words(g, h), lossless=True)
                return None
        opened = 0
        for n in range(30):
            self.log.check_stop()
            if getattr(self, "_bag_full", False):
                break
            self._bag_settle(h)                              # список после поиска/открытия пачки ещё мог не обновиться
            before = self.ctx.grab().crop(x, y, w, hh)
            slot = 0
            if what == "душ" and before is not None:
                # в поиске «Душ» первой всегда лежат «соски» (заряды души, 153K) - их не трогаем: первая клетка без них
                slot = self._first_not_soulshot(before)
            fx, fy = self._at(h, self._slot_pt(slot))
            if before is not None and self._slot_empty(before, w, hh, self._slot_pt(slot)):
                # список после поиска / после открытия пачки обновляется не сразу: «пусто» признаём, только если
                # и через 1.5 с, и ещё через 2 с клетка по-прежнему пустая (ложное «больше нет» оставляло души/карты)
                still = True
                for wait_ in (TUNING["empty_recheck"],):
                    self.log.sleep(wait_)
                    before = self.ctx.grab().crop(x, y, w, hh)
                    if before is None:
                        break
                    slot = self._first_not_soulshot(before) if what == "душ" else 0
                    if not self._slot_empty(before, w, hh, self._slot_pt(slot)):
                        still = False
                        break
                if still:
                    self.log(f"сборщик: L2M {nick} - {what} в сумке больше нет" + (f" (открыто {opened})" if opened else ""))
                    self._word_empty = True
                    break
                fx, fy = self._at(h, self._slot_pt(slot))
                self.log(f"сборщик: L2M {nick} - {what}: список дообновился - клетка не пустая, открываю")
            one_ = "карта" if what == "карт" else "душа"   # подпись и ключ обучения (у карт - как раньше, выучено)
            if not self.dclick(fx, fy, f"L2M {nick}: {one_} в клетке {slot + 1} - открыть",
                               g, h, where, "открыть карту" if what == "карт" else "открыть душу", "claim"):
                break
            self.log.sleep(0.4)
            self.words(g, h, region=(0.15, 0.10, 0.85, 0.25), fast=True)     # красная строка «Нельзя использовать... сумка переполнена»
            if getattr(self, "_bag_full", False):
                self.log(f"сборщик: L2M {nick} - {what}: сумка переполнена, открыть нечем - не тапаю экран призыва")
                break
            after = self.ctx.grab().crop(x, y, w, hh)
            if before is not None and after is not None and not self._big_change(before, after):
                self._bag_settle(h)                          # экран мог ещё не смениться - смотрим второй раз
                after = self.ctx.grab().crop(x, y, w, hh)
            if before is not None and after is not None and not self._big_change(before, after):
                self.log(f"сборщик: L2M {nick} - {what} в сумке больше нет")
                self._word_empty = True
                break
            if not self._cards_result(g, h, nick):
                break
            opened += 1
        if opened:
            self.log(f"сборщик: L2M {nick} - открыто ({what}): {opened}")
        return opened

    def _cards_result(self, g, h, nick):
        """Экраны призыва после открытия пачки: кнопки внизу по центру - до «Выход» (назад в сумку)."""
        x, y, w, hh = self.rect(h)
        bottom = (x, y + hh * 0.84, x + w, y + hh)
        empty = 0
        empty_t0 = None                                      # с какого момента кнопок нет (терпение - по времени)
        for _ in range(25):
            self.log.check_stop()
            lines = self.words(g, h, region=(0.0, 0.84, 1.0, 1.0))
            t = self.full_text(lines)
            if any(k in t for k in ("алмаз", "купить", "приобрести", "грн", "uah")):
                c = self.phrase(lines, CANCEL, exact=True)
                self.log(f"сборщик: L2M {nick} - при открытии карт что-то про оплату - «Отмена», стоп", level="warn")
                if c:
                    self.click(c[0][1], c[0][2], "открытие карт: оплата - «Отмена»")
                return False
            rep = self.phrase(lines, ("повтор", "повто"), region=bottom)
            if rep:
                cx = self._orange_span(h, rep[0][2], rep[0][1]) or rep[0][1]
                self.click(cx, rep[0][2], f"L2M {nick}: «Повтор» (ещё такие же)", g, h, "открытие карт", "повтор", "claim")
                empty = 0
                continue
            for ph, lab in ((("показать все", "показа"), "показать все"),
                            (("перейти к результату", "перейти", "результату"), "перейти к результату")):
                c = self.phrase(lines, ph, region=bottom)
                if c:
                    cx = self._orange_span(h, c[0][2], c[0][1]) or c[0][1]   # центр кнопки, а не прочитанного куска
                    self.click(cx, c[0][2], f"L2M {nick}: «{lab}»", g, h, "открытие карт", lab, "nav")
                    break
            else:
                c = self.phrase(lines, ("выход",), exact=True, region=bottom)
                if c:
                    self.click(c[0][1], c[0][2], f"L2M {nick}: «Выход» - пачка открыта", g, h, "открытие карт", "выход", "nav")
                    self.nap(1.0)
                    return True
                # надпись не прочиталась, но внизу по центру оранжевая кнопка (на экранах призыва это только
                # «Показать все» / «Перейти к результату» / «Повтор»)
                ox = self._orange_span(h, y + hh * 0.905, x + w * 0.5)
                if ox and abs(ox - (x + w * 0.5)) < w * 0.12:
                    self.click(ox, y + hh * 0.905, f"L2M {nick}: оранжевая кнопка внизу (надпись не прочиталась)", g, h,
                               "открытие карт", "оранжевая кнопка призыва", "nav")
                    empty = 0
                    continue
                empty += 1                                   # анимация - кнопок ещё нет
                empty_t0 = empty_t0 or time.time()
                if empty in (2, 4):                          # как вы в записи: тап внизу по центру - промотать анимацию
                    self.click(x + w * 0.48, y + hh * 0.905, f"L2M {nick}: тап - промотать анимацию призыва", g, h,
                               "открытие карт", "тап анимация", "nav")
                    continue
                if empty >= 6 and time.time() - empty_t0 >= 15:      # анимация призыва - до ~15 с: терпение временем
                    self.log(f"сборщик: L2M {nick} - экран призыва без кнопок, выхожу", level="warn")
                    return False
                self.log.sleep(1.0)
                continue
            empty = 0
            empty_t0 = None
        return False

    @staticmethod
    def _slot_pt(k):
        p, c = L2M_BAG["pitch"], L2M_BAG["cols"]
        return L2M_BAG["first"][0] + p * (k % c), L2M_BAG["first"][1] + p * (k // c)

    @staticmethod
    def _slot_empty(a, w, hh, pt=None):
        """Клетка сумки пустая: ровный тёмный фон (разброс яркости ~2), у предмета - 50+ (запись 29.11)."""
        import numpy as np
        a = np.asarray(a)
        H, W = a.shape[:2]
        pt = pt or L2M_BAG["first"]
        cx, cy, r = int(pt[0] * W / 1920), int(pt[1] * H / 1080), max(6, int(22 * W / 1920))
        return float(a[cy - r:cy + r, cx - r:cx + r].astype(np.int16).std()) < 15

    _SOULSHOT = None

    def _is_soulshot(self, a, k):
        """В клетке k - «соски» (заряды души): совпадение с образцом anchors/l2m/soulshot.png (капсула 0.9,
        кристаллы душ 0.2-0.3 - порог 0.5, три масштаба)."""
        import numpy as np
        from PIL import Image
        if Collector._SOULSHOT is None:                    # образцы: фиолетовые и золотые «соски» (29.11)
            import glob
            ps = sorted(glob.glob(os.path.join(os.path.dirname(self.mem_path), "anchors", "l2m", "soulshot*.png")))
            Collector._SOULSHOT = [np.asarray(Image.open(p).convert("L")).astype(float) for p in ps] or False
        if Collector._SOULSHOT is False:
            return k == 0                                  # нет образца - как вы сказали: соски всегда первые
        a = np.asarray(a)
        H, W = a.shape[:2]
        sc = W / 1920
        cx, cy = self._slot_pt(k)
        cx, cy, r = int(cx * sc), int(cy * H / 1080), int(46 * sc)
        cell = np.asarray(Image.fromarray(a[max(0, cy - r):cy + r, max(0, cx - r):cx + r].astype(np.uint8)).convert("L")).astype(float)
        best = -1.0
        for t0, zs in ((t0, zs) for t0 in Collector._SOULSHOT for zs in (0.9, 1.0, 1.1)):   # масштаб плавает
            th, tw = int(t0.shape[0] * sc * zs), int(t0.shape[1] * sc * zs)
            t = np.asarray(Image.fromarray(t0.astype(np.uint8)).resize((tw, th))).astype(float)
            m = max(1, int(8 * sc * zs))
            t = t[m:-m, m:-m]
            t = t - t.mean()
            tn = np.sqrt((t * t).sum()) + 1e-9
            th, tw = t.shape
            for dy in range(0, max(1, cell.shape[0] - th + 1), 2):
                for dx in range(0, max(1, cell.shape[1] - tw + 1), 2):
                    q = cell[dy:dy + th, dx:dx + tw]
                    if q.shape != t.shape:
                        continue
                    q = q - q.mean()
                    best = max(best, float((q * t).sum() / (np.sqrt((q * q).sum()) * tn + 1e-9)))
        return best > 0.5

    def _is_redorb(self, a, k):
        """Красный шар в клетке k (29.11 21:54, ваше правило: не юзаем): иконка в среднем сильно красная,
        у кристалла души (фиолетовый), «сосков» (фиолетовые/золотые) его нет."""
        import numpy as np
        a = np.asarray(a)
        H, W = a.shape[:2]
        cx, cy = self._slot_pt(k)
        cx, cy, r = int(cx * W / 1920), int(cy * H / 1080), max(8, int(24 * W / 1920))
        c = a[max(0, cy - r):cy + r, max(0, cx - r):cx + r].astype(np.int16)
        if c.ndim != 3 or c.size == 0:
            return False
        m = c.reshape(-1, 3).mean(0)                          # красный шар: среднее ~(158, 76, 69); остальные R ~80-110
        return bool(m[0] > 130 and m[0] - m[1] > 60 and m[0] - m[2] > 60)

    def _first_not_soulshot(self, a):
        for k in range(8):
            if not self._is_soulshot(a, k) and not self._is_redorb(a, k):
                return k
        return 8

    @staticmethod
    def _big_change(a, b, thr=8.0):
        """Экран заметно сменился (открылся призыв), а не просто подсказка у предмета."""
        import numpy as np
        a, b = np.asarray(a)[::8, ::8].astype(np.int16), np.asarray(b)[::8, ::8].astype(np.int16)
        return a.shape == b.shape and float(abs(a - b).mean()) > thr

    def _orange_span(self, h, cy, x_hint):
        """Центр оранжевой кнопки в строке cy рядом с x_hint (надпись + значок + «1/1»): оранжевые столбцы,
        разрывы до 30 px (буквы, значок) - одна кнопка."""
        import numpy as np
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return None
        a = np.asarray(a).astype(np.int16)
        H, W = a.shape[:2]
        r = int((cy - y) * H / hh)
        band = a[max(0, r - 12):r + 12]
        o = ((band[..., 0] > 200) & (band[..., 1] > 80) & (band[..., 1] < 180) & (band[..., 2] < 100)).mean(0) > 0.3
        cols = np.where(o)[0]
        if not len(cols):
            return None
        gap = max(8, int(30 * W / 1920))
        spans, st = [], cols[0]
        for p, q in zip(cols[:-1], cols[1:]):
            if q - p > gap:
                spans.append((st, p))
                st = q
        spans.append((st, cols[-1]))
        xi = (x_hint - x) * W / w
        near = [(l, rr) for l, rr in spans if l - 40 <= xi <= rr + 40 and rr - l > 40 * W / 1920]
        if not near:
            return None
        l, rr = near[0]
        return x + (l + rr) / 2 * w / W

    # ---------- Алхимия L2M ----------
    def l2m_alchemy(self, h, nick):
        """Алхимия по записям 29.11 и вашим правилам: круги 1-2 - бижутерия «+1», круги 3-5 - вещи без заточки;
        «+8» и выше - НИКОГДА. Цели прогноза (5 вещей +8, 3-я ячейка) добавляются каждый раз; условие - «Золотой»;
        «Автоматический прогноз сотворения» крутится до цели (лимита адены нет - как вы сказали); затем «Начать».
        Повторяем, пока хватает предметов. Каждое новое название предмета - вопрос вам (алхимия их уничтожает)."""
        g = "l2m"
        if self.alch_skip(nick):
            self.log(f"сборщик: L2M {nick} - в прошлый раз для алхимии не хватало предметов, новых не получали - не захожу")
            return 0
        self._alch_short = False
        if not self.go(g, h, "алхимия"):
            return 0
        self.log.sleep(1.5)
        self._bag_full = False          # алхимия сама освобождает место (5 предметов -> 1); флаг от прежних экранов не мешает
        if getattr(self, "_bag_free", None) is not None and self._bag_free < 1:
            # 29.11 22:07 (ваш ответ): при полной сумке алхимию начать нельзя - не тратим минуты на прогноз
            self.log(f"сборщик: L2M {nick} - сумка полна (свободно {self._bag_free}): алхимию пропускаю до освобождения места",
                     level="warn")
            self.back(g, h, 3)
            return 0
        done = 0
        # 29.11: алхимия может открыться с уже положенными предметами и готовым прогнозом (прошлый заход).
        # Ваше правило: в 3-м (верхнем) круге нужная +8 на золотом - «Начать», иначе - «Автоматический прогноз».
        left = self._alch_leftover(h, nick)
        if left == "prog" and ALCH_RESET_LEFTOVER:
            # прошлый набор не на цели - не продолжаем, сбрасываем и собираем свой. Набор на золотой цели ("start")
            # УДАЧНЫЙ - его не трогаем, жмём «Начать» (29.11 22:28: сброс удачного набора - ошибка)
            self._alch_reset(h, nick)
            left = None
        if left:
            self._alch_placed = 5
            ok = (left == "start" or (self._alch_targets(h, nick) and self._alch_prognosis(h, nick))) \
                and self._alch_start(h, nick)
            if not ok:
                self._alch_close_dialogs(h)
                if left == "start" and ALCH_RESET_LEFTOVER and not getattr(self, "_bag_full", False):
                    self.log(f"сборщик: L2M {nick} - удачный набор не стартовал - сбрасываю и собираю свой")
                    self._alch_reset(h, nick)
                else:
                    self.back(g, h, 3)
                    return 0
            else:
                done += 1
                self.stats.setdefault("notes", []).append(f"⚗ L2M {nick}: алхимия {done} - готово (продолжил прошлый прогноз)")
        for _ in range(20):
            self.log.check_stop()
            if getattr(self, "_bag_full", False):
                break
            plan = self._alch_plan(h, nick)
            if not plan:
                break
            if not self._alch_place(h, nick, plan):
                self._alch_clear(h, nick)
                break
            if not self._alch_verify_circles(h, nick, plan):
                self._alch_clear(h, nick)
                break
            if not self._alch_targets(h, nick):
                self._alch_clear(h, nick)
                break
            if not self._alch_prognosis(h, nick):
                self._alch_clear(h, nick)
                break
            if not self._alch_start(h, nick):
                self._alch_clear(h, nick)
                break
            done += 1
            self.stats.setdefault("notes", []).append(f"⚗ L2M {nick}: алхимия {done} - готово")
        self.back(g, h, 3)
        if done:
            self.log(f"сборщик: L2M {nick} - алхимий: {done}")
        if getattr(self, "_alch_short", False) and not getattr(self, "_bag_full", False):
            self.alch_short_mark(nick)                       # набрать нечем - до новой выдачи не заходим
        else:
            self._alch_short_clear(nick)
        return done

    def _alch_result(self, h, nick):
        """Экран результата алхимии: тапаем, пока не появится «Подтвердить», и жмём её. True - готово."""
        g = "l2m"
        if True:
            # «Коснитесь экрана…» -> тап -> серая «Подтвердить». 29.11 14:25: ждали 3,5 мин без тапа - надпись
            # читалась «после успокоения экрана», а анимация не успокаивается. Теперь: быстрое чтение низа экрана
            # без ожидания покоя каждые ~1.5 с и тап в место надписи (или под кругами), раз в ~3 с
            t0, last_tap = time.time(), 0.0
            tap_pt = self._at(h, (960, 940))
            while time.time() - t0 < 240:
                self.log.check_stop()
                self.log.sleep(1.5)
                lines = self.words(g, h, region=(0.25, 0.75, 0.75, 1.0), fast=True)
                c = self.phrase(lines, ("подтвердить",), exact=True)
                if c:
                    self.click(c[0][1], c[0][2], f"L2M {nick}: алхимия - «Подтвердить» (предмет получен)")
                    self.nap(1.0)
                    return True
                tap = self.phrase(lines, ("коснитесь экрана", "коснитесь"))
                if tap:
                    tap_pt = (tap[0][1], tap[0][2])
                if time.time() - last_tap > 3.0 and time.time() - t0 > 2.0:
                    self.ctx.inp.click(int(tap_pt[0]), int(tap_pt[1]), hover=True, after=0.1)
                    last_tap = time.time()
                    if int(time.time() - t0) % 15 < 2:
                        self.log("сборщик: алхимия: тап - результат")
        return False

    def _alch_stuck(self, h):
        """Экран результата алхимии: одна серая «Подтвердить» внизу по центру, без «Отмена»/цены (ваш ответ 29.11:
        агент жмёт сам - предмет уже получен, кнопка только закрывает экран)."""
        g = "l2m"
        lines = self.words(g, h, fast=True)
        t = self.full_text(lines)
        if "результаты алхимии" in t or "коснитесь экрана, чтобы увидеть" in t:
            # 29.11 14:29: прогон остановили на анимации результата - доводим до «Подтвердить» и работаем дальше
            self.log("сборщик: L2M: окно на результате алхимии - дотапываю до «Подтвердить»")
            return self._alch_result(h, getattr(self, "_nick", ""))
        if re.search(r"отмена|цена|купить|в наличии", t):
            return False
        x, y, w, hh = self.rect(h)
        c = [q for q in self.phrase(lines, ("подтвердить",), exact=True)
             if abs(q[1] - (x + w / 2)) < w * 0.12 and q[2] > y + hh * 0.85]
        if not c:
            return False
        self.click(c[0][1], c[0][2], "L2M: алхимия - «Подтвердить» (окно осталось на результате)")
        self.nap(1.5)
        return True

    def _alch_leftover(self, h, nick):
        """None - круги пустые (обычный заход). Иначе прогноз уже стоит («Повторить прогноз» внизу):
        'start' - свечение золотое И в верхнем (3-м) круге одна из целей; 'prog' - всё остальное."""
        g = "l2m"
        if not self.phrase(self.words(g, h, region=(0.0, 0.85, 0.6, 1.0)), ("повторить прогноз",)):
            return None
        gf = self._alch_gold(h)
        name = ""
        if gf >= 0.2:
            self.click(*self._at(h, ALCH["top"]), "алхимия: смотрю, что выпало в 3-м круге")   # только подсказка
            self.log.sleep(0.25)
            name = self.full_text(self.words(g, h, region=(0.30, 0.05, 0.70, 0.45), fast=True)).lower()
            self.click(*self._at(h, ALCH["tap"]), "алхимия: убираю подсказку")
            self.log.sleep(0.5)
        hit = next((n for _, n in ALCH_TARGETS if n in name or " ".join(n.split()[:3]) in name), None)
        if hit:
            self.log(f"сборщик: L2M {nick} - алхимия: прошлый прогноз уже на цели «{hit}» (золото {gf:.2f}) - «Начать»")
            return "start"
        self.log(f"сборщик: L2M {nick} - алхимия: прошлый прогноз не на цели (золото {gf:.2f}) - «Автоматический прогноз»")
        return "prog"

    TIP_OK = re.compile(r"^(\+\d+ )?[а-яёa-z]", re.I)        # 29.11: «Плащ Святого Духа» - с заглавной

    def _alch_cell_name(self, h, cx, cy):
        """Одиночный щелчок по клетке - только подсказка с названием (ваш ответ 29.11). Берём ОДНУ строку-название
        ближе всего к месту подсказки: начинается с «+N » или с буквы, без скобок и «получает» (сообщения чата
        закрывали подсказку: «иквии 066ta (ћри< з.) (библи +1 пояс цербера», 29.11). Подсказка не сменилась
        после щелчка - перечитываем. Не читается чисто - "" (клетку не используем)."""
        x, y, w, hh = self.rect(h)
        self.click(cx, cy, "алхимия: смотрю название предмета")          # safe - без вопроса
        # кадры 29.11 12:39: подсказка - тёмная плашка НАД клеткой (бывает в 2 строки) и гаснет меньше чем за
        # секунду; в самой клетке появляется «Добавить» - это не название
        exp_y = cy - hh * 0.085
        bad = re.compile(r"получа|[<>\[\]]|сервер|добав|повторите|этаж|зона")
        name = ""
        for att in range(3):
            self.log.sleep(0.25)
            top = (cy - y - hh * 0.17) / hh            # 2-строчная подсказка выше обычной
            lines = self.words("l2m", h, region=(0.72, max(0.0, top), 1.0, min(1.0, top + 0.13)), fast=True)
            rows, wsd = [], {}
            for t, ws in lines:
                t = t.strip()
                if not ws or bad.search(t.lower()) or len(t) < 2:
                    continue
                rows.append((sum(q["y"] + q["h"] / 2 for q in ws) / len(ws), t))
                wsd[t] = ws
            rows.sort()
            anchors = [(abs(ry - exp_y), i) for i, (ry, t) in enumerate(rows)
                       if self.TIP_OK.match(t) and len(t) >= 6]
            if not anchors:
                name = ""
                continue
            # 29.11 12:55: «+4 … перчатки» / «правосудия (привяз.)» - строки одной подсказки склеиваем,
            # иначе терялась заточка и +4 шла как «без заточки»
            i0 = i1 = min(anchors)[1]
            # 29.11 13:4x: к названию прилипали чат («еарас6;э6-й урб5€нь).») и вкладка «Все» - клеим только
            # строки ТОГО ЖЕ цвета, что и основная
            rk0 = self._tip_rank(h, [wsd[rows[i0][1]]])
            same = lambda i: self._tip_rank(h, [wsd[rows[i][1]]]) == rk0
            gap = hh * 0.05                           # 29.11 13:13: строки «+6 двуручный меч» / «хранителя
                                                      # (привяз.)» шли через ~37 px - старый порог 38 их рвал
            while i0 > 0 and rows[i0][0] - rows[i0 - 1][0] < gap and same(i0 - 1):
                i0 -= 1
            while i1 + 1 < len(rows) and rows[i1 + 1][0] - rows[i1][0] < gap and same(i1 + 1):
                i1 += 1
            name = " ".join(t for _, t in rows[i0:i1 + 1])
            m_ = re.search(r"\+\d+\s+[а-яё]", name)
            if m_ and m_.start() > 0:
                name = name[m_.start():]                    # мусор перед «+N название» отрезаем
            self._last_rank = self._tip_rank(h, [ws for t, ws in lines if t.strip() in
                                                 {tt for _, tt in rows[i0:i1 + 1]}])
            if name and name != getattr(self, "_last_tip", None):
                break
        self._last_tip = name
        return name

    RANK_OK = ("blue",)              # ваше правило 29.11: в алхимию - только синие; красные - НИКОГДА

    def _tip_rank(self, h, wss):
        """Ранг предмета по цвету букв названия: blue/red/purple/green/grey (кадры 29.11: синие ~(55,92,122),
        оттенок ~205°; «Росток Развития (Ивент)» - белый -> grey). Не измерили - None."""
        import colorsys
        try:
            x, y, w, hh = self.rect(h)
            a = np.asarray(self.ctx.grab().crop(x, y, w, hh)).astype(np.int16)
        except Exception:
            return None
        if a.ndim != 3:
            return None
        H, W = a.shape[:2]
        sx, sy = W / max(1, w), H / max(1, hh)
        px = []
        for ws in wss:
            for q in ws:
                x0, y0 = int((q["x"] - x) * sx), int((q["y"] - y) * sy)
                c = a[max(0, y0):max(0, y0) + int(q["h"] * sy) + 1, max(0, x0):max(0, x0) + int(q["w"] * sx) + 1]
                if c.size:
                    px.append(c.reshape(-1, 3))
        if not px:
            return None
        p = np.concatenate(px)
        mx, mn = p.max(1), p.min(1)
        bright = p[mx > 110]
        if len(bright) < 5:
            return None
        col = p[(mx > 110) & (mx - mn > 45)]
        if len(col) < max(5, len(bright) * 0.25):
            return "grey"                                     # белые/серые буквы
        r, g, b = (col.mean(0) / 255).tolist()
        hue = colorsys.rgb_to_hsv(r, g, b)[0] * 360
        if 175 <= hue < 250:
            return "blue"
        if 250 <= hue < 330:
            return "purple"
        if 80 <= hue < 175:
            return "green"
        if hue >= 330 or hue < 25:
            return "red"
        return "other"

    def _itemcat(self):
        if getattr(self, "_cat", None) is None:
            from .itemcat import ItemCatalog
            self._cat = ItemCatalog(os.path.dirname(self.mem_path), "l2m")
        return self._cat

    @staticmethod
    def _alch_sub_rank(base, plus):
        """Замена бижутерии +1 в кругах 1-2: 0 - +6 сапоги Кронвиста/плащ Гермункуса, 1 - вещь +5 (не бижу, не оружие,
        не книга/свиток), 2 - оружие +7. Иначе None."""
        low = base.lower()
        if plus == 6 and any(low.startswith(x) for x in ALCH_PLUS6_AS_JEWEL):
            return 0
        if plus == 5 and not JEWEL_RX.search(low) and not WEAPON_RX.search(low) and not NOT_GEAR_RX.search(low):
            return 1
        if plus == 7 and WEAPON_RX.search(low) and not NOT_GEAR_RX.search(low):
            return 2
        return None

    def _alch_kind(self, name, jewel, gear, plus=0):
        """Куда предмет (ваши правила 29.11):
        'j' - бижутерия +1 (круги 1-2);
        'a' - сапоги Кронвиста / плащ Гермункуса +6: вместо бижутерии +1, если её нет (круги 1-2);
        'g' - вещь или книга без заточки (3-5, в первую очередь);
        'f' - запас для 3-5, если 'g' не хватает (ваши правила 29.11): сначала бижутерия/пояс +0, потом вещи
              +1..+4 (меньшая заточка первой); бижутерия с заточкой в 3-5 - никогда;
        None - не берём (+5 и выше, +8 - никогда; бижутерия сверх двух; свитки, карты, материалы)."""
        m = re.match(r"^\+(\d+)\s", name)
        np_ = max(int(m.group(1)) if m else 0, plus or 0)
        low = name.lower()
        if self._alch_sub_rank(re.sub(r"^\+\d+\s+", "", low), np_) is not None:
            return "a"                                       # +6 сапоги/плащ, вещь +5, оружие +7 = бижутерия +1 (запасная)
        if np_ >= 5:
            return None
        if NOT_GEAR_RX.search(low):                         # книги («Записи Жреца…») - можно в 3-5 (ваш ответ 29.11)
            return None
        if JEWEL_RX.search(low):
            if np_ == 1 and len(jewel) < 2:
                return "j"
            return "f" if np_ == 0 else None                 # 29.11 14:13: бижу/пояс +0 - запас для 3-5
        if np_ == 0:
            return "g" if len(gear) < 3 else None
        return "f"

    @staticmethod
    def bag_grid(scr):
        """Сетка клеток сумки ПО КАДРУ (1920x1080): ((4 столбца), (6 строк)) в тех же координатах, что ALCH["cols"/"rows"],
        или None. Клетки - серые плитки на почти чёрном фоне, между ними тёмные щели ~10 px. Нужна, чтобы не зависеть от
        вбитых чисел (29.11: шаг строк 106 вместо 110 стоил нескольких сорванных циклов)."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        g = a.astype(np.float32).mean(2)

        def runs(mask):
            out, st = [], None
            for i, v in enumerate(mask):
                if v and st is None:
                    st = i
                if not v and st is not None:
                    out.append((st, i - 1))
                    st = None
            if st is not None:
                out.append((st, len(mask) - 1))
            return out

        def mids(rs, lo, hi):          # плитки = промежутки между щелями, ~100 px
            pr = [(rs[i][1] + 1, rs[i + 1][0] - 1) for i in range(len(rs) - 1)]
            return [(a_ + b_) / 2.0 for a_, b_ in pr if 85 <= b_ - a_ + 1 <= 115 and lo <= (a_ + b_) / 2 <= hi]
        x0, x1 = int(1425 * k), int(1500 * k)
        rs = runs((g[int(200 * k):int(930 * k), x0:x1] <= 22).mean(1) > 0.9)
        rows = [(m + 200 * k) / k for m in mids(rs, 0, 1e9)]
        if len(rows) != 6:
            return None
        y0, y1 = int((rows[0] - 40) * k), int((rows[0] + 40) * k)
        cr = runs((g[y0:y1, int(1380 * k):int(1920 * k)] <= 22).mean(0) > 0.9)
        cols = [(m + 1380 * k) / k for m in mids(cr, 0, 1e9)]
        if len(cols) != 4:
            return None
        return tuple(int(round(c + 5)) for c in cols), tuple(int(round(r + 6)) for r in rows)

    @staticmethod
    def _cell_color(scr, cx, cy, hf=38):
        """Доля цветных (насыщенных) пикселей значка клетки (центр в шкале 1920x1080): стопки материалов серые - ~0,
        предметы (даже серебряные кольца) - 0.06 и больше. None - кадр мелкий."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        c = a[int((cy - hf) * k):int((cy + hf) * k), int((cx - hf) * k):int((cx + hf) * k)].astype(np.float32)
        if c.size == 0:
            return None
        mx, mn = c.max(2), c.min(2)
        sat = np.where(mx > 40, (mx - mn) / np.maximum(mx, 1), 0)
        return float((sat > 0.25).mean())

    @staticmethod
    def _cell_count_white(scr, cx, cy):
        """Доля белых пикселей в углу клетки, где у стопки материалов стоит число (центр в шкале 1920x1080)."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        c = a[int((cy + 22) * k):int((cy + 48) * k), int((cx + 10) * k):int((cx + 50) * k)].astype(np.int16)
        if c.size == 0:
            return None
        return float((c.min(2) > 190).mean())

    @staticmethod
    def _mark_frac(scr, cx, cy):
        """Доля оранжево-золотых пикселей метки «+N» в правом нижнем углу клетки (центр cx,cy в шкале 1920x1080).
        Проверено 29.11 на полноразмерном скрине сумки: с меткой 0.09-0.15, без метки (книги, перчатки,
        материалы) 0.0. Цифры OCR читает нестабильно (рамка «Добавить» поверх) - цвет надёжнее."""
        a = np.asarray(scr)
        if a.ndim != 3:
            return None
        H, W = a.shape[:2]
        if W < 1500:                                   # мелкий кадр (плёнка) - метка сливается, не судим
            return None
        k = W / 1920.0
        x0, x1 = int((cx + 15) * k), int((cx + 48) * k)
        y0, y1 = int((cy + 22) * k), int((cy + 48) * k)
        c = a[max(0, y0):y1, max(0, x0):x1].astype(np.int16)
        if c.size == 0:
            return None
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        return float(((R > 200) & (G > 150) & (G < 235) & (B < 170) & (R - B > 70)).mean())

    @staticmethod
    def _mark_in_circle(scr, cx, cy):
        """Метка «+N» у круга алхимии (полноразмерный снимок 29.11: справа снизу от иконки, +8..+34 / +5..+30 px)."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        c = a[int((cy + 5) * k):int((cy + 30) * k), int((cx + 8) * k):int((cx + 34) * k)].astype(np.int16)
        if c.size == 0:
            return None
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        return float(((R > 200) & (G > 150) & (G < 235) & (B < 170) & (R - B > 70)).mean())

    def _alch_verify_circles(self, h, nick, plan):
        """ПОСЛЕДНИЙ БАРЬЕР перед прогнозом и «Начать» (предметы исчезнут): в кругах 1-2 должна быть метка заточки
        (+1), в 3-5 - как по плану (без заточки - метки нет). Не сошлось - False, вызывающий всё убирает.
        29.11 14:25: ушла алхимия +1 0 0 0 0 - теперь невозможно."""
        if getattr(self, "_cell_mark_off", False):
            return True
        x, y, w, hh = self.rect(h)
        scr = self.ctx.grab().crop(x, y, w, hh)
        for i, (cx, cy) in enumerate(ALCH["circles"][:len(plan)]):
            mf = self._mark_in_circle(scr, cx, cy)
            if mf is None:
                return True                                    # кадр мелкий (тесты/плёнка) - не судим
            want = i < 2 or bool(getattr(self, "_alch_want_plus", {}).get(i))
            has = mf >= 0.04
            if has != want:
                self.log(f"сборщик: L2M {nick} - алхимия: в круге {i + 1} {'есть' if has else 'нет'} метки заточки, "
                         f"а по правилу должна {'быть' if want else 'отсутствовать'} - не запускаю, убираю", level="warn")
                return False
        return True

    def _cell_plus_ex(self, h, cx, cy, snap=None):
        """Заточка клетки: 0 - метки нет; N - прочитали; -1 - метка есть, а цифра не читается (не берём)."""
        mf = None
        try:
            if getattr(self, "_cell_mark_off", False):      # тесты на кадрах, где метки не совпадают с моком
                raise RuntimeError
            x, y, w, hh = self.rect(h)
            # snap - кадр сумки до подсказок: плашка названия закрывает метки соседних клеток (29.11 17:39: «+7» меч
            # прочитан как +0, пока висела подсказка, - поймал только последний барьер у круга)
            scr = snap if snap is not None else self.ctx.grab().crop(x, y, w, hh)
            mf = self._mark_frac(scr, (cx - x) * 1920.0 / w, (cy - y) * 1080.0 / hh)
        except Exception:
            mf = None
        if mf is not None and mf < 0.04:
            return 0
        mk = None
        if mf is not None:
            from .itemcat import MarkDigits
            if getattr(self, "_marks", None) is None:
                self._marks = MarkDigits(os.path.dirname(self.mem_path))
            mk = self._marks.mask(scr, (cx - x) * 1920.0 / w, (cy - y) * 1080.0 / hh)
            d = self._marks.read(mk)
            if d is not None:
                return d                                      # по эталону: надёжнее OCR (29.11 OCR «+1» не видел)
        for sc in (4, 3, 5):
            pv = self._cell_plus(h, cx, cy, scale=sc)
            if pv:
                if mk is not None:
                    try:
                        self._marks.learn(pv, mk)             # OCR прочитал уверенно - запоминаем эталон цифры
                    except Exception:
                        pass
                return pv
        return -1 if mf is not None else 0

    def _cell_plus(self, h, cx, cy, scale=4):
        """Заточка в нижнем правом углу клетки сумки, крупным масштабом: 0 - нет «+N»."""
        x, y, w, hh = self.rect(h)
        r = ((cx - x - w * 0.005) / w, (cy - y + hh * 0.005) / hh, (cx - x + w * 0.03) / w, (cy - y + hh * 0.045) / hh)
        try:
            lines = self.words("l2m", h, region=r, scale=scale, fast=True)   # сумка неподвижна - без ожидания покоя
        except Exception:
            return 0
        for t, _ in lines:
            m = re.search(r"\+\s?(\d{1,2})", t)
            if m:
                return int(m.group(1))
        return 0

    def _cell_locked(self, scr, pt):
        """Вещь с замком (красный фон, «E» и замок - 29.11): не трогаем никогда. Красный - по КРАЮ клетки
        (в центре тёмный значок вещи); на кадрах 29.11 у замковых 0.3-0.64, у прочих 0-0.1."""
        a = np.asarray(scr)
        H, W = a.shape[:2]
        cx, cy = int(pt[0] * W / 1920), int(pt[1] * H / 1080)
        r = int(46 * W / 1920)
        c = a[max(0, cy - r):cy + r, max(0, cx - r):cx + r].astype(np.int16)
        if c.shape[0] < 2 * r or c.shape[1] < 2 * r:
            return False
        m = np.ones(c.shape[:2], bool)
        k = int(r * 0.55)
        m[r - k:r + k, r - k:r + k] = False
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        return float((((R - G) > 25) & ((R - B) > 15) & (R > 60))[m].mean()) > 0.2

    def _alch_plan(self, h, nick):
        """2 бижутерии «+1» в круги 1-2; в 3-5 - вещи/книги без заточки, а если их меньше трёх - вещи до +4
        (меньшая заточка первой; не бижутерия, не с замком). Сначала - справочник значков (без щелчков);
        незнакомые - одиночным щелчком (подсказка), вразнобой и с паузами; точёные +2..+4 щёлкаем только если
        без них не хватает. None - не хватает предметов."""
        import random
        from .itemcat import ItemCatalog
        g = "l2m"
        x, y, w, hh = self.rect(h)
        scr = self.ctx.grab().crop(x, y, w, hh)
        # 29.11: мелкие «+4»/«+6» под клетками при обычном масштабе терялись - читаем сумку крупнее
        lines = self.words(g, h, region=(0.73, 0.2, 1.0, 0.85), scale=OCR_SCALE[g] + 1)
        cat = self._itemcat()
        jewel, gear, spare = [], [], []                      # spare: (plus, cx, cy, name)
        alt = []                                             # +6 сапоги Кронвиста / плащ Гермункуса - замена бижутерии +1
        jcount = lambda: min(2, len(jewel) + len(alt))
        unknown, unknown_hi, unknown_six = [], [], []
        H, W = (np.asarray(scr).shape[:2] if scr is not None else (hh, w))
        half = 40 * W / 1920

        meta = {}                                            # (cx, cy) -> номер клетки, заточка, название без «+N»

        def put(cx, cy, name, plus, src, idx):
            # 29.11 13:35: «+1 бирюзовое кольцо» из справочника легло во 2-й круг, а в клетке было кольцо БЕЗ
            # заточки - значок у +0 и +1 одинаковый. Заточку берём только из САМОЙ клетки: крупное чтение угла,
            # подпись сумки; «+N» из подсказки - только если подсказка от этой клетки (src="tip")
            base = re.sub(r"^\+\d+\s+", "", name)
            m = re.match(r"^\+(\d+)\s", name)
            pv = self._cell_plus_ex(h, cx, cy, snap=scr)
            if pv < 0 and src == "tip" and m:
                pv = int(m.group(1))                              # цифру не узнали по эталону - берём из подсказки клетки
            if pv < 0:
                self.log(f"сборщик: L2M {nick} - у «{name}» метка заточки есть, цифра не читается - пропускаю")   # lesson-ok: уровень заточки решает судьбу предмета - число обязательно
                return
            p = pv
            special = self._alch_sub_rank(base, p) is not None
            if p >= 5 and not special:                       # 29.11 15:30: «+8 перчатки авадона» чуть не легли в круг - из клетки
                return                                       # читаем заточку, и +5 и выше не берём НИКОГДА (кроме +6 бижу-замен)
            if any(base.startswith(re.sub(r"^\+\d+\s+", "", t[1])) or re.sub(r"^\+\d+\s+", "", t[1]) in base
                   for t in ALCH_TARGETS):
                self.log(f"сборщик: L2M {nick} - «{base}» - это цель прогноза (+8), в круги не кладу")
                return
            k = self._alch_kind(base, jewel, gear, p)
            disp = f"+{p} {base}" if p else base
            meta[(cx, cy)] = {"idx": idx, "plus": p, "base": base, "special": k == "a"}
            if k == "a":
                alt.append((cx, cy, disp))
                alt.sort(key=lambda a_: self._alch_sub_rank(re.sub(r"^\+\d+\s+", "", a_[2]), meta[(a_[0], a_[1])]["plus"]))
            elif k == "j":
                jewel.append((cx, cy, disp))
            elif k == "g":
                gear.append((cx, cy, disp))
            elif k == "f":
                # порядок запаса: бижу/пояс +0 (0.5) раньше вещей +1..+4
                spare.append((0.5 if p == 0 else p, cx, cy, disp))

        gcols, grows = ALCH["cols"], ALCH["rows"]
        try:                                                 # сетка - по кадру; вбитые числа только запас
            bg = None if getattr(self, "_cell_mark_off", False) else self.bag_grid(scr)
            if bg and (max(abs(a_ - b_) for a_, b_ in zip(bg[0], gcols)) > 12
                       or max(abs(a_ - b_) for a_, b_ in zip(bg[1], grows)) > 12):
                self.log(f"сборщик: L2M {nick} - сетка сумки по кадру {bg} отличается от прежней - беру по кадру", level="warn")
                gcols, grows = bg
        except Exception:
            pass
        cells = [(rx, ry) for ry in grows for rx in gcols]
        trace = []                                           # разбор по клеткам - для лога при нехватке
        for idx, (rx, ry) in enumerate(cells):
                cx, cy = self._at(h, (rx, ry))
                if scr is not None and (self._slot_empty(scr, w, hh, (rx, ry)) or self._cell_locked(scr, (rx, ry))):
                    trace.append(f"{idx}:пусто/замок")
                    continue
                # подпись внизу клетки: «+N» - заточка, цифра без «+» - стопка материалов
                lab = [q["t"] for _, ws in lines for q in ws
                       if abs(q["x"] + q["w"] / 2 - cx) < w * 0.03 and 0 < q["y"] - cy < hh * 0.065]
                plus = next((int(m.group(1)) for t in lab for m in [re.match(r"^\+(\d+)$", t)] if m), 0)
                stack = any(re.search(r"\d", t) and not t.lstrip().startswith("+") for t in lab)
                if not stack and scr is not None and not getattr(self, "_cell_mark_off", False):
                    # материалы - ч/б значок без метки заточки: узнаём и по цвету, не только по подписи (OCR подпись теряет)
                    # серые вещи (перчатки, поножи) бесцветны, как и материалы, - различаем по БЕЛЫМ цифрам количества
                    # в углу клетки: у стопок 0.15+, у вещей 0 (проверено на 4 кадрах; 29.11 17:18 перчатки = «стопка»)
                    mf0 = self._mark_frac(scr, rx, ry)
                    wf0 = self._cell_count_white(scr, rx, ry)
                    stack = wf0 is not None and wf0 >= 0.05 and (mf0 is None or mf0 < 0.04)
                if stack:
                    # 29.11 15:59: «+7» прочиталось как «(7)» (без «+») и принялось за стопку материалов - обход сумки
                    # оборвался на 4-й клетке. У стопки метки заточки (оранжевой) нет - с меткой это предмет
                    # и второе: материалы - серые (ч/б), у них цветных пикселей ~0; у предмета (даже серебряного кольца) >0.05
                    try:
                        mfr = None if getattr(self, "_cell_mark_off", False) else self._mark_frac(scr, rx, ry)
                        cf = None if getattr(self, "_cell_mark_off", False) else self._cell_color(scr, rx, ry)
                    except Exception:
                        mfr, cf = None, None
                    if (mfr is not None and mfr >= 0.04) or (cf is not None and cf >= 0.03):
                        stack = False
                if stack:
                    trace.append(f"{idx}:СТОПКА{lab} - стоп")
                    break                                    # ваше правило 29.11: годные (цветные) - только ВВЕРХУ
                                                             # сумки, до первой стопки материалов; дальше ч/б
                if plus >= 5 and plus not in (5, 6, 7):
                    trace.append(f"{idx}:+{plus}")
                    continue                                 # +5 и выше (+8 - никогда) не трогаем; +6 - возможная замена бижу
                icon_pt = (rx * W / 1920, ry * H / 1080)
                area = ItemCatalog.area(scr, *icon_pt, half) if scr is not None else None
                name = cat.match(area)
                rk = cat.rank(name) if name else None
                trace.append(f"{idx}:{name or '?'}/{rk or '?'}/+{plus}")
                if name and rk:
                    if rk in self.RANK_OK:
                        put(cx, cy, name, plus, "cat", idx)
                else:
                    if plus not in (5, 7):                   # +5/+7 - только кандидаты в замену бижутерии (unknown_six)
                        (unknown if plus < 2 else unknown_hi).append((cx, cy, icon_pt, plus, idx))
                    if plus in (5, 6, 7):
                        unknown_six.append((cx, cy, icon_pt, plus, idx))   # возможная замена бижутерии +1

        def look(cells, spare_ok):
            random.shuffle(cells)                            # не подряд - как человек
            for cx, cy, icon_pt, plus, idx in cells:
                self.log.check_stop()
                if jcount() >= 2 and len(gear) + (len(spare) if spare_ok else 0) >= 3:
                    return
                self.log.sleep(random.uniform(0.6, 1.6))
                self._last_rank = None
                name = self._alch_cell_name(h, cx, cy)
                self._alch_tip_shown = True
                if not name:
                    continue
                rk = getattr(self, "_last_rank", None)
                if scr is not None:                          # в справочник - БЕЗ «+N» (значок от заточки не зависит)
                    cat.add(ItemCatalog.icon(scr, *icon_pt, half), re.sub(r"^\+\d+\s+", "", name), rk)
                if rk not in self.RANK_OK:
                    self.log(f"сборщик: L2M {nick} - «{name}» - ранг {rk or '?'}, в алхимию только синие - пропускаю")
                    continue
                put(cx, cy, name, plus, "tip", idx)

        if jcount() < 2 or len(gear) < 3:
            look(unknown, False)                         # сначала ищем полные 3 без заточки
        if jcount() < 2 and unknown_six:
            look(unknown_six, False)                     # бижутерии +1 нет - ищем среди +6 сапоги Кронвиста / плащ Гермункуса
        if jcount() >= 2 and len(gear) + len(spare) < 3:
            look(unknown_hi, True)
        spare.sort(key=lambda s_: s_[0])
        fill = gear[:3] + [(cx, cy, n) for _, cx, cy, n in spare][:3 - len(gear[:3])]
        ok = jcount() >= 2 and len(fill) >= 3
        chosen = ((jewel + alt)[:2] + fill[:3]) if ok else None
        self._alch_dump(scr, trace, chosen, jewel + alt, gear, spare)
        try:                                                 # кладовщик: сколько материалов осталось в этом окне
            if getattr(self, "crew", None):
                self.crew.store.note(nick, len(jewel) + len(alt), len(gear), len(spare), ok)
        except Exception:
            pass
        if ok:
            if len(gear) < 3:
                self.log(f"сборщик: L2M {nick} - без заточки только {len(gear)}, добираю точёными до +4: "
                         + ", ".join(n for _, _, n in fill[len(gear):]))
            self._alch_cells, self._alch_meta = cells, meta
            return chosen
        self.log("сборщик: разбор сумки: " + "; ".join(trace))
        self.log(f"сборщик: L2M {nick} - для алхимии не хватает предметов (бижутерия +1: {len(jewel)}/2, "
                 f"вещи/книги для 3-5 (до +4): {len(fill)}/3)")
        self._alch_short = True
        return None

    def _alch_dump(self, scr, trace, chosen, jewel, gear, spare):
        """Чёрный ящик: КАЖДЫЙ разбор сумки - полный кадр + таблица решений (shots/alch_plan_ЧЧММСС.png/.json).
        Любой сбой разбирается по ним без догадок; хранится 7 дней, как остальные снимки."""
        try:
            import json
            from PIL import Image
            d = os.path.join(os.path.dirname(self.mem_path), "shots")
            os.makedirs(d, exist_ok=True)
            stem = os.path.join(d, time.strftime("alch_plan_%H%M%S"))
            Image.fromarray(np.clip(np.asarray(scr), 0, 255).astype(np.uint8)).save(stem + ".png")
            with open(stem + ".json", "w", encoding="utf-8") as f:
                json.dump({"cells": trace, "jewel": [j[2] for j in jewel], "gear": [g_[2] for g_ in gear],
                           "spare": [sp[3] for sp in spare], "plan": [c[2] for c in chosen] if chosen else None},
                          f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _alch_place(self, h, nick, plan):
        """Двойной щелчок - в следующий круг. Каждое название - вопрос, пока не выучено (предметы исчезнут).
        Сумка НЕ сдвигается (кадр 29.11 13:54: положенный предмет остаётся на месте с оранжевой галочкой).
        Перед каждым щелчком сверяем заточку в клетке: круги 1-2 только +1, иначе останавливаемся и всё убираем."""
        self._alch_placed = 0
        cells = getattr(self, "_alch_cells", None)
        meta = getattr(self, "_alch_meta", {}) or {}
        items = [(cx, cy, name, meta.get((cx, cy))) for cx, cy, name in plan]
        self._alch_want_plus = {i: bool(mt and mt.get("plus")) for i, (_, _, _, mt) in enumerate(items)}
        # 29.11 16:02: подсказка последней щёлкнутой клетки (плашка над ней) закрывала метки заточки соседнего ряда -
        # «+1» читалось как «+0», круг 1 отказывал. Убираем подсказку тем же безопасным щелчком, что в _alch_leftover
        if getattr(self, "_alch_tip_shown", False):
            self.click(*self._at(h, ALCH["tap"]), "алхимия: убираю подсказку")
            self.log.sleep(0.5)
            self._alch_tip_shown = False
        for i, (cx, cy, name, mt) in enumerate(items):
            self.log.check_stop()
            if cells and mt:
                cx, cy = self._at(h, cells[mt["idx"]])
                need = mt["plus"] if (i >= 2 or mt.get("special")) else 1     # круги 1-2: +1 (или +6 у сапог/плаща-замены)
                pv = self._cell_plus_ex(h, cx, cy)
                if pv < 0 or pv != need:
                    self.log.sleep(0.5)                       # курсор/рамка могли перекрыть метку - читаем ещё раз
                    pv = self._cell_plus_ex(h, cx, cy)
                if pv != need:
                    self.log(f"сборщик: L2M {nick} - алхимия: в клетке для круга {i + 1} заточка +{pv}, а нужна "
                             f"+{need} («{name}») - не кладу, убираю положенное", level="warn")
                    return False
            short = re.sub(r"[^\w+ ]", "", name)[:40]
            if not self.dclick(cx, cy, f"L2M {nick}: алхимия, круг {i + 1} - «{name}»", "l2m", h, "алхимия",
                               f"ингредиент {short}", "paid"):
                self.log(f"сборщик: L2M {nick} - «{name}» в алхимию не кладу (не одобрено)")
                try:
                    if self._itemcat().forget((mt or {}).get("base") or name):
                        self.log(f"сборщик: справочник предметов - «{name}» убрал (прочитаю заново)")
                except Exception:
                    pass
                return False
            self._alch_placed = i + 1
            self.log.sleep(0.6)
        return True

    def _alch_reset(self, h, nick):
        """Сбросить набор в кругах (кружок со стрелкой слева внизу). Не помогло - убираем двойным щелчком по кругам."""
        g = "l2m"
        self._alch_close_dialogs(h)
        self.click(*self._at(h, ALCH["reset"]), f"L2M {nick}: алхимия - сброс старого набора", g, h, "алхимия",
                   "сброс набора", "nav")
        self.log.sleep(1.2)
        # окно «Сбросить ячейки ингредиентов?» (кадр 29.11 22:00): кнопки «Отмена» / оранжевая «Сбросить» внизу окна;
        # заголовок тоже содержит «Сбросить» - берём только нижнюю часть (кнопки ~65% высоты)
        lines = self.words(g, h, region=(0.30, 0.58, 0.75, 0.74))
        if self.phrase(lines, ("отмена",), exact=True):
            c = self.phrase(lines, ("сбросить",), exact=True)
            bx, by = (c[0][1], c[0][2]) if c else self._at(h, ALCH["reset_ok"])
            self.click(bx, by, f"L2M {nick}: алхимия - «Сбросить» (окно подтверждения)", g, h, "алхимия",
                       "сбросить ячейки", "nav")
            self.log.sleep(1.5)
        if self.phrase(self.words(g, h, region=(0.0, 0.85, 0.6, 1.0)), ("повторить прогноз",)):
            self.log(f"сборщик: L2M {nick} - после сброса набор остался - убираю круги вручную", level="warn")
            self._alch_placed = 5
            self._alch_clear(h, nick)

    def _alch_clear(self, h, nick):
        """Вернуть положенное из кругов в сумку: ДВОЙНОЙ щелчок по предмету в круге (вы видели 29.11 - одиночный
        не убирает). Только круги, куда агент что-то положил в этом заходе."""
        self._alch_close_dialogs(h)                     # 29.11: щелчки по кругам шли в открытое окно прогноза
        n = getattr(self, "_alch_placed", 5)
        for cx, cy in ALCH["circles"][:n][::-1]:
            ax, ay = self._at(h, (cx, cy))
            self.log(f"сборщик: алхимия: убираю предмет из круга")
            self.ctx.inp.dclick(int(ax), int(ay))
            self.log.sleep(0.8)
        self._alch_placed = 0

    def _alch_close_dialogs(self, h):
        """Закрыть окна поиска цели и прогноза (крестик/«Отмена»), прежде чем трогать круги или выходить."""
        g = "l2m"
        for _ in range(3):
            lines = self.words(g, h)
            t = self.full_text(lines)
            if "поиск сотворяемых" in t:
                cc = self.phrase(lines, CANCEL, exact=True)
                if cc:
                    self.click(cc[0][1], cc[0][2], "алхимия: закрываю поиск цели («Отмена»)")
                else:
                    self.esc()
            elif "настройки условий завершения" in t or "автоматический прогноз сотворения" in t:
                self.click(*self._at(h, ALCH["dlg_close"]), "алхимия: закрываю окно прогноза (крестик)")
            else:
                return
            self.log.sleep(1.0)

    def _alch_targets(self, h, nick):
        """Цели прогноза - каждый раз заново (игра их сбрасывает). 29.11 14:13: было ~16 с на цель - ускорено:
        места «Нажмите здесь…» и поля поиска запоминаем с первой цели, читаем только левую половину окна
        (список), паузы короче (лагов в этом окне нет)."""
        g = "l2m"
        x, y, w, hh = self.rect(h)
        c = self.phrase(self.words(g, h, region=(0.0, 0.85, 0.5, 1.0)), ("автоматический прогноз", "автоматический"))
        if not c or not self.click(c[0][1], c[0][2], f"L2M {nick}: «Автоматический прогноз»", g, h, "алхимия",
                                   "автоматический прогноз", "nav"):
            return False
        self.log.sleep(0.8)
        left = (0.0, 0.0, 0.55, 1.0)
        add_pt = fld_pt = None
        listed = self.full_text(self.words(g, h, region=left))     # что в списке до наших добавлений
        for word, name in ALCH_TARGETS:
            self.log.check_stop()
            # 29.11 15:16: цели после «крестика» остаются в окне (все 5 уже в списке, строки «Нажмите здесь» нет) -
            # уже добавленные не добавляем второй раз
            base = " ".join(name.replace("+8", "").split()[:2])
            if base and base in listed:
                self.log(f"сборщик: L2M {nick} - цель «{name}» уже в списке")
                continue
            if add_pt is None:
                add = self.phrase(self.words(g, h, region=left), ("нажмите здесь", "чтобы добавить"))
                if not add:
                    self.log(f"сборщик: L2M {nick} - алхимия: нет «Нажмите здесь, чтобы добавить целевой предмет»",
                             level="warn")
                    return False
                add_pt = (add[0][1], add[0][2])
            self.click(*add_pt, "алхимия: добавить цель прогноза", g, h, "алхимия", "добавить цель", "nav")
            self.log.sleep(0.5)
            if fld_pt is None:
                fld = self.phrase(self.words(g, h, region=left), ("введите ключевое", "введите"))
                fld_pt = (fld[0][1], fld[0][2]) if fld else None
            if fld_pt:
                self.click(*fld_pt, "алхимия: поле поиска цели", g, h, "алхимия", "поиск цели", "nav")
                self.log.sleep(0.2)
            self.ctx.inp.type_text(word)
            self.log.sleep(0.7)
            lines = self.words(g, h, region=left)
            rows = [cc for cc in self.phrase(lines, (name,)) if cc[1] < x + w * 0.5]
            if not rows and len(name.split()) > 3:
                # длинное название переносится на 2 строки («+8 кожаные перчатки» / «молнии») - по первым словам
                pre = " ".join(name.split()[:3])
                rows = [cc for cc in self.phrase(lines, (pre,)) if cc[1] < x + w * 0.5]
                rows = [cc for cc in rows if self.full_text([(t, ws) for t, ws in lines if ws and
                        abs(ws[0]["y"] - cc[2]) < hh * 0.05]).find(name.split()[-1][:4]) >= 0] or rows[:1]
            if not rows:
                self.log(f"сборщик: L2M {nick} - цель «{name}» в поиске не нашлась - пропускаю её", level="warn")
                cc = self.phrase(self.words(g, h), CANCEL, exact=True)
                if cc:
                    self.click(cc[0][1], cc[0][2], "алхимия: «Отмена» поиска")
                add_pt = fld_pt = None                       # окно могло сместиться - найдём заново
                continue
            tx, ty = self._at(h, (ALCH["target_col3_x"], (rows[0][2] - y) * 1080 / hh))
            self.click(tx, ty, f"алхимия: «{name}» - 3-я ячейка", g, h, "алхимия", f"цель {name}", "nav")
            self.log.sleep(0.4)
            ad = self.phrase(self.words(g, h, region=left), ("добавить",), exact=True)
            ad = [a for a in ad if abs(a[2] - ty) < hh * 0.06] or ad
            if ad:
                self.click(ad[0][1], ad[0][2], f"алхимия: «Добавить» - {name}", g, h, "алхимия", "добавить", "nav")
                self.log.sleep(0.5)
        return True

    def _alch_prognosis(self, h, nick):
        """«Золотой» -> «Автоматический прогноз сотворения» -> ждать, пока игра сама не остановится на цели."""
        g = "l2m"
        lines = self.words(g, h)
        gold = self.phrase(lines, ("золотой",), exact=True)
        if gold:
            self.click(gold[0][1], gold[0][2], "алхимия: условие «Золотой»", g, h, "алхимия", "золотой", "nav")
            self.nap(0.8)
        else:
            self.log(f"сборщик: L2M {nick} - алхимия: кнопки «Золотой» нет - прогноз не запускаю", level="warn")
            return False
        # кнопка - внизу справа окна; НЕ заголовок окна с тем же текстом (29.11 агент целился в заголовок)
        x, y, w, hh = self.rect(h)
        run = self.phrase(self.words(g, h, region=(0.70, 0.78, 1.0, 0.95)),
                          ("автоматический прогноз сотворения", "прогноз сотворения", "автоматический прогноз"))
        bx, by = (run[0][1], run[0][2]) if run else (None, None)
        if bx is None:
            rx, ry = self._at(h, ALCH["run_btn"])
            ox = self._orange_span(h, ry, rx)
            if ox:
                bx, by = ox, ry
        if bx is None or not (bx > x + w * 0.7 and by > y + hh * 0.78):
            self.log(f"сборщик: L2M {nick} - алхимия: оранжевой кнопки прогноза внизу справа нет - не запускаю", level="warn")
            return False
        if not self.click(bx, by, f"L2M {nick}: «Автоматический прогноз сотворения» (оранжевая кнопка внизу)", g, h,
                          "алхимия", "прогноз сотворения", "paid"):
            return False
        t0 = time.time()
        self.log(f"сборщик: L2M {nick} - алхимия: прогноз крутится до золотой цели (может быть долго)")
        while time.time() - t0 < 90 * 60:                   # лимита адены нет; время - чтобы не висеть вечно
            self.log.sleep(2.0)
            # без ожидания покоя: пока крутится, экран не успокаивается - чтение тормозило заметно остановку
            t = self.full_text(self.words(g, h, fast=True))
            if "происходит остановка" in t or "цель прогноза появля" in t:
                # золото - по ЦВЕТУ свечения: тексты у золотой ауры разные («Ослепительная золотая…», «Священная…»,
                # 29.11); золотое ~27-30% оранжевого в центре круга, белое - 0%
                gf = self._alch_gold(h)
                if gf < 0.2:
                    self.log(f"сборщик: L2M {nick} - прогноз остановился, но свечение не золотое ({gf:.2f}) - не начинаю",
                             level="warn")
                    return False
                self.log(f"сборщик: L2M {nick} - алхимия: золотая цель выпала за {int(time.time() - t0)} с")
                return True
            # 29.11 15:14: красная подсказка «Недостаточно ...» мелькает прямо во время вращения круга (прогноз при этом идёт,
            # адены 2 млрд) - это не отказ. Адены не хватает, только если прогноз не идёт и в тексте «адены»
            if ("недостаточно" in t and "адены" in t and "идет автоматический" not in t
                    and "остановить прогноз" not in t):
                self.log(f"сборщик: L2M {nick} - алхимия: не хватает адены", level="warn")
                return False
        self.log(f"сборщик: L2M {nick} - алхимия: прогноз 90 мин без цели - останавливаюсь", level="warn")
        return False

    def _alch_gold(self, h):
        """Доля золотого (оранжевого) в центре круга перевоплощения."""
        import numpy as np
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return 0.0
        a = np.asarray(a)
        H, W = a.shape[:2]
        c = a[int(380 * H / 1080):int(700 * H / 1080), int(760 * W / 1920):int(1160 * W / 1920)].astype(np.int16)
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        return float(((R > 180) & (G > 90) & (G < 200) & (B < 90) & (R - B > 110)).mean())

    def _alch_start(self, h, nick):
        g = "l2m"
        x, y, w, hh = self.rect(h)
        st = self.phrase(self.words(g, h, region=(0.5, 0.85, 1.0, 1.0)), ("начать",))
        if not st or not self.click(st[0][1], st[0][2], f"L2M {nick}: алхимия - «Начать»", g, h, "алхимия", "начать", "nav"):
            return False
        self.log.sleep(1.2)
        if not self.confirm_paid(g, h, f"L2M {nick}: алхимия (предметы исчезнут)", 0, "начать", ("цена",),
                                 need=("начать процесс алхимии",)):
            return False
        if self._alch_result(h, nick):
            return True
        self.log(f"сборщик: L2M {nick} - алхимия: «Подтвердить» не появилось", level="warn")
        return False

    SEASON_TABS = (None, "башня испытаний", "памятный миг")    # по записи 29.11: первая вкладка открыта сразу

    def season_claim(self, g, h, where):
        """Сезонный пропуск L2M по записи показом: в каждой вкладке - верхнее «Получить» в списке заданий, пока есть
        (выполненные уходят вниз, следующие поднимаются), затем «Получить награду» внизу. Никогда: «Перейти»,
        «Активировать премиум»."""
        x, y, w, hh = self.rect(h)
        task_reg = (x + w * 0.60, y + hh * 0.08, x + w * 0.76, y + hh * 0.88)   # кнопки «Получить» у заданий
        got = 0
        for tab in self.SEASON_TABS:
            self.log.check_stop()
            if tab:
                # после «Получить награду» игра 3-5 с показывает «Поиск информации…» и анимацию награды
                # на весь экран (29.11 Hanniba) - ждём покоя и ищем вкладку до 3 раз
                pace = getattr(self.ctx, "pace", None)
                c = None
                for _ in range(3):
                    if pace:
                        pace.stable(self.rect(h), h, timeout=6.0)
                    c = self.phrase(self.words(g, h), (tab,))
                    if c:
                        break
                    self.log.sleep(1.5)
                if not c:
                    self.log(f"сборщик: {where} - вкладки «{tab}» нет")
                    continue
                if not self._dot_near(g, h, c[0][4], right=90):
                    self.log(f"сборщик: {where} - у вкладки «{tab}» нет красной точки, пропускаю")
                    continue
                if not self.click(c[0][1], c[0][2], f"{where}: вкладка «{tab}»", g, h, where, tab, "nav"):
                    continue
                self.log.sleep(1.0)
            for sub in range(4):                    # подвкладки слева (значки столбцом) - у каждой своя красная точка
                if sub:
                    self.log.sleep(1.0)
                claimed, prev_n, stuck = 0, None, 0
                for _ in range(15):
                    if getattr(self, "_bag_full", False):
                        break
                    # кнопки заданий - по оранжевому цвету (надпись бывает закрыта сообщением чата, 29.11);
                    # не нашли по цвету - по надписи
                    ob = self._orange_buttons(h, (0.645, 0.735), (0.10, 0.88))
                    if ob:
                        # то же задание всё ещё вверху с кнопкой - игра не дала забрать (сумка, перегруз...)
                        row = self._row_strip(h, ob[0][1])
                        if prev_n is not None and row is not None and prev_n.shape == row.shape and \
                                abs(row.astype(int) - prev_n.astype(int)).mean() < 6:
                            stuck += 1
                            if stuck >= 2:
                                self.log(f"сборщик: {where} - «Получить» не забирается (задание не уходит) - дальше не жму",
                                         level="warn")
                                break
                        else:
                            stuck = 0
                        prev_n = row
                        bx, by = ob[0]
                    else:
                        lines = self.words(g, h)
                        btn = [c for c in self.phrase(lines, ("получить",), exact=True, region=task_reg)
                               if not re.search(r"получить\s+наград", c[0])]
                        if not btn:
                            break
                        b = sorted(btn, key=lambda c: c[2])[0]          # верхнее
                        bx, by = b[1], b[2]
                    if not self.click(bx, by, f"{where}: «Получить» (задание)", g, h, where, "получить", "claim"):
                        break
                    claimed += 1
                    got += 1
                # «Получить награду» (уровни пропуска): после заданий - один раз; ещё - пока у кнопки красная точка
                for k in range(3):
                    if getattr(self, "_bag_full", False):
                        break
                    lines = self.words(g, h)
                    # мелкая надпись читается рвано («награду- л и ь») - ищем по слову «награду» внизу справа
                    r = self.phrase(lines, ("получить награду", "награду"),
                                    region=(x + w * 0.74, y + hh * 0.84, x + w * 0.88, y + hh))
                    if not r:
                        break
                    r = sorted(r, key=lambda c: -c[2])[0]
                    if not (k == 0 and claimed) and not self._dot_near(g, h, r[4], right=140):
                        break
                    rx0, _, rx1, _ = r[4]
                    cx = r[1] if r[3] == "получить награду" else rx0 - (rx1 - rx0) * 0.1   # прочитано одно «награду» - центр кнопки левее
                    if not self.click(cx, r[2], f"{where}: «Получить награду»", g, h, where, "получить награду", "claim"):
                        break
                    got += 1
                    self.log.sleep(1.0)
                if sub >= 3 or getattr(self, "_bag_full", False) or not self._season_subtab(g, h, where):
                    break
        return got

    def _season_subtab(self, g, h, where):
        """Сезонный пропуск: слева столбцом значки подвкладок (кадр 29.11 22:48, «Памятный миг» - их две). Нажать ту, у
        которой красная точка: точка у ЛЕВОГО ВЕРХНЕГО угла значка (1920: точка 67,340 -> центр значка 100,372). True - нажали."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        c = [(dx, dy) for dx, dy, _ in dots if dx < w * 0.075 and hh * 0.20 < dy < hh * 0.60]
        if not c:
            return False
        dx, dy = sorted(c, key=lambda p_: p_[1])[0]
        return bool(self.click(x + dx + w * 0.017, y + dy + hh * 0.030, f"{where}: подвкладка слева с красной точкой",
                               g, h, where, "подвкладка точка", "nav"))

    def _row_strip(self, h, cy):
        """Полоса с названием задания в строке кнопки (слева от неё) - чтобы понять, ушло ли задание."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return None
        import numpy as np
        a = np.asarray(a)
        H, W = a.shape[:2]
        r = int((cy - y) * H / hh)
        return a[max(0, r - H // 40):r + H // 40, int(W * 0.05):int(W * 0.55)]

    def _orange_buttons(self, h, xr, yr):
        """Оранжевые кнопки («Получить») в полосе окна: [(cx, cy)] сверху вниз. Строки, где >35% полосы оранжевые;
        соседние куски одной кнопки (надпись посередине) склеиваются."""
        import numpy as np
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return []
        a = np.asarray(a)
        H, W = a.shape[:2]
        x0, x1, y0, y1 = int(W * xr[0]), int(W * xr[1]), int(H * yr[0]), int(H * yr[1])
        st = a[y0:y1, x0:x1].astype(np.int16)
        R, G, B = st[..., 0], st[..., 1], st[..., 2]
        rows = np.where(((R > 200) & (G > 80) & (G < 175) & (B < 90)).mean(1) > 0.35)[0]
        grp = []
        for r in rows:
            if grp and r - grp[-1][-1] <= max(3, H // 25):   # половинки одной кнопки (надпись посередине)
                grp[-1].append(r)
            else:
                grp.append([r])
        sx, sy = w / W, hh / H
        return [(x + (x0 + x1) / 2 * sx, y + (y0 + (g[0] + g[-1]) / 2) * sy) for g in grp if len(g) >= H // 60]

    def _dot_near(self, g, h, box, right=120):
        """Красная точка у правого верхнего края кнопки (box - x0, y0, x1, y1 экрана)."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        x0, y0, x1, y1 = box
        return any(x0 - 20 <= x + dx <= x1 + right and y0 - 40 <= y + dy <= y1 + 15 for dx, dy, _ in dots)

    NEWS_Q = ("сегодня больше не показывать", "больше не показывать")

    def close_news(self, g, h, lines):
        """Окно новостей («Сведения о новых товарах…» + «Сегодня больше не показывать»): как в записи - галочка
        слева от надписи (закрывает окно на сегодня). True - нажали."""
        c = self.phrase(lines or [], self.NEWS_Q)
        if not c:
            return False
        self.click(c[0][4][0] - 12, c[0][2], "окно новостей - «Сегодня больше не показывать»", g, h,
                   "магазин", "сегодня больше не показывать", "nav")
        self.log.sleep(1.0)
        return True

    # ---------- память магазина: обновляется раз в сутки, лишний раз не открываем ----------
    SHOP_RESET_UTC = (6, 0)          # сутки магазина L2M начинаются в 06:00 UTC (config.ini [collector] shop_reset_utc = ЧЧ:ММ)

    def _shop_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "shop_memory.json")

    def _shop_reset_ts(self, now=None):
        """Время последнего обновления магазина (unix) - ближайшее 06:00 UTC (или из config.ini) в прошлом."""
        now = time.time() if now is None else now
        hh, mm = self.SHOP_RESET_UTC
        try:
            if getattr(self, "crew", None):                  # сверщик времени: по наблюдениям, иначе значение по умолчанию
                hh, mm = self.crew.time.reset_utc()
        except Exception:
            pass
        try:
            v = str(self.cfg.get("collector", "shop_reset_utc", fallback="")).strip() if getattr(self, "cfg", None) else ""
            if re.match(r"^\d{1,2}:\d{2}$", v):
                hh, mm = (int(q) for q in v.split(":"))
        except Exception:
            pass
        day = 86400
        r = (now // day) * day + hh * 3600 + mm * 60
        return r if r <= now else r - day

    def _shop_load(self):
        try:
            with open(self._shop_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, TypeError):
            return NickMap()

    def shop_done(self, nick, now=None):
        """True - магазин этого окна уже обработан после последнего обновления (всё куплено или покупать нечего)."""
        t = self._shop_load().get(nick, {}).get("done")
        return isinstance(t, (int, float)) and t >= self._shop_reset_ts(now)

    def shop_mark(self, nick, bought):
        d = self._shop_load()
        d[nick] = {"done": time.time(), "at": time.strftime("%Y-%m-%d %H:%M"), "bought": int(bought)}
        try:
            with open(self._shop_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    # ---------- прогон окна «за игровые сутки» (запуск окон из приложения: уже был - пропускаем) ----------
    def _days_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "collector_days.json")

    def _days_load(self):
        try:
            with open(self._days_path(), encoding="utf-8") as f:
                d = json.load(f)
            return NickMap(d) if isinstance(d, dict) else NickMap()
        except (OSError, ValueError, AttributeError):
            return NickMap()

    def day_done(self, g, nick):
        """Время прогона окна в текущие игровые сутки (строка «ЧЧ:ММ») или None. Сутки - с обновления игры, как у магазина.
        Ник - любым написанием («Мұха» = «Муха»): _days_load - NickMap."""
        t = (self._days_load().get(f"{g}|{nick}") or {}).get("done")
        if isinstance(t, (int, float)) and t >= self._shop_reset_ts():
            return time.strftime("%H:%M", time.localtime(t))
        return None

    def day_mark(self, g, nick):
        try:
            d = self._days_load()
            d[f"{g}|{nick}"] = {"done": time.time(), "at": time.strftime("%Y-%m-%d %H:%M")}
            with open(self._days_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def days_today(self):
        """{'игра|ник': 'ЧЧ:ММ'} - окна, прогнанные в текущие игровые сутки (для приложения)."""
        out = {}
        try:
            for k in self._days_load():
                g, _, nick = k.partition("|")
                t = self.day_done(g, nick)
                if t:
                    out[k] = t
        except Exception:
            pass
        return out

    def l2m_shop(self, h, nick):
        if self.shop_done(nick):
            self.log(f"сборщик: L2M {nick} - магазин уже обработан после обновления, не открываю")
            return 0
        self._shop_complete = False
        n = self._l2m_shop(h, nick)
        if n:
            self.packs_touch()                               # магазин продаёт карты - купили, значит есть что открывать
        if self._shop_complete:
            self.shop_mark(nick, n)
            try:                                             # наблюдение для сверщика: товар был (купили) / всё уже продано
                if getattr(self, "crew", None):
                    self.crew.time.add(nick, "bought" if n else "sold")
            except Exception:
                pass
        return n

    def _l2m_shop(self, h, nick):
        """Магазин L2M по записи показом 29.11: значок вверху -> (окно новостей: «Сегодня больше не показывать») ->
        «Адены» -> в каждом подразделе из записи «Купить все» -> «Купить». Отметки в окне «Купить все» - ваш набор
        в игре, агент их НЕ меняет. Платит только адена: проверка цены и вкладки, реальные деньги - «Отмена»."""
        g = "l2m"
        x, y, w, hh = self.rect(h)
        ix, iy = L2M_SHOP_ICON
        if not self.click(x + w * ix / 1920, y + hh * iy / 1080, f"L2M {nick}: значок магазина (верхняя панель)",
                          g, h, "магазин", "значок магазина", "nav"):
            return 0
        lines, t = None, ""
        for _ in range(int(4 * self._k(h)) + 2):
            lines = self.words(g, h)
            t = self.full_text(lines)
            if "магазин алмазов" in t or "больше не показывать" in t:
                break
            self.log.sleep(1.0)
        else:
            self.trace("магазин_не_открылся", lines, lossless=True)
            self.log(f"сборщик: L2M {nick} - магазин не открылся (значок вверху)", level="warn")
            return 0
        # окно новостей подгружается на 1-2 с позже самого магазина (29.11 Hanniba): ждём, пока экран успокоится
        pace = getattr(self.ctx, "pace", None)
        if pace:
            pace.stable(self.rect(h), h, timeout=4.0)
        tab_ok = False
        for _ in range(3):
            lines = self.words(g, h)
            if self.close_news(g, h, lines):
                continue
            if self.tab(g, h, "адены"):
                tab_ok = True
                break
            self.log.sleep(1.0)
        if not tab_ok:
            self.trace("нет_вкладки_адены", self.words(g, h), lossless=True)
            self.log(f"сборщик: L2M {nick} - вкладку «Адены» не нашёл (след сохранён)", level="warn")
            self.back(g, h, 3)
            return 0
        bought = 0
        sub_ok = 0                                      # подразделы, где исход ясен: куплено или уже всё куплено
        for key, name in L2M_SHOP_SUBS:
            self.log.check_stop()
            lines = self.words(g, h)
            t = self.full_text(lines)
            if not any(k in t for k, _ in L2M_SHOP_SUBS):  # не та вкладка - ничего не покупаем
                self.log(f"сборщик: L2M {nick} - это не вкладка «Адены» (нет её подразделов) - не покупаю", level="warn")
                break
            c = self.phrase(lines, (key,), region=(x + w * 0.83, y, x + w, y + hh))
            if not c:
                self.log(f"сборщик: L2M {nick} - подраздел «{name}» не найден")
                continue
            if not self.click(c[0][1], c[0][2], f"L2M {nick} магазин: «{name}»", g, h, "магазин", name.lower(), "nav"):
                continue
            self.log.sleep(1.0)
            b = self.phrase(self.words(g, h), ("купить все", "купить всё"))
            if not b:
                self.log(f"сборщик: L2M {nick} «{name}»: кнопки «Купить все» нет")
                continue
            b = sorted(b, key=lambda c: -c[2])[0]
            if not self.click(b[1], b[2], f"L2M {nick} «{name}»: «Купить все»", g, h, "магазин",
                              f"купить все ({name.lower()})", "nav"):
                continue
            self.log.sleep(1.0)
            if "цена" not in self.full_text(self.words(g, h)):
                self.log(f"сборщик: L2M {nick} «{name}»: окна покупки нет - видимо, всё уже куплено")
                self.stats.setdefault("paid", []).append(f"L2M {nick}: {name} - уже всё куплено")
                sub_ok += 1
                continue
            if self._buy_disabled(g, h):
                # 29.11 19:36: всё уже куплено - окно «Купить все» всё равно открывается, но «Купить» серая (список без отметок)
                self.log(f"сборщик: L2M {nick} «{name}»: кнопка «Купить» серая - всё уже куплено")
                self.stats.setdefault("paid", []).append(f"L2M {nick}: {name} - уже всё куплено")
                cancel = self.phrase(self.words(g, h), CANCEL, exact=True)
                if cancel:
                    self.click(cancel[0][1], cancel[0][2], f"L2M {nick} «{name}»: окно «Купить все» - «Отмена»")
                else:
                    self.esc()
                sub_ok += 1
                continue
            # цена может не прочитаться (цифры золотом на тёмном): проверка - это окно «Купить все» с «Цена»,
            # вкладка «Адены» проверена выше, реальных денег нет (их проверяет confirm_paid)
            if self.confirm_paid(g, h, f"L2M {nick}: {name} за адены", 0, "купить", ("цена",), need=("купить все", "цена")):
                bought += 1
                if not getattr(self, "_bag_full", False):      # при полной сумке покупка могла не пройти - не отмечаем
                    sub_ok += 1
            elif getattr(self, "_paid_why", "") == "no_button" and not getattr(self, "_bag_full", False):
                # окно «Купить все» открылось, но «Купить» нет/серая - всё уже куплено (30.11: Мұха не попадал в память)
                self.log(f"сборщик: L2M {nick} «{name}»: «Купить» недоступна - считаю, что всё куплено")
                sub_ok += 1
        self._shop_complete = sub_ok == len(L2M_SHOP_SUBS)
        self.back(g, h, 3)                              # стрелка выхода - в мир
        return bought

    def _buy_disabled(self, g, h):
        """В окне «Купить все» кнопка «Купить» серая: покупать нечего (всё куплено, лимит дня исчерпан)."""
        b = self.phrase(self.words(g, h), ("купить",), exact=True)
        return bool(b) and not self.active(b[0][4])

    def paid_l2m(self, h, nick, only=None, lines=None):
        g = "l2m"
        if self.on(g, "shop") and only in (None, "магазин") and self.go(g, h, "магазин", lines=lines if only else None):
            if self.tab(g, h, "адены"):
                c = self.phrase(self.words(g, h), ("купить все", "купить всё"))
                if c:
                    if self.click(c[0][1], c[0][2], f"L2M {nick} магазин: открыть «Купить все» (адены)", g, h, "магазин", "купить все", "nav"):
                        self.confirm_paid(g, h, f"L2M {nick}: покупка за адены", 1_000_000, "купить", ("цена",))
            self.back(g, h, 2)

    # ---------- одно окно ----------
    SLEEP = {"rf": ["rf_sleep", "rf_done"], "vampir": ["v_sleep", "economy"], "l2m": []}   # L2M спит тёмным экраном

    def asleep_text(self, g, h):
        return is_sleep_text(self.full_text(self.words(g, h)))

    def wake(self, g, h):
        """Общий wake (тёмный экран) + спящие экраны, которые не тёмные: узнаём по картинкам и по тексту «Проведите…»."""
        for att in range(3):
            if self.r.wake(g, h):
                continue
            if self.quick_world(g, h):
                return                                      # проснулось и виден мир - дальше не проверяем
            gd = self.r.games[g]
            names = [n for n in self.SLEEP[g] if n in gd.anchors]
            n, _ = gd.detect(self.ctx.grab(), self.win, h, names) if names else (None, 0)
            if n or self.asleep_text(g, h):
                self.r.wake(g, h, force=True)
                continue
            return
        if self.asleep_text(g, h):
            shot = self.log.shot(self.ctx.grab(), f"collector_wake_{g}")
            self.log(f"сборщик: {TITLE[g]} окно не просыпается - снимок", level="warn", shot=shot)

    def _diamonds_after(self, g, h, nick):
        """Конец сбора по окну: прочитать алмазы и отправить число в приложение (как «Обновить алмазы»). Не вышло -
        не сбой сбора: следующее чтение алмазов подхватит."""
        try:
            line = self.r.read_diamond_for(g, h, nick)
            if line and ("не прочитано" in line or "НЕ РАСПОЗНАНО" in line):
                # 29.11 18:08: после алхимии панель алмазов ещё не видна (анимация выхода) - выходим ещё раз и читаем снова
                self.log("сборщик: панель алмазов не видна - выхожу в мир ещё раз и читаю снова")
                self.back(g, h, 4)
                self.log.sleep(3.0)
                line = self.r.read_diamond_for(g, h, nick) or line
            if line:
                self.log(("сборщик: " + line.replace(" | ", " ").split(' {"')[0]),
                         level="info" if "отправлено:" in line else "warn")
        except Exception as e:
            if e.__class__.__name__ == "Stopped":
                raise
            self.log(f"сборщик: {TITLE[g]} {nick} - алмазы после сбора не прочитаны ({e!r})", level="warn")

    def _claim_section(self, g, h, nick, label, lines):
        """Зайти в раздел меню и забрать (по виду раздела). 0 - не зашли / забирать нечего."""
        got = 0
        if self.go(g, h, label, lines=lines):        # тот же снимок меню, где нашли точку
            before = got
            if g == "vampir" and label == "достижения":
                got += self.tabs_claim_all(g, h, f"{TITLE[g]} «{label}»")
            elif g == "vampir" and label == "портреты":
                got += self.vampir_portraits(h, nick)
            elif g == "l2m" and label == "бонусы":
                got += self.side_tabs_claim(g, h, f"{TITLE[g]} «{label}»")
            elif g == "l2m" and label == "сезонный":
                got += self.season_claim(g, h, f"{TITLE[g]} «{label}»")
            elif g == "l2m" and label == "аукцион":
                got += self.auction_claim(g, h, f"{TITLE[g]} «{label}»")
            elif g == "l2m" and label == "почта":
                got += self.claim_all_button(g, h, f"{TITLE[g]} «{label}»", "почта")
            else:
                got += self.crawl(g, h, f"{TITLE[g]} «{label}»")
            if got > before:
                self.packs_touch()                       # что-то получили (почта, пропуск, бонусы...) - там могли быть карты/души
            if got == before and not getattr(self, "_bag_full", False):   # места нет - это не «игра изменилась»
                self.zero_in_dotted(g, h, nick, label)
        return got

    # ---------- место в сумке: «занято/ёмкость» под вкладкой «Все» (кадр 29.11: 128/128) ----------
    def _bag_count(self, h):
        """(занято, ёмкость) или None. Сумка должна быть открыта."""
        try:
            lines = self.words("l2m", h, region=(0.74, 0.16, 0.83, 0.24), fast=True)
            m = re.search(r"(\d{1,3})\s*/\s*(\d{2,3})", self.full_text(lines))
            if m and int(m.group(2)) >= 50 and int(m.group(1)) <= int(m.group(2)):
                return int(m.group(1)), int(m.group(2))
        except Exception as e:
            if e.__class__.__name__ == "Stopped":
                raise
        return None

    def _bag_state_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "bag_state.json")

    def _bag_state(self):
        try:
            with open(self._bag_state_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, AttributeError, TypeError):
            return NickMap()

    def _bag_state_put(self, nick, **kw):
        try:
            st = self._bag_state()
            e = st.setdefault(nick, {})
            e.update(kw)
            e["at"] = time.strftime("%Y-%m-%d %H:%M")
            with open(self._bag_state_path(), "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _bag_tight(self, nick):
        """В прошлый раз сумка была забита (мало места или награды упирались в неё) - карты и души открываем первыми."""
        e = self._bag_state().get(nick) or {}
        if e.get("full_hit"):
            return True
        used, cap = e.get("used"), e.get("cap")
        return bool(used is not None and cap and cap - used <= 3)

    # ---------- память карт/душ: уже всё открыли - пока ничего нового не получали, сумку не ищем ----------
    def _packs_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "packs_memory.json")

    def _packs_load(self):
        try:
            with open(self._packs_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, AttributeError, TypeError):
            return NickMap()

    def packs_mark(self, nick, words):
        """Поиск в сумке закончился пустым: карт/душ (words) нет. Действует до новой выдачи и до конца игровых суток."""
        d = self._packs_load()
        cur = d.get(nick, {})
        have = set(cur.get("words", [])) if self._packs_fresh(cur) else set()
        have |= {w.lower() for w in words}
        d[nick] = dict(cur if self._packs_fresh(cur) else {}, done=time.time(), at=time.strftime("%Y-%m-%d %H:%M"),
                       words=sorted(have))
        try:
            with open(self._packs_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
        self._packs_dirty = False

    def _packs_fresh(self, rec):
        t = (rec or {}).get("done")
        return isinstance(t, (int, float)) and t >= self._shop_reset_ts()

    def alch_short_mark(self, nick):
        """Алхимия не нашла материала: запоминаем до новой выдачи (почта/пропуск/магазин/открытые карты) и до конца суток."""
        if getattr(self, "only", None) and self.only[1] != "morning":
            return
        try:
            d = self._packs_load()
            rec = d.get(nick, {}) if self._packs_fresh(d.get(nick, {})) else {}
            rec["alch_short"] = time.time()
            rec.setdefault("done", time.time())
            d[nick] = rec
            with open(self._packs_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _alch_short_clear(self, nick):
        try:
            d = self._packs_load()
            if nick in d and "alch_short" in d[nick]:
                d[nick].pop("alch_short")
                with open(self._packs_path(), "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    ALCH_SHORT_MEMORY = False        # 30.11 (ваш ответ): предметы для алхимии падают с мобов, пока окно качается - память не годится

    def alch_skip(self, nick):
        if not self.ALCH_SHORT_MEMORY:
            return False
        only = getattr(self, "only", None)
        if getattr(self, "_packs_dirty", False) or (only and only[1] not in ("morning",)):
            return False
        try:
            rec = self._packs_load().get(nick, {})
            t = rec.get("alch_short")
            return isinstance(t, (int, float)) and t >= self._shop_reset_ts()
        except Exception:
            return False

    def packs_touch(self):
        """Получили что-то новое: пометка «всё открыто» снимается сразу и в файле (если прогон оборвётся до открытия)."""
        self._packs_dirty = True
        try:
            nick = getattr(self, "_nick", None)
            d = self._packs_load()
            if nick and nick in d:
                d.pop(nick)
                with open(self._packs_path(), "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def packs_clean(self, nick, words):
        """True - в эти игровые сутки карты/души (words) уже все открыты и после этого ничего не получали."""
        only = getattr(self, "only", None)
        if getattr(self, "_packs_dirty", False) or (only and only[1] != "morning"):   # «утренний прогон» - обычный, с памятью
            return False
        try:
            rec = self._packs_load().get(nick, {})
            if time.time() - (rec.get("done") or 0) > TUNING["packs_ttl_h"] * 3600:
                return False                       # метка устарела: новые карты/души падают во время кача
            return self._packs_fresh(rec) and {w.lower() for w in words} <= set(rec.get("words", []))
        except Exception:
            return False

    def _open_packs(self, g, h, nick):
        """Карты и души из сумки (одним заходом: сначала карты, потом души - поиск в том же поле). 0 - навыки выключены."""
        if not (self.on(g, "cards") or self.on(g, "souls")):
            return 0
        self.close_menu(g, h)
        self.back(g, h, 3)
        items = tuple(it for sk, it in (("cards", self.CARDS), ("souls", self.SOULS)) if self.on(g, sk))
        if self.packs_clean(nick, tuple(w for w, _ in items)):
            self.log(f"сборщик: L2M {nick} - карты и души уже открыты, новых не получали - сумку не ищу")
            return 0
        got = self._cards_safe(h, nick, items)
        if got:
            self._alch_short_clear(nick)                   # открыли карты/души - могли выпасть вещи для алхимии
        self._packs_dirty = False                          # поиск прошёл (пометка «чисто» ставится внутри, если всё кончилось)
        return got

    def _claim_again(self, g, h, nick, labels):
        """Второй заход после освобождения места (карты/души/алхимия): разделы, где сумка кончилась. Один раз -
        если места снова нет, не крутимся: в сводку про сумку остаётся. Не открылось меню - один повторный заход
        (29.11 22:36: «сезонный» с красной точкой так и остался несобранным)."""
        got = 0
        self._bag_full = False
        self.log(f"сборщик: L2M {nick} - добираю разделы, где не хватило места: {', '.join(labels)}")
        pending = list(labels)
        for attempt in range(2):
            self.back(g, h, 4 if attempt else 3)
            lines = self.open_menu(g, h)
            done_now = []
            for label in pending:
                self.log.check_stop()
                if lines is None or getattr(self, "_bag_full", False):
                    break
                try:
                    got += self._claim_section(g, h, nick, label, lines)
                except SectionStop:
                    self.log(f"сборщик: {TITLE[g]} {nick} «{label}» - закончили по вашему ответу")
                done_now.append(label)
                if label != pending[-1]:
                    self.back(g, h, 3, to_menu=True)
                    lines = self.menu_open(g, h) or self.open_menu(g, h)
            pending = [l for l in pending if l not in done_now]
            if not pending or getattr(self, "_bag_full", False):
                break
            self.log(f"сборщик: L2M {nick} - не добрал {', '.join(pending)}: меню не открылось - пробую ещё раз", level="warn")
        if pending:
            self.log(f"сборщик: L2M {nick} - не добрал: {', '.join(pending)} (меню не открылось или снова нет места)",
                     level="warn")
        elif not getattr(self, "_bag_full", False):        # места хватило - предупреждение про сумку снимаем
            notes = self.stats.get("notes", [])
            self.stats["notes"] = [n for n in notes if not (n.startswith("🎒") and nick in n)]
            self.log(f"сборщик: L2M {nick} - место освободилось, пропущенное забрано")
        return got

    def one(self, g, h, nick):
        self.cur_h = h                                 # для нажатий без явного окна (закрыть, ОК)
        self._bag_full, self._nick = False, nick
        self._packs_dirty = False
        self._bag_free = None                          # свободных клеток по последнему чтению сумки (None - не знаем)
        self._menu_up = False
        self.stats.setdefault(g, {"ok": 0, "all": 0, "got": 0})
        self.stats[g]["all"] += 1
        try:
            # 29.11: окно осталось на результате алхимии - сначала довести его (тёмная анимация похожа на сон)
            if g == "l2m" and not self._alch_stuck(h):
                self.wake(g, h)
                self._alch_stuck(h)
            elif g != "l2m":
                self.wake(g, h)
            self.back(g, h, 4)                       # остался открытым раздел/окно - сначала в мир
            got = 0
            self._draw_done = False
            done = set()
            if g == "l2m" and not getattr(self, "only", None) and (self.on(g, "cards") or self.on(g, "souls")) \
                    and self._bag_tight(nick):
                # 29.11 23:12: в прошлый раз сумка была забита - сначала карты и души (освобождают место), потом магазин и разделы
                self.log(f"сборщик: L2M {nick} - сумка в прошлый раз была почти полна: сначала карты и души")
                got += self._open_packs(g, h, nick)
            if g == "l2m" and self.on(g, "shop"):
                try:
                    self.l2m_shop(h, nick)
                except SectionStop:
                    self.log(f"сборщик: L2M {nick} магазин - закончили по вашему ответу")
                    self.back(g, h, 3)
                only = getattr(self, "only", None)
                if only and only[1] == "shop":            # проверка одного навыка - остальное не трогаем
                    self.stats[g]["ok"] += 1
                    return
            only = getattr(self, "only", None)
            if g == "l2m" and only and only[1] == "alchemy":
                try:
                    got += self.l2m_alchemy(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
                self.stats[g]["ok"] += 1
                return
            if g == "rf" and only and only[1] == "dismantle":      # проверка одного навыка из трея
                got += self.rf_dismantle(h, nick)
                self.stats[g]["ok"] += 1
                return
            if g == "vampir" and only and only[1] in ("chests", "dismantle"):   # проверка одного навыка из трея
                got += self.vampir_bag(h, nick)
                self.stats[g]["ok"] += 1
                return
            if g == "l2m" and only and only[1] in ("cards", "souls"):   # проверка одного навыка
                got += self._cards_safe(h, nick, (self.CARDS,) if only[1] == "cards" else (self.SOULS,))
                self.stats[g]["ok"] += 1
                return
            if g == "rf":
                if self.on("rf", "events"):
                    got += self.rf_event_bar(h, nick)
                done.add("событие")
            starved = []                                    # разделы, где не хватило места в сумке
            lines = self.open_menu(g, h)
            todo = self.dotted(g, h, lines) if lines else []
            self.log(f"сборщик: {TITLE[g]} {nick} - красные точки в меню: {', '.join(todo) or 'нет'}")
            if lines and not todo and (getattr(self, "only", None) or self.mode == "learn"):
                # разбор «точек нет»: полный снимок меню + что прочитано (подписи) и что найдено (точки)
                want = tuple(l for l in VISIT[g] + PAID[g] if self.label_on(g, l))
                seen = [(c[3], int(c[1]), int(c[2])) for c in self.phrase(lines, want)]
                x, y, w, hh = self.rect(h)
                a = self.ctx.grab().crop(x, y, w, hh)
                dots = [(int(dx), int(dy)) for dx, dy, _ in (reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else [])]
                self.trace("меню_без_точек", lines, lossless=True)
                self.log(f"сборщик: разбор меню - ищу {want}, подписи прочитаны: {seen or 'ни одной'}; "
                         f"красные точки (в окне): {dots[:12]}", level="warn")
            can_free = g == "l2m" and (self.on(g, "cards") or self.on(g, "souls") or self.on(g, "alchemy"))
            for label in todo:
                self.log.check_stop()
                if label in done:
                    continue
                if can_free and getattr(self, "_bag_full", False):
                    # 29.11 (ваше правило): сумка полна - не ходим по остальным разделам впустую, сразу освобождаем место
                    rest = [l for l in todo if l not in done and l not in starved]
                    starved.extend(rest)
                    self.log(f"сборщик: L2M {nick} - сумка полна: остальные разделы ({', '.join(rest)}) отложены, "
                             "сначала освобождаю место")
                    break
                done.add(label)
                try:
                    if label in PAID[g]:                       # меню уже открыто - сценарий жмёт значок в нём
                        getattr(self, f"paid_{g}")(h, nick, only=label, lines=lines)
                        continue
                    got += self._claim_section(g, h, nick, label, lines)
                except SectionStop:
                    self.log(f"сборщик: {TITLE[g]} {nick} «{label}» - закончили по вашему ответу")
                if getattr(self, "_bag_full", False) and label not in starved:
                    starved.append(label)                   # сумка кончилась на этом разделе - вернёмся после освобождения места
                if not [l for l in todo if l not in done]:
                    break                                   # разделов больше нет - меню заново не открываем
                if can_free and getattr(self, "_bag_full", False):
                    continue                                # следующий проход цикла отложит остальное; меню не листаем
                self.back(g, h, 3, to_menu=True)
                lines = self.menu_open(g, h) or self.open_menu(g, h)   # следующий раздел - из меню (свежий снимок)
                if lines is None:
                    break
            # 29.11 (ваше правило): «нет места в сумке» - не бросаем, а открываем карты/души и гоняем алхимию (освобождает
            # места), потом добираем разделы, где места не хватило
            if g == "l2m" and getattr(self, "_bag_full", False) and (
                    self.on(g, "cards") or self.on(g, "souls") or self.on(g, "alchemy")):
                self.log(f"сборщик: L2M {nick} - сумка полна: сначала карты/души и алхимия (освободят место), "
                         "потом доберу пропущенное")
                self.close_menu(g, h)
                self.back(g, h, 3)
                # флаг снимаем ПОСЛЕ выхода в мир: на открытом разделе (сезонный, аукцион) постоянно висит текст
                # «сумка переполнена» и тут же поднимал флаг снова - карты, души и алхимия пропускались (29.11 18:56)
                self._bag_full = False
                recovering = True
            else:
                recovering = False
            # карты - последними: в бонусах и сезонном пропуске их тоже дают (так открываются за один проход)
            def _alch_run():
                try:
                    return self.l2m_alchemy(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
                    return 0
            # 29.11 22:21 (ваш ответ): при ПОЛНОМ инвентаре алхимию начать нельзя, души и карты работают всегда -
            # сначала они (место), потом алхимия, потом добор разделов
            if g == "l2m":
                got += self._open_packs(g, h, nick)
            if g == "l2m" and self.on(g, "alchemy"):
                got += _alch_run()
            if g == "l2m" and recovering and starved:
                again = self._claim_again(g, h, nick, starved)
                got += again
                if again:                                   # добранное (почта, бонусы, пропуск) тоже даёт карты и души - открываем
                    got += self._open_packs(g, h, nick)
            if g == "l2m" and recovering and self.on(g, "shop") and not self.shop_done(nick) \
                    and not getattr(self, "_bag_full", False):
                # 29.11 23:00: магазин шёл при полной сумке - покупки не прошли и не отмечены; место освободили - повторяем
                self.log(f"сборщик: L2M {nick} - место освободилось: повторяю магазин (покупки при полной сумке не прошли)")
                try:
                    self.close_menu(g, h)
                    self.back(g, h, 4)
                    got += self.l2m_shop(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
            if g == "l2m":
                self._bag_state_put(nick, full_hit=bool(recovering))
            if g == "rf" and not (only and only[1] not in ("morning",)):
                try:
                    got += self.rf_dismantle(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
                except Exception as e:
                    if e.__class__.__name__ == "Stopped":
                        raise
                    self.log(f"сборщик: RF {nick} - инвентарь: сбой {e!r}", level="warn")
            if g == "vampir" and not (only and only[1] not in ("morning",)):
                try:
                    got += self.vampir_bag(h, nick)
                except SectionStop:
                    self.back(g, h, 3)
                except Exception as e:
                    if e.__class__.__name__ == "Stopped":
                        raise
                    self.log(f"сборщик: Vampir {nick} - сумка: сбой {e!r}", level="warn")
            try:                                            # панель алмазов видна только в мире - выходим из меню/раздела
                self.close_menu(g, h)
                self.back(g, h, 4)
            except Exception as e:
                if e.__class__.__name__ == "Stopped":
                    raise
            only_ = getattr(self, "only", None)
            if not (only_ and only_[1] != "morning"):        # проверка одного навыка - алмазы не читаем
                self._diamonds_after(g, h, nick)             # алмазы окна - в таблицу (аукцион и награды их меняют)
            self.stats[g]["got"] += got
            self.stats[g]["ok"] += 1
            if not getattr(self, "only", None) or self.only[1] == "morning":
                self.day_mark(g, nick)                      # окно прогнано в эти игровые сутки
            self.log(f"сборщик: {TITLE[g]} {nick} - готово, нажато «получить/забрать»: {got}")
        except Exception as e:
            if e.__class__.__name__ == "Stopped":
                raise
            shot = self.log.shot(self.ctx.grab(), f"collector_fail_{g}")
            self.log(f"сборщик: {TITLE[g]} {nick} - ошибка {e!r}", level="error", shot=shot)
            self.stats.setdefault("notes", []).append(f"{TITLE[g]} {nick}: ошибка, снимок в журнале")
        finally:
            self.close_menu(g, h)
            self.back(g, h, 4)
            only_ = getattr(self, "only", None)
            if not (only_ and only_[1] != "morning"):    # проверка одного навыка из трея: окно оставляем как есть (30.11)
                try:
                    if g == "l2m":
                        self.r.l2m_sleep_if_awake(h)     # L2M: сразу режим экономии энергии (проверка темноты внутри)
                    else:
                        self.r.settle_window(g, h)       # RF/Vampir: обычным путём агента - расписание/поддержка + сон
                except Exception as e:
                    if e.__class__.__name__ == "Stopped":
                        raise
                    self.log(f"сборщик: окно {h} не уложено ({e!r})", level="warn")

    # ---------- Офлайн-кач: отправить окна в офлайн самому (кнопки - по вашим скриншотам) ----------
    # RF: меню ≡ -> «Вне сети» -> окно «Выйти из игры?» (время «Время режима вне игры 12:56:24») -> «Режим вне игры»
    # Vampir: кнопка «Автономный режим» -> окно («Осталось 4 ч. 54 мин.») -> «Включить автономный режим»
    # L2M: экран экономии энергии («Осталось 9 ч. 18 мин.») -> «Игра без подключения к сети» (+ подтверждение)
    # НИКОГДА не жмём «Да»/«Выход»/«Выйти» - только эти точные надписи; пока навык учится - каждое нажатие на ваше одобрение.
    OFF_OPEN = {"rf": ("вне сети",), "vampir": ("автономный режим",), "l2m": ("игра без подключения к сети",)}
    OFF_GO = {"rf": ("режим вне игры",), "vampir": ("включить автономный режим",), "l2m": ("игра без подключения к сети",)}
    OFF_DIALOG = {"rf": ("выйти из игры",), "vampir": ("автономн",), "l2m": ("без подключения",)}
    # последнее подтверждение (по записям показом 28.11): RF - «Начать сейчас» в окне «Скоро начнется режим вне игры!»
    OFF_CONFIRM = {"rf": ("начать сейчас",), "vampir": ("подтвердить", "ок", "ok"), "l2m": ("ок", "ok", "подтвердить")}

    def _left_from(self, lines):
        from .offline import OfflineWatch
        return OfflineWatch.parse_left(OfflineWatch, self.full_text(lines))

    def _k(self, h):
        pace = getattr(self.ctx, "pace", None)
        return pace.factor(h) if pace else 1.0

    def send_offline(self, g, h, nick, offline_set):
        """Одно окно - в офлайн. True - окно закрылось (игра ушла фармить без окна), офлайн записан с точным временем."""
        where = f"{TITLE[g]} офлайн"
        self.cur_h = h
        # из сна НЕ будим (так показано в записях): кнопки офлайна есть прямо на экране сна.
        # Но окно - на передний план (без пробуждения): иначе читаем то, что лежит поверх игры
        if not self.win.activate(h):
            self.log(f"сборщик: {TITLE[g]} {nick} - окно не вышло на передний план, офлайн пропускаю", level="warn")
            return False
        self.log.sleep(0.4)
        x, y, w, hh = self.rect(h)
        lines = []
        if g == "l2m":
            self.r.l2m_sleep_if_awake(h)                 # кнопка - на экране экономии энергии (спящее не трогаем)
            lines = self.words(g, h)
        elif g == "vampir":
            lines = self.words(g, h)
        if g == "rf":
            # RF: крестик окна (как в записи) - игра перехватывает закрытие и спрашивает «Выйти из игры?»
            self.log(f"сборщик: RF {nick} - крестик окна → жду вопрос «Выйти из игры?»")
            # именно НАЖАТИЕ крестика (как в записи): на системную команду «закрыть» игра закрывается без вопроса
            # (28.11 RF Hanniba так закрылась). Место крестика - по записи: 34 px от правого края рамки, 18 px от верха
            self.click(x + w - 34, y + 18, f"RF {nick}: крестик окна (офлайн)", g, h, where, "крестик окна", "offline")
            dlg0 = None
            for _ in range(int(6 * self._k(h)) + 4):
                self.log.sleep(1.0)
                if not self.win.exists(h):
                    break
                dlg0 = self.words(g, h)
                if self.phrase(dlg0, self.OFF_GO[g], exact=True):
                    break
            if not self.win.exists(h):
                self.log(f"сборщик: RF {nick} - окно закрылось БЕЗ вопроса про режим вне игры (офлайн не включён) - "
                         "агент перезапустит окно по расписанию", level="error")
                self.notify(f"⚠️ RF {nick}: окно закрылось без режима вне игры - офлайн не включён")
                return False
            if not (dlg0 and self.phrase(dlg0, self.OFF_GO[g], exact=True)):
                self.trace("нет_режим_вне_игры", dlg0 or [])
                self.log(f"сборщик: RF {nick} - после крестика нет «Режим вне игры» (след сохранён)", level="warn")
                return False
            lines = dlg0
        hit = [] if g == "rf" else self.phrase(lines, self.OFF_OPEN[g], exact=True)
        if g != "rf" and not hit:
            self.trace(f"нет_{self.OFF_OPEN[g][0]}", lines)
            self.log(f"сборщик: {TITLE[g]} {nick} - кнопку «{self.OFF_OPEN[g][0]}» не нашёл (след сохранён)", level="warn")
            return False
        dy = ICON_DY[g] * hh if g == "rf" else 0          # в меню RF жмём значок над подписью
        if g != "rf" and not self.click(hit[0][1], hit[0][2] - dy, f"{TITLE[g]} {nick}: «{self.OFF_OPEN[g][0]}»", g, h, where,
                          self.OFF_OPEN[g][0], "offline"):
            self.back(g, h, 3)
            return False
        left, dlg = None, None
        for i in range(6):                                 # окно офлайна (и время в нём)
            if g == "rf" and i == 0:
                dlg = lines                                # у RF окно уже открыто крестиком
            else:
                self.log.sleep(0.8)
                dlg = self.words(g, h)
            txt = self.full_text(dlg)
            if any(k in txt for k in self.OFF_DIALOG[g]):
                left = self._left_from(dlg) or left
                if left:
                    break
        if g == "l2m" and left is None:
            left = self._left_from(lines)                  # у L2M время - на самом экране экономии
        # L2M: кнопка одна и та же (уже нажата) - дальше только возможное подтверждение
        go = None if g == "l2m" else self.phrase(dlg or [], self.OFF_GO[g], exact=True)
        if go:
            go = sorted(go, key=lambda c: -c[2])[0]        # кнопка внизу окна, а не текст в описании
            if not self.click(go[1], go[2], f"{TITLE[g]} {nick}: «{self.OFF_GO[g][0]}»"
                              + (f" (запас {left // 60} ч {left % 60} мин)" if left else ""), g, h, where,
                              self.OFF_GO[g][0], "offline"):
                self.back(g, h, 3)
                return False
        # подтверждение (если игра спросит): только «Подтвердить/ОК», и только в окне про офлайн
        for _ in range(int(4 * self._k(h)) + 2):
            self.log.sleep(1.0)
            if not self.win.exists(h):
                break
            l2 = self.words(g, h)
            t2 = self.full_text(l2)
            conf = self.phrase(l2, self.OFF_CONFIRM[g], exact=True)
            if conf and any(k in t2 for k in self.OFF_DIALOG[g] + ("вне игры", "офлайн", "автономн")):
                c = sorted(conf, key=lambda c: -c[2])[0]  # кнопка внизу окна
                self.click(c[1], c[2], f"{TITLE[g]} {nick}: «{self.OFF_CONFIRM[g][0]}» - подтверждаю уход в офлайн",
                           g, h, where, "подтвердить офлайн", "offline")
        t0 = time.time()
        while time.time() - t0 < 40 and self.win.exists(h):
            self.log.sleep(1.0)
        if self.win.exists(h):
            shot = self.log.shot(self.ctx.grab(), f"offline_not_closed_{g}")
            self.log(f"сборщик: {TITLE[g]} {nick} - окно не закрылось после ухода в офлайн - снимок", level="warn", shot=shot)
            return False
        offline_set(g, nick, left)
        self.log(f"сборщик: {TITLE[g]} {nick} - ушёл в офлайн" + (f" на {left // 60} ч {left % 60} мин" if left else ""))
        return True

    # шаги, без которых окно не уйдёт в офлайн (подтверждение у Vampir - не всегда): по расписанию ночью
    # отвечать некому - если хоть один не выучен (2 ваших «да»), окно не трогаем вовсе, а не бросаем на полпути
    OFF_NEED = {"l2m": ("игра без подключения к сети", "подтвердить офлайн"),
                "vampir": ("автономный режим", "включить автономный режим"),
                "rf": ("крестик окна", "режим вне игры", "подтвердить офлайн")}

    def offline_unlearned(self, g):
        m = self.mem()
        return [lb for lb in self.OFF_NEED[g] if not self.learned(m.get(f"{g}|{TITLE[g]} офлайн|{lb}"))]

    def send_offline_all(self, offline_set, accounts, only=None, pick=None, unattended=False):
        """Все открытые окна - в офлайн по очереди (RF, Vampir, L2M в порядке очереди). accounts: g -> [(ник, окно)]."""
        lv = self.level()
        self.mode = "auto" if lv == "auto" or unattended else "learn"   # по расписанию - без вопросов
        self.tracing = lv != "auto"
        self.stats = {}
        done, fail, notopen, unlearned = [], [], [], []
        if pick:                                          # выбранные аккаунты (кнопка в строке / правило расписания)
            want = {(g, n) for g, n in pick}
            have = {(g, n) for g in accounts for n, _ in accounts[g]}
            notopen = [f"{TITLE.get(g, g)} {n}" for g, n in pick if (g, n) not in have]
            accounts = {g: [(n, h) for n, h in accounts.get(g, []) if (g, n) in want] for g in accounts}
        if not any(accounts.get(g) for g in GAMES_ORDER) and not notopen:
            self.log("офлайн-кач: открытых окон включённых аккаунтов нет - отправлять нечего")
            self.offline_last = {"at": time.strftime("%H:%M"), "text": "открытых окон не было"}
            self.notify("💤 Офлайн-кач: открытых окон нет - отправлять нечего")
            return 0, 0, "открытых окон нет"
        self.log("=== ОФЛАЙН-КАЧ: отправляю окна в офлайн ===")
        if only:                                          # проверка на одном окне (трей), с плёнкой
            og, onick = only
            accounts = {og: [(n, h) for n, h in accounts.get(og, []) if onick in (n, self.r.acc_name(og, h))]}
            if not accounts[og]:
                self.notify(f"🧪 Офлайн: окно {onick} не найдено среди открытых включённых аккаунтов")
                return 0, 0, f"окно {onick} не найдено"
        for g in GAMES_ORDER:
            for nick, h in accounts.get(g, []):
                self.log.check_stop()
                lg = self.level(g)                       # уровень доверия именно этой игры (а не общий)
                if lg == "off" and not only:
                    self.log(f"сборщик: {TITLE[g]} {nick} - игра выключена в приложении, офлайн пропускаю")
                    continue
                self.mode = "auto" if unattended or lg == "auto" else "learn"
                self.tracing = self.mode == "learn"
                if self.mode == "auto" and self.offline_unlearned(g):
                    miss = self.offline_unlearned(g)
                    self.log(f"сборщик: {TITLE[g]} {nick} - офлайн ещё не выучен ({', '.join(miss)}), "
                             "по расписанию не трогаю")
                    unlearned.append(f"{TITLE[g]} {nick}")
                    continue
                film = None
                if only:
                    from .film import Film
                    film = Film(self.ctx, self.log, os.path.dirname(self.mem_path), lambda h=h: self.rect(h), nick).start()
                self.film = film
                try:
                    (done if self.send_offline(g, h, nick, offline_set) else fail).append(f"{TITLE[g]} {nick}")
                except Exception as e:
                    if e.__class__.__name__ == "Stopped":
                        raise
                    fail.append(f"{TITLE[g]} {nick}")
                    self.log(f"сборщик: {TITLE[g]} {nick} - офлайн: ошибка {e!r}", level="error")
                finally:
                    self.film = None
                    if film:
                        film.stop()
        alln = len(done) + len(fail) + len(notopen) + len(unlearned)
        text = (f"💤 Офлайн-кач · {len(done)}/{alln}" + (" (по расписанию)" if unattended else "")
                + ("\n\nушли: " + ", ".join(done) if done else "") + ("\n❌ не вышло: " + ", ".join(fail) if fail else "")
                + ("\n🚪 окно не открыто: " + ", ".join(notopen) if notopen else "")
                + ("\n🎓 не выучено (сначала отправьте вручную и подтвердите 2 раза): " + ", ".join(unlearned)
                   if unlearned else ""))
        self.notify(text)
        self.offline_last = {"at": time.strftime("%H:%M"),
                             "text": f"ушли {len(done)} из {alln}" + (" (расписание)" if unattended else "")}
        return len(done), alln, text.replace("\n", "; ")

    def run(self, only=None, picks=None, force=False):
        """only = (игра, навык, ник) - проверить один навык на одном окне (трей «Проверить навык на одном окне»).
        picks = [(игра, ник), ...] - прогон выбранных окон из приложения, по порядку «Очереди»; окно, уже прогнанное в эти
        игровые сутки, пропускается, если не force («Всё равно» в приложении)."""
        t0 = time.time()
        self.log.tm = {}
        self.stats = {}
        self.only = only
        pick_set = {(g_, n_) for g_, n_ in picks} if picks else None
        skipped = []
        lvls = self.game_levels()
        if all(v == "off" for v in lvls.values()):
            self.log("Сборщик наград: нет навыков для запуска (все выключены или не в режиме «Сам» для запуска по расписанию)")
            return 0, 0, "выключен в приложении"
        self.game_lv = lvls
        self.mode = "learn" if any(v not in ("off", "auto") for v in lvls.values()) else "auto"
        self.load_skills()
        self.tracing = self.mode == "learn"          # пока учится - подробный след каждого шага (снимок + текст)
        self.log(f"=== СБОРЩИК НАГРАД начат ({'сам' if self.mode == 'auto' else 'обучение: каждое новое действие - вопрос в приложении'})"
                 + (f", {'утренний прогон' if only[1] == 'morning' else 'проверка навыка «' + only[1] + '»'} на окне {only[2]}" if only else "") + " ===")
        if self.mode == "learn":
            self.notify("🎁 Сборщик наград: режим обучения - вопросы приходят в приложение (ПК → Пульт). "
                        "Выученное (2 ваших «да») дальше делает сам.")
        for g in GAMES_ORDER:
            if not any(self.on(g, sk["id"]) for sk in SKILLS if sk["game"] == g and not sk.get("system")):
                self.log(f"сборщик: {TITLE[g]} - все навыки выключены в приложении, пропускаю")
                continue
            lg = lvls.get(g, "suggest")
            if lg == "off":
                self.log(f"сборщик: {TITLE[g]} - выключен в приложении (ИИ-агенты → Сборщик: {TITLE[g]}), пропускаю")
                continue
            self.mode = "auto" if lg == "auto" else "learn"          # у каждой игры свой режим
            self.tracing = self.mode == "learn"
            ws = list(self.r.raw_clients(g))
            if g == "l2m":
                ws.sort(key=lambda h: self.r.order_key(g, self.r.win_nick(g, h)))
            for h in ws:
                self.log.check_stop()
                if only and (g != only[0] or nick_key(self.r.acc_name(g, h)) != nick_key(only[2])):
                    continue
                if pick_set is not None:
                    nm = self.r.acc_name(g, h)
                    hit = next((p_ for p_ in pick_set if p_[0] == g and nick_key(p_[1]) == nick_key(nm)), None)
                    if hit is None:
                        continue
                    pick_set.discard(hit)
                    when = None if force else self.day_done(g, nm)
                    if when:
                        self.log(f"сборщик: {TITLE[g]} {nm} - уже прогнан в эти игровые сутки ({when}), пропускаю")
                        skipped.append(f"{nm} (уже был в {when})")
                        continue
                film = None
                if only:                                  # проверка навыка: плёнка прогона для разбора
                    from .film import Film
                    film = Film(self.ctx, self.log, os.path.dirname(self.mem_path), lambda h=h: self.rect(h),
                                only[2]).start()
                self.film = film
                try:
                    self.one(g, h, self.r.acc_name(g, h))
                finally:
                    self.film = None
                    if film:
                        film.stop()
        self.only = None
        if pick_set:                                         # выбрали, а окна нет (закрыто / ник не совпал)
            for g_, n_ in sorted(pick_set):
                self.log(f"сборщик: {TITLE.get(g_, g_)} {n_} - окно не найдено среди открытых, пропускаю", level="warn")
                skipped.append(f"{n_} (окно не открыто)")
        if skipped:
            self.stats.setdefault("notes", []).append("⏭ пропущено: " + ", ".join(skipped))
        secs = int(time.time() - t0)
        try:                                                 # куда ушло время прогона (для ускорения)
            tm = self.log.tm
            parts = [f"{k} {v[0]:.0f} с ({v[1]})" for k, v in sorted(tm.items(), key=lambda kv: -kv[1][0])]
            other = max(0.0, (time.time() - t0) - sum(v[0] for v in tm.values()))
            self.log(f"сборщик: тайминг прогона {secs} с: " + "; ".join(parts) + f"; снимки/расчёты/прочее {other:.0f} с")
        except Exception:
            pass
        try:                                                 # сравнение с прошлыми прогонами: стало хуже после правки?
            from . import runwatch
            accounts = sum(s_["all"] for g_, s_ in self.stats.items() if g_ in GAMES_ORDER)
            warns = 0                                        # предупреждения считает журнал; здесь - только «не отреагировала»
            kind = "picks" if picks else ("only" if only else "full")
            notes_w = runwatch.record(os.path.join(os.path.dirname(self.mem_path), "run_history.json"),
                                      {"secs": secs, "accounts": accounts, "noreact": self.stats.get("noreact", 0),
                                       "warns": warns}, kind)
            for n_ in notes_w:
                self.log(f"сборщик: сравнение с прошлыми прогонами - {n_}", level="warn")
                self.stats.setdefault("notes", []).append("📉 " + n_)
        except Exception:
            pass
        lines = []
        for g in GAMES_ORDER:
            s = self.stats.get(g)
            if s:
                lines.append(f"{'✅' if s['ok'] == s['all'] else '❌'} {TITLE[g]} {s['ok']}/{s['all']} · забрано {s['got']}")
        paid = self.stats.get("paid", [])
        notes = self.stats.get("notes", [])
        ansc = self.stats.get("answers", {})
        if ansc:
            notes = [", ".join(f"{self.ANS_TEXT.get(k, k)} {v}" for k, v in ansc.items()) + " - ваши ответы"] + notes
        text = (f"🎁 Сбор наград · {secs // 60} мин {secs % 60:02d} с\n\n" + "\n".join(lines)
                + ("\n\n💰 " + "\n💰 ".join(paid) if paid else "") + ("\n\n⚠️ " + "\n⚠️ ".join(notes) if notes else ""))
        if picks and getattr(self, "unattended", False) and not lines and not paid and not ansc:
            self.log("сборщик: ничего не прогонялось - в Telegram не пишу")      # без спама от умной очереди
        else:
            self.notify(text)
        self.log(f"=== СБОРЩИК НАГРАД закончен за {secs} с ===")
        if getattr(self, "crew", None):
            self.crew.after_run(t0)                          # разборщик логов: отчёт по прогону
        ok = sum(s["ok"] for g, s in self.stats.items() if g in GAMES_ORDER)
        tot = sum(s["all"] for g, s in self.stats.items() if g in GAMES_ORDER)
        return ok, tot, text.replace("\n", "; ")
