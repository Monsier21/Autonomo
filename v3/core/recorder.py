"""Запись показом: вы один раз проходите сбор наград в окне игры, агент записывает каждое ваше действие.

Для каждого нажатия в окне выбранной игры сохраняется:
  * снимок окна в момент нажатия (до того, как игра на него отреагировала);
  * картинка самой кнопки (вырезка вокруг точки) - по ней агент потом найдёт кнопку;
  * точка нажатия: в пикселях окна и в долях ширины/высоты;
  * текст экрана (OCR Windows) со словами и координатами, и слова рядом с точкой;
  * была ли рядом красная точка-уведомление;
  * протяжки (зажал-провёл), удержания (нажал и держал > 0,6 с), правый клик, любые клавиши (Esc, I, Enter...)
    - тоже шаги; в конце - снимок итогового экрана (как выглядит «готово»).
Записываются действия только в ОДНОМ окне - в котором был первый клик. Колесо мыши не записывается: листайте протяжкой.
Всё лежит в training/recordings/<игра>_<дата-время>/ : steps.json + картинки. Ничего не нажимает сам.
Пока идёт запись, агент на паузе «я играю» (никаких своих прогонов, чтобы не мешать вам).
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import threading
import time

from . import reddots

user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None   # тесты - не на Windows
VK_LBUTTON, VK_RBUTTON, VK_ESCAPE = 0x01, 0x02, 0x1B
HOLD_SEC = 0.6                 # дольше - это удержание, а не клик
# клавиши: всё, кроме кнопок мыши и самих Shift/Ctrl/Alt (они пишутся вместе с основной клавишей)
KEYS = [k for k in range(0x08, 0xFF) if k not in (0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5)]
KEY_NAMES = {0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x1B: "Esc", 0x20: "Space", 0x25: "←", 0x26: "↑",
             0x27: "→", 0x28: "↓", 0x2E: "Delete"}


def key_name(vk):
    if vk in KEY_NAMES:
        return KEY_NAMES[vk]
    if 0x30 <= vk <= 0x5A:
        return chr(vk)
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    return f"vk{vk:02X}"
GA_ROOT = 2
TITLE = {"rf": "RF", "vampir": "Vampir", "l2m": "L2M"}


def _down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _cursor():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _root_at(x, y):
    h = user32.WindowFromPoint(wt.POINT(x, y))
    return user32.GetAncestor(h, GA_ROOT) if h else 0


class Recorder:
    MAX_MIN = 20                 # запись сама остановится через 20 минут

    def __init__(self, runner, ctx, log, notify, base):
        self.r, self.ctx, self.log, self.notify = runner, ctx, log, notify
        self.root = os.path.join(base, "training", "recordings")
        self.active = False
        self.game = None
        self.dir = None
        self.steps = []
        self.q = queue.Queue()

    # ---------- управление ----------
    def start(self, game, skill=None):
        if self.active:
            self.notify(f"🎬 Запись уже идёт ({TITLE[self.game]}) - сначала остановите её в трее.")
            return False
        self.game, self.skill = game, skill
        self.final = None                    # итоговый кадр - только этой записи
        self.dir = os.path.join(self.root, f"{game}_{skill or 'all'}_{time.strftime('%Y%m%d_%H%M%S')}")
        os.makedirs(self.dir, exist_ok=True)
        self.steps = []
        self.lock_h = None               # окно, в котором был первый клик - пишем только его
        self.other_told = False
        try:                              # окна - на стандартные места: координаты шагов совпадут с прогонами
            for h in self.r.raw_clients(game):
                self.r.games[game].normalize(self.r.win, h)
        except Exception as e:
            self.log(f"запись показом: окна не поставлены на место ({e!r})", level="warn")
        self.active = True
        self.t0 = time.time()
        threading.Thread(target=self._watch, daemon=True).start()
        threading.Thread(target=self._saver, daemon=True).start()
        self.log(f"запись показом: {TITLE[game]} - начата, папка {self.dir}")
        self.notify(f"🎬 Запись показом: {TITLE[game]}" + (f" - навык «{skill}»" if skill else "") +
                    f". Пройдите {'этот навык' if skill else 'сбор наград'} в ОДНОМ окне {TITLE[game]}:\n" +
                    ("• начните из открытого мира и дойдите до ухода в офлайн; когда окно закроется, запись остановится сама;\n"
                     if skill == "offline" else "• начните из открытого мира, закончите снова в мире;\n") +
                    "• по одному действию, дождитесь реакции игры;\n"
                    "• листайте протяжкой, не колесом мыши;\n"
                    "• записывается только окно первого клика.\n"
                    "Закончили - в трее «Остановить запись».")
        return True

    def stop(self, why="вы остановили"):
        if not self.active:
            return
        self.active = False
        self.q.put(None)
        t0 = time.time()
        while not self.q.empty() and time.time() - t0 < 60:     # дописать последние шаги
            time.sleep(0.3)
        self._final_shot()
        self.log(f"запись показом: разбираю {len(self.steps)} шагов (кнопки, текст, красные точки)...")
        for st in self.steps:
            try:
                self._analyse(st)
            except Exception as e:
                self.log(f"запись показом: шаг {st['n']} не разобран ({e!r})", level="warn")
        self._dump()
        n = len(self.steps)
        self.log(f"запись показом: {TITLE[self.game]} - закончена ({why}), шагов: {n}")
        self.notify(f"🎬 Запись {TITLE[self.game]} закончена ({why}): шагов {n}. "
                    "Напишите Claude «смотри запись» - он соберёт по ней сценарий.")

    # ---------- слежение за мышью и Esc ----------
    def _watch(self):
        was_btn = was_rbtn = False
        down = {}
        keys_down, t_keys = set(), 0.0
        wins, t_wins = set(), 0.0
        while self.active:
            if time.time() - self.t0 > self.MAX_MIN * 60:
                threading.Thread(target=self.stop, args=("20 минут прошло",), daemon=True).start()
                return
            if time.time() - t_wins > 2:
                try:
                    wins = set(self.r.raw_clients(self.game))
                except Exception:
                    wins = set()
                t_wins = time.time()
                if self.skill == "offline" and self.lock_h and not self.r.win.exists(self.lock_h):
                    self.log("запись показом: окно закрылось (ушло в офлайн) - запись остановлена")
                    threading.Thread(target=self.stop, args=("окно ушло в офлайн",), daemon=True).start()
                    return
            btn, rbtn = _down(VK_LBUTTON), _down(VK_RBUTTON)
            for b, was, right in ((btn, was_btn, False), (rbtn, was_rbtn, True)):
                if b and not was:
                    x, y = _cursor()
                    h = _root_at(x, y)
                    # снимок сразу при нажатии - экран ещё «до»
                    down[right] = (x, y, h, time.time(), self.ctx.grab()) if self._mine(h, wins) else None
                if not b and was and down.get(right):
                    x2, y2 = _cursor()
                    x, y, h, t, scr = down[right]
                    dur = time.time() - t
                    moved = abs(x2 - x) + abs(y2 - y) > 40
                    kind = "rclick" if right else "swipe" if moved else "hold" if dur > HOLD_SEC else "click"
                    self.q.put({"kind": kind, "x": x, "y": y, "x2": x2, "y2": y2, "h": h, "t": t, "scr": scr,
                                "dur": round(dur, 2)})
                    down[right] = None
            # клавиши - реже (раз в 20 мс): нажатие короче не бывает
            if time.time() - t_keys > 0.02:
                t_keys = time.time()
                fg = user32.GetForegroundWindow()
                for vk in KEYS:
                    d = _down(vk)
                    if d and vk not in keys_down and self._mine(fg, wins):
                        mods = "+".join(m for m, v in (("Ctrl", 0x11), ("Shift", 0x10), ("Alt", 0x12)) if _down(v))
                        name = key_name(vk)
                        self.q.put({"kind": "esc" if vk == VK_ESCAPE else "key", "key": (mods + "+" if mods else "") + name,
                                    "x": 0, "y": 0, "x2": 0, "y2": 0, "h": fg, "t": time.time(), "scr": self.ctx.grab()})
                    if d:
                        keys_down.add(vk)
                    else:
                        keys_down.discard(vk)
            was_btn, was_rbtn = btn, rbtn
            time.sleep(0.004)

    def _mine(self, h, wins):
        """Действие в «своём» окне: первое окно игры, в котором вы кликнули. Клик в другом окне - не пишем."""
        if h not in wins:
            return False
        if self.lock_h is None:
            self.lock_h = h
            return True
        if h != self.lock_h and not self.other_told:
            self.other_told = True
            self.notify(f"🎬 Клик в другом окне {TITLE[self.game]} не записан - запись идёт только по первому окну.")
        return h == self.lock_h

    def _final_shot(self):
        """Итоговый экран после последнего действия - по нему агент поймёт, как выглядит «готово»."""
        if not self.lock_h:
            return
        try:
            wx, wy, ww, wh = self.r.win.rect(self.lock_h)
            self.ctx.grab().pil(wx, wy, ww, wh).convert("RGB").save(os.path.join(self.dir, "final.jpg"), quality=88)
            self.final = "final.jpg"
        except Exception as e:
            self.log(f"запись показом: итоговый экран не снят ({e!r})", level="warn")

    # ---------- сохранение шага (OCR и файлы - в отдельном потоке, мышь не тормозит) ----------
    def _saver(self):
        while True:
            st = self.q.get()
            if st is None:
                return
            try:
                self._save(st)
            except Exception as e:
                self.log(f"запись показом: шаг не сохранён ({e!r})", level="warn")

    def _save(self, st):
        """Во время записи - только снимок окна и точка (быстро). Остальное - _analyse после остановки:
        тяжёлый разбор во время записи занимал Python, и часть ваших кликов терялась."""
        n = len(self.steps) + 1
        wx, wy, ww, wh = self.r.win.rect(st["h"])
        scr = st["scr"]
        win_img = scr.pil(wx, wy, ww, wh).convert("RGB")
        name = f"{n:03d}_{st['kind']}"
        win_img.save(os.path.join(self.dir, name + ".jpg"), quality=88)
        rx, ry = st["x"] - wx, st["y"] - wy
        step = {"n": n, "kind": st["kind"], "t": round(st["t"] - self.t0, 2),
                "window": {"rect": [wx, wy, ww, wh], "title": self.r.win.title(st["h"]),
                           "nick": self.r.win_nick(self.game, st["h"])},
                "image": name + ".jpg"}
        if st.get("key"):
            step["key"] = st["key"]
        if st.get("dur") is not None and st["kind"] in ("hold", "click", "rclick"):
            step["dur"] = st["dur"]
        if st["kind"] not in ("esc", "key"):
            step["px"] = [rx, ry]
            step["frac"] = [round(rx / ww, 4), round(ry / wh, 4)]
            if st["kind"] == "swipe":
                step["px2"] = [st["x2"] - wx, st["y2"] - wy]
        self.steps.append(step)
        self.log(f"запись показом: шаг {n} - {st['kind']}")
        if n % 5 == 0:
            self._dump()

    def _analyse(self, step):
        """После записи: кнопка (вырезка), красные точки рядом, текст экрана - по сохранённому снимку."""
        from PIL import Image
        win_img = Image.open(os.path.join(self.dir, step["image"])).convert("RGB")
        ww, wh = win_img.size
        name = step["image"][:-4]
        if "px" in step:
            rx, ry = step["px"]
            # кнопка: вырезка вокруг точки (по ней агент будет искать кнопку на экране)
            r = max(40, int(ww * 0.03))
            crop = win_img.crop((max(0, rx - r), max(0, ry - r), min(ww, rx + r), min(wh, ry + r)))
            crop.save(os.path.join(self.dir, name + "_btn.png"))
            step["btn"] = name + "_btn.png"
            # красная точка рядом (до ~5% ширины)
            try:
                import numpy as np
                a = np.asarray(win_img).astype("int16")
                dots = reddots.find_dots(a, scale=ww / 2560, game=self.game)
                near = [(round(dx), round(dy)) for dx, dy, _ in dots
                        if abs(dx - rx) < ww * 0.05 and abs(dy - ry) < wh * 0.07]
                step["red_dot_near"] = near
                step["red_dots_all"] = len(dots)
            except Exception:
                pass
        # текст экрана со словами
        ocr = self.ctx.ocr
        if ocr and ocr.available:
            words = []
            for ln in ocr.read(win_img, 2 if self.game == "l2m" else 1):
                for wd in ln.get("words") or []:
                    words.append([wd["text"], int(wd["x"]), int(wd["y"]), int(wd["w"]), int(wd["h"])])
            step["ocr"] = words
            if "px" in step:
                rx, ry = step["px"]
                step["text_near"] = " ".join(w[0] for w in sorted(
                    (w for w in words if abs(w[1] + w[3] / 2 - rx) < ww * 0.08 and abs(w[2] + w[4] / 2 - ry) < wh * 0.05),
                    key=lambda w: (w[2], w[1])))

    def _dump(self):
        if not self.dir:
            return
        with open(os.path.join(self.dir, "steps.json"), "w", encoding="utf-8") as f:
            json.dump({"game": self.game, "skill": getattr(self, "skill", None), "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.t0)),
                       "final": getattr(self, "final", None), "steps": self.steps}, f, ensure_ascii=False, indent=1)
