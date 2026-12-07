"""Сборщик, RF: аукцион (красные точки), событие, разбор инвентаря. Методы подмешиваются в Collector."""
from core.collector_common import (CLAIM, SectionStop, Stopped, TAP_CLOSE, np, re, reddots, time)
from plugins.rf.layout import RB, RF_BOARD, RF_EVENT_CLOSE, RF_EVENT_DOT, RF_EVENT_ICON


def rf_auc_dots(arr, y0, y1, xmax=0.55):
    """Красные точки в полосе [y0, y1) по высоте и до xmax по ширине: [(x, y)] в долях. Мягкая маска красного."""
    import numpy as np
    H, W = arr.shape[:2]
    s = W / 2560.0
    r, g, b = (arr[..., i].astype(int) for i in range(3))
    m = (r - g > 60) & (r - b > 40)
    m[:int(H * y0)] = False
    m[int(H * y1):] = False
    m[:, int(W * xmax):] = False
    out = []
    seen = np.zeros_like(m)
    ys, xs = np.nonzero(m)
    for y0_, x0_ in zip(ys, xs):
        if seen[y0_, x0_]:
            continue
        stack, pts = [(y0_, x0_)], []
        seen[y0_, x0_] = True
        while stack:
            cy, cx = stack.pop()
            pts.append((cy, cx))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        py = [q[0] for q in pts]
        px = [q[1] for q in pts]
        bh, bw = max(py) - min(py) + 1, max(px) - min(px) + 1
        if len(pts) >= 20 * s * s and 5 * s <= bh <= 40 * s and 4 * s <= bw <= 40 * s:
            out.append(((min(px) + bw / 2) / W, (min(py) + bh / 2) / H))
    return sorted(out)
def rf_auc_active(arr):
    """Какой раздел аукциона открыт по шапке: у активного заголовок белый, у неактивного серый. 'world' / 'usual' / None."""
    import numpy as np
    H, W = arr.shape[:2]

    def white(x0, x1):
        r = arr[int(H * .05):int(H * .09), int(W * x0):int(W * x1)].astype(int)
        return int((r.min(axis=2) > 215).sum())
    wo, us = white(.075, .22), white(.26, .40)
    if max(wo, us) < 20 * (W / 2560.0) ** 2:
        return None
    return "usual" if us > wo else "world"



class RFMixin:
    # RF «Розыгрыш благодарности»: «Имеется N» - число шрифтом игры OCR не читает (проверено по записи),
    # поэтому так: жмём закрытое серое поле; поле открылось - купон был, повторяем; не открылось - купонов нет.
    def rf_grey_cells(self, h):
        import numpy as np
        x, y, w, hh = self.rect(h)
        scr = self.ctx.grab()
        x0, dx, y0, dy = RF_BOARD
        out = []
        for j in range(5):
            for i in range(5):
                cx, cy = x + w * (x0 + dx * i), y + hh * (y0 + dy * j)
                r = int(w * 0.018)
                a = scr.crop(int(cx - r), int(cy - r), 2 * r, 2 * r)
                if a is None:
                    continue
                a = a[..., :3].astype(int)
                sat = float((a.max(axis=2) - a.min(axis=2)).mean())
                bright = float(np.percentile(a.max(axis=2), 99))
                mean = float(a.mean())
                if sat < 35 and bright < 215 and mean > 70:     # серое закрытое поле (не тёмное открытое с галочкой)
                    out.append((cx, cy))
        return out
    def rf_draw(self, g, h, lines, where):
        txt = self.full_text(lines)
        only = getattr(self, "only", None)
        board_ok = self.on("rf", "board") or bool(only and tuple(only[:2]) == ("rf", "events"))   # проверка «событий» - доска в их записи
        if g != "rf" or not board_ok or "благодарности" not in txt or "имеется" not in txt \
                or getattr(self, "_draw_done", False):
            return False
        cells = self.rf_grey_cells(h)
        if not cells:
            return False
        cx, cy = cells[0]
        if not self.click(cx, cy, f"{where}: открываю поле доски розыгрыша (тратит купон, если есть)", g, h, where,
                          "поле доски", "claim"):
            self._draw_done = True
            return False
        self.log.sleep(1.5)
        self.handle_popup(g, h, self.words(g, h))
        if len(self.rf_grey_cells(h)) >= len(cells):
            self.log(f"{where}: поле не открылось - купонов больше нет")
            self._draw_done = True
            return False
        return True
    # ---------- события RF (запись 30.11 19:47): список справа с красными ромбами, внутри - календари и доска ----------
    def rf_list_dots(self, h):
        """Красные ромбы у пунктов списка событий справа: [(x, y)] на экране (своя маска - find_dots пропускал часть)."""
        from plugins.rf.rf_calendar import list_diamonds
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        return [(x + dx, y + dy) for dx, dy in list_diamonds(a, w)] if a is not None else []

    def rf_ready_cell(self, h, lines, skip):
        """Календарь «День N»: ячейка со светлой рамкой (награда доступна сегодня) - не красная точка, а подсветка."""
        from plugins.rf.rf_calendar import ready_cells
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return None
        ws = [dict(t=q["t"], x=q["x"] - x, y=q["y"] - y, w=q["w"], h=q["h"]) for _, wl in lines for q in wl]
        info = []
        found = ready_cells(a, ws, w, info)
        self._cal_info = "; ".join(info)
        for cx, cy in found:
            if (round(cx / 25), round(cy / 25)) not in skip:
                return x + cx, y + cy
        return None

    def rf_event_content(self, g, h, where):
        """Внутри открытого события: доска (билеты), подсвеченная награда дня, кнопки «получить». Окно наград закрываем."""
        x, y, w, hh = self.rect(h)
        got, skip, retried = 0, set(), False
        for _ in range(8):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            if self.rf_draw(g, h, lines, where):
                got += 1
                continue
            c = self.rf_ready_cell(h, lines, skip)
            if c:
                skip.add((round((c[0] - x) / 25), round((c[1] - y) / 25)))
                if self.click(c[0], c[1], f"{where}: награда дня (ячейка со светлой рамкой)", g, h, where, "награда дня", "claim"):
                    got += 1
                    self.log.sleep(1.3)
                continue
            btn = [b for b in self.phrase(lines, CLAIM) if b[1] < x + w * 0.70 and b[2] > y + hh * 0.08
                   and self.standalone(b, lines) and self.active(b[4])
                   and (round(b[1] / 25), round(b[2] / 25)) not in skip]
            if btn:
                b = sorted(btn, key=lambda b: (-len(b[3]), b[2]))[0]
                skip.add((round((b[1] - x) / 25), round((b[2] - y) / 25)))
                if self.click(b[1], b[2], f"{where}: «{b[3]}»", g, h, where, b[3], "claim"):
                    got += 1
                    self.log.sleep(1.0)
                continue
            if not got and not retried:                 # страница пункта могла ещё не прорисоваться - один повтор
                retried = True
                self.log.sleep(1.5)
                continue
            if not got:
                self.log(f"сборщик: {where} - в пункте нечего забрать; {getattr(self, '_cal_info', '') or 'не календарь'}")
                self.trace("событие_ничего_не_нашли", lines, lossless=True)
            break
        return got

    def rf_events_walk(self, g, h, where="RF «событие»"):
        """Окно событий: пункты списка с красным ромбом - по очереди (список листаем вверх, как в записи), в каждом
        забираем всё доступное. (забрано, пунктов открыто)."""
        x, y, w, hh = self.rect(h)
        k = w / 2000.0
        if self.in_world(g, h):                 # окно событий не открылось - в мире красные ромбы квестов, их не трогаем
            return 0, 0
        got = items = scrolls = 0
        tried = set()
        for _ in range(16):
            self.log.check_stop()
            p = self.handle_popup(g, h, self.words(g, h))
            if p == "stop":
                break
            if p:
                continue
            dots = [d for d in self.rf_list_dots(h) if (scrolls, round(d[1] / 30)) not in tried]
            if dots:
                dx, dy = min(dots, key=lambda d: d[1])
                tried.add((scrolls, round(dy / 30)))
                if not self.click(dx - 117 * k, dy + 34 * k, f"{where}: пункт списка с красным ромбом", g, h, where, "пункт списка", "nav"):
                    continue
                items += 1
                self.log.sleep(1.2)
                got += self.rf_event_content(g, h, where)
                if any(abs(px - dx) < 40 * k and abs(py - dy) < 40 * k for px, py in self.rf_list_dots(h)):
                    self.log(f"сборщик: {where} - после обхода у пункта красный ромб остался (награды откроются позже или не распознаны)", level="warn")
                continue
            if scrolls >= 3:
                break
            scrolls += 1
            from autonomo.platform.pace import local_diff, sig
            col = lambda: sig(self.ctx.grab().crop(int(x + w * 0.70), y, int(w * 0.20), hh))
            before = col()
            self.log(f"сборщик: {where} - листаю список событий ({scrolls})")
            self.ctx.inp.swipe(int(x + w * 0.79), int(y + hh * 0.78), int(x + w * 0.79), int(y + hh * 0.29), steps=30, dur=0.5)
            self.log.sleep(1.0 * self.k(h))
            if local_diff(before, col()) < 6:
                break
        return got, items

    def rf_event_bar(self, h, nick):
        """RF: значок «Событие» в верхней панели - если у него красная точка: зайти, забрать (точки/кнопки/доска),
        закрыть крестиком окна (Esc в RF такие окна не закрывает)."""
        g = "rf"
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        ex, ey = RF_EVENT_DOT
        if not any(abs(dx / w - ex) < 0.012 and abs(dy / hh - ey) < 0.02 for dx, dy, _ in dots):
            self.log(f"сборщик: RF {nick} - у значка «Событие» красной точки нет")
            return 0
        if not self.click(x + w * RF_EVENT_ICON[0], y + hh * RF_EVENT_ICON[1], "RF: значок «Событие» (верхняя панель)",
                          g, h, "панель", "событие", "nav"):
            return 0
        self.log.sleep(1.5)
        got = 0
        try:
            got, items = self.rf_events_walk(g, h)
            if not items:                    # ромбов в списке не нашли - прежний общий обход (кнопки/точки)
                got = self.crawl(g, h, "RF «событие»")
        except SectionStop:
            pass
        if not self.in_world(g, h):
            self.click(x + w * RF_EVENT_CLOSE[0], y + hh * RF_EVENT_CLOSE[1], "RF: закрываю окно события (крестик)")
            self.nap(1.0)
        return got
    def paid_rf(self, h, nick, only=None, lines=None):
        """Аукцион: вкладка «Оплата» -> «Оплатить» (алмазы за проданные вещи, запись 30.11); «Все заново» - перевыставить
        непроданное (комиссия)."""
        pay, relist = self.on("rf", "auction_pay"), self.on("rf", "auction_relist")
        if not (pay or relist) or only not in (None, "аукцион") or not self.go("rf", h, "аукцион", lines=lines if only else None):
            return
        try:
            if pay:
                self._rf_auction_pay(h, nick)
            if relist:
                self.crawl("rf", h, f"RF {nick} аукцион", extra=("все заново",))
        finally:
            self.back("rf", h, 3)
    def _rf_auction_pay(self, h, nick):
        """Вкладка «Оплата» по подписи (точка красная только рядом - жать по ней вслепую нельзя), кнопка «Оплатить» -
        внизу справа, пока есть неоплаченные предметы («Нет неоплаченных предметов» - готово)."""
        # у «Мирового рынка» и «Обычного аукциона» своя вкладка «Оплата»; жмём только там, где красная точка (запись 30.11)
        total = 0
        sec_dots = self._rf_auc_dots(h, 0.0, 0.075)
        worlds = [d for d in sec_dots if d[0] < 0.31]
        usual = [d for d in sec_dots if d[0] >= 0.31]
        self.log(f"сборщик: RF {nick} - аукцион, точки в шапке: мировой рынок={'да' if worlds else 'нет'}, "
                 f"обычный аукцион={'да' if usual else 'нет'}")
        for sec, has in (("мировой рынок", worlds), ("обычный аукцион", usual)):
            self.log.check_stop()
            # 05.12: точка «обычного аукциона» в шапке тусклая и не находилась (обычный=нет при точке в меню) - раздел
            # пропускали. Заходим в него всегда: нет точки на вкладке «Оплата» - _rf_auction_pay_tab вернётся сразу
            if not has and sec != "обычный аукцион":
                continue
            if sec == "обычный аукцион" and not self._rf_auc_open_usual(h, nick):
                self.log(f"сборщик: RF {nick} - раздел «{sec}» в аукционе не открылся", level="warn")
                continue
            if sec == "обычный аукцион":
                self.nap(0.8)
            total += self._rf_auction_pay_tab(h, nick, sec)
        return total
    def _rf_auc_open_usual(self, h, nick):
        """Переход в «Обычный аукцион». Макет шапки постоянный: заголовок левее своей точки, по высоте на уровне
        значка (30.11 13:05: клик «от точки» попадал ниже надписи). Перешли - красная точка «Мирового рынка» гаснет
        (точка активного раздела не рисуется); не перешли - второй клик по слову «обычный» из OCR."""
        x, y, w, hh = self.rect(h)
        import numpy as np
        for att in range(3):
            img = self.ctx.grab().crop(x, y, w, hh)
            if img is not None and rf_auc_active(np.asarray(img)) == "usual":
                return True                     # уже в обычном аукционе - больше не жмём (30.11 13:11: лишние клики)
            if att == 0:
                cx, cy = x + w * 0.34, y + hh * 0.07
            else:
                hit = self.phrase(self.words("rf", h, region=(0.2, 0.0, 0.6, 0.12)), ("обычный",))
                if not hit:
                    cx, cy = x + w * 0.34, y + hh * (0.06 + 0.01 * att)
                else:
                    cx, cy = hit[0][1], hit[0][2]
            if not self.click(cx, cy, "вкладка «обычный аукцион»" + (" (ещё раз)" if att else ""),
                              "rf", h, "вкладка", "обычный аукцион", "nav"):
                continue
            self.log.sleep(1.0)
        img = self.ctx.grab().crop(x, y, w, hh)
        return img is not None and rf_auc_active(np.asarray(img)) == "usual"
    def _rf_auc_dots(self, h, y0, y1):
        """Красные точки аукциона в полосе по высоте окна [y0, y1): [(x в долях ширины, y в долях высоты)].
        Точка неактивного раздела тусклая и наполовину под текстом - обычный поиск кругов её не видит, поэтому
        мягкая маска красного + размер пятна; правее 55% ширины не смотрим (там оранжевый налог «3%»)."""
        import numpy as np
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return []
        return rf_auc_dots(np.asarray(a), y0, y1)
    def _rf_auction_pay_tab(self, h, nick, sec):
        g = "rf"
        x, y, w, hh = self.rect(h)
        # точка должна стоять именно на «Оплате» (ближайшая вкладка слева от точки), иначе платить нечего
        lines = self.words(g, h)
        centers = {}
        for lab in ("покупки", "продажи", "оплата", "история"):
            hit = self.phrase(lines, (lab,), exact=True)
            if hit:
                centers[lab] = (hit[0][1] - x) / w
        tab_dots = [d for d in self._rf_auc_dots(h, 0.075, 0.19)]
        owners = set()
        for dx, _dy in tab_dots:
            left = [(c, lab) for lab, c in centers.items() if c <= dx + 0.01]
            if left:
                owners.add(max(left)[1])
        self.log(f"сборщик: RF {nick} - «{sec}»: точки на вкладках: {', '.join(sorted(owners)) or 'нет'}")
        if "оплата" not in owners:
            return 0
        if not self.tab(g, h, "оплата"):
            self.log(f"сборщик: RF {nick} - вкладка «Оплата» в разделе «{sec}» не найдена", level="warn")
            return 0
        n = 0
        for _ in range(6):
            self.log.check_stop()
            lines = self.words(g, h)
            if "нет неоплаченных" in self.full_text(lines).lower():
                break
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            reg = (x + w * 0.55, y + hh * 0.85, x + w, y + hh)
            hits = [c for c in self.phrase(lines, ("оплатить",), region=reg) if self.standalone(c, lines) and self.active(c[4])]
            if not hits:
                break
            c = hits[0]
            ok = self.click(c[1], c[2], f"RF {nick} аукцион ({sec}): «Оплатить»", g, h, "аукцион", "оплатить", "claim")
            n += 1
            if not ok:                                   # 05.12: «не отреагировала» - ложное (хроника); нажато было, перечитываем экран
                self.log.sleep(1.0)
                continue
            self.log.sleep(1.5)
        if n:
            # 06.12: итог оплаты было не видно в логе (только «Оплатить», потом «экран не мир и не меню»). Подтверждаем
            # по надписи «Нет неоплаченных предметов»; не появилась - предупреждаем, платить повторно не пытаемся
            done = False
            for _ in range(3):
                if "нет неоплаченных" in self.full_text(self.words(g, h)).lower():
                    done = True
                    break
                self.log.sleep(1.0)
            if done:
                self.log(f"сборщик: RF {nick} аукцион ({sec}): оплачено, неоплаченных больше нет")
            else:
                self.log(f"сборщик: RF {nick} аукцион ({sec}): после «Оплатить» не вижу «Нет неоплаченных предметов» - оплата не подтверждена", level="warn")
        return n
    def _rf_header(self, h, scale=3, fast=True):
        """(открыт ли инвентарь, (занято, ёмкость) или None) по шапке «ИНВЕНТАРЬ 184/160+». Шрифт RF распознаётся с
        ошибками («В4/1Б0+» вместо «184/160+», 30.11 запись) - похожие буквы переводим в цифры."""
        try:
            lines = self.words("rf", h, region=RB["count"], fast=fast, scale=scale)
            txt = self.full_text(lines)
            opened = "инвентар" in txt.lower()
            t = txt.translate(self.RF_DIG)
            m = re.search(r"(\d{2,3})\s*/\s*(\d{2,3})", t)
            if m and int(m.group(2)) >= 40 and int(m.group(1)) <= 999:
                return True, (int(m.group(1)), int(m.group(2)))
            return opened, None
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        return False, None
    def _rf_count(self, h):
        """(занято, ёмкость) из «ИНВЕНТАРЬ 184/160+» или None."""
        return self._rf_header(h)[1]
    def rf_dismantle(self, h, nick):
        """Инвентарь RF: «Переработка» в окне «Ручной разбор» - ваши фильтры ранга/типа не меняем. Только когда инвентарь
        заполнен - всегда, без порога (решение 30.11). Сколько действий сделано."""
        g = "rf"
        if not (self.on(g, "dismantle") and "dismantle" in self.allow):
            return 0
        if not self.click(*self._vp(h, RB["icon"]), f"RF {nick}: инвентарь (значок вверху)", g, h, "инвентарь", "значок инвентаря", "nav"):
            return 0
        cnt, opened = None, False
        t0 = time.time()
        only = getattr(self, "only", None)
        test = bool(only) and len(only) > 1 and only[1] == "dismantle"
        # 30.11 13:05: инвентарь открылся (в плёнке «149/160+»), а шапку OCR не прочитал на выезде - разбор пропустили.
        # Теперь не ждём чтения: пауза на выезд, число читаем «если получится» (для лога), дальше сразу к переработке;
        # открылось ли окно «Ручной разбор» - проверяется ниже по его подписи.
        self.log.sleep(min(2.5, 1.2 * self.k(h)))
        for sc, fast in ((3, True), (2, False)):
            opened, cnt = self._rf_header(h, scale=sc, fast=fast)
            if cnt:
                break
        cnt = cnt or (0, 0)
        pct = 100.0 * cnt[0] / cnt[1] if cnt[1] else 100.0
        self.log(f"сборщик: RF {nick} - инвентарь " + (f"{cnt[0]}/{cnt[1]} ({pct:.0f}%)" if cnt[1] else "заполнение не прочитано (проверка навыка)"))
        got = 0
        try:
            if self.click(*self._vp(h, RB["recycle"]), f"RF {nick}: инвентарь - значок переработки", g, h, "инвентарь", "значок переработки", "nav"):
                self.log.sleep(1.2)
                if not self.phrase(self.words(g, h), ("ручной разбор",)):
                    # инвентарь мог ещё выезжать - ещё раз нажимаем переработку после паузы
                    self.log.sleep(2.0)
                    self.click(*self._vp(h, RB["recycle"]), f"RF {nick}: инвентарь - значок переработки (ещё раз)", g, h, "инвентарь", "значок переработки", "nav")
                    self.log.sleep(1.2)
                if not self.phrase(self.words(g, h), ("ручной разбор",)):
                    self.log(f"сборщик: RF {nick} - окно разбора не открылось", level="warn")
                elif self.click(*self._vp(h, RB["go"]), f"RF {nick}: «Переработка» (инвентарь {cnt[0]}/{cnt[1]})" if cnt[1] else f"RF {nick}: «Переработка»", g, h, "инвентарь", "переработка", "paid"):
                    got = 1
                    self.log.sleep(1.2)
                    if self.phrase(self.words(g, h), ("переработка предмета",)):     # «Предмет R класса или выше выбран...»
                        self.click(*self._vp(h, RB["confirm"]), f"RF {nick}: подтверждаю переработку", g, h, "инвентарь", "подтвердить переработку", "paid")
                    for _ in range(6):
                        self.log.sleep(1.2)
                        if not self.phrase(self.words(g, h), TAP_CLOSE):
                            break
                        self.click(*self._vp(h, RB["tap"]), "закрываю итог разбора (тап)")
                    if self.phrase(self.words(g, h), ("ручной разбор",)):
                        self.click(*self._vp(h, RB["dlg_close"]), "закрываю окно разбора")
                        self.nap(0.8)
        finally:
            try:
                self.click(*self._vp(h, RB["close"]), "закрываю инвентарь")
                self.nap(1.0)
                self.back(g, h, 2)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
        return got
