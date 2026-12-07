"""Репетиция навыка по записи показом: настоящий код Сборщика играет против кадров вашей записи, без игры.

Мир репетиции: текущий кадр = снимок «до» очередного шага записи. Нажатие рядом с тем местом, где нажимали вы,
переводит мир на следующий кадр (как игра). Нажатие не туда - «лишнее нажатие» (мир не меняется). Протяжка и Esc -
так же. Текст экрана берётся из записи (распознан при разборе), красные точки и картинки-якоря - по самим кадрам.
Итог: какие ваши шаги агент повторил, где сделал лишнее, дошёл ли до конца. Ловит ошибки логики до живого прогона."""
import json
import os
import time

import numpy as np
from PIL import Image

from . import vision
from .collector import Collector, _n
from .engine import GameDef
from .pace import Pace

TOL = 0.035                     # нажатие засчитано, если ближе 3,5% ширины окна к вашему


class Log:
    def __init__(self):
        self.lines = []
        self.logdir = "."
        self.tm = {}
        self.cat = ""

    def __call__(self, msg, level="info", **k):
        self.lines.append((level, msg))

    def sleep(self, s):
        pass

    def phase(self, cat):
        import contextlib
        return contextlib.nullcontext()

    def check_stop(self):
        pass

    def shot(self, *a, **k):
        return None


def group_lines(words):
    """Слова записи [[текст, x, y, w, h]] -> строки как у OCR: [(текст, [слова])]. Сначала ряды по высоте,
    внутри ряда - слева направо, разрыв больше трёх высот букв - новая строка (как отдельные кнопки)."""
    rows = []
    for t, x, y, w, h in sorted(words, key=lambda q: q[2] + q[4] / 2):
        cy = y + h / 2
        r = rows[-1] if rows else None              # слова идут по высоте: соседний по высоте ряд - последний
        if r and abs(r["cy"] - cy) <= max(6, 0.45 * max(h, r["h"])):
            r["ws"].append(dict(t=_n(t), x=x, y=y, w=w, h=h))
            r["cy"] = sum(q["y"] + q["h"] / 2 for q in r["ws"]) / len(r["ws"])
            r["h"] = max(r["h"], h)
        else:
            rows.append({"cy": cy, "h": h, "ws": [dict(t=_n(t), x=x, y=y, w=w, h=h)]})
    out = []
    for r in rows:
        line = []
        for q in sorted(r["ws"], key=lambda q: q["x"]):
            if line and q["x"] - (line[-1]["x"] + line[-1]["w"]) > 3 * max(q["h"], line[-1]["h"]):
                out.append((" ".join(z["t"] for z in line), line))
                line = []
            line.append(q)
        if line:
            out.append((" ".join(z["t"] for z in line), line))
    return out


class World:
    def __init__(self, rec_dir):
        self.dir = rec_dir
        d = json.load(open(os.path.join(rec_dir, "steps.json"), encoding="utf-8"))
        self.game, self.skill = d["game"], d.get("skill")
        self.steps = d["steps"]
        if d.get("final") and not os.path.exists(os.path.join(rec_dir, d["final"])):
            d["final"] = None
        names = [s["image"] for s in self.steps] + ([d["final"]] if d.get("final") else [])
        self.frames = [np.asarray(Image.open(os.path.join(rec_dir, n)).convert("RGB")).astype(np.int16) for n in names]
        self.ocr = [group_lines(s.get("ocr") or []) for s in self.steps] + ([[]] if d.get("final") else [])
        self.h, self.w = self.frames[0].shape[:2]
        if self.skill == "offline":                    # повторное нажатие той же кнопки из-за лага - это один шаг
            keep = [0]
            for i in range(1, len(self.steps)):
                a, b = self.steps[keep[-1]], self.steps[i]
                if (a["kind"] == b["kind"] == "click" and abs(a["px"][0] - b["px"][0]) <= TOL * self.w
                        and abs(a["px"][1] - b["px"][1]) <= TOL * self.w and b["t"] - a["t"] < 2.5):
                    continue
                keep.append(i)
            tail = len(self.frames) - len(self.steps)  # итоговый кадр
            self.steps = [self.steps[i] for i in keep]
            self.frames = [self.frames[i] for i in keep] + self.frames[len(self.frames) - tail:] if tail else \
                [self.frames[i] for i in keep]
            self.ocr = [self.ocr[i] for i in keep] + ([[]] if tail else [])
        self.cur = 0
        self.done, self.extra = [], []

    def expected(self):
        return self.steps[self.cur] if self.cur < len(self.steps) else None

    def grab(self):
        return vision.Screen(self.frames[min(self.cur, len(self.frames) - 1)], 0, 0)

    def lines(self):
        return self.ocr[min(self.cur, len(self.ocr) - 1)]

    def _ok(self, kinds, x=None, y=None):
        e = self.expected()
        if not e or e["kind"] not in kinds:
            return False
        if x is None:
            return True
        ex, ey = e["px"]
        return abs(x - ex) <= TOL * self.w and abs(y - ey) <= TOL * self.w

    def click(self, x, y, why=""):
        if self._ok(("click", "hold"), x, y):
            self.done.append((self.cur + 1, why))
            self.cur += 1
        else:
            e = self.expected()
            self.extra.append((self.cur + 1, f"нажатие ({int(x)},{int(y)}) «{why}»"
                               + (f", а вы нажимали ({e['px'][0]},{e['px'][1]})" if e and e.get("px") else "")))

    def swipe(self, x1, y1, x2, y2):
        if self._ok(("swipe",)):
            self.done.append((self.cur + 1, "протяжка"))
            self.cur += 1
        else:
            self.extra.append((self.cur + 1, "протяжка"))

    def keys(self, text):
        """Набор текста: в записи - подряд шаги «key» (буквы в раскладке)."""
        n = 0
        while self._ok(("key",)):
            self.cur += 1
            n += 1
        if n:
            self.done.append((self.cur, f"набор «{text}» ({n} клавиш)"))
        else:
            self.extra.append((self.cur + 1, f"набор «{text}»"))

    def esc(self):
        if self._ok(("esc",)):
            self.done.append((self.cur + 1, "Esc"))
            self.cur += 1
        else:
            self.extra.append((self.cur + 1, "Esc"))


def rehearse(rec_dir, base, skill=None, nick="репетиция", autonomo=False):
    """Прогнать навык по записи. Возвращает (отчёт-строки, world). autonomo=True - прогон окна по плагину игры
    (для сверки: тот же результат, что по-старому)."""
    world = World(rec_dir)
    g = world.game
    skill = skill or world.skill
    log = Log()
    gd = GameDef(os.path.join(base, "plugins", g, "game.yaml"), os.path.join(base, "anchors"))
    W, H = world.w, world.h

    class Win:
        def rect(self, h): return (0, 0, W, H)
        def activate(self, h): return True
        def is_min(self, h): return False
        def is_max(self, h): return False
        def move(self, *a): pass
        def restore(self, h): pass
        def title(self, h): return nick
        def exists(self, h): return skill != "offline" or world.cur < len(world.steps)   # ушло в офлайн - окна нет
        def close(self, h):                            # крестик окна (RF офлайн)
            e = world.expected()
            if e and e.get("px") and e["px"][0] > W * 0.95 and e["px"][1] < H * 0.05:
                world.click(e["px"][0], e["px"][1], "крестик окна")
            else:
                world.extra.append((world.cur + 1, "крестик окна"))

    class Inp:
        def click(self, x, y, **k): world.click(x, y, cur_why[0])
        def swipe(self, x1, y1, x2, y2, **k): world.swipe(x1, y1, x2, y2)
        def dclick(self, x, y): world.click(x, y, cur_why[0]); world.click(x, y, cur_why[0])   # в записи - 2 нажатия
        def type_text(self, text): world.keys(text)
        def key_vk(self, vk, times=1): world.extra.append((world.cur + 1, f"клавиша {vk:#x} ×{times}"))

    cur_why = [""]

    class Ctx:
        ocr = type("O", (), {"available": True})()
        win, inp = Win(), Inp()
        def grab(self): return world.grab()

    ctx = Ctx()
    ctx.pace = Pace(ctx.grab, log, lambda s: None)
    ctx.pace.timeout = lambda h: 0.05

    import configparser
    _cfg = configparser.ConfigParser()
    if autonomo:
        _cfg.read_dict({"autonomo": {g: "on"}})

    class Runner:
        games = {g: gd}
        cfg = _cfg
        def __init__(self): self.ctx, self.win = ctx, ctx.win
        def wake(self, g, h, force=False):
            e = world.expected()                      # запись началась с пробуждения (протяжка по спящему экрану) - агент будит сам
            if e and e.get("kind") == "swipe":
                world.swipe(*e["px"], *e.get("px2", e["px"]))
                return True
            return False
        def l2m_sleep_if_awake(self, h):
            e = world.expected()                      # в записи вы сами нажали молнию (сон) - агент делает это сам
            if e and e.get("px") and abs(e["px"][0] - 54 * W / 1920) < TOL * W and abs(e["px"][1] - 484 * H / 1080) < TOL * W:
                world.click(e["px"][0], e["px"][1], "сон: молния (агент)")
                e = world.expected()                  # и кнопка режима экономии в «Быстрых настройках» (центр экрана)
                if e and e.get("px") and 0.4 * W < e["px"][0] < 0.6 * W and 0.4 * H < e["px"][1] < 0.75 * H:
                    world.click(e["px"][0], e["px"][1], "сон: режим экономии (агент)")
            return True
        def settle_window(self, g, h): return True
        def read_diamond_for(self, g, h, nick): return None     # чтение алмазов в репетиции не нужно
        def acc_name(self, g, h): return nick
        def order_key(self, g, n): return 0

    c = Collector(Runner(), log, lambda *a, **k: None, allow={"buy", "market", "chests", "dismantle"}, base=base)
    c.mode, c.tracing, c.stats, c.enabled = "auto", False, {}, {}
    c._steps = lambda: None                          # репетиция (Тестировщик) не пишет в журнал шагов настоящих прогонов
    c.only = (g, skill, nick)
    c.shop_done = lambda *a, **k: False             # репетиция не трогает настоящую память магазина
    c.shop_mark = lambda *a, **k: None
    c.day_mark = lambda *a, **k: None               # и отметки «окно прогнано сегодня»
    c._bag_state_put = lambda *a, **k: None         # и состояние сумки
    c._label_mem_d, c._label_mem_save = {}, (lambda: None)   # и запомненные места пунктов меню
    c.gate = lambda *a, **k: True
    def words(g_, h_, region=None, scale=None, fast=False):
        ls = world.lines()
        if not region:
            return ls
        x0, y0, x1, y1 = region[0] * W, region[1] * H, region[2] * W, region[3] * H
        out = []
        for t, ws in ls:                               # как настоящее чтение части окна: только слова внутри
            ws2 = [q for q in ws if x0 <= q["x"] + q["w"] / 2 <= x1 and y0 <= q["y"] + q["h"] / 2 <= y1]
            if ws2:
                out.append((" ".join(q["t"] for q in ws2), ws2))
        return out
    c.words = words
    c.esc = lambda: world.esc()
    orig_click = c.click

    def click(x, y, why, *a, **k):
        cur_why[0] = why
        return orig_click(x, y, why, *a, **k)
    c.click = click
    t0 = time.time()
    if skill == "offline":
        c.send_offline(g, 1, nick, lambda *a: None)
    else:
        c.one(g, 1, nick)
    secs = time.time() - t0
    n = len(world.steps)
    rep = [f"Репетиция «{skill}» ({g}) по записи {os.path.basename(rec_dir)}: повторено шагов {len(world.done)} из {n}"
           + (" - дошёл до итогового экрана ✓" if world.cur >= n else f" - остановился на шаге {world.cur + 1}"),
           f"время логики: {secs:.1f} с (без ожиданий игры)"]
    for st, why in world.extra:
        rep.append(f"⚠ лишнее на шаге {st}: {why}")
    if world.cur < n:
        e = world.steps[world.cur]
        rep.append(f"✗ не повторил шаг {world.cur + 1}: {e['kind']} у «{e.get('text_near', '')[:40]}» ({e.get('px')})")
    rep += [f"  журнал: {m}" for lv, m in log.lines if lv in ("warn", "error")]
    return rep, world


# Известные расхождения с записями (разобраны 30.11, LESSONS.md): НЕ поломки навыков - живые прогоны проходят.
# Причина: (старт) запись начата внутри раздела/с открытым меню, навык начинает с чистого мира; (хвост) последний шаг
# записи - закрытие окна своим способом. Тестировщик их не считает и не шлёт в Telegram; пересняли запись - уберите отсюда.
KNOWN_DIVERGENT = {
    "l2m_cards_20261129_103513": "хвост: последний клик закрытия",
    "l2m_mail_20261128_135353": "хвост: последний клик закрытия",
    "rf_dismantle_20261130_012212": "хвост: окно разбора закрыто другим способом",
    "rf_events_20261130_012439": "старт: запись начата внутри раздела",
    "rf_events_20261130_194707": "кадры записи не меняются: после 4 билетов агент жмёт ещё поле; окно наград закрыто по тексту, а не в том же месте",
    "vampir_achievements_20261130_005816": "старт: запись начата внутри раздела",
    "vampir_chests_20261130_005919": "старт: запись начата внутри раздела",
    "vampir_dismantle_20261130_005404": "старт: запись начата внутри раздела",
    "vampir_events_20261130_005624": "старт: запись начата с открытым меню",
    "vampir_mail_20261130_005528": "старт: запись начата внутри раздела",
    "vampir_portraits_20261130_005956": "хвост: лишний Esc в конце",
    "vampir_shop_20261130_005724": "старт: запись начата с открытым меню",
}
