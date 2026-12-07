"""Skill rehearsal from a recording by demonstration: the real Collector code plays against the frames of your recording, without the game.

The rehearsal world: the current frame = the "before" snapshot of the recording's next step. A press near the place where you pressed
moves the world to the next frame (like the game). A press elsewhere - an "extra press" (the world does not change). A drag and Esc -
likewise. The screen text comes from the recording (recognised during parsing), red dots and anchor pictures - from the frames themselves.
Result: which of your steps the agent repeated, where it did extra, whether it reached the end. Catches logic errors before a live run."""
import json
import os
import time

import numpy as np
from PIL import Image

from . import vision
from .collector import Collector, _n
from .engine import GameDef
from .pace import Pace

TOL = 0.035                     # a press is counted if it is closer than 3.5% of the window width to yours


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
    """Recording words [[text, x, y, w, h]] -> lines as in OCR: [(text, [words])]. First rows by height,
        within a row - left to right, a gap larger than three letter heights - a new line (like separate buttons)."""
    rows = []
    for t, x, y, w, h in sorted(words, key=lambda q: q[2] + q[4] / 2):
        cy = y + h / 2
        r = rows[-1] if rows else None              # words go by height: the row neighbouring by height - the last one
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
        if self.skill == "offline":                    # a repeated press of the same button because of lag is one step
            keep = [0]
            for i in range(1, len(self.steps)):
                a, b = self.steps[keep[-1]], self.steps[i]
                if (a["kind"] == b["kind"] == "click" and abs(a["px"][0] - b["px"][0]) <= TOL * self.w
                        and abs(a["px"][1] - b["px"][1]) <= TOL * self.w and b["t"] - a["t"] < 2.5):
                    continue
                keep.append(i)
            tail = len(self.frames) - len(self.steps)  # final frame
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
        """Text input: in a recording - consecutive "key" steps (letters in the layout)."""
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
    """Run a skill by a recording. Returns (report lines, world). autonomo=True - run the window through the game plugin
        (for comparison: the same result as the old way)."""
    world = World(rec_dir)
    g = world.game
    skill = skill or world.skill
    log = Log()
    gd = GameDef(os.path.join(base, "plugins", g, "game.yaml"))
    W, H = world.w, world.h

    class Win:
        def rect(self, h): return (0, 0, W, H)
        def activate(self, h): return True
        def is_min(self, h): return False
        def is_max(self, h): return False
        def move(self, *a): pass
        def restore(self, h): pass
        def title(self, h): return nick
        def exists(self, h): return skill != "offline" or world.cur < len(world.steps)   # went offline - no window
        def close(self, h):                            # the window's cross (RF offline)
            e = world.expected()
            if e and e.get("px") and e["px"][0] > W * 0.95 and e["px"][1] < H * 0.05:
                world.click(e["px"][0], e["px"][1], "крестик окна")
            else:
                world.extra.append((world.cur + 1, "крестик окна"))

    class Inp:
        def click(self, x, y, **k): world.click(x, y, cur_why[0])
        def swipe(self, x1, y1, x2, y2, **k): world.swipe(x1, y1, x2, y2)
        def dclick(self, x, y): world.click(x, y, cur_why[0]); world.click(x, y, cur_why[0])   # 2 presses in the recording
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
            e = world.expected()                      # the recording started with a wake-up (a drag across the sleeping screen) - the agent wakes by itself
            if e and e.get("kind") == "swipe":
                world.swipe(*e["px"], *e.get("px2", e["px"]))
                return True
            return False
        def l2m_sleep_if_awake(self, h):
            e = world.expected()                      # in the recording you pressed the lightning (sleep) yourself - the agent does it itself
            if e and e.get("px") and abs(e["px"][0] - 54 * W / 1920) < TOL * W and abs(e["px"][1] - 484 * H / 1080) < TOL * W:
                world.click(e["px"][0], e["px"][1], "сон: молния (агент)")
                e = world.expected()                  # and the saving-mode button in "Quick settings" (screen centre)
                if e and e.get("px") and 0.4 * W < e["px"][0] < 0.6 * W and 0.4 * H < e["px"][1] < 0.75 * H:
                    world.click(e["px"][0], e["px"][1], "сон: режим экономии (агент)")
            return True
        def settle_window(self, g, h): return True
        def read_diamond_for(self, g, h, nick): return None     # reading diamonds is not needed in a rehearsal
        def acc_name(self, g, h): return nick
        def order_key(self, g, n): return 0

    c = Collector(Runner(), log, lambda *a, **k: None, allow={"buy", "market", "chests", "dismantle"}, base=base)
    c.mode, c.tracing, c.stats, c.enabled = "auto", False, {}, {}
    c._steps = lambda: None                          # a rehearsal (Tester) does not write to the step journal of real runs
    c.only = (g, skill, nick)
    c.shop_done = lambda *a, **k: False             # a rehearsal does not touch the real shop memory
    c.shop_mark = lambda *a, **k: None
    c.day_mark = lambda *a, **k: None               # and the "window run today" marks
    c._bag_state_put = lambda *a, **k: None         # and the bag state
    c._label_mem_d, c._label_mem_save = {}, (lambda: None)   # and the remembered menu item places
    c.gate = lambda *a, **k: True
    def words(g_, h_, region=None, scale=None, fast=False):
        ls = world.lines()
        if not region:
            return ls
        x0, y0, x1, y1 = region[0] * W, region[1] * H, region[2] * W, region[3] * H
        out = []
        for t, ws in ls:                               # like a real read of part of the window: only the words inside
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


# Known discrepancies with the recordings (analysed 30.11, LESSONS.md): NOT skill breakages - live runs pass.
# Cause: (start) the recording began inside a section/with the menu open, the skill starts from a clean world; (tail) the last step
# of the recording is closing the window its own way. The Tester does not count them and does not send them to Telegram; re-record - remove from here.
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
