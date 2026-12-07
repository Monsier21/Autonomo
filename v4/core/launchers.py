"""Launchers: common techniques (finding the launcher window, clicks, dialogs). The launchers themselves are plugins: plugins/launchers/netmarble
(RF Online, Vampir) and plugins/launchers/purple (Lineage2M)."""
from autonomo.i18n import T  # noqa: E402
import os
import re
import subprocess
import time

import psutil
from .errors import Stopped

from plugins.launchers.netmarble.launcher import NETMARBLE_EXE, NETMARBLE_PATH, NetmarbleMixin  # noqa: F401  (Netmarble - a launcher plugin)
from plugins.launchers.purple.launcher import PURPLE_EXE, PURPLE_PATH, PurpleMixin  # noqa: F401  (Purple - a launcher plugin)


class Launchers(NetmarbleMixin, PurpleMixin):
    def __init__(self, ctx, anchors, games):
        self.ctx = ctx
        self.win = ctx.win
        self.inp = ctx.inp
        self.log = ctx.log
        self.a = anchors          # launcher anchors (plugins/launchers/anchors)
        self.games = games        # id -> GameDef

    def vram_ok(self, what):
        """Launch with an eye on video memory (VramGate from the Runner); without it - always allowed."""
        g = getattr(self, "vram_gate", None)
        return g.ok(what) if g else True

    # ---------- primitives ----------
    def grab(self):
        return self.ctx.grab()

    def find_rel(self, h, name, margin=40):
        x, y, _w, _h = self.win.rect(h)
        a = self.a[name]
        return a.find(self.grab(), x + a.x, y + a.y, margin)

    def find_screen(self, name, margin=80):
        a = self.a[name]
        return a.find(self.grab(), a.x, a.y, margin)

    def _front(self, h):
        """During a "ahead" launch a new game window may grab the focus: before a click/Esc the launcher
                returns to the top; if it fails - the action is not done (False). In normal mode always True."""
        fg = getattr(self.win, "foreground", None)
        if not h or not fg or getattr(self, "_pending", None) is None:
            return True
        try:
            same = lambda: fg() == h or self.win.pid(fg()) == self.win.pid(h)
            if same():
                return True
            self.win.activate(h)
            self.log.sleep(0.4)
            if same():
                return True
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            return True
        self.log(T("launchers.the_launcher_is_not_in"), level="warn")
        return False

    def lclick(self, h, x, y, rw=1616, rh=1028):
        # the launcher window must be on top: a new game window (an "ahead" launch) may grab the focus -
        # then the click would go elsewhere. Someone else's window on top - bring the launcher back, failed - do not click.
        if not self._front(h):
            return
        wx, wy, ww, wh = self.win.rect(h)
        self.inp.click(wx + x * ww / rw, wy + y * wh / rh, hover=True, after=0)

    def dismiss_dialog(self, why):
        """The launcher's "Game launched" window blocks clicks: press OK. True - the window was there."""
        was = False
        for _ in range(3):
            p = self.find_screen("launcher_dialog")
            if not p:
                return was
            was = True
            self.log(T("launchers.launch_the_launcher_window_game", why=why))
            self.inp.click(p[0] + 165, p[1] + 138, after=0)
            self.log.sleep(1.2)
        return was

    def find_launcher(self, exe, minw, minh, timeout, start_path):
        t0 = time.time()
        started = False
        while time.time() - t0 < timeout:
            self.log.check_stop()
            best, area = 0, 0
            for h in self.win.list_windows():
                if self.win.exe(h) != exe:
                    continue
                if self.win.is_min(h):
                    self.win.restore(h)
                    time.sleep(0.6)
                _x, _y, w, hh = self.win.rect(h)
                if w >= minw and hh >= minh and w * hh > area:
                    best, area = h, w * hh
            if best:
                return best
            el = time.time() - t0
            running = any(p.info["name"] and p.info["name"].lower() == exe for p in psutil.process_iter(["name"]))
            if not started and ((el > 1 and not running) or el > 8):
                started = True
                self.log(T("launchers.launch_the_launcher_is_not", exe=exe))
                try:
                    subprocess.Popen([start_path], cwd=os.path.dirname(start_path))
                except Exception as e:
                    self.log(T("launchers.launch_could_not_start", start_path=start_path, e=e), level="error")
            self.log.sleep(0.5)
        return 0

    # ---------- nicks, login, launching the selected row ----------
    @staticmethod
    def _letters(s):
        from .cycle import nick_key
        return "".join(ch for ch in nick_key(s or "") if ch.isalnum())

    def canon(self, raw_name, names):
        """A nick read from the button (with OCR junk: ". <nick>", a garbled nick) -> the nearest known nick."""
        import difflib
        r = Launchers._letters(raw_name)
        if len(r) < 2:
            return ""
        best, score = "", 0.0
        for n in names:
            sc = difflib.SequenceMatcher(None, r, Launchers._letters(n)).ratio()
            if sc > score:
                best, score = n, sc
        return best if score >= 0.6 else ""

    def say(self, text):
        cb = getattr(self, "notify", None)
        if cb:
            try:
                cb("⚠️ " + text)
            except Exception:
                pass

