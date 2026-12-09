"""L2M: menu sections (bonuses, season, auction, mail), bag, cards/souls, shop, repeat visits.
Moved from core/collector.py verbatim (stage 2 step 4c); the Collector gets these methods through L2MSectionsMixin."""
from autonomo.i18n import T  # noqa: E402
from core.collector_common import NickMap, SectionStop, Stopped, TITLE, json, np, os, re, reddots, time  # noqa: F401


class L2MSectionsMixin:
    def claim_all_button(self, g, h, where, title, button=("получить все", "получить всё"), limit=8,
                         box=(0.7, 0.85, 1.0, 1.0)):
        """A section with one "Receive all" button (L2M mail - as you showed): make sure the section is open
                (the title at the top), press "Receive all" while it is active, on the Einhasad energy question - "OK"
                (as in the recording). Letters are not opened one by one."""
        x, y, w, hh = self.rect(h)
        t0 = time.time()
        while title not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(T("l2m.sections.collector_the_section_did_not", where=where, title=title), level="warn")
                return 0
            self.log.sleep(0.5)
        got, presses, idle, last_n, asked = 0, 0, 0, None, False
        first_n, ein = None, 0                       # letters at the start; how many times the Einhasad question came
        self._mail_einhasad = False
        count = lambda ls: next((int(m.group(1)) for m in (re.search(r"письма:?\s*(\d+)", self.full_text(ls)),) if m), None)
        for _ in range(limit * 2):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines, einhasad_ok=True)
            if p == "stop":
                break
            if p:
                asked = True
                ein += 1
                self.log.sleep(0.8)                     # the letter count updates a moment after the question's OK
                continue
            n = count(lines)
            first_n = first_n if first_n is not None else n
            # 09.12 13:28 (1715, 9 letters): the question after every press, the count not always read - 5 presses and a
            # second visit. Letters with Einhasad energy are not given while the energy is full: twice the question and
            # not fewer letters - stop, and no second visit (the reason is known, it is not a game error)
            if ein >= 2 and (n is None or first_n is None or n >= first_n):
                left = n if n is not None else first_n
                self._mail_einhasad = True
                self.log(T("l2m.sections.mail_einhasad_full", where=where, n=left if left is not None else "?"), level="warn")
                self.stats.setdefault("notes", []).append(
                    T("l2m.sections.mail_einhasad_full_note", g=TITLE[g], n=left if left is not None else "?"))
                break
            # 09.12 06aHa: «Эйнхасад переполнена» -> OK after every press, yet 7 letters stayed (7 presses). The count after
            # the question is what matters: the same number twice in a row - these letters are not taken
            if presses and n is not None and n == last_n:
                idle += 1                                # pressed (with or without the question), the same number of letters
                if idle >= 2:
                    self.log(T("l2m.sections.collector_receive_all_collects_nothing", where=where, n=n),
                             level="warn")
                    self.stats.setdefault("notes", []).append(
                        f"{TITLE[g]} почта: осталось {n} писем, которые не забираются - посмотрите (лишнее можно удалить)")
                    break
            elif n is not None:
                idle = 0                                 # an unread count is no news - it does not reset the count
            last_n, asked = (n if n is not None else last_n), False
            b = [q for q in self.phrase(lines, button)
                 if x + w * box[0] <= q[1] <= x + w * box[2] and y + hh * box[1] <= q[2] <= y + hh * box[3]]
            if not b or presses >= limit or not self.active(b[0][4]):
                break                                   # no button / grey - all collected
            presses += 1
            if self.click(b[0][1], b[0][2], f"{where}: «Получить все»" + (f" ({presses})" if presses > 1 else ""),
                          g, h, where, "получить все", "claim"):
                got += 1
                self._mail_t = time.time()              # the game: "Receive all" - at most once a minute
        return got

    def auction_claim(self, g, h, where):
        """L2M "Auction" (as you showed on 29.11): the "Sold" tab (red dot) -> bottom right "Receive" -
                the diamonds for what was sold arrive at once. Only this button: "Sell", "Search", "History", relisting - no."""
        x, y, w, hh = self.rect(h)
        t0 = time.time()
        while "аукцион" not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(T("l2m.sections.collector_the_section_did_not", where=where), level="warn")
                return 0
            self.log.sleep(0.5)
        tab = []
        t1 = time.time()
        while True:                                          # the screen is loading ("Searching for information…", dimmed) - wait for the tab
            tab = [q for q in self.phrase(self.words(g, h, (0.0, 0.08, 0.9, 0.22)), ("продано",), exact=True)]
            if tab or time.time() - t1 > 8 * self.k(h):
                break
            self.log.check_stop()
            self.log.sleep(1.0)
        if not tab:
            self.log(T("l2m.sections.collector_there_is_no_sold", where=where), level="warn")
            return 0
        self.click(tab[0][1], tab[0][2], f"{where}: вкладка «Продано»", g, h, where, "продано", "nav")
        self.nap(1.0)
        got = 0
        for _ in range(3):                                   # in batches: after "Receive" there may be more left
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            if "ничего не продано" in self.full_text(lines).lower():
                self.log(T("l2m.sections.collector_nothing_sold_nothing_to", where=where))
                break
            txt = self.full_text(self.words(g, h, (0.0, 0.85, 1.0, 1.0))).lower()
            m = re.search(r"продано\s*(\d+)", txt)
            if m and int(m.group(1)) == 0:
                self.log(T("l2m.sections.collector_sold_0_nothing_to", where=where))
                break
            b = [q for q in self.phrase(self.words(g, h, (0.7, 0.85, 1.0, 1.0)), ("получить",))
                 if x + w * 0.7 <= q[1] and y + hh * 0.85 <= q[2]]
            if b and not self.active(b[0][4]):
                break                                       # the button is grey - all collected
            if b:
                bx, by = b[0][1], b[0][2]
            elif "общий доход" in txt and (m is None or int(m.group(1)) > 0):
                bx, by = x + w * 0.8875, y + hh * 0.9019    # the caption was not read (the cursor is on top) - the place from the recording
            else:
                break                                       # no button - nothing to collect
            inc = re.search(r"доход\D{0,6}(\d[\d ,.]*)", txt)
            if self.click(bx, by, f"{where}: «Получить» (доход {inc.group(1).strip() if inc else '?'})",
                          g, h, where, "получить", "claim"):
                got += 1
            self.log.sleep(1.2)
        return got

    def side_tabs_claim(self, g, h, where, limit=24):
        """L2M "Daily help" (as you showed in the recording): a list of tabs on the right, the tab with a reward has a red
                dot. Tab -> "Receive bonus" -> "OK" on the Einhasad energy question (the bonus is daily: not collected -
                lost) -> next. No visible dots - the list is scrolled up (up to 2 times), then exit."""
        x, y, w, hh = self.rect(h)
        # is this really "Daily help"? No title - we touch nothing (do not scroll or press in the world/menu)
        t0 = time.time()
        while "ежедневная помощь" not in self.full_text(self.words(g, h, (0.6, 0.0, 0.95, 0.12))):
            if time.time() - t0 > 4 * self.k(h):
                self.log(T("l2m.sections.collector_daily_help_did_not", where=where), level="warn")
                return 0
            self.log.sleep(0.8)
        got, tried, presses, swipes, cur, revealed = 0, {}, {}, 0, "первая", False
        CENTER = (0.2, 0.22, 0.86, 0.8)                 # the "Receive bonus" button and popup windows - here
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
                # the button is still active: because of lag the last press did not go through - press the same one again (up to 3 times),
                # rather than return to the tab's red dot
                presses[cur] = n + 1
                if self.click(b[0][1], b[0][2], f"{where}: «Получить бонус»" + (f" (ещё раз, {n})" if n else ""),
                              g, h, where, "получить бонус", "claim") and n == 0:
                    got += 1
                continue
            a = self.ctx.grab().crop(x, y, w, hh)
            dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
            # a tab counts only when its dot has gone; if it stays - we return (up to 2 visits to a tab)
            side = [(x + d[0], y + d[1]) for d in dots if d[0] > w * 0.95 and hh * 0.12 < d[1] < hh * 0.98
                    and tried.get((round(d[0] / 25), round(d[1] / 25)), 0) < 2]
            if side:
                dx, dy = side[0]
                key = (round((dx - x) / 25), round((dy - y) / 25))
                tried[key] = tried.get(key, 0) + 1
                presses.pop(key, None)
                revealed = swipes > 0
                # the dot is on the right at the edge, the tab name is to the left: press the name
                if self.click(x + w * 0.909, dy + hh * 0.012, f"{where}: вкладка с красной точкой", g, h, where,
                              "вкладка с точкой", "dot"):
                    cur = key
                    self.log.sleep(1.0)
                continue
            if swipes < 2 and (swipes == 0 or revealed):  # tabs below - scroll, as in the recording; once more - if new ones opened
                swipes += 1
                tried.clear()                           # after scrolling, dots in other places
                sx = x + w * 0.89
                self.log(T("l2m.sections.collector_scrolling_the_tab_list", where=where, swipes=swipes))
                if getattr(self, "film", None):
                    self.film.mark(sx, y + hh * 0.78, f"протяжка вверх ({swipes})")
                from autonomo.platform.pace import local_diff, sig
                col = lambda: sig(self.ctx.grab().crop(int(x + w * 0.85), y, int(w * 0.15), hh))
                before = col()
                self.ctx.inp.swipe(int(sx), int(y + hh * 0.78), int(sx), int(y + hh * 0.29), steps=30, dur=0.5)
                self.log.sleep(1.0 * self.k(h))
                if local_diff(before, col()) < 6:            # the list did not move - it has ended, we do not scroll further
                    break
                continue
            break
        return got

    SEASON_TABS = (None, "башня испытаний", "памятный миг")    # by the 29.11 recording: the first tab is open at once

    def season_claim(self, g, h, where):
        """L2M season pass by a recording by demonstration: in each tab - the top "Receive" in the task list while there is one
                (completed ones go down, the next ones rise), then "Receive reward" at the bottom. Never: "Go",
                "Activate premium"."""
        x, y, w, hh = self.rect(h)
        task_reg = (x + w * 0.60, y + hh * 0.08, x + w * 0.76, y + hh * 0.88)   # "Receive" buttons at the tasks
        got = 0
        seen = set()
        for tab in self._season_tabs_seq(g, h, where, seen):
            self.log.check_stop()
            strict = False
            if isinstance(tab, tuple):
                # 09.12: a tab the agent has not seen before («Экспериментальная Лаборатория Мимира» after the patch): entered
                # by its red dot; inside only buttons READ as «Получить…» (no orange-colour guess), the spend guard is on
                name, c0 = tab
                strict = not any(k[:6] in name for k in self.SEASON_KNOWN)   # «памятный мит» (OCR) is still known
                if strict:
                    self.log(T("l2m.sections.season_new_tab", where=where, tab=name), level="warn")
                if not self.click(c0[1], c0[2], f"{where}: вкладка «{name}»", g, h, where, f"вкладка|{name[:24]}", "nav"):
                    continue
                self.log.sleep(1.5)
            elif tab:
                # after "Receive reward" the game shows "Searching for information…" and the reward animation for 3-5 s
                # full screen (29.11) - we wait for calm and look for the tab up to 3 times
                pace = getattr(self.ctx, "pace", None)
                c = None
                for _i in range(3):
                    lines_ = self.words(g, h)
                    c = self.phrase(lines_, (tab,))      # first look at once: the tab is usually already visible
                    if c:
                        break
                    # 07.12 (a ~10 s pause at every window): there is no "trial tower" tab this season. If a neighbouring tab
                    # is visible - the screen is already loaded, nothing to wait for
                    if any(self.phrase(lines_, (o,)) for o in self.SEASON_TABS if o and o != tab):
                        break
                    if pace:
                        pace.stable(self.rect(h), h, timeout=3.0 if _i else 4.0)
                    self.log.sleep(0.8)
                if not c:
                    self.log(T("l2m.sections.collector_there_is_no_tab", where=where, tab=tab))
                    continue
                if not self._dot_near(g, h, c[0][4], right=90):
                    self.log(T("l2m.sections.collector_the_tab_has_no", where=where, tab=tab))
                    continue
                if not self.click(c[0][1], c[0][2], f"{where}: вкладка «{tab}»", g, h, where, tab, "nav"):
                    continue
                self.log.sleep(1.0)
            for sub in range(4):                    # sub-tabs on the left (icons in a column) - each has its own red dot
                if sub:
                    self.log.sleep(1.0)
                claimed, prev_n, stuck = 0, None, 0
                last_pos, dead = None, 0          # 09.12: «Получить» at the same place without any reaction - stop
                for _ in range(15):
                    if getattr(self, "_bag_full", False):
                        break
                    # task buttons - by the orange colour (the caption is sometimes covered by a chat message, 29.11);
                    # not found by colour - by the caption. A new tab - only by the caption (its orange may be a paid button)
                    ob = [] if strict else self._orange_buttons(h, (0.645, 0.735), (0.10, 0.88))
                    if ob:
                        # the same task is still at the top with a button - the game did not let it be collected (bag, overweight...)
                        row = self._row_strip(h, ob[0][1])
                        if prev_n is not None and row is not None and prev_n.shape == row.shape and \
                                abs(row.astype(int) - prev_n.astype(int)).mean() < 6:
                            stuck += 1
                            if stuck >= 2:
                                self.log(T("l2m.sections.collector_receive_does_not_collect", where=where),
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
                        b = sorted(btn, key=lambda c: c[2])[0]          # the top one
                        bx, by = b[1], b[2]
                    pos = (round(bx / 25), round(by / 25))
                    if not self.click(bx, by, f"{where}: «Получить» (задание)", g, h, where, "получить", "claim"):
                        break
                    if pos == last_pos and not getattr(self, "_last_react", True):
                        dead += 1
                        if dead >= 1:
                            self.log(T("l2m.sections.season_claim_dead", where=where), level="warn")
                            break
                    else:
                        dead = 0
                    last_pos = pos
                    claimed += 1
                    got += 1
                # "Receive reward" (pass levels): after the tasks - once; more - while the button has a red dot
                for k in range(3):
                    if getattr(self, "_bag_full", False):
                        break
                    lines = self.words(g, h)
                    # a small caption is read in pieces ("награду- л и ь") - look for the word "награду" at the bottom right
                    r = self.phrase(lines, ("получить награду", "награду"),
                                    region=(x + w * 0.74, y + hh * 0.84, x + w * 0.88, y + hh))
                    if not r:
                        break
                    r = sorted(r, key=lambda c: -c[2])[0]
                    if not (k == 0 and claimed) and not self._dot_near(g, h, r[4], right=140):
                        break
                    rx0, _, rx1, _ = r[4]
                    cx = r[1] if r[3] == "получить награду" else rx0 - (rx1 - rx0) * 0.1   # only "награду" was read - the button's centre is further left
                    if not self.click(cx, r[2], f"{where}: «Получить награду»", g, h, where, "получить награду", "claim"):
                        break
                    got += 1
                    self.log.sleep(1.0)
                if sub >= 3 or getattr(self, "_bag_full", False) or not self._season_subtab(g, h, where):
                    break
        return got

    SEASON_KNOWN = ("сезонный пропуск", "башня испытаний", "памятный миг")

    def _season_tabs_seq(self, g, h, where, seen):
        """Tabs of the season pass in order: the fixed ones (as recorded 29.11), then EVERY other tab of the top strip that still
                has a red dot - new ones too (09.12: «Лаборатория Мимира» kept the menu dot lit on 8 of 8 accounts)."""
        seen.update(self.SEASON_KNOWN)
        for t in self.SEASON_TABS:
            seen.add(t or "")
            yield t
        for _ in range(4):
            lines = self.words(g, h, region=(0.0, 0.10, 0.66, 0.18))
            cand = []
            for text, ws in lines:
                name = text.strip().lower()
                if len(name) < 4 or not ws or any(name.startswith(s) or s.startswith(name) for s in seen if s):
                    continue
                x0, y0 = min(q["x"] for q in ws), min(q["y"] for q in ws)
                x1, y1 = max(q["x"] + q["w"] for q in ws), max(q["y"] + q["h"] for q in ws)
                if self._dot_near(g, h, (x0, y0, x1, y1), right=90):
                    cand.append((name, (text, (x0 + x1) / 2, (y0 + y1) / 2)))
            if not cand:
                return
            name, c0 = cand[0]
            seen.add(name)
            yield (name, c0)

    def _season_subtab(self, g, h, where):
        """Season pass: on the left a column of sub-tab icons (frame 29.11 22:48, "Memorable moment" - there are two). Press the one that
                has a red dot: the dot is at the TOP LEFT corner of the icon (1920: dot 67,340 -> icon centre 100,372). True - pressed."""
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
        """The strip with the task name in the button's row (to its left) - to understand whether the task went away."""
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
        """Orange buttons ("Receive") in the window strip: [(cx, cy)] top to bottom. Rows where >35% of the strip is orange;
                neighbouring pieces of one button (a caption in the middle) are glued together."""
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
            if grp and r - grp[-1][-1] <= max(3, H // 25):   # halves of one button (a caption in the middle)
                grp[-1].append(r)
            else:
                grp.append([r])
        sx, sy = w / W, hh / H
        return [(x + (x0 + x1) / 2 * sx, y + (y0 + (g[0] + g[-1]) / 2) * sy) for g in grp if len(g) >= H // 60]

    def _dot_near(self, g, h, box, right=120):
        """A red dot at the top right edge of the button (box - x0, y0, x1, y1 of the screen)."""
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        dots = reddots.find_dots(a, scale=w / 2560, game=g) if a is not None else []
        x0, y0, x1, y1 = box
        return any(x0 - 20 <= x + dx <= x1 + right and y0 - 40 <= y + dy <= y1 + 15 for dx, dy, _ in dots)

    NEWS_Q = ("сегодня больше не показывать", "больше не показывать")

    def close_news(self, g, h, lines):
        """News window ("Information about new goods…" + "Do not show again today"): as in the recording - a checkbox
                to the left of the caption (closes the window for today). True - pressed."""
        c = self.phrase(lines or [], self.NEWS_Q)
        if not c:
            return False
        self.click(c[0][4][0] - 12, c[0][2], "окно новостей - «Сегодня больше не показывать»", g, h,
                   "магазин", "сегодня больше не показывать", "nav")
        self.log.sleep(1.0)
        return True

    # ---------- shop memory: refreshes once a day, we do not open it needlessly ----------
    SHOP_RESET_UTC = (6, 0)          # the L2M shop day starts at 06:00 UTC (config.ini [collector] shop_reset_utc = HH:MM)

    def _shop_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "shop_memory.json")

    def _shop_reset_ts(self, now=None):
        """Time of the shop's last refresh (unix) - the nearest 06:00 UTC (or from config.ini) in the past."""
        now = time.time() if now is None else now
        hh, mm = self.SHOP_RESET_UTC
        try:
            if getattr(self, "crew", None):                  # timekeeper: by observations, otherwise the default value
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
        """True - this window's shop has already been handled after the last refresh (all bought or nothing to buy)."""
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

    # ---------- room in the bag: "used/capacity" under the "All" tab (frame 29.11: 128/128) ----------
    def _bag_count(self, h):
        """(used, capacity) or None. The bag must be open."""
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
        """(a flag) Last time the bag was full (little room or rewards hit its limit) - we open cards and souls first."""
        e = self._bag_state().get(nick) or {}
        if e.get("full_hit"):
            return True
        used, cap = e.get("used"), e.get("cap")
        return bool(used is not None and cap and cap - used <= 3)

    # ---------- card/soul memory: all already opened - while nothing new was received, we do not look in the bag ----------
    def _packs_path(self):
        return os.path.join(os.path.dirname(self.mem_path), "packs_memory.json")

    def _packs_load(self):
        try:
            with open(self._packs_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, AttributeError, TypeError):
            return NickMap()

    def packs_mark(self, nick, words):
        """The search in the bag ended empty: no cards/souls (words). Holds until a new issue and until the end of the game day."""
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
        """Alchemy found no material: remember until a new issue (mail/pass/shop/opened cards) and until the end of the day."""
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

    ALCH_SHORT_MEMORY = False        # 30.11 (your answer): alchemy items drop from mobs while the window farms - memory does not fit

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
        """Received something new: the "all opened" mark is removed at once, also in the file (if the run breaks off before opening)."""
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
        """True - in this game day the cards/souls (words) are already all opened and nothing was received after that."""
        only = getattr(self, "only", None)
        if getattr(self, "_packs_dirty", False) or (only and only[1] != "morning"):   # "morning run" - the ordinary one, with memory
            return False
        try:
            rec = self._packs_load().get(nick, {})
            return self._packs_fresh(rec) and {w.lower() for w in words} <= set(rec.get("words", []))
        except Exception:
            return False

    def _open_packs(self, g, h, nick):
        """Cards and souls from the bag (in one visit: cards first, then souls - the search in the same field). 0 - the skills are off."""
        if not (self.on(g, "cards") or self.on(g, "souls")):
            return 0
        items = tuple(it for sk, it in (("cards", self.CARDS), ("souls", self.SOULS)) if self.on(g, sk))
        if self.packs_clean(nick, tuple(w for w, _ in items)):
            # 30.11: nothing to open - we do NOT close the menu (the next step, alchemy, will open it again: an extra round)
            self.log(T("l2m.sections.collector_l2m_cards_and_souls", nick=nick))
            return 0
        self.close_menu(g, h)
        self.back(g, h, 3)
        got = self._cards_safe(h, nick, items)
        if got:
            self._alch_short_clear(nick)                   # opened cards/souls - items for alchemy could have dropped
        self._packs_dirty = False                          # the search went through (the "clean" mark is set inside if everything ended)
        return got

    def _claim_again(self, g, h, nick, labels):
        """A second visit after freeing room (cards/souls/alchemy): the sections where the bag ran out. Once -
                if there is no room again, we do not loop: the bag warning stays in the summary. The menu did not open - one repeat visit
                (29.11 22:36: "season" with a red dot stayed uncollected)."""
        got = 0
        self._bag_full = False
        self.log(T("l2m.sections.collector_l2m_picking_up_the", nick=nick, v=', '.join(labels)))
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
                    self.log(T("l2m.sections.collector_finished_by_your_answer", v=TITLE[g], nick=nick, label=label))
                done_now.append(label)
                if label != pending[-1]:
                    self.back(g, h, 3, to_menu=True)
                    lines = self.menu_open(g, h) or self.open_menu(g, h)
            pending = [l for l in pending if l not in done_now]
            if not pending or getattr(self, "_bag_full", False):
                break
            self.log(T("l2m.sections.collector_l2m_did_not_pick", nick=nick, v=', '.join(pending)), level="warn")
        if pending:
            self.log(T("l2m.sections.collector_l2m_did_not_pick", nick=nick, v=', '.join(pending)),
                     level="warn")
        elif not getattr(self, "_bag_full", False):        # there was room - remove the bag warning
            notes = self.stats.get("notes", [])
            self.stats["notes"] = [n for n in notes if not (n.startswith("🎒") and nick in n)]
            self.log(T("l2m.sections.collector_l2m_room_has_freed", nick=nick))
        return got

    def _mail_again(self, g, h, nick):
        """Your decision 06.12 (an account: "An error occurred in the game. Try again in a few minutes", the letter stayed):
                the mail dot did not go out - at the end of the window we enter the mail once more and press "Receive all" (the game allows once a minute,
                so we wait out the rest of the minute). Once per window. Letters are not opened one by one."""
        self._mail_retry, self._mail_second = False, True
        got = 0
        try:
            wait = 62 - (time.time() - getattr(self, "_mail_t", 0))
            self.log(T("l2m.sections.mail_not_taken", nick=nick, wait=T("l2m.sections.mail_wait", wait=int(wait)) if wait > 0 else ''))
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
                got += self._open_packs(g, h, nick)         # cards/souls arrive from the mail
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("l2m.sections.collector_l2m_the_second_visit", nick=nick, e=e), level="warn")
        return got
