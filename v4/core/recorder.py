"""Recording by demonstration: you go through reward collection once in the game window, the agent records each of your actions.

For each press in the selected game's window it saves:
  * a window snapshot at the moment of the press (before the game reacted to it);
  * a picture of the button itself (a crop around the point) - the agent later finds the button by it;
  * the press point: in window pixels and in fractions of width/height;
  * the screen text (Windows OCR) with words and coordinates, and the words near the point;
  * whether a red notification dot was near;
  * drags (press-move), holds (pressed and held > 0.6 s), right click, any keys (Esc, I, Enter...)
    - also steps; at the end - a snapshot of the final screen (what "done" looks like).
Actions are recorded only in ONE window - the one with the first click. The mouse wheel is not recorded: scroll by dragging.
Everything lies in training/recordings/<game>_<date-time>/ : steps.json + pictures. It presses nothing itself.
While recording, the agent is on the "I'm playing" pause (no runs of its own so as not to disturb you).
"""
from autonomo.i18n import T  # noqa: E402
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import threading
import time

from . import reddots
from .layout import OCR_SCALE, TITLE

user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None   # tests - not on Windows
VK_LBUTTON, VK_RBUTTON, VK_ESCAPE = 0x01, 0x02, 0x1B
HOLD_SEC = 0.6                 # longer - this is a hold, not a click
# keys: everything except mouse buttons and Shift/Ctrl/Alt themselves (they are written together with the main key)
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
    MAX_MIN = 20                 # the recording stops by itself after 20 minutes

    def __init__(self, runner, ctx, log, notify, base):
        self.r, self.ctx, self.log, self.notify = runner, ctx, log, notify
        self.root = os.path.join(base, "training", "recordings")
        self.active = False
        self.game = None
        self.dir = None
        self.steps = []
        self.q = queue.Queue()

    # ---------- control ----------
    def start(self, game, skill=None):
        if self.active:
            self.notify(T("recorder.a_recording_is_already_going", v=TITLE[self.game]))
            return False
        self.game, self.skill = game, skill
        self.final = None                    # the final frame - of this recording only
        self.dir = os.path.join(self.root, f"{game}_{skill or 'all'}_{time.strftime('%Y%m%d_%H%M%S')}")
        os.makedirs(self.dir, exist_ok=True)
        self.steps = []
        self.lock_h = None               # the window with the first click - only it is recorded
        self.other_told = False
        try:                              # windows to standard places: the step coordinates will match the runs
            for h in self.r.raw_clients(game):
                self.r.games[game].normalize(self.r.win, h)
        except Exception as e:
            self.log(T("recorder.demonstration_recording_the_windows_were", e=e), level="warn")
        self.active = True
        self.t0 = time.time()
        threading.Thread(target=self._watch, daemon=True).start()
        threading.Thread(target=self._saver, daemon=True).start()
        self.log(T("recorder.demonstration_recording_started_folder", v=TITLE[game], dir=self.dir))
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
        while not self.q.empty() and time.time() - t0 < 60:     # write the last steps
            time.sleep(0.3)
        self._final_shot()
        self.log(T("recorder.demonstration_recording_analysing_steps_", v=len(self.steps)))
        for st in self.steps:
            try:
                self._analyse(st)
            except Exception as e:
                self.log(T("recorder.demonstration_recording_step_was_not", v=st['n'], e=e), level="warn")
        self._dump()
        n = len(self.steps)
        self.log(T("recorder.demonstration_recording_finished_steps", v=TITLE[self.game], why=why, n=n))
        self.notify(T("recorder.recording_finished_steps_tell_claude", v=TITLE[self.game], why=why, n=n))

    # ---------- mouse and Esc tracking ----------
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
                    self.log(T("recorder.demonstration_recording_the_window_close"))
                    threading.Thread(target=self.stop, args=("окно ушло в офлайн",), daemon=True).start()
                    return
            btn, rbtn = _down(VK_LBUTTON), _down(VK_RBUTTON)
            for b, was, right in ((btn, was_btn, False), (rbtn, was_rbtn, True)):
                if b and not was:
                    x, y = _cursor()
                    h = _root_at(x, y)
                    # a snapshot right at the press - the screen is still "before"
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
            # keys - less often (every 20 ms): a press is never shorter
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
        """An action in "its own" window: the first game window you clicked. A click in another window is not recorded."""
        if h not in wins:
            return False
        if self.lock_h is None:
            self.lock_h = h
            return True
        if h != self.lock_h and not self.other_told:
            self.other_told = True
            self.notify(T("recorder.a_click_in_another_window", v=TITLE[self.game]))
        return h == self.lock_h

    def _final_shot(self):
        """The final screen after the last action - the agent understands from it what "done" looks like."""
        if not self.lock_h:
            return
        try:
            wx, wy, ww, wh = self.r.win.rect(self.lock_h)
            self.ctx.grab().pil(wx, wy, ww, wh).convert("RGB").save(os.path.join(self.dir, "final.jpg"), quality=88)
            self.final = "final.jpg"
        except Exception as e:
            self.log(T("recorder.demonstration_recording_the_final_screen", e=e), level="warn")

    # ---------- saving a step (OCR and files - in a separate thread, the mouse does not lag) ----------
    def _saver(self):
        while True:
            st = self.q.get()
            if st is None:
                return
            try:
                self._save(st)
            except Exception as e:
                self.log(T("recorder.demonstration_recording_the_step_was", e=e), level="warn")

    def _save(self, st):
        """While recording - only a window snapshot and the point (fast). The rest - _analyse after stopping:
                heavy analysis during recording kept Python busy and some of your clicks were lost."""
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
        self.log(T("recorder.demonstration_recording_step", n=n, v=st['kind']))
        if n % 5 == 0:
            self._dump()

    def _analyse(self, step):
        """After recording: the button (crop), red dots nearby, the screen text - from the saved snapshot."""
        from PIL import Image
        win_img = Image.open(os.path.join(self.dir, step["image"])).convert("RGB")
        ww, wh = win_img.size
        name = step["image"][:-4]
        if "px" in step:
            rx, ry = step["px"]
            # button: a crop around the point (the agent will search for the button on the screen by it)
            r = max(40, int(ww * 0.03))
            crop = win_img.crop((max(0, rx - r), max(0, ry - r), min(ww, rx + r), min(wh, ry + r)))
            crop.save(os.path.join(self.dir, name + "_btn.png"))
            step["btn"] = name + "_btn.png"
            # red dot nearby (up to ~5% of the width)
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
        # screen text with words
        ocr = self.ctx.ocr
        if ocr and ocr.available:
            words = []
            for ln in ocr.read(win_img, OCR_SCALE.get(self.game, 1)):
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
