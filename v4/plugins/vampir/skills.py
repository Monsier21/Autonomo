"""Collector, Vampir: portraits, bag (mass opening and disassembly), market/clan/shop. The methods are mixed into Collector."""
from autonomo.i18n import T  # noqa: E402
from core.collector_common import (CANCEL, Stopped, TAP_CLOSE, re, reddots)
from plugins.vampir.layout import VB


class VampirMixin:
    # ---------- Vampir "Portraits" (recording 30.11): "Restore" (upgrade) and "Receive" (reward for collecting) ----------
    def _vp_button(self, h, nick, name):
        """The bottom right button of the portrait window: "Receive" (reward for collecting) - first; "Restore" - upgrade with
                the items at hand, while the button is active (no more than 10 times per portrait). How many presses."""
        g = "vampir"
        x, y, w, hh = self.rect(h)
        n = 0
        miss = 0
        for _ in range(16):
            self.log.check_stop()
            lines = self.words(g, h)
            p = self.handle_popup(g, h, lines)
            if p == "stop":
                break
            if p:
                continue
            reg = (x + w * 0.74, y + hh * 0.90, x + w * 0.96, y + hh * 0.995)
            hits = [c for c in self.phrase(lines, ("получить", "восстановить"), region=reg)
                    if self.standalone(c, lines) and self.active(c[4])]
            if not hits:
                # after pressing, the button goes grey for the upgrade animation - we wait, rather than move on to the next portrait
                miss += 1
                if n == 0 or miss > 3:
                    break
                self.log.sleep(1.5)
                continue
            miss = 0
            if n >= 10:
                break
            hits.sort(key=lambda c: c[3] != "получить")
            c = hits[0]
            kind = "claim" if c[3] == "получить" else "confirm"
            if not self.click(c[1], c[2], f"Vampir {nick} портрет «{name}»: «{c[3]}»", g, h, "портреты", c[3], kind):
                break
            n += 1
            self.log.sleep(1.8)
        return n
    def _vp_dots(self, h, g="vampir"):
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        ds = reddots.find_dots(a, scale=w / 2560.0, game=g) if a is not None else []
        return [d for d in ds if d[0] < w * 0.25 and hh * 0.12 < d[1] < hh * 0.96]
    def _vp_ranks(self, h, nick, name):
        """A portrait's rank is upgraded to the maximum - a red dot lights up on the tab of the next rank of the same
                portrait. We press only tabs with a dot, while they appear (no more than 5)."""
        g = "vampir"
        x, y, w, hh = self.rect(h)
        s = w / 2560.0
        got = 0
        for _ in range(5):
            self.log.check_stop()
            tabs = [d for d in self._vp_dots(h) if d[0] >= w * 0.1]
            if not tabs:
                break
            d = tabs[0]
            if not self.click(x + d[0] - 155 * s, y + d[1] + 40 * s, f"Vampir {nick} портрет «{name}»: вкладка ранга с красной точкой",
                              g, h, "портреты", "вкладка редкости", "nav"):
                break
            self.log.sleep(1.2)
            n = self._vp_button(h, nick, f"{name}, след. ранг")
            got += n
            if not n:
                break
        return got
    def vampir_portraits(self, h, nick):
        """"Portraits" window: the current portrait, then avatars with a red dot; for each - all rank tabs in a row."""
        g = "vampir"
        x, y, w, hh = self.rect(h)
        s = w / 2560.0

        def dots():
            return [d for d in self._vp_dots(h) if d[0] < w * 0.1]

        got = self._vp_button(h, nick, "текущий") + self._vp_ranks(h, nick, "текущий")
        seen = set()
        for _ in range(8):
            self.log.check_stop()
            cand = [d for d in dots() if (round(d[0] / 25), round(d[1] / 25)) not in seen]
            if not cand:
                break
            d = cand[0]
            seen.add((round(d[0] / 25), round(d[1] / 25)))
            if not self.click(x + d[0] - 49 * s, y + d[1] + 47 * s, f"Vampir {nick} портреты: портрет с красной точкой",
                              g, h, "портреты", "портрет", "nav"):
                continue
            self.log.sleep(1.2)
            got += self._vp_button(h, nick, "портрет") + self._vp_ranks(h, nick, "портрет")
        return got
    # ---------- Vampir bag: mass opening of chests/tickets and mass disassembly (recording 30.11) ----------
    def _vp(self, h, pt):
        x, y, w, hh = self.rect(h)
        return x + w * pt[0], y + hh * pt[1]
    def _vamp_load(self, h):
        """(percent, used, capacity) under the bag grid or None."""
        try:
            lines = self.words("vampir", h, region=VB["load"], fast=True)
            txt = self.full_text(lines)
            pm = re.search(r"(\d{1,3}(?:[.,]\d{1,2})?)\s*%", txt)
            nm = re.search(r"(\d{1,3})\s*/\s*(\d{2,3})", txt)
            if pm and nm:
                return float(pm.group(1).replace(",", ".")), int(nm.group(1)), int(nm.group(2))
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        return None
    def _vamp_sel(self, h):
        """(selected, total) in the mass action window ("4/4", "32/61") or None."""
        try:
            lines = self.words("vampir", h, region=VB["sel"], fast=True)
            m = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})", self.full_text(lines))
            if m:
                return int(m.group(1)), int(m.group(2))
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        return None
    def _vamp_close_results(self, h):
        """Results screen ("Touch to close") - we tap until it goes away (up to 6 times). How many taps were made."""
        g = "vampir"
        n = 0
        for _ in range(6):
            self.log.sleep(1.2)
            lines = self.words(g, h)
            if not self.phrase(lines, TAP_CLOSE):
                break
            self.click(*self._vp(h, VB["tap"]), "закрываю экран итогов (тап)")
            n += 1
        return n
    def _vamp_dialog_open(self, h, title):
        return bool(self.phrase(self.words("vampir", h), (title,)))
    def _vamp_close_dialog(self, h, title):
        if self._vamp_dialog_open(h, title):
            self.click(*self._vp(h, VB["dlg_close"]), "закрываю окно массового действия")
            self.nap(0.8)
    def vampir_bag(self, h, nick):
        """Vampir bag: mass opening of chests and summon tickets (free) and mass disassembly (always, without a fill threshold;
                your set of rank ticks in the window is NOT changed). How many actions were done."""
        g = "vampir"
        chests = self.on(g, "chests") and "chests" in self.allow
        dis = self.on(g, "dismantle") and "dismantle" in self.allow
        if not (chests or dis):
            return 0
        if getattr(self, "_menu_up", False):
            # 30.11: the menu section (market) did not open, the menu stayed on screen and covered the bag icon - we exit to the world
            self.back(g, h, 4)
            self._menu_up = False
        elif not self.quick_world(g, h):
            # 01.12 08:02: after the market ("Collect all revenue" is inactive - no revenue) the section stayed open, the bag icon
            # did not work, "Mass disassembly" did not open. Before the bag we make sure we are in the world (back checks itself and does not press
            # extra if the world is already visible)
            self.back(g, h, 4)
        if not self.click(*self._vp(h, VB["icon"]), f"Vampir {nick}: сумка (значок вверху)", g, h, "сумка", "значок сумки", "nav"):
            return 0
        self.log.sleep(1.2)
        load = self._vamp_load(h)
        if load is None:                                      # the bag did not open (or the text was not read): one repeat
            self.log.sleep(1.5)
            load = self._vamp_load(h)
        if load is None:
            # 30.11 13:21: the fill is not read - no reason to skip (as in RF): the mass action windows check
            # their captions themselves, the number is only for the log
            self.log(T("vampir.skills.collector_vampir_the_bag_fill", nick=nick), level="warn")
            load = (0.0, 0, 0)
        else:
            self.log(T("vampir.skills.collector_vampir_the_bag_is", nick=nick, v=load[0], v2=load[1], v3=load[2]))
        got = 0
        try:
            if chests:
                got += self._vamp_mass_use(h, nick)
                load = self._vamp_load(h) or load
            if dis:
                got += self._vamp_mass_dismantle(h, nick, load)       # disassembly always, without a threshold (decision 30.11 13:03)
        finally:
            try:
                self.click(*self._vp(h, VB["close"]), "закрываю сумку")
                self.nap(1.0)
                self.back(g, h, 2)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
        return got
    def _vamp_mass_use(self, h, nick):
        """"Mass use" window: tabs "Chest" and "Summon ticket"; the "Use" button is a free action."""
        g = "vampir"
        TITLE_D = "массовое использование"
        got = 0
        for tab in ("сундук", "билет призыва"):
            if not self.click(*self._vp(h, VB["chest_btn"]), f"Vampir {nick}: сумка - «Массовое использование»", g, h, "сумка", "массовое использование", "nav"):
                break
            self.log.sleep(1.2)
            if not self._vamp_dialog_open(h, TITLE_D):
                self.log(T("vampir.skills.collector_vampir_the_mass_use", nick=nick), level="warn")
                break
            if tab == "билет призыва":
                self.click(*self._vp(h, VB["tab_ticket"]), "вкладка «Билет призыва»")
                self.nap(0.8)
            sel = self._vamp_sel(h)
            txt = self.full_text(self.words(g, h)).lower()
            if "нет предметов" in txt or (sel is not None and sel[1] == 0):
                self.log(T("vampir.skills.collector_vampir_tab_no_items", nick=nick, tab=tab))
                self._vamp_close_dialog(h, TITLE_D)
                continue
            if self.click(*self._vp(h, VB["use"]), f"Vampir {nick}: «Использовать» ({tab})", g, h, "сумка", "использовать", "claim"):
                got += 1
                self._vamp_close_results(h)
            self._vamp_close_dialog(h, TITLE_D)
        return got
    def _vamp_mass_dismantle(self, h, nick, load):
        """"Mass disassembly" window: we do not touch your rank ticks, we press "Disassemble" (the step is paid by the rules - only the learned one)."""
        g = "vampir"
        TITLE_D = "массовый разбор"
        if not self.click(*self._vp(h, VB["dis_btn"]), f"Vampir {nick}: сумка - «Массовый разбор»", g, h, "сумка", "массовый разбор", "nav"):
            return 0
        self.log.sleep(1.2)
        if not self._vamp_dialog_open(h, TITLE_D):
            self.log(T("vampir.skills.collector_vampir_the_mass_disassembly", nick=nick), level="warn")
            return 0
        sel = self._vamp_sel(h)
        if sel is not None and sel[0] == 0:
            self.log(T("vampir.skills.collector_vampir_nothing_to_disassemble", nick=nick))
            self._vamp_close_dialog(h, TITLE_D)
            return 0
        got = 0
        if self.click(*self._vp(h, VB["dis_go"]), f"Vampir {nick}: «Разбор» (сумка {load[0]:g}%)", g, h, "сумка", "разбор", "paid"):
            got = 1
            self._vamp_close_results(h)
        self._vamp_close_dialog(h, TITLE_D)
        return got
    def paid_vampir(self, h, nick, only=None, lines=None):
        g = "vampir"
        if self.on(g, "market") and only in (None, "рынок") and self.go(g, h, "рынок", lines=lines if only else None):
            if self.tab(g, h, "продать"):
                c = self.phrase(self.words(g, h), ("забрать всю выручку",))
                if c:
                    # 05.12: "did not react" is sometimes false (the confirmation window comes later than the check frame) - we always look for the window
                    self.click(c[0][1], c[0][2], f"Vampir {nick} рынок: «Забрать всю выручку»", g, h, "рынок", "забрать всю выручку", "claim")
                    self.log.sleep(0.8)
                    self.handle_popup(g, h, self.words(g, h))
            self.back(g, h, 2)
        if self.on(g, "clan") and only in (None, "клан") and self.go(g, h, "клан", lines=lines if only else None):
            c = self.phrase(self.words(g, h), ("пожертвовать",), exact=True)
            if c:
                if not self.click(c[0][1], c[0][2], f"Vampir {nick} клан: открыть «Пожертвовать»", g, h, "клан", "пожертвовать", "nav"):
                    c = None
            if c:
                lines = self.words(g, h)
                btns = sorted(self.phrase(lines, ("пожертвовать",)), key=lambda c: c[1])
                txt = self.full_text(lines)
                if btns and "пожертвование золота" in txt and "осталось пожертвований: 0" not in txt:
                    if self.click(btns[0][1], btns[0][2], f"Vampir {nick} клан: пожертвовать 10 000 золота", g, h,
                                  "клан", "пожертвование золота", "paid"):
                        self.stats.setdefault("paid", []).append(f"Vampir {nick}: пожертвование клану золотом")
                        self.handle_popup(g, h, self.words(g, h))
            self.back(g, h, 3)
        if self.on(g, "shop") and only in (None, "магазин") and self.go(g, h, "магазин", lines=lines if only else None):
            c = self.phrase(self.words(g, h), ("оптовая покупка",))
            if c:
                c = sorted(c, key=lambda c: -c[2])[0]
                if not self.click(c[1], c[2], f"Vampir {nick} магазин: открыть «Оптовая покупка»", g, h, "магазин", "оптовая покупка", "nav"):
                    c = None
            if c:
                lines = self.words(g, h)
                if "нет товаров" in self.full_text(lines):
                    self.log(T("vampir.skills.collector_vampir_bulk_purchase_everythin", nick=nick))
                    self.stats.setdefault("paid", []).append(f"Vampir {nick}: оптовая покупка - уже всё куплено")
                    cc = self.phrase(lines, CANCEL, exact=True)
                    if cc:
                        self.click(cc[0][1], cc[0][2], "закрываю «Оптовая покупка»")
                    self.back(g, h, 2)
                    return
                if not self.phrase(lines, ("оптовая покупка",)) or "выбрать все" not in self.full_text(lines):
                    shot = self.log.shot(self.ctx.grab(), "collector_bulk")
                    self.log(T("vampir.skills.collector_vampir_the_window_did", nick=nick), level="warn", shot=shot)
                ack = self.phrase(lines, ("я подтверждаю",))
                if ack:
                    self.click(ack[0][1] - 20, ack[0][2], "Vampir магазин: галочка «я подтверждаю»", g, h, "магазин", "я подтверждаю", "nav")
                self.confirm_paid(g, h, f"Vampir {nick}: оптовая покупка за золото", 100_000, "оптовая покупка", ("выбрать все", "итого", "всего"))
            self.back(g, h, 2)
