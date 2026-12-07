"""Vampir: "character died", fast saving mode, waking. Moved from core/cycle.py verbatim."""
import time  # noqa: F401

from core import vision  # noqa: F401
from core.errors import Stopped  # noqa: F401


class VampirRunnerMixin:
    def vampir_dead(self, h):
        """The health bar at the top left is empty (0/...) - the character is dead. Red bar: x 104..380, y 45..54."""
        self.win.activate(h)
        self.games["vampir"].normalize(self.win, h)
        scr = self.ctx.grab()
        _, cpos = self.games["vampir"].frame(self.win, h)
        red = 0
        for y in (47, 52):
            for x in range(106, 380, 6):
                p = scr.pixel(*cpos(x, y))
                if p is not None and p[0] > 140 and p[1] < 90 and p[2] < 90:
                    red += 1
        return red < 3

    def vampir_quick_eco(self, h):
        """Vampir woke in the world. First we just press the saving mode (without the menu): if the sleeping screen says
                "Support mode" - support was running anyway, done. Otherwise returns False - then we take the full path through the menu."""
        gd = self.games["vampir"]
        self.win.activate(h)
        gd.normalize(self.win, h)
        _, cpos = gd.frame(self.win, h)
        self.ctx.inp.click(*cpos(64, 1120))
        self.log.sleep(3)
        scr = self.ctx.grab()
        n, _ = gd.detect(scr, self.win, h, ["v_sleep", "economy"])
        txt = ""
        if self.ctx.ocr and self.ctx.ocr.available:
            x, y, w, hh = self.win.rect(h)
            txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(scr.pil(x, y, w, hh))))
        if (n or "спящего режима" in txt) and ("режим поддержки" in txt or not (self.ctx.ocr and self.ctx.ocr.available)):
            return True
        self.log(f"проверка: Vampir окно {h} - после экономного режима «Режим поддержки» не видно, включаю поддержку через меню")
        if n or "спящего режима" in txt:
            self.vampir_wake(h)
        return False

    def vampir_wake(self, h):
        """Exit from sleep mode - the common wake."""
        self.wake("vampir", h)
