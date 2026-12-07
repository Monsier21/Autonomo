"""L2M: разделы меню (бонусы, сезонный, аукцион, почта), сумка, карты/души, магазин, повторные заходы.
Перенесено из core/collector.py дословно (этап 2 шаг 4c); Collector получает эти методы через L2MSectionsMixin."""
from core.collector_common import NickMap, SectionStop, Stopped, TITLE, json, np, os, re, reddots, time  # noqa: F401


class L2MSectionsMixin:
    def claim_all_button(self, g, h, where, title, button=("получить все", "получить всё"), limit=8,
                         box=(0.7, 0.85, 1.0, 1.0)):
        """Раздел с одной кнопкой «Получить все» (почта L2M - как вы показали): убедиться, что раздел открыт
        (заголовок сверху), жать «Получить все», пока она активна, на вопросе про энергию Эйнхасад - «ОК»
        (так в записи). Письма по одному не открываем."""
        x, y, w, hh = self.rect(h)
        t0 = time.time()
        while title not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(f"сборщик: {where} - раздел «{title}» не открылся, ничего не нажимаю", level="warn")
                return 0
            self.log.sleep(0.5)
        got, presses, idle, last_n, asked = 0, 0, 0, None, False
        count = lambda ls: next((int(m.group(1)) for m in (re.search(r"письма:?\s*(\d+)", self.full_text(ls)),) if m), None)
        for _ in range(limit * 2):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines, einhasad_ok=True)
            if p == "stop":
                break
            if p:
                asked = True
                continue
            n = count(lines)
            if presses and not asked and n is not None and n == last_n:
                idle += 1                                # нажали, вопроса не было, писем столько же
                if idle >= 2:
                    self.log(f"сборщик: {where} - «Получить все» больше ничего не забирает, осталось писем: {n}",
                             level="warn")
                    self.stats.setdefault("notes", []).append(
                        f"{TITLE[g]} почта: осталось {n} писем, которые не забираются - посмотрите (лишнее можно удалить)")
                    break
            else:
                idle = 0
            last_n, asked = n, False
            b = [q for q in self.phrase(lines, button)
                 if x + w * box[0] <= q[1] <= x + w * box[2] and y + hh * box[1] <= q[2] <= y + hh * box[3]]
            if not b or presses >= limit or not self.active(b[0][4]):
                break                                   # кнопки нет / серая - всё забрано
            presses += 1
            if self.click(b[0][1], b[0][2], f"{where}: «Получить все»" + (f" ({presses})" if presses > 1 else ""),
                          g, h, where, "получить все", "claim"):
                got += 1
                self._mail_t = time.time()              # игра: «Получить все» - не чаще раза в минуту
        return got

    def auction_claim(self, g, h, where):
        """L2M «Аукцион» (как вы показали 29.11): вкладка «Продано» (красная точка) -> внизу справа «Получить» -
        алмазы за проданное приходят сразу. Только эта кнопка: «Продажа», «Поиск», «История», перевыставление - нет."""
        x, y, w, hh = self.rect(h)
        t0 = time.time()
        while "аукцион" not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(f"сборщик: {where} - раздел не открылся, ничего не нажимаю", level="warn")
                return 0
            self.log.sleep(0.5)
        tab = []
        t1 = time.time()
        while True:                                          # экран грузится («Поиск информации…», затемнён) - ждём вкладку
            tab = [q for q in self.phrase(self.words(g, h, (0.0, 0.08, 0.9, 0.22)), ("продано",), exact=True)]
            if tab or time.time() - t1 > 8 * self.k(h):
                break
            self.log.check_stop()
            self.log.sleep(1.0)
        if not tab:
            self.log(f"сборщик: {where} - вкладки «Продано» нет, ничего не нажимаю", level="warn")
            return 0
        self.click(tab[0][1], tab[0][2], f"{where}: вкладка «Продано»", g, h, where, "продано", "nav")
        self.nap(1.0)
        got = 0
        for _ in range(3):                                   # пачками: после «Получить» может остаться ещё
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            if "ничего не продано" in self.full_text(lines).lower():
                self.log(f"сборщик: {where} - «Ничего не продано», забирать нечего")
                break
            txt = self.full_text(self.words(g, h, (0.0, 0.85, 1.0, 1.0))).lower()
            m = re.search(r"продано\s*(\d+)", txt)
            if m and int(m.group(1)) == 0:
                self.log(f"сборщик: {where} - продано 0, забирать нечего")
                break
            b = [q for q in self.phrase(self.words(g, h, (0.7, 0.85, 1.0, 1.0)), ("получить",))
                 if x + w * 0.7 <= q[1] and y + hh * 0.85 <= q[2]]
            if b and not self.active(b[0][4]):
                break                                       # кнопка серая - всё забрано
            if b:
                bx, by = b[0][1], b[0][2]
            elif "общий доход" in txt and (m is None or int(m.group(1)) > 0):
                bx, by = x + w * 0.8875, y + hh * 0.9019    # подпись не прочиталась (курсор сверху) - место из записи
            else:
                break                                       # кнопки нет - забирать нечего
            inc = re.search(r"доход\D{0,6}(\d[\d ,.]*)", txt)
            if self.click(bx, by, f"{where}: «Получить» (доход {inc.group(1).strip() if inc else '?'})",
                          g, h, where, "получить", "claim"):
                got += 1
            self.log.sleep(1.2)
        return got

    def side_tabs_claim(self, g, h, where, limit=24):
        """L2M «Ежедневная помощь» (как вы показали в записи): справа список вкладок, у вкладки с наградой красная
        точка. Вкладка -> «Получить бонус» -> «ОК» на вопросе про энергию Эйнхасад (бонус дневной: не забрать -
        пропадёт) -> следующая. Видимых точек нет - список листается вверх (до 2 раз), потом выход."""
        x, y, w, hh = self.rect(h)
        # это точно «Ежедневная помощь»? Нет заголовка - ничего не трогаем (не листать и не жать в мире/меню)
        t0 = time.time()
        while "ежедневная помощь" not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(f"сборщик: {where} - «Ежедневная помощь» не открылась, ничего не нажимаю", level="warn")
                return 0
            self.log.sleep(0.8)
        got, tried, presses, swipes, cur, revealed = 0, {}, {}, 0, "первая", False
        CENTER = (0.2, 0.22, 0.86, 0.8)                 # кнопка «Получить бонус» и всплывающие окна - здесь
        for _ in range(limit):
            self.log.check_stop()
            lines = self.words(g, h, CENTER)
            p = self.handle_popup(g, h, lines, einhasad_ok=True)
            if p == "stop":
                break
            if p:
                self.log.sleep(0.8)
                continue
            b = [q for q in self.phrase(lines, ("получить бонус", "бонус получить")) if q[1] < x + w * 0.86]
            n = presses.get(cur, 0)
            if b and n < 3 and self.active(b[0][4]):
                # кнопка ещё активна: из-за лага прошлое нажатие не прошло - жмём её же снова (до 3 раз),
                # а не возвращаемся к красной точке вкладки
                presses[cur] = n + 1
                if self.click(b[0][1], b[0][2], f"{where}: «Получить бонус»" + (f" (ещё раз, {n})" if n else ""),
                              g, h, where, "получить бонус", "claim") and n == 0:
                    got += 1
                continue
            a = self.ctx.grab().crop(x, y, w, hh)
            dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
            # вкладка засчитана, только когда её точка пропала; осталась - вернёмся (до 2 заходов на вкладку)
            side = [(x + d[0], y + d[1]) for d in dots if d[0] > w * 0.95 and hh * 0.12 < d[1] < hh * 0.98
                    and tried.get((round(d[0] / 25), round(d[1] / 25)), 0) < 2]
            if side:
                dx, dy = side[0]
                key = (round((dx - x) / 25), round((dy - y) / 25))
                tried[key] = tried.get(key, 0) + 1
                presses.pop(key, None)
                revealed = swipes > 0
                # точка - справа у края, название вкладки левее: жмём в название
                if self.click(x + w * 0.909, dy + hh * 0.012, f"{where}: вкладка с красной точкой", g, h, where,
                              "вкладка с точкой", "dot"):
                    cur = key
                    self.log.sleep(1.0)
                continue
            if swipes < 2 and (swipes == 0 or revealed):  # вкладки ниже - листаем, как в записи; ещё раз - если открылись новые
                swipes += 1
                tried.clear()                           # после прокрутки точки на других местах
                sx = x + w * 0.89
                self.log(f"сборщик: {where} - листаю список вкладок ({swipes})")
                if getattr(self, "film", None):
                    self.film.mark(sx, y + hh * 0.78, f"протяжка вверх ({swipes})")
                from autonomo.platform.pace import local_diff, sig
                col = lambda: sig(self.ctx.grab().crop(int(x + w * 0.85), y, int(w * 0.15), hh))
                before = col()
                self.ctx.inp.swipe(int(sx), int(y + hh * 0.78), int(sx), int(y + hh * 0.29), steps=30, dur=0.5)
                self.log.sleep(1.0 * self.k(h))
                if local_diff(before, col()) < 6:            # список не сдвинулся - он кончился, дальше не листаем
                    break
                continue
            break
        return got

    SEASON_TABS = (None, "башня испытаний", "памятный миг")    # по записи 29.11: первая вкладка открыта сразу

    def season_claim(self, g, h, where):
        """Сезонный пропуск L2M по записи показом: в каждой вкладке - верхнее «Получить» в списке заданий, пока есть
        (выполненные уходят вниз, следующие поднимаются), затем «Получить награду» внизу. Никогда: «Перейти»,
        «Активировать премиум»."""
        x, y, w, hh = self.rect(h)
        task_reg = (x + w * 0.60, y + hh * 0.08, x + w * 0.76, y + hh * 0.88)   # кнопки «Получить» у заданий
        got = 0
        for tab in self.SEASON_TABS:
            self.log.check_stop()
            if tab:
                # после «Получить награду» игра 3-5 с показывает «Поиск информации…» и анимацию награды
                # на весь экран (29.11 Hanniba) - ждём покоя и ищем вкладку до 3 раз
                pace = getattr(self.ctx, "pace", None)
                c = None
                for _i in range(3):
                    lines_ = self.words(g, h)
                    c = self.phrase(lines_, (tab,))      # сначала смотрим сразу: вкладка обычно уже видна
                    if c:
                        break
                    # 07.12 (пауза ~10 с у каждого окна): вкладки «башня испытаний» в этом сезоне нет. Если соседняя вкладка
                    # видна - экран уже загружен, ждать нечего
                    if any(self.phrase(lines_, (o,)) for o in self.SEASON_TABS if o and o != tab):
                        break
                    if pace:
                        pace.stable(self.rect(h), h, timeout=3.0 if _i else 4.0)
                    self.log.sleep(0.8)
                if not c:
                    self.log(f"сборщик: {where} - вкладки «{tab}» нет")
                    continue
                if not self._dot_near(g, h, c[0][4], right=90):
                    self.log(f"сборщик: {where} - у вкладки «{tab}» нет красной точки, пропускаю")
                    continue
                if not self.click(c[0][1], c[0][2], f"{where}: вкладка «{tab}»", g, h, where, tab, "nav"):
                    continue
                self.log.sleep(1.0)
            for sub in range(4):                    # подвкладки слева (значки столбцом) - у каждой своя красная точка
                if sub:
                    self.log.sleep(1.0)
                claimed, prev_n, stuck = 0, None, 0
                for _ in range(15):
                    if getattr(self, "_bag_full", False):
                        break
                    # кнопки заданий - по оранжевому цвету (надпись бывает закрыта сообщением чата, 29.11);
                    # не нашли по цвету - по надписи
                    ob = self._orange_buttons(h, (0.645, 0.735), (0.10, 0.88))
                    if ob:
                        # то же задание всё ещё вверху с кнопкой - игра не дала забрать (сумка, перегруз...)
                        row = self._row_strip(h, ob[0][1])
                        if prev_n is not None and row is not None and prev_n.shape == row.shape and \
                                abs(row.astype(int) - prev_n.astype(int)).mean() < 6:
                            stuck += 1
                            if stuck >= 2:
                                self.log(f"сборщик: {where} - «Получить» не забирается (задание не уходит) - дальше не жму",
                                         level="warn")
                                break
                        else:
                            stuck = 0
                        prev_n = row
                        bx, by = ob[0]
                    else:
                        lines = self.words(g, h)
                        btn = [c for c in self.phrase(lines, ("получить",), exact=True, region=task_reg)
                               if not re.search(r"получить\s+наград", c[0])]
                        if not btn:
                            break
                        b = sorted(btn, key=lambda c: c[2])[0]          # верхнее
                        bx, by = b[1], b[2]
                    if not self.click(bx, by, f"{where}: «Получить» (задание)", g, h, where, "получить", "claim"):
                        break
                    claimed += 1
                    got += 1
                # «Получить награду» (уровни пропуска): после заданий - один раз; ещё - пока у кнопки красная точка
                for k in range(3):
                    if getattr(self, "_bag_full", False):
                        break
                    lines = self.words(g, h)
                    # мелкая надпись читается рвано («награду- л и ь») - ищем по слову «награду» внизу справа
                    r = self.phrase(lines, ("получить награду", "награду"),
                                    region=(x + w * 0.74, y + hh * 0.84, x + w * 0.88, y + hh))
                    if not r:
                        break
                    r = sorted(r, key=lambda c: -c[2])[0]
                    if not (k == 0 and claimed) and not self._dot_near(g, h, r[4], right=140):
                        break
                    rx0, _, rx1, _ = r[4]
                    cx = r[1] if r[3] == "получить награду" else rx0 - (rx1 - rx0) * 0.1   # прочитано одно «награду» - центр кнопки левее
                    if not self.click(cx, r[2], f"{where}: «Получить награду»", g, h, where, "получить награду", "claim"):
                        break
                    got += 1
                    self.log.sleep(1.0)
                if sub >= 3 or getattr(self, "_bag_full", False) or not self._season_subtab(g, h, where):
                    break
        return got

    def _season_subtab(self, g, h, where):
        """Сезонный пропуск: слева столбцом значки подвкладок (кадр 29.11 22:48, «Памятный миг» - их две). Нажать ту, у
        которой красная точка: точка у ЛЕВОГО ВЕРХНЕГО угла значка (1920: точка 67,340 -> центр значка 100,372). True - нажали."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        c = [(dx, dy) for dx, dy, _ in dots if dx < w * 0.075 and hh * 0.20 < dy < hh * 0.60]
        if not c:
            return False
        dx, dy = sorted(c, key=lambda p_: p_[1])[0]
        return bool(self.click(x + dx + w * 0.017, y + dy + hh * 0.030, f"{where}: подвкладка слева с красной точкой",
                               g, h, where, "подвкладка точка", "nav"))

    def _row_strip(self, h, cy):
        """Полоса с названием задания в строке кнопки (слева от неё) - чтобы понять, ушло ли задание."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return None
        import numpy as np
        a = np.asarray(a)
        H, W = a.shape[:2]
        r = int((cy - y) * H / hh)
        return a[max(0, r - H // 40):r + H // 40, int(W * 0.05):int(W * 0.55)]

    def _orange_buttons(self, h, xr, yr):
        """Оранжевые кнопки («Получить») в полосе окна: [(cx, cy)] сверху вниз. Строки, где >35% полосы оранжевые;
        соседние куски одной кнопки (надпись посередине) склеиваются."""
        import numpy as np
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return []
        a = np.asarray(a)
        H, W = a.shape[:2]
        x0, x1, y0, y1 = int(W * xr[0]), int(W * xr[1]), int(H * yr[0]), int(H * yr[1])
        st = a[y0:y1, x0:x1].astype(np.int16)
        R, G, B = st[..., 0], st[..., 1], st[..., 2]
        rows = np.where(((R > 200) & (G > 80) & (G < 175) & (B < 90)).mean(1) > 0.35)[0]
        grp = []
        for r in rows:
            if grp and r - grp[-1][-1] <= max(3, H // 25):   # половинки одной кнопки (надпись посередине)
                grp[-1].append(r)
            else:
                grp.append([r])
        sx, sy = w / W, hh / H
        return [(x + (x0 + x1) / 2 * sx, y + (y0 + (g[0] + g[-1]) / 2) * sy) for g in grp if len(g) >= H // 60]

    def _dot_near(self, g, h, box, right=120):
        """Красная точка у правого верхнего края кнопки (box - x0, y0, x1, y1 экрана)."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        x0, y0, x1, y1 = box
        return any(x0 - 20 <= x + dx <= x1 + right and y0 - 40 <= y + dy <= y1 + 15 for dx, dy, _ in dots)

    NEWS_Q = ("сегодня больше не показывать", "больше не показывать")

    def close_news(self, g, h, lines):
        """Окно новостей («Сведения о новых товарах…» + «Сегодня больше не показывать»): как в записи - галочка
        слева от надписи (закрывает окно на сегодня). True - нажали."""
        c = self.phrase(lines or [], self.NEWS_Q)
        if not c:
            return False
        self.click(c[0][4][0] - 12, c[0][2], "окно новостей - «Сегодня больше не показывать»", g, h,
                   "магазин", "сегодня больше не показывать", "nav")
        self.log.sleep(1.0)
        return True

    # ---------- память магазина: обновляется раз в сутки, лишний раз не открываем ----------
    SHOP_RESET_UTC = (6, 0)          # сутки магазина L2M начинаются в 06:00 UTC (config.ini [collector] shop_reset_utc = ЧЧ:ММ)

    def _shop_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "shop_memory.json")

    def _shop_reset_ts(self, now=None):
        """Время последнего обновления магазина (unix) - ближайшее 06:00 UTC (или из config.ini) в прошлом."""
        now = time.time() if now is None else now
        hh, mm = self.SHOP_RESET_UTC
        try:
            if getattr(self, "crew", None):                  # сверщик времени: по наблюдениям, иначе значение по умолчанию
                hh, mm = self.crew.time.reset_utc()
        except Exception:
            pass
        try:
            v = str(self.cfg.get("collector", "shop_reset_utc", fallback="")).strip() if getattr(self, "cfg", None) else ""
            if re.match(r"^\d{1,2}:\d{2}$", v):
                hh, mm = (int(q) for q in v.split(":"))
        except Exception:
            pass
        day = 86400
        r = (now // day) * day + hh * 3600 + mm * 60
        return r if r <= now else r - day

    def _shop_load(self):
        try:
            with open(self._shop_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, TypeError):
            return NickMap()

    def shop_done(self, nick, now=None):
        """True - магазин этого окна уже обработан после последнего обновления (всё куплено или покупать нечего)."""
        t = self._shop_load().get(nick, {}).get("done")
        return isinstance(t, (int, float)) and t >= self._shop_reset_ts(now)

    def shop_mark(self, nick, bought):
        d = self._shop_load()
        d[nick] = {"done": time.time(), "at": time.strftime("%Y-%m-%d %H:%M"), "bought": int(bought)}
        try:
            with open(self._shop_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    # ---------- место в сумке: «занято/ёмкость» под вкладкой «Все» (кадр 29.11: 128/128) ----------
    def _bag_count(self, h):
        """(занято, ёмкость) или None. Сумка должна быть открыта."""
        try:
            lines = self.words("l2m", h, region=(0.74, 0.16, 0.83, 0.24), fast=True)
            m = re.search(r"(\d{1,3})\s*/\s*(\d{2,3})", self.full_text(lines))
            if m and int(m.group(2)) >= 50 and int(m.group(1)) <= int(m.group(2)):
                return int(m.group(1)), int(m.group(2))
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        return None

    def _bag_state_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "bag_state.json")

    def _bag_state(self):
        try:
            with open(self._bag_state_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, AttributeError, TypeError):
            return NickMap()

    def _bag_state_put(self, nick, **kw):
        try:
            st = self._bag_state()
            e = st.setdefault(nick, {})
            e.update(kw)
            e["at"] = time.strftime("%Y-%m-%d %H:%M")
            with open(self._bag_state_path(), "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _bag_tight(self, nick):
        """В прошлый раз сумка была забита (мало места или награды упирались в неё) - карты и души открываем первыми."""
        e = self._bag_state().get(nick) or {}
        if e.get("full_hit"):
            return True
        used, cap = e.get("used"), e.get("cap")
        return bool(used is not None and cap and cap - used <= 3)

    # ---------- память карт/душ: уже всё открыли - пока ничего нового не получали, сумку не ищем ----------
    def _packs_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "packs_memory.json")

    def _packs_load(self):
        try:
            with open(self._packs_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, AttributeError, TypeError):
            return NickMap()

    def packs_mark(self, nick, words):
        """Поиск в сумке закончился пустым: карт/душ (words) нет. Действует до новой выдачи и до конца игровых суток."""
        d = self._packs_load()
        cur = d.get(nick, {})
        have = set(cur.get("words", [])) if self._packs_fresh(cur) else set()
        have |= {w.lower() for w in words}
        d[nick] = dict(cur if self._packs_fresh(cur) else {}, done=time.time(), at=time.strftime("%Y-%m-%d %H:%M"),
                       words=sorted(have))
        try:
            with open(self._packs_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
        self._packs_dirty = False

    def _packs_fresh(self, rec):
        t = (rec or {}).get("done")
        return isinstance(t, (int, float)) and t >= self._shop_reset_ts()

    def alch_short_mark(self, nick):
        """Алхимия не нашла материала: запоминаем до новой выдачи (почта/пропуск/магазин/открытые карты) и до конца суток."""
        if getattr(self, "only", None) and self.only[1] != "morning":
            return
        try:
            d = self._packs_load()
            rec = d.get(nick, {}) if self._packs_fresh(d.get(nick, {})) else {}
            rec["alch_short"] = time.time()
            rec.setdefault("done", time.time())
            d[nick] = rec
            with open(self._packs_path(), "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _alch_short_clear(self, nick):
        try:
            d = self._packs_load()
            if nick in d and "alch_short" in d[nick]:
                d[nick].pop("alch_short")
                with open(self._packs_path(), "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    ALCH_SHORT_MEMORY = False        # 30.11 (ваш ответ): предметы для алхимии падают с мобов, пока окно качается - память не годится

    def alch_skip(self, nick):
        if not self.ALCH_SHORT_MEMORY:
            return False
        only = getattr(self, "only", None)
        if getattr(self, "_packs_dirty", False) or (only and only[1] not in ("morning",)):
            return False
        try:
            rec = self._packs_load().get(nick, {})
            t = rec.get("alch_short")
            return isinstance(t, (int, float)) and t >= self._shop_reset_ts()
        except Exception:
            return False

    def packs_touch(self):
        """Получили что-то новое: пометка «всё открыто» снимается сразу и в файле (если прогон оборвётся до открытия)."""
        self._packs_dirty = True
        try:
            nick = getattr(self, "_nick", None)
            d = self._packs_load()
            if nick and nick in d:
                d.pop(nick)
                with open(self._packs_path(), "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def packs_clean(self, nick, words):
        """True - в эти игровые сутки карты/души (words) уже все открыты и после этого ничего не получали."""
        only = getattr(self, "only", None)
        if getattr(self, "_packs_dirty", False) or (only and only[1] != "morning"):   # «утренний прогон» - обычный, с памятью
            return False
        try:
            rec = self._packs_load().get(nick, {})
            return self._packs_fresh(rec) and {w.lower() for w in words} <= set(rec.get("words", []))
        except Exception:
            return False

    def _open_packs(self, g, h, nick):
        """Карты и души из сумки (одним заходом: сначала карты, потом души - поиск в том же поле). 0 - навыки выключены."""
        if not (self.on(g, "cards") or self.on(g, "souls")):
            return 0
        items = tuple(it for sk, it in (("cards", self.CARDS), ("souls", self.SOULS)) if self.on(g, sk))
        if self.packs_clean(nick, tuple(w for w, _ in items)):
            # 30.11: открывать нечего - меню НЕ закрываем (следующий шаг, алхимия, откроет его же заново: лишний круг)
            self.log(f"сборщик: L2M {nick} - карты и души уже открыты, новых не получали - сумку не ищу")
            return 0
        self.close_menu(g, h)
        self.back(g, h, 3)
        got = self._cards_safe(h, nick, items)
        if got:
            self._alch_short_clear(nick)                   # открыли карты/души - могли выпасть вещи для алхимии
        self._packs_dirty = False                          # поиск прошёл (пометка «чисто» ставится внутри, если всё кончилось)
        return got

    def _claim_again(self, g, h, nick, labels):
        """Второй заход после освобождения места (карты/души/алхимия): разделы, где сумка кончилась. Один раз -
        если места снова нет, не крутимся: в сводку про сумку остаётся. Не открылось меню - один повторный заход
        (29.11 22:36: «сезонный» с красной точкой так и остался несобранным)."""
        got = 0
        self._bag_full = False
        self.log(f"сборщик: L2M {nick} - добираю разделы, где не хватило места: {', '.join(labels)}")
        pending = list(labels)
        for attempt in range(2):
            self.back(g, h, 4 if attempt else 3)
            lines = self.open_menu(g, h)
            done_now = []
            for label in pending:
                self.log.check_stop()
                if lines is None or getattr(self, "_bag_full", False):
                    break
                try:
                    got += self._claim_section(g, h, nick, label, lines)
                except SectionStop:
                    self.log(f"сборщик: {TITLE[g]} {nick} «{label}» - закончили по вашему ответу")
                done_now.append(label)
                if label != pending[-1]:
                    self.back(g, h, 3, to_menu=True)
                    lines = self.menu_open(g, h) or self.open_menu(g, h)
            pending = [l for l in pending if l not in done_now]
            if not pending or getattr(self, "_bag_full", False):
                break
            self.log(f"сборщик: L2M {nick} - не добрал {', '.join(pending)}: меню не открылось - пробую ещё раз", level="warn")
        if pending:
            self.log(f"сборщик: L2M {nick} - не добрал: {', '.join(pending)} (меню не открылось или снова нет места)",
                     level="warn")
        elif not getattr(self, "_bag_full", False):        # места хватило - предупреждение про сумку снимаем
            notes = self.stats.get("notes", [])
            self.stats["notes"] = [n for n in notes if not (n.startswith("🎒") and nick in n)]
            self.log(f"сборщик: L2M {nick} - место освободилось, пропущенное забрано")
        return got

    def _mail_again(self, g, h, nick):
        """Ваше решение 06.12 (1715: «В игре произошла ошибка. Попробуйте снова через несколько минут», письмо осталось):
        точка почты не погасла - в конце окна заходим в почту ещё раз и жмём «Получить все» (игра разрешает раз в минуту,
        поэтому ждём остаток минуты). Один раз на окно. Письма по одному не открываем."""
        self._mail_retry, self._mail_second = False, True
        got = 0
        try:
            wait = 62 - (time.time() - getattr(self, "_mail_t", 0))
            self.log(f"сборщик: L2M {nick} - почта не забралась (точка осталась) - захожу ещё раз"
                     + (f", жду {int(wait)} с (игра даёт «Получить все» раз в минуту)" if wait > 0 else ""))
            if wait > 0:
                self.log.sleep(wait)
            self.close_menu(g, h)
            self.back(g, h, 3)
            lines = self.open_menu(g, h)
            if not lines:
                self._verify(g, h, nick, "«почта» (второй заход)", False, "меню не открылось")
                return 0
            try:
                got = self._claim_section(g, h, nick, "почта", lines)
            except SectionStop:
                pass
            self._verify_menu(g, h, nick, ["почта"], {"почта"}, [])
            if got:
                got += self._open_packs(g, h, nick)         # из почты приходят карты/души
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"сборщик: L2M {nick} - второй заход в почту не удался ({e!r})", level="warn")
        return got
