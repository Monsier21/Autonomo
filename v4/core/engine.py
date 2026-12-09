"""Engine: a game description (YAML) -> a state machine "recognised the screen -> did the action -> checked that the screen changed".

The same for all games. Each game's specifics are only in plugins/<game>/game.yaml.
"""
from autonomo.i18n import T  # noqa: E402
import contextlib
import os
import re
import time

import yaml

from . import vision
from .errors import GameUpdating, Stopped


class GameDef:
    def __init__(self, path, anchors_root=None):
        """The game's anchors lie in the plugin folder next to game.yaml (plugins/<game>/anchors); anchors_root is for tests only."""
        d = yaml.safe_load(open(path, encoding="utf-8"))
        self.d = d
        self.id = d["id"]
        self.title = d["title"]
        self.exe = d["exe"]
        self.geo = d["geometry"]
        self.order = d["order"]
        self.states = d.get("states", {})
        self.alias = d.get("alias", {})
        self.max_same = d.get("max_same", 6)
        self.unknown_fail = d.get("unknown_fail_sec", 300)
        self.blind = d.get("blind", [])
        self.freeze = d.get("freeze")
        self.text_states = [(re.compile(t["re"], re.I), t["state"]) for t in d.get("text_states", [])]
        self.anchors_dir = os.path.join(anchors_root, self.id) if anchors_root else os.path.join(os.path.dirname(os.path.abspath(path)), "anchors")
        self.anchors = vision.load_anchors(self.anchors_dir)
        missing = [n for n in self.order if n not in self.anchors]
        if missing:
            raise ValueError(f"{self.id}: нет картинок якорей {missing}")

    # ---------- geometry: where on the screen to expect an anchor and where to click ----------
    def frame(self, win, h, calib=(0, 0)):
        """Returns the functions anchor_pos(a) and click_pos(x, y) for window h."""
        wx, wy, ww, wh = win.rect(h)
        g = self.geo
        if g["mode"] == "origin":
            ox, oy = wx + calib[0], wy + wh - g["content_h"] + calib[1]
            return (lambda a: (ox + a.x, oy + a.y)), (lambda x, y: (ox + x, oy + y))
        sx, sy = ww / g["rw"], wh / g["rh"]
        return ((lambda a: (wx + (a.x + g["ax"]) * sx, wy + (a.y + g["ay"]) * sy)),
                (lambda x, y: (wx + x * sx, wy + (y + g["cy"]) * sy)))

    def normalize(self, win, h, log=None):
        n = self.geo.get("normalize")
        if not n:
            return False
        if win.is_min(h) or win.is_max(h):
            win.restore(h)
            time.sleep(0.4)
        x, y, w, hh = win.rect(h)
        if abs(x - n[0]) > 8 or abs(y - n[1]) > 8 or abs(w - n[2]) > 8 or abs(hh - n[3]) > 8:
            if log:
                log(T("engine.window_was_x_at_setting", h=h, w=w, hh=hh, x=x, y=y, v=n[2], v2=n[3], v3=n[0], v4=n[1]))
            win.move(h, *n)
            time.sleep(0.8)
            return True
        return False

    def detect(self, scr, win, h, names=None, margin=40, calib=(0, 0)):
        """The first recognised screen from order (or names): (name, (x, y) of the top-left) or (None, None)."""
        apos, _ = self.frame(win, h, calib)
        for n in names or self.order:
            a = self.anchors[n]
            ex, ey = apos(a)
            p = a.find(scr, ex, ey, margin)
            if p:
                return n, p
        # the RF menu icon lies over the live 3D world: colours drift (red diamond, brightness) - an exact search misses.
        # Then we recognise it by shape (normalised correlation); menus/sections give no more than 0.57, the world 0.8-0.9.
        if (names is None or "rf_world" in names) and "rf_world" in self.anchors:
            a = self.anchors["rf_world"]
            ex, ey = apos(a)
            p = a.find_ncc(scr, ex, ey, 30)
            if p:
                return "rf_world", p
        return None, None



class ClientRun:
    """One client's way to the goal (done) or failure."""

    def __init__(self, game, h, client_no, ctx):
        self.g = game
        self.h = h
        self.c = client_no
        self.ctx = ctx                 # Context: win, inp, grab, ocr, log, shots
        self.log = ctx.log
        self.flags = set()
        self.marks = {}                # name -> time of the mark
        self.timers = {}               # name -> time of the last action
        self.counters = {}
        self.once = set()
        self.calib = (0, 0)
        self.last_recal = 0.0
        self.fail_reason = ""
        self.fail_shot = None

    # ---- primitives
    def scr(self):
        return self.ctx.grab()

    def offer_dataset(self, scr, state):
        """Auto-labelling: the window frame + boxes of all recognised anchors of the game (for training our own detector)."""
        ds = getattr(self.ctx, "dataset", None)
        if not ds or not ds.wants(self.g.id, state):
            return
        try:
            apos, _ = self.g.frame(self.ctx.win, self.h, self.calib)
            boxes = []
            for name, a in self.g.anchors.items():
                ex, ey = apos(a)
                p = a.find(scr, ex, ey, 40)
                if p:
                    boxes.append((name, p[0], p[1], a.w, a.h))
            ds.offer(self.g.id, state, scr, self.ctx.win.rect(self.h), boxes)
        except Exception:
            pass                                   # labelling never interferes with working with the game

    def click(self, x, y):
        _, cpos = self.g.frame(self.ctx.win, self.h, self.calib)
        px, py = cpos(x, y)
        t = getattr(self.ctx.inp, "target", None)
        with (t(self.h) if t else contextlib.nullcontext()):
            self.ctx.inp.click(px, py)

    def found(self, names, margin=40):
        self.ctx.win.activate(self.h)
        n, p = self.g.detect(self.scr(), self.ctx.win, self.h, names, margin, self.calib)
        return n, p

    def k(self):
        """How many times to stretch the waits: the game lags - wait longer (the window's pace)."""
        p = getattr(self.ctx, "pace", None)
        return p.factor(self.h) if p else 1.0

    def wait_gone(self, name, sec):
        sec = sec * self.k()
        if name not in self.g.anchors:   # the screen is recognised only by text - just a pause
            self.log.sleep(min(sec, 1.5 * self.k()))
            return True
        t0 = time.time()
        self.log.sleep(0.2)
        while time.time() - t0 < sec:
            n, _ = self.g.detect(self.scr(), self.ctx.win, self.h, [name], 40, self.calib)
            if not n:
                p = getattr(self.ctx, "pace", None)
                if p:
                    p.note(self.h, time.time() - t0)      # how long the game took to react to a press
                return True
            self.log.sleep(0.1)
        p = getattr(self.ctx, "pace", None)
        if p:
            p.note(self.h, sec)
        return False

    def wait_appear(self, name, sec):
        sec = sec * self.k()
        if name not in self.g.anchors:   # the screen is recognised only by text - just a pause
            self.log.sleep(min(sec, 1.5 * self.k()))
            return True
        t0 = time.time()
        self.log.sleep(0.2)
        while time.time() - t0 < sec:
            n, _ = self.g.detect(self.scr(), self.ctx.win, self.h, [name], 40, self.calib)
            if n:
                return True
            self.log.sleep(0.1)
        return False

    def stable(self, name, ms):
        if name not in self.g.anchors:   # the screen is recognised only by text - just a pause
            self.log.sleep(min(ms / 1000, 1.5))
            return True
        t0 = time.time()
        while time.time() - t0 < ms / 1000:
            n, _ = self.g.detect(self.scr(), self.ctx.win, self.h, [name], 40, self.calib)
            if not n:
                return False
            self.log.sleep(0.15)
        return True

    def fail(self, step, why):
        self.fail_reason = f"{step}: {why}"
        fl = getattr(self.ctx, "ai_failed", None)
        if fl:
            fl(self.g, self.c)
        scr = self.scr()
        self.fail_shot = self.log.shot(scr, f"fail_{self.g.id}{self.c}")
        self.log(T("engine.client_failure_at", title=self.g.title, client_no=self.c, step=step, why=why), level="error", shot=self.fail_shot)
        return False

    def text_state(self, scr, any_text=False):
        """Fallback way to recognise a screen - by text (Windows OCR)."""
        ocr = self.ctx.ocr
        if not (ocr and ocr.available and (self.g.text_states or any_text)):
            return None, ""
        x, y, w, hh = self.ctx.win.rect(self.h)
        lines = ocr.read(scr.pil(x, y, w, hh))
        txt = vision.norm_text(" | ".join(l["text"] for l in lines))
        for rx, st in self.g.text_states:
            if rx.search(txt):
                return st, txt
        return None, txt

    # ---- action step
    def cond_ok(self, s, same, state_name):
        if "if" in s and s["if"] not in self.flags:
            return False
        if "ifnot" in s and s["ifnot"] in self.flags:
            return False
        if "once" in s and s["once"] in self.once:
            return False
        if "if_same" in s and same < s["if_same"]:
            return False
        if "recent" in s:
            k, sec = s["recent"]
            if not (k in self.marks and time.time() - self.marks[k] < sec):
                return False
        if "every_sec" in s:
            k = s.get("timer", state_name)
            if time.time() - self.timers.get(k, 0) < s["every_sec"]:
                return False
        return True

    def do_step(self, s, state_name, pos):
        """Performs the step's action. Returns None (continue), True (done) or False (failure)."""
        if "once" in s:
            self.once.add(s["once"])
        if "counter" in s:
            k, mx = s["counter"]
            self.counters[k] = self.counters.get(k, 0) + 1
            if self.counters[k] > mx:
                return self.fail(state_name, f"экран не меняется после {mx} попыток")
        if "every_sec" in s:
            self.timers[s.get("timer", state_name)] = time.time()
        if "click" in s:
            self.click(*s["click"])
        if "click_rel" in s and pos:
            a = self.g.anchors[state_name]
            self.ctx.inp.click(pos[0] + a.w // 2 + s["click_rel"][0], pos[1] + a.h // 2 + s["click_rel"][1])
        for f in s.get("set", []):
            self.flags.add(f)
        if "mark" in s:
            self.marks[s["mark"]] = time.time()
        if "sleep" in s:
            self.log.sleep(s["sleep"] / 1000)
        if "fail" in s:
            return self.fail(state_name, s["fail"])
        if "postpone" in s:
            # 09.12: a patch / closed server - not a client failure: no restarts, the game waits (core/cycle.py postpone_game)
            pp = s["postpone"]
            self.fail_reason = f"{state_name}: {pp['why']}"
            self.fail_shot = self.log.shot(self.scr(), f"update_{self.g.id}{self.c}")
            raise GameUpdating(pp.get("min", 30), pp["why"])
        if "wait_gone" in s:
            self.wait_gone(state_name if pos is not None else state_name, s["wait_gone"] / 1000)
        if "wait_appear" in s:
            nm, ms = s["wait_appear"]
            self.wait_appear(nm, ms / 1000)
        return None

    # ---- main loop
    def run(self, total_sec=600):
        g, win, log = self.g, self.ctx.win, self.log
        h = self.h
        log(T("engine.client_window", title=g.title, c=self.c, h=h, v=win.title(h)))
        win.activate(h)
        log.sleep(0.5)
        g.normalize(win, h, log)
        last, same = "", 0
        t0 = time.time()
        last_seen = time.time()
        last_shot = 0
        sig, sig_t, freeze_tap = None, time.time(), 0
        loops = 0
        while time.time() - t0 < total_sec:
            log.check_stop()
            if not win.exists(h):
                return self.fail("окно", "окно клиента закрылось")
            win.activate(h)
            g.normalize(win, h)
            loops += 1
            scr = self.scr()
            # picture freeze
            if g.freeze:
                s2 = self.signature(scr)
                if s2 != sig:
                    sig, sig_t = s2, time.time()
                fz = g.freeze
                if time.time() - sig_t > fz["fail_sec"]:
                    return self.fail("завис", f"картинка не менялась {fz['fail_sec']} с")
                if (time.time() - sig_t > fz["tap_sec"] and time.time() - freeze_tap > fz["tap_every_sec"]
                        and last in fz["when_last"]):
                    freeze_tap = time.time()
                    log(T("engine.client_the_picture_does_not", title=g.title, c=self.c, v=fz['tap_sec']))
                    self.click(*fz["click"])
            margin = 120 if loops % 6 == 0 else 40
            n, pos = g.detect(scr, win, h, None, margin, self.calib)
            if n and pos:
                self.offer_dataset(scr, n)
                rp = getattr(self.ctx, "replay", None)
                if rp and n == last and rp.wants(g.id, n):   # the Tester accumulates screens recognised twice in a row
                    rp.offer(g.id, n, scr, win.rect(h))
            if (not n and g.geo["mode"] == "origin" and time.time() - last_seen > 20
                    and time.time() - self.last_recal > 30):
                self.last_recal = time.time()      # a search over the whole window is slow - at most once per 30 s
                n, pos = self.recalibrate(scr)
            via_text = ""
            if not n and time.time() - last_seen > 1.5 and loops % 2 == 0:   # the picture is not recognised - quickly try the text
                n, txt = self.text_state(scr)
                if n:
                    via_text = " (по тексту)"
                    pos = None
                    rp = getattr(self.ctx, "replay", None)
                    if rp and n == last:
                        rp.offer_text(g.id, n, txt)
            if not n:
                if time.time() - last_seen > 60 and time.time() - last_shot > 60:
                    last_shot = time.time()
                    _, txt = self.text_state(scr) if self.ctx.ocr and self.ctx.ocr.available else (None, "")
                    shot = log.shot(scr, f"unknown_{g.id}{self.c}")
                    log(T("engine.screen_unknown", title=g.title, c=self.c, secs=int(time.time() - last_seen), text=T("engine.screen_text", txt=txt[:200]) if txt else ''), level="warn", shot=shot)
                    self.ctx.on_unknown(g, self.c, shot, txt)
                for b in g.blind:
                    lasts = b["after_state"] if isinstance(b["after_state"], list) else [b["after_state"]]
                    if last in lasts and time.time() - last_seen > b["after_sec"]:
                        key = "blind_" + str(lasts)
                        if b.get("once") and key in self.once:
                            continue
                        if "every_sec" in b and time.time() - self.timers.get(b.get("timer", key), 0) < b["every_sec"]:
                            continue
                        self.once.add(key)
                        self.timers[b.get("timer", key)] = time.time()
                        log(T("engine.client_screen_not_recognised_after", title=g.title, c=self.c, last=last))
                        self.click(*b["click"])
                # an unfamiliar screen for longer than 15 s - ask the AI operator (its learned rules first, then the neural network)
                fx = getattr(self.ctx, "anchor_fix", None)
                if fx and time.time() - last_seen > 45 and "fixer" not in self.once:   # only if really stuck
                    self.once.add("fixer")                   # Anchor Fixer: an "almost recognised" screen (once per run)
                    try:
                        fx(g, self.c, h, scr)
                    except Exception as e:
                        if isinstance(e, Stopped):
                            raise
                        log(T("engine.anchor_fixer_error", e=e), level="warn")
                # after the login screens an unfamiliar picture is usually just loading: we do not call the AI too early,
                # and we save one snapshot to make an anchor for this screen
                aw = g.d.get("ai_wait") or {}
                quiet = last in (aw.get("after") or [])
                if quiet and time.time() - last_seen > 8 and "loadshot" not in self.once:
                    self.once.add("loadshot")
                    try:
                        log.shot(scr, f"loading_{g.id}_after_{last}")
                    except Exception:
                        pass
                op = getattr(self.ctx, "ai_unknown", None)
                if op and time.time() - last_seen > (aw.get("sec", 15) if quiet else 15):
                    try:
                        if op(g, self.c, h, scr):
                            last_seen = time.time()        # the action was done (or you answered) - the "not recognised" countdown starts again
                            log.sleep(2.5)
                            continue
                    except Exception as e:
                        if isinstance(e, Stopped):
                            raise
                        log(T("engine.ai_operator_error", e=e), level="warn")
                if time.time() - last_seen > g.unknown_fail:
                    return self.fail("неизвестный_экран", f"{g.unknown_fail // 60} минут нет ни одного известного экрана")
                log.sleep(0.15)
                continue
            last_seen = time.time()
            n = g.alias.get(n, n)
            seen = getattr(self.ctx, "ai_seen", None)
            if seen:
                seen(g, self.c, n)
            st = g.states.get(n, {})
            if st.get("text_override") and self.ctx.ocr and self.ctx.ocr.available:
                # the picture is the same but the meaning differs (for example, the schedule is already running) - clarify by the screen text
                _, txt = self.text_state(scr, any_text=True)
                for o in st["text_override"]:
                    if re.search(o["re"], txt):
                        n, pos, via_text = o["state"], None, f" (уточнено по тексту: «{txt[:110]}»)"
                        st = g.states.get(n, {})
                        break
            if n == last:
                same += 1
            else:
                same, last = 0, n
                log(T("engine.client_screen_s", title=g.title, c=self.c, n=n, via_text=via_text, v=int(time.time() - t0)))
            if st.get("done"):
                ms = st.get("stable_ms", 0)
                si = st.get("stable_ms_if")
                if si and si["flag"] in self.flags:
                    ms = si["ms"]
                if not ms or pos is None or self.stable(n, ms):
                    return True
                log(T("engine.client_flashed_and_vanished_this", title=g.title, c=self.c, n=n))
                continue
            lim = st.get("max_same", g.max_same)
            if not st.get("no_same_limit") and same >= lim:
                return self.fail(n, f"экран не меняется после {same} действий")
            log.sleep(0.1)
            for s in st.get("steps", []):
                if not self.cond_ok(s, same, n):
                    continue
                r = self.do_step(s, n, pos)
                if s.get("reset_same"):
                    same = 0
                if r is not None:
                    return r
                break
        return self.fail("общий", f"не дошли до цели за {total_sec // 60} минут")

    def recalibrate(self, scr):
        """L2M: the game picture may have shifted in the window - look for anchors across the whole window and remember the shift."""
        x, y, w, hh = self.ctx.win.rect(self.h)
        apos, _ = self.g.frame(self.ctx.win, self.h, (0, 0))
        for n in self.g.order:
            if n == "l2m_world2":
                continue
            a = self.g.anchors[n]
            ex, ey = apos(a)
            p = a.find(scr, ex, ey, margin=max(w, hh) // 2)
            if p:
                self.calib = (p[0] - ex, p[1] - ey)
                self.log(T("engine.client_the_picture_is_shifted", title=self.g.title, c=self.c, calib=self.calib))
                return n, p
        return None, None

    def signature(self, scr):
        x, y, w, hh = self.ctx.win.rect(self.h)
        out = []
        for fx in (0.15, 0.35, 0.5, 0.65, 0.85):
            for fy in (0.2, 0.4, 0.6, 0.8):
                p = scr.pixel(x + w * fx, y + hh * fy)
                out.append(tuple(p) if p is not None else None)
        return tuple(out)
