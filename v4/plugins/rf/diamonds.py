"""RF: reading diamonds from the panel (RF digit templates, a fallback list by circle i). Moved from core/cycle.py
(the common read_rv_diamond split by game verbatim: only the RF branches stayed). Runner gets the method through RFDiamondsMixin."""
from autonomo.i18n import T  # noqa: E402
import os

from core.errors import Stopped  # noqa: F401


class RFDiamondsMixin:
    # reading areas - as in the first version (window coordinates at size ww x wh)
    RF_DIAMOND = {'ww': 2576, 'wh': 1408, 'rects': [[923, 88, 175, 45], [923, 37, 175, 45], [923, 55, 175, 45], [923, 19, 175, 45], [923, 108, 175, 45], [923, 126, 175, 45]], 'alt': {'open': [1603, 57], 'rect': [1440, 100, 520, 60], 'opts': [[4, 190], [3, 190], [2, 160]]}}

    def read_rf_diamond(self, idx, game, nick, h):
        """RF: the same method as in the first version (RF digit templates), inside the agent: window into place -> wake if asleep ->
                read -> send. Moved from the common read_rv_diamond (branches kind == "rf")."""
        kind = "rf"
        from core import diamond_ocr as DO
        from core import l2m_diamonds as L2      # asleep(): the common dark screen sign
        K = self.RF_DIAMOND
        tag = f"алмазы {game} / {nick}: "
        tpl = os.path.join(os.path.dirname(self.base), "rf_digits.txt")
        gd = self.games[kind]
        self.win.activate(h)
        self.log.sleep(0.3)
        gd.normalize(self.win, h)
        wx, wy, ww, wh = self.win.rect(h)
        sx, sy = ww / K["ww"], wh / K["wh"]
        P = lambda x, y: (wx + round(x * sx), wy + round(y * sy))

        def crop(r, scr=None):
            X, Y = P(r[0], r[1])
            return (scr or self.ctx.grab()).crop(X, Y, round(r[2] * sx), round(r[3] * sy))

        def window():
            return self.ctx.grab().crop(wx, wy, ww, wh)

        def wake():
            self.wake(kind, h)

        st = {"clicked": False, "alt": 0, "alt_open": False}
        raws = []

        def read_rf():
            scr = self.ctx.grab()
            for r in K["rects"]:
                a = crop(r, scr)
                if a is None:
                    continue
                d = DO.rf_tpl(a, tpl)
                raws.append(d or "-")
                if DO.valid(d):
                    return d
            return ""

        def read_rf_alt():
            alt = K["alt"]
            for i in range(4):
                if i >= 1 and not st["alt_open"] and st["alt"] < 2 and i in (1, 3):
                    self.log(T("rf.diamonds.no_value_in_the_top", tag=tag))
                    self.ctx.inp.click(*P(*alt["open"]))
                    st["alt"] += 1
                    st["clicked"] = True
                if i >= 1:
                    self.log.sleep(0.7)
                a = crop(alt["rect"])
                if a is None:
                    continue
                res, txt = "", ""
                for sc, thr in alt["opts"]:
                    txt = self._ocr_text(DO.binarize(a, thr=thr, scale=sc), "en")
                    if "лмаз" in txt:
                        st["alt_open"] = True
                    res = DO.alt_digits_line(txt)
                    if res:
                        break
                if not res:
                    txt = self._ocr_text(DO.binarize(a, thr=190, scale=4))
                    if "лмаз" in txt:
                        st["alt_open"] = True
                    res = DO.alt_digits_line(txt)
                raws.append("i:" + txt.replace("\n", " ")[:40])
                if DO.valid(res):
                    st["alt_open"] = True
                    return res
            return ""

        def sleep_screen():
            from core.shared import sleep_screen as _ss
            return _ss(self.ctx, gd, self.win, h, kind, lambda: self._ocr_text(self.ctx.grab().pil(wx, wy, ww, wh)))

        img = window()
        woke = False
        if img is not None and L2.asleep(img):
            wake()
            woke = True
        read = read_rf
        val = read()
        if not val and not woke:
            if sleep_screen():
                self.wake(kind, h, force=True)
            else:
                wake()
            woke = True
            val = read()
        if not val:
            val = read_rf_alt()
        tries = 0
        while not val and tries < 4:                    # the digits could have been covered by a popup message - we wait and read again
            tries += 1
            self.log.sleep(1.0)
            val = read() or (read_rf_alt() if st["alt"] < 3 else "")
        if val and not st["alt_open"]:
            # RF top row: we accept the number only if the second reading matched (after waking the picture is still being drawn)
            self.log.sleep(0.3)
            again = read_rf()
            if again != val:
                self.log.sleep(0.5)
                val2 = read_rf()
                val = val2 if val2 and val2 == again else ""
        if not val:
            shot = self._diamond_shot(window(), kind)
            self.log(T("rf.diamonds.not_read_readings", tag=tag, v=raws[-6:]), level="warn", shot=shot)
            self._diamond_http("PUT", "/api/diamonds/fail", {"game": game, "nickname": nick, "reason": "число не распознано"})
            return tag + "НЕ РАСПОЗНАНО, ничего не отправлено"
        def reread():
            v = read()
            return int(v) if v else None
        return self._diamond_send(idx, game, nick, int(val), reread=reread, shot=window)
