"""Vampir: чтение алмазов (строка «Обычный алмаз» в раскрытом списке, запасные вырезки и эталоны цифр). Перенесено из
core/cycle.py (общий read_rv_diamond разделён по играм дословно: остались только ветки Vampir). Runner - через
VampirDiamondsMixin."""


class VampirDiamondsMixin:
    # области чтения - как в первой версии (координаты окна при размере ww x wh)
    VAMPIR_DIAMOND = {'ww': 2576, 'wh': 1408, 'rect': [1060, 288, 520, 60], 'rect_val': [1380, 288, 200, 60], 'open': [1486, 80], 'opts': [[4, 190], [3, 190], [2, 160]]}

    def read_vampir_diamond(self, idx, game, nick, h):
        """Vampir: тот же способ, что в первой версии (OCR строки «Обычный алмаз»), внутри агента: окно на место ->
        разбудить если спит -> прочитать -> отправить. Перенесено из общего read_rv_diamond (ветки kind == "vampir")."""
        kind = "vampir"
        from core import diamond_ocr as DO
        from core import l2m_diamonds as L2      # asleep(): общий признак тёмного экрана
        K = self.VAMPIR_DIAMOND
        tag = f"алмазы {game} / {nick}: "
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

        def vampir_list_open():
            scr = self.ctx.grab()
            lo, hi, n = 255, 0, 0
            for x, y in [[1300, 181], [1300, 238], [1300, 311], [1250, 262], [1350, 262], [1060, 262], [1100, 205],
                         [1400, 205], [1500, 262]]:
                px = scr.pixel(*P(x, y))
                if px is not None:
                    m = int(max(px[:3]))
                    lo, hi, n = min(lo, m), max(hi, m), n + 1
            return n >= 7 and hi < 50 and hi - lo <= 14

        st = {"clicked": False, "alt": 0, "alt_open": False}
        raws = []

        def read_vampir(do_open=True):
            if do_open and not vampir_list_open():
                self.ctx.inp.click(*P(*K["open"]))
                st["clicked"] = True
                self.log.sleep(0.35)
            a = crop(K["rect"])
            if a is None:
                return ""
            first = ""
            for sc, thr in K["opts"]:
                txt = self._ocr_text(DO.binarize(a, thr=thr, scale=sc))
                raws.append(txt.replace("\n", " ")[:40] or "-")
                d = DO.parse_digits_row(txt)
                if not d and DO.row_has_label(txt):
                    # 01.12 13:57 Hanniba (1 871): подпись читается, число - нет (большой разрыв, тысячи с пробелом): читаем
                    # правую часть строки отдельно и склеиваем цифры. Дальше действует та же сверка двух проходов
                    b = crop(K["rect_val"])
                    if b is not None:
                        # 01.12 15:01: русский OCR на узкой вырезке с числом отдаёт пустоту (на кадре число отлично читается
                        # другим движком) - пробуем английский распознаватель цифр и большие поля вокруг числа
                        for lg, pd in ((None, 12), ("en", 12), ("en", 50), (None, 50)):
                            txt2 = self._ocr_text(DO.binarize(b, thr=thr, scale=sc, pad=pd), lg)
                            raws.append(f"v{lg or 'ru'}{pd}:" + (txt2.replace("\n", " ")[:20] or "-"))
                            d = DO.parse_value_only(txt2)
                            if d:
                                break
                        if not d:
                            # OCR движка число не отдаёт совсем - читаем цифры по эталонам шрифта (core/vdigits.py)
                            from plugins.vampir import vdigits
                            t_ = vdigits.read(b)
                            raws.append("tpl:" + (t_ or "-"))
                            d = t_ if DO.valid(t_) else ""
                if not d:
                    continue
                if not first:
                    first = d
                    continue
                if d != first:
                    return ""          # проходы не совпали - не угадываем
                break
            return first if DO.valid(first) else ""

        def sleep_screen():
            from core.shared import sleep_screen as _ss
            return _ss(self.ctx, gd, self.win, h, kind, lambda: self._ocr_text(self.ctx.grab().pil(wx, wy, ww, wh)))

        img = window()
        woke = False
        if img is not None and L2.asleep(img):
            wake()
            woke = True
        read = read_vampir
        val = read()
        if not val and not woke:
            if sleep_screen():
                self.wake(kind, h, force=True)
            else:
                wake()
            woke = True
            val = read()
        if not val and not st["clicked"]:
            self.ctx.inp.click(*P(*K["open"]))           # список сочли раскрытым, а числа нет - кликаем принудительно
            st["clicked"] = True
            self.log.sleep(0.35)
            val = read_vampir(False)
        tries = 0
        while not val and tries < 4:                    # цифры могли закрыть всплывающим сообщением - ждём и читаем снова
            tries += 1
            self.log.sleep(1.0)
            val = read() or ""
        if not val:
            shot = self._diamond_shot(window(), kind)
            self.log(f"{tag}не прочитано (чтения: {raws[-6:]})", level="warn", shot=shot)
            self._diamond_http("PUT", "/api/diamonds/fail", {"game": game, "nickname": nick, "reason": "число не распознано"})
            return tag + "НЕ РАСПОЗНАНО, ничего не отправлено"
        def reread():
            v = read()
            return int(v) if v else None
        return self._diamond_send(idx, game, nick, int(val), reread=reread, shot=window)
