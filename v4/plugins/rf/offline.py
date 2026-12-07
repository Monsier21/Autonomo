"""RF: the offline remainder in the "Leave the game?" window (the window cross -> read -> "No"). Moved from core/collector.py verbatim."""
from core.collector_common import Stopped, re  # noqa: F401


class RFOfflineMixin:
    def _left_rf(self, h, nick):
        g, where = "rf", "RF офлайн"
        self.cur_h = h
        if not self.win.activate(h):
            return None
        self.log.sleep(0.8)
        x, y, w, hh = self.rect(h)
        self.click(x + w - 34, y + 18, f"RF {nick}: крестик окна (читаю остаток офлайна)", g, h, where, "крестик окна", "offline")
        dlg = None
        for _ in range(int(6 * self._k(h)) + 4):
            self.log.sleep(1.0)
            if not self.win.exists(h):
                return None
            dlg = self.words(g, h)
            if self.phrase(dlg, self._plug("rf").off_go, exact=True):
                break
        if not (dlg and self.phrase(dlg, self._plug("rf").off_go, exact=True)):
            self.log(f"запас офлайна: RF {nick} - после крестика нет окна «Режим вне игры»; вижу: "
                     f"{self.full_text(dlg or [])[:160]}", level="warn")
            return None
        left = self._left_from(dlg)
        if not left:
            # 07.12: the window text was read, but the time to the right of "Offline mode time" was not ("...offline 8 no"): white digits
            # on a dark plate. We reread only this piece, larger
            try:
                ln = next((ws for t, ws in dlg if "вне игры" in t and "время" in t), None)
                if ln:
                    lx1 = max(wd["x"] + wd["w"] for wd in ln)
                    ly0 = min(wd["y"] for wd in ln)
                    ly1 = max(wd["y"] + wd["h"] for wd in ln)
                    lw = lx1 - min(wd["x"] for wd in ln)
                    pad = (ly1 - ly0) * 0.6
                    reg = ((lx1 - x) / w, (ly0 - pad - y) / hh, (lx1 + lw * 0.8 - x) / w, (ly1 + pad - y) / hh)
                    tt = self.full_text(self.words(g, h, region=reg, scale=3))
                    m_ = re.search(r"(\d{1,2})\s?[:.]\s?(\d{2})\s?[:.]\s?(\d{2})", tt)
                    if m_:
                        left = int(m_.group(1)) * 60 + int(m_.group(2))
                        self.log(f"запас офлайна: RF {nick} - время дочитано отдельно: {m_.group(0)}")
            except Exception as e_:
                if isinstance(e_, Stopped):
                    raise
        if not left:
            left = self._left_rf_white(h, nick, dlg)
        if not left:
            shot = self.log.shot(self.ctx.grab(), "rf_offline_left")      # window frame - to work out what was not read
            self.log(f"запас офлайна: RF {nick} - время в окне не прочитано; вижу: {self.full_text(dlg)[:200]}", level="warn",
                     shot=shot)
        # 06.12 (your frame): in the "Leave the game?" window the buttons are "No" / "Yes" / "Offline mode" - there is no "Cancel", and the former
        # fallback (back) could miss next to "Yes" (leaving the game). We press only "No" or "Cancel"; if absent -
        # the cross of the question window itself at the top right. We never touch "Yes" and "Offline mode".
        cancel = [c for c in self.phrase(dlg, ("нет", "отмена"), exact=True) if self._is_button(c[0])]
        if cancel:
            c = sorted(cancel, key=lambda c: (-c[2], c[1]))[0]        # the bottom row of buttons, the leftmost
            self.click(c[1], c[2], f"RF {nick}: «{c[3].capitalize()}» (остаток {'прочитан' if left else 'не прочитан'}, "
                                   "из игры не выхожу)")
        else:
            self.log(f"запас офлайна: RF {nick} - в окне нет «Нет»/«Отмена», закрываю крестиком окна-вопроса", level="warn")
            self.click(x + w * 0.676, y + hh * 0.315, f"RF {nick}: крестик окна «Выйти из игры?»")
        self.log.sleep(1.0)
        if self.win.exists(h) and self.phrase(self.words(g, h), self._plug("rf").off_go, exact=True):
            self.log(f"запас офлайна: RF {nick} - окно «Режим вне игры» не закрылось", level="warn")
        return left

    def _left_rf_white(self, h, nick, dlg):
        """The RF remainder by the white digits "⧗06:09:16" to the right of "Offline mode time". 07.12 (your frame 13:57): the digits are purely
                white (>=215), the caption and clock icon are grey - we keep only the white, large, with English OCR (like diamonds).
                Where to look: to the right of the WORD "offline" of this caption (the OCR line caught garbage and "No" - the end of the line ran past
                the digits), otherwise - the permanent place in the window (frame 2560x1440: digits x 0.555-0.607, y 0.566-0.587).
                Ordinary window reading does not see the digits, but sees the game clock "3:57" - we do not take it."""
        from core import diamond_ocr as DO
        x, y, w, hh = self.rect(h)
        regs = []
        for t, ws in dlg or []:
            if "вне игры" in t and ("время" in t or "режима" in t):
                lab = [wd for wd in ws if wd["t"].startswith("игр")]
                first = [wd for wd in ws if wd["t"].startswith(("врем", "режима"))]
                if lab:
                    e = lab[-1]
                    lx1, lh = e["x"] + e["w"], e["h"]
                    lw = lx1 - (first[0]["x"] if first else e["x"] - 6 * e["w"])
                    regs.append((int(lx1 + lh * 0.3), int(e["y"] - lh * 0.6), int(lx1 + lw * 0.8), int(e["y"] + lh * 1.6)))
                break
        regs.append((int(x + w * 0.535), int(y + hh * 0.553), int(x + w * 0.66), int(y + hh * 0.60)))
        seen = []
        from plugins.rf import lcd_digits
        for X0, Y0, X1, Y1 in regs:
            a_ = self.ctx.grab().crop(X0, Y0, X1 - X0, Y1 - Y0)
            if a_ is None:
                continue
            # 07.12 14:03: OCR on this "electronic" font is empty on all attempts - first the segment parse of the digits;
            # we believe it only if two thresholds gave the same and it is a valid time (minutes/seconds < 60)
            r1, r2 = lcd_digits.read(a_, 215), lcd_digits.read(a_, 200)
            seen.append(f"сегм:{r1}")
            m_ = re.fullmatch(r"(\d{1,2}):([0-5]\d):([0-5]\d)", r1 or "")
            if m_ and r1 == r2:
                self.log(f"запас офлайна: RF {nick} - время прочитано по сегментам цифр: {r1}")
                return int(m_.group(1)) * 60 + int(m_.group(2))
            from PIL import ImageFilter
            for thr, thick in ((215, False), (215, True), (200, False), (230, True)):
                img = DO.binarize(a_, thr=thr, scale=4)
                if thick:                                  # font strokes of 1 pixel - thicker (black on white)
                    img = img.filter(ImageFilter.MinFilter(5))
                tt = self.r._ocr_text(img, "en")
                seen.append(tt.replace("\n", " ")[:20])
                tt = tt.translate(str.maketrans("OoОоDQ", "000000"))
                m_ = re.search(r"(\d{1,2})\s?[:.]\s?(\d{2})\s?[:.]\s?(\d{2})", tt)
                if m_:
                    self.log(f"запас офлайна: RF {nick} - время дочитано по белым цифрам: {m_.group(0)}")
                    return int(m_.group(1)) * 60 + int(m_.group(2))
        self.log(f"запас офлайна: RF {nick} - белые цифры не прочитаны (мест {len(regs)}), OCR дал: {seen}", level="warn")
        return None
