"""Collector, Lineage2M: cards and souls, alchemy, the adena shop. The methods are mixed into the Collector."""
from autonomo.i18n import T  # noqa: E402
from core.collector_common import (CANCEL, OCR_SCALE, SectionStop, TUNING, json, np, os, re, time)
from plugins.l2m.layout import L2M_BAG, L2M_SHOP_ICON
from plugins.l2m.alchemy_rules import ALCH, ALCH_PLUS6_AS_JEWEL, ALCH_RESET_LEFTOVER, ALCH_TARGETS, JEWEL_RX, L2M_SHOP_SUBS, NOT_GEAR_RX, WEAPON_RX
from core.errors import Stopped


class L2MMixin:
    CARDS = ("Карта", "карт")
    SOULS = ("Душ", "душ")
    def _cards_safe(self, h, nick, items=(CARDS,)):
        try:
            return self.l2m_cards(h, nick, items)
        except SectionStop:
            self.log(T("l2m.skills.collector_l2m_card_opening_finished", nick=nick))
            self.back("l2m", h, 3)
            return 0
    def l2m_cards(self, h, nick, items=(CARDS,)):
        """Opening L2M cards and souls (recordings 29.11) in ONE bag visit: bag icon -> search "Card" (only
                cards remain wherever they lie) -> the first cell by double click -> summon screens up to "Exit" -> until
                they run out -> in the same field "Souls" -> souls (skipping the "soulshots") -> the bag closes once."""
        g = "l2m"
        where0 = f"открытие {items[0][1]}"
        self._bag_words = tuple(w.lower() for w, _ in items)   # the search field shows one of them while the bag is open
        self._bag_back = True
        if not self.click(*self._at(h, L2M_BAG["icon"]), f"L2M {nick}: сумка (значок вверху)", g, h, where0, "сумка", "nav"):
            return 0
        self.log.sleep(1.0)
        cnt = self._bag_count(h)
        if cnt:
            self._bag_free = cnt[1] - cnt[0]
        total = 0
        empties = 0
        for word, what in items:
            self.log.check_stop()
            if getattr(self, "_bag_full", False):
                break
            self._word_empty = False
            n = self._open_word(h, nick, word, what)
            if n is None:
                # 01.12 08:30: after the "Season pass" the section stayed open, the bag icon did not work and "Card" was typed
                # into the void. One retry: close the sections, press the bag icon once more (only after a real failure - the cell
                # counter is not always read, so we do not decide "bag did not open" by it)
                self.log(T("l2m.skills.bag_search_retry", nick=nick, word=word),
                         level="warn")
                self.back(g, h, 3)
                if not self._bag_shown(h):                  # 08.12: the bag had come back late - the icon closed it again
                    self.click(*self._at(h, L2M_BAG["icon"]), f"L2M {nick}: сумка (значок вверху, повтор)", g, h, where0,
                               "сумка", "nav")
                    self.log.sleep(1.0)
                n = self._open_word(h, nick, word, what)
            if n is None:                                   # the search was not entered even the second time - we go no further
                self._verify(g, h, nick, f"{what}: открыть все", False, f"«{word}» не ввелось в поиск сумки")
                break
            empties += 1 if self._word_empty else 0
            self._verify(g, h, nick, f"{what}: открыть все", bool(self._word_empty),
                         f"открыто {n}, поиск пуст" if self._word_empty else
                         f"открыто {n}, но пустой поиск не подтверждён" + (" (сумка полна)" if getattr(self, "_bag_full", False) else ""))
            total += n
        if empties == len(items) and not getattr(self, "_bag_full", False):
            self.packs_mark(nick, tuple(w for w, _ in items))   # there are no more cards/souls in the bag - remember it
        cnt = self._bag_count(h) or cnt
        if cnt:
            self._bag_free = cnt[1] - cnt[0]
            self.log(T("l2m.skills.collector_l2m_the_bag_holds", nick=nick, v=cnt[0], v2=cnt[1], bag_free=self._bag_free))
            self._bag_state_put(nick, used=cnt[0], cap=cnt[1])
        if self._bag_back or self._bag_shown(h):             # the bag is gone: the "close" point is in the world (quests)
            self.click(*self._at(h, L2M_BAG["close"]), "закрываю сумку")
            self.nap(1.0)
        return total
    def _bag_settle(self, h, timeout=None):
        """Wait until the bag item list stops changing (two consecutive frames are almost the same). Usually 0.3-0.5 s."""
        timeout = timeout or TUNING["settle_timeout"]
        try:
            x, y, w, hh = self.rect(h)
            rect = (x, y + int(hh * 0.2), int(w * 0.75), int(hh * 0.7))
            pace = getattr(self.ctx, "pace", None)
            if not pace:
                self.log.sleep(1.0)
                return
            t0, prev = time.time(), pace.frame(rect)
            with self.log.phase("ожидание списка сумки"):
                while time.time() - t0 < timeout:
                    self.log.sleep(0.3)
                    cur = pace.frame(rect)
                    from autonomo.platform.pace import diff
                    if diff(prev, cur) < 2.0:
                        return
                    prev = cur
        except Exception:
            self.log.sleep(1.0)
    def _bag_shown(self, h):
        """The bag is on screen: the "All NNN/128" counter or a search word ("Card"/"Souls") in its field (frame 08.12 20:09)."""
        # narrow regions: quest lines lie right under the bag (their "0/100" and words must not count)
        if self._bag_count(h):
            return True
        try:
            t = self.full_text(self.words("l2m", h, region=(0.78, 0.13, 0.86, 0.21), fast=True))
        except Stopped:
            raise
        except Exception:
            return False
        return bool(set(re.findall(r"\w+", t)) & set(getattr(self, "_bag_words", ())))
    def _bag_wait(self, h, nick, timeout):
        """Wait for the bag to come back (after the summon the screen stays dark for up to ~15 s). False - it did not."""
        t0 = time.time()
        while True:
            if self._bag_shown(h):
                return True
            if time.time() - t0 >= timeout:
                self.log(T("l2m.skills.bag_not_shown", nick=nick, secs=int(timeout)), level="warn")
                return False
            self.log.sleep(0.7)
    def _open_word(self, h, nick, word, what):
        """In an open bag: search word and open all found (by the first cell; for souls - the first without "soulshots").
                None - the word was not entered into the search."""
        g = "l2m"
        x, y, w, hh = self.rect(h)
        where = f"открытие {what}"
        lw = word.lower()
        field = (0.78, 0.13, 0.86, 0.21)                     # bag search line (window fractions)
        txt = self.full_text(self.words(g, h, region=field))
        if lw not in txt.replace(" ", ""):
            if getattr(self, "_bag_back", True) is False:
                if not self._bag_wait(h, nick, 5):
                    return None                              # the bag is not there: under the field are quests
                self._bag_back = True
            if not self.click(*self._at(h, L2M_BAG["search"]), f"L2M {nick}: строка поиска в сумке", g, h, where,
                              "строка поиска", "nav"):
                return None
            if True:        # we ALWAYS erase: the field's read text may be empty, while the word of the previous search ("Card") is there
                # there is other text (for example, "Card"). 29.11 16:47: a click places the cursor INSIDE the word, Backspace alone
                # erased only the left part ("Souta") - first to the end, then erase backwards and forwards
                self.ctx.inp.key_vk(0x23, 1)                 # End
                self.ctx.inp.key_vk(0x08, 20)                # Backspace
                self.ctx.inp.key_vk(0x2E, 10)                # Delete - in case something is left on the right
            self.ctx.inp.type_text(word)
            ok_ = False
            for _ in range(3):                              # the field updates not at once; the cursor interferes with reading a small piece
                self.log.sleep(0.8)
                if lw in self.full_text(self.words(g, h, region=field)).replace(" ", ""):
                    ok_ = True
                    break
                bag_lines = [t for t, ws in self.words(g, h) if ws and ws[0]["x"] > x + w * 0.74 and ws[0]["y"] < y + hh * 0.3]
                if any(lw in t.replace(" ", "") for t in bag_lines):
                    ok_ = True
                    break
            if not ok_:
                self.log(T("l2m.skills.collector_l2m_was_not_entered", nick=nick, word=word, what=what), level="warn")
                self.trace(f"поиск_{lw}", self.words(g, h), lossless=True)
                return None
        opened = 0
        skip = set()                                         # cells with skill books ("Soul Memory") - we do not use them
        # 09.12 (your rule): open ALL of them however many there are. Before - at most 30 cells per search; now the end is only
        # "the search is empty" / "the screen does not change" / a full bag / a price; the cap is only a guard against a hang
        for n in range(TUNING.get("cards_max", 600)):
            self.log.check_stop()
            if getattr(self, "_bag_full", False):
                break
            self._bag_settle(h)                              # the list after a search/after opening a batch may not have updated yet
            before = self.ctx.grab().crop(x, y, w, hh)
            slot = 0
            if what == "душ" and before is not None:
                # in the "Souls" search the "soulshots" (soul charges, 153K) always lie first - we do not touch them: the first cell without them
                slot = self._first_not_soulshot(before, skip)
            fx, fy = self._at(h, self._slot_pt(slot))
            if before is not None and self._slot_empty(before, w, hh, self._slot_pt(slot)):
                # the list after a search / after opening a batch updates not at once: "empty" is accepted only if
                # the cell is still empty both after 1.5 s and after another 2 s (a false "no more" left souls/cards behind)
                still = True
                for wait_ in (TUNING["empty_recheck"],):
                    self.log.sleep(wait_)
                    before = self.ctx.grab().crop(x, y, w, hh)
                    if before is None:
                        break
                    slot = self._first_not_soulshot(before, skip) if what == "душ" else 0
                    if not self._slot_empty(before, w, hh, self._slot_pt(slot)):
                        still = False
                        break
                if still:
                    self.log(T("l2m.skills.not_in_bag", nick=nick, what=what, opened=T("l2m.skills.opened_n", opened=opened) if opened else ''))
                    self._word_empty = True
                    break
                fx, fy = self._at(h, self._slot_pt(slot))
                self.log(T("l2m.skills.collector_l2m_the_list_has", nick=nick, what=what))
            one_ = "карта" if what == "карт" else "душа"   # caption and learning key (for cards - as before, learned)
            if not self.dclick(fx, fy, f"L2M {nick}: {one_} в клетке {slot + 1} - открыть",
                               g, h, where, "открыть карту" if what == "карт" else "открыть душу", "claim"):
                break
            self.log.sleep(0.4)
            self.words(g, h, region=(0.15, 0.10, 0.85, 0.25), fast=True)     # red line "Cannot use... bag overfull"
            if getattr(self, "_bag_full", False):
                self.log(T("l2m.skills.collector_l2m_the_bag_is", nick=nick, what=what))
                break
            dlg = self.full_text(self.words(g, h, region=(0.2, 0.2, 0.8, 0.8), fast=True))
            if "изучить" in dlg or "изучи" in dlg and "умени" in dlg:
                # 06.12: the "Souls" search catches the book "Soul Memory" - the "Learn the skill?" dialog: cancel, skip the cell
                c = self.phrase(self.words(g, h, region=(0.2, 0.2, 0.8, 0.8)), CANCEL, exact=True)
                self.log(T("l2m.skills.collector_l2m_cell_a_skill", nick=nick, v=slot + 1), level="warn")
                if c:
                    self.click(c[0][1], c[0][2], f"L2M {nick}: книга умения - «Отмена»", g, h, where, "отмена", "nav")
                else:
                    self.back(g, h, 1)
                skip.add(slot)
                self.log.sleep(0.5)
                if len(skip) >= 8:
                    break
                continue
            after = self.ctx.grab().crop(x, y, w, hh)
            if before is not None and after is not None and not self._big_change(before, after):
                self._bag_settle(h)                          # the screen may not have changed yet - look a second time
                after = self.ctx.grab().crop(x, y, w, hh)
            if before is not None and after is not None and not self._big_change(before, after):
                self.log(T("l2m.skills.collector_l2m_no_more_in", nick=nick, what=what))
                self._word_empty = True
                break
            if not self._cards_result(g, h, nick):
                break
            opened += 1
            if not self._bag_back:                           # the bag is not back: a dark frame is not "empty", stop here
                break
        if opened:
            self.log(T("l2m.skills.collector_l2m_opened", nick=nick, what=what, opened=opened))
        return opened
    def _cards_result(self, g, h, nick):
        """Summon screens after opening a batch: buttons at the bottom centre - up to "Exit" (back to the bag)."""
        x, y, w, hh = self.rect(h)
        bottom = (x, y + hh * 0.84, x + w, y + hh)
        empty = 0
        empty_t0 = None                                      # since when there have been no buttons (patience - by time)
        bag_seen = 0
        rep_key = None                                       # the «Повтор» row was checked for a price on the first press
        taps = 0                                             # taps to skip the animation on this screen
        # 09.12: «Повтор» ×9 used up the old 25 steps and the batch "failed". Each «Повтор» opens the next batch of the same
        # cards - as many as there are; stop on a price (above), when the game says there are none, or on a hang guard
        for _ in range(TUNING.get("summon_steps_max", 800)):
            self.log.check_stop()
            # 09.12 (1715: 7 batches 334 s, ~100 presses): the buttons here are a still strip at the bottom while the cards
            # animate above - waiting for a calm frame before each read cost ~18 s per window; read the strip at once
            lines = self.words(g, h, region=(0.0, 0.84, 1.0, 1.0), fast=True)
            t = self.full_text(lines)
            if any(k in t for k in ("алмаз", "купить", "приобрести", "грн", "uah")) or self.SPEND_RX.search(t):
                c = self.phrase(lines, CANCEL, exact=True)
                self.log(T("l2m.skills.collector_l2m_something_about_payment", nick=nick), level="warn")
                if c:
                    self.click(c[0][1], c[0][2], "открытие карт: оплата - «Отмена»")
                return False
            rep = self.phrase(lines, ("повтор", "повто"), region=bottom)
            if rep and re.search(r"недостаточно|не хватает|нет предмет", t):
                rep = None                                   # «Повтор» stays but there is nothing more to open
            if rep:
                cx = self._orange_span(h, rep[0][2], rep[0][1]) or rep[0][1]
                # 09.12 (51 min collection, ~440 summon presses): the price check of the row - once per batch (the bottom strip
                # is still read on every step: «алмаз/купить» there stops at once); the screen after - read by this loop itself
                self._spend_checked = rep_key
                try:
                    ok = self.click(cx, rep[0][2], f"L2M {nick}: «Повтор» (ещё такие же)", g, h, "открытие карт", "повтор",
                                    "claim", quick=True)
                finally:
                    self._spend_checked = None
                if not ok:
                    return False                             # refused (a price next to it): no blind repeats
                rep_key = self.key(g, h, "открытие карт", "повтор", cx, rep[0][2])
                empty, empty_t0, taps = 0, None, 0          # a new animation - its own clock
                continue
            for ph, lab in ((("показать все", "показа"), "показать все"),
                            (("перейти к результату", "перейти", "результату"), "перейти к результату")):
                c = self.phrase(lines, ph, region=bottom)
                if c:
                    cx = self._orange_span(h, c[0][2], c[0][1]) or c[0][1]   # the button's centre, not of the read piece
                    self.click(cx, c[0][2], f"L2M {nick}: «{lab}»", g, h, "открытие карт", lab, "nav", quick=True)
                    break
            else:
                c = self.phrase(lines, ("выход",), exact=True, region=bottom)
                if c:
                    self.click(c[0][1], c[0][2], f"L2M {nick}: «Выход» - пачка открыта", g, h, "открытие карт", "выход", "nav")
                    self.nap(1.0)
                    # 08.12 20:08: after a long summon animation the screen stayed dark ~10 s - "no more cards" was decided
                    # on a dark frame and the search was typed into nowhere. Wait for the bag itself
                    self._bag_back = self._bag_wait(h, nick, 15)
                    return True
                # the caption was not read, but at the bottom centre there is an orange button (on summon screens it is only
                # "Show all" / "Go to result" / "Repeat")
                ox = self._orange_span(h, y + hh * 0.905, x + w * 0.5)
                if ox and abs(ox - (x + w * 0.5)) < w * 0.12:
                    self.click(ox, y + hh * 0.905, f"L2M {nick}: оранжевая кнопка внизу (надпись не прочиталась)", g, h,
                               "открытие карт", "оранжевая кнопка призыва", "nav")
                    empty, empty_t0, taps = 0, None, 0
                    continue
                # 06.12 [account]: after a batch the bag is on screen again (without "Exit") - "All NNN/128": the batch is open
                full_t = self.full_text(self.words(g, h, region=(0.55, 0.0, 1.0, 0.2), fast=True))
                if re.search(r"\d{2,3}\s*/\s*1\d{2}", full_t):
                    bag_seen += 1
                    if bag_seen >= 2:
                        self.log(T("l2m.skills.collector_l2m_the_bag_is", nick=nick))
                        self._bag_back = True
                        return True
                else:
                    bag_seen = 0
                empty += 1                                   # animation - no buttons yet
                empty_t0 = empty_t0 or time.time()
                if taps < 2 and time.time() - empty_t0 >= 2 * (taps + 1):   # as in your recording: tap at the bottom
                    taps += 1                                # centre ~2 s and ~4 s into the animation - skip it
                    self.click(x + w * 0.48, y + hh * 0.905, f"L2M {nick}: тап - промотать анимацию призыва", g, h,
                               "открытие карт", "тап анимация", "nav")
                    continue
                if empty >= 6 and time.time() - empty_t0 >= 15:      # summon animation - up to ~15 s: patience by time
                    self.log(T("l2m.skills.collector_l2m_a_summon_screen", nick=nick), level="warn")
                    try:
                        self.trace("призыв_без_кнопок", lines, lossless=True)   # 06.12: [account] - 4 runs out of 4; what is on screen is not visible
                    except Exception as e_:
                        if isinstance(e_, Stopped):
                            raise
                    return False
                self.log.sleep(0.4)                          # the button is caught ~0.3 s sooner (was 1 s: 71 s per window)
                continue
            empty = 0
            empty_t0 = None
            taps = 0
        return False
    @staticmethod
    def _slot_pt(k):
        p, c = L2M_BAG["pitch"], L2M_BAG["cols"]
        return L2M_BAG["first"][0] + p * (k % c), L2M_BAG["first"][1] + p * (k // c)
    @staticmethod
    def _slot_empty(a, w, hh, pt=None):
        """A bag cell is empty: an even dark background (brightness spread ~2), an item has 50+ (recording 29.11)."""
        import numpy as np
        a = np.asarray(a)
        H, W = a.shape[:2]
        pt = pt or L2M_BAG["first"]
        cx, cy, r = int(pt[0] * W / 1920), int(pt[1] * H / 1080), max(6, int(22 * W / 1920))
        return float(a[cy - r:cy + r, cx - r:cx + r].astype(np.int16).std()) < 15
    def _is_soulshot(self, a, k):
        """Cell k holds "soulshots" (soul charges): a match with the sample anchors/l2m/soulshot.png (capsule 0.9,
                soul crystals 0.2-0.3 - threshold 0.5, three scales)."""
        import numpy as np
        from PIL import Image
        if type(self)._SOULSHOT is None:                    # samples: violet and golden "soulshots" (29.11)
            import glob
            ps = sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "anchors", "soulshot*.png")))
            type(self)._SOULSHOT = [np.asarray(Image.open(p).convert("L")).astype(float) for p in ps] or False
        if type(self)._SOULSHOT is False:
            return k == 0                                  # no sample - as you said: soulshots are always first
        a = np.asarray(a)
        H, W = a.shape[:2]
        sc = W / 1920
        cx, cy = self._slot_pt(k)
        cx, cy, r = int(cx * sc), int(cy * H / 1080), int(46 * sc)
        cell = np.asarray(Image.fromarray(a[max(0, cy - r):cy + r, max(0, cx - r):cx + r].astype(np.uint8)).convert("L")).astype(float)
        best = -1.0
        for t0, zs in ((t0, zs) for t0 in type(self)._SOULSHOT for zs in (0.9, 1.0, 1.1)):   # the scale drifts
            th, tw = int(t0.shape[0] * sc * zs), int(t0.shape[1] * sc * zs)
            t = np.asarray(Image.fromarray(t0.astype(np.uint8)).resize((tw, th))).astype(float)
            m = max(1, int(8 * sc * zs))
            t = t[m:-m, m:-m]
            t = t - t.mean()
            tn = np.sqrt((t * t).sum()) + 1e-9
            th, tw = t.shape
            for dy in range(0, max(1, cell.shape[0] - th + 1), 2):
                for dx in range(0, max(1, cell.shape[1] - tw + 1), 2):
                    q = cell[dy:dy + th, dx:dx + tw]
                    if q.shape != t.shape:
                        continue
                    q = q - q.mean()
                    best = max(best, float((q * t).sum() / (np.sqrt((q * q).sum()) * tn + 1e-9)))
        return best > 0.5
    def _is_redorb(self, a, k):
        """Red orb in cell k (29.11 21:54, your rule: do not use): the icon is strongly red on average,
                the soul crystal (violet) and the "soulshots" (violet/golden) are not."""
        import numpy as np
        a = np.asarray(a)
        H, W = a.shape[:2]
        cx, cy = self._slot_pt(k)
        cx, cy, r = int(cx * W / 1920), int(cy * H / 1080), max(8, int(24 * W / 1920))
        c = a[max(0, cy - r):cy + r, max(0, cx - r):cx + r].astype(np.int16)
        if c.ndim != 3 or c.size == 0:
            return False
        m = c.reshape(-1, 3).mean(0)                          # red orb: average ~(158, 76, 69); the others have R ~80-110
        return bool(m[0] > 130 and m[0] - m[1] > 60 and m[0] - m[2] > 60)
    def _first_not_soulshot(self, a, skip=()):
        for k in range(8):
            if k in skip:
                continue
            if not self._is_soulshot(a, k) and not self._is_redorb(a, k):
                return k
        return 8
    @staticmethod
    def _big_change(a, b, thr=8.0):
        """The screen changed noticeably (a summon opened), not just a tooltip by the item."""
        import numpy as np
        a, b = np.asarray(a)[::8, ::8].astype(np.int16), np.asarray(b)[::8, ::8].astype(np.int16)
        return a.shape == b.shape and float(abs(a - b).mean()) > thr
    def _orange_span(self, h, cy, x_hint):
        """Centre of the orange button in row cy near x_hint (caption + icon + "1/1"): orange columns,
                gaps up to 30 px (letters, icon) - one button."""
        import numpy as np
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return None
        a = np.asarray(a).astype(np.int16)
        H, W = a.shape[:2]
        r = int((cy - y) * H / hh)
        band = a[max(0, r - 12):r + 12]
        o = ((band[..., 0] > 200) & (band[..., 1] > 80) & (band[..., 1] < 180) & (band[..., 2] < 100)).mean(0) > 0.3
        cols = np.where(o)[0]
        if not len(cols):
            return None
        gap = max(8, int(30 * W / 1920))
        spans, st = [], cols[0]
        for p, q in zip(cols[:-1], cols[1:]):
            if q - p > gap:
                spans.append((st, p))
                st = q
        spans.append((st, cols[-1]))
        xi = (x_hint - x) * W / w
        near = [(l, rr) for l, rr in spans if l - 40 <= xi <= rr + 40 and rr - l > 40 * W / 1920]
        if not near:
            return None
        l, rr = near[0]
        return x + (l + rr) / 2 * w / W
    # ---------- L2M alchemy ----------
    def l2m_alchemy(self, h, nick):
        """Alchemy by the 29.11 recordings and your rules: circles 1-2 - jewellery "+1", circles 3-5 - unenchanted items;
                "+8" and higher - NEVER. The forecast targets (5 items +8, 3rd cell) are added every time; condition - "Golden";
                "Automatic crafting forecast" runs until the target (no adena limit - as you said); then "Start".
                Repeat while there are enough items. Every new item name is a question to you (alchemy destroys them)."""
        g = "l2m"
        if self.alch_skip(nick):
            self.log(T("l2m.skills.collector_l2m_last_time_there", nick=nick))
            return 0
        self._alch_short = False
        if not self.go(g, h, "алхимия"):
            return 0
        self.log.sleep(1.5)
        self._bag_full = False          # alchemy frees room itself (5 items -> 1); a flag from earlier screens does not interfere
        if getattr(self, "_bag_free", None) is not None and self._bag_free < 1:
            # 29.11 22:07 (your answer): with a full bag alchemy cannot start - we do not spend minutes on the forecast
            self.log(T("l2m.skills.collector_l2m_the_bag_is", nick=nick, bag_free=self._bag_free),
                     level="warn")
            self.back(g, h, 3)
            return 0
        done = 0
        # 29.11: alchemy may open with items already placed and a ready forecast (the previous visit).
        # Your rule: in the 3rd (top) circle the needed +8 on golden - "Start", otherwise - "Automatic forecast".
        left = self._alch_leftover(h, nick)
        if left == "unknown":
            self._alch_keep = True
            self.back(g, h, 3)
            return 0
        if left == "prog" and ALCH_RESET_LEFTOVER:
            # the previous set is not on target - we do not continue, we reset and build our own. A set on a golden target ("start")
            # is SUCCESSFUL - we do not touch it, we press "Start" (29.11 22:28: resetting a successful set was a mistake)
            self._alch_reset(h, nick)
            left = None
        if left:
            self._alch_placed = 5
            ok = (left == "start" or (self._alch_targets(h, nick) and self._alch_prognosis(h, nick))) \
                and self._alch_start(h, nick)
            if not ok:
                self._alch_close_dialogs(h)
                if left == "start" and ALCH_RESET_LEFTOVER and not getattr(self, "_bag_full", False) \
                        and not getattr(self, "_alch_keep", False):
                    self.log(T("l2m.skills.collector_l2m_the_successful_set", nick=nick))
                    self._alch_reset(h, nick)
                else:
                    self.back(g, h, 3)
                    return 0
            else:
                done += 1
                self._alch_tally(nick)
        for _ in range(20):
            self.log.check_stop()
            if getattr(self, "_bag_full", False):
                break
            plan = self._alch_plan(h, nick)
            if not plan:
                break
            if not self._alch_place(h, nick, plan):
                self._alch_clear(h, nick)
                break
            if not self._alch_verify_circles(h, nick, plan):
                self._alch_clear(h, nick)
                break
            if not self._alch_targets(h, nick):
                self._alch_clear(h, nick)
                break
            if not self._alch_prognosis(h, nick):
                self._alch_clear(h, nick)
                break
            if not self._alch_start(h, nick):
                if not getattr(self, "_alch_keep", False):
                    self._alch_clear(h, nick)             # the golden set (_alch_keep) is not removed: "Start" on the next visit
                break
            done += 1
            self._alch_tally(nick)
        self.back(g, h, 3)
        if done:
            self.log(T("l2m.skills.collector_l2m_alchemies", nick=nick, n=done))
        if getattr(self, "_alch_short", False) and not getattr(self, "_bag_full", False):
            self.alch_short_mark(nick)                       # nothing to gather - we do not enter until a new issue
        else:
            self._alch_short_clear(nick)
        return done
    def _alch_tally(self, nick):
        """Account summary for the report: stats["alch"][nick] = {"tries": N, "won": [what was won in each spin, or None]}."""
        won = (getattr(self, "_alch_won", {}) or {}).get(nick, [])
        slots = (getattr(self, "_alch_slots", {}) or {}).get(nick, [])
        d = self.stats.setdefault("alch", {}).setdefault(nick, {"tries": 0, "won": [], "slots": []})
        d["tries"] += 1
        d["won"].append(won[-1] if won else None)
        d.setdefault("slots", []).append(slots[-1] if slots else None)
    @staticmethod
    def alch_slot_from(rgb):
        """Alchemy result screen: the number (1-5) of the slot that came up (its diamond is outlined in light blue). rgb - the game window picture
                (H x W x 3). Five diamonds stand at a 0.16 width step, the middle (3rd) one - in the centre. None - the frame was not found."""
        import numpy as np
        a = np.asarray(rgb).astype(int)
        h, w = a.shape[:2]
        sub = a[int(h * 0.38):int(h * 0.66)]
        r, g, b = sub[..., 0], sub[..., 1], sub[..., 2]
        m = (r < 150) & (g > 190) & (b > 210) & (b - r > 80)
        if m.sum() < 80:
            return None
        cx = np.nonzero(m)[1].mean() / w
        slot = int(round((cx - 0.479) / 0.16)) + 3
        return slot if 1 <= slot <= 5 else None

    def _alch_slot(self, h):
        try:
            x, y, w, hh = self.rect(h)
            return self.alch_slot_from(self.ctx.grab().crop(int(x), int(y), int(w), int(hh)))
        except Exception as e:
            self.log(T("l2m.skills.collector_the_alchemy_result_slot", e=e), level="warn")
            return None

    RANK_EMOJI = {"blue": "🟦", "red": "🟥", "purple": "🟪", "green": "🟩", "white": "⬜"}

    @staticmethod
    def rank_by_color(rgb):
        """Grade by the colour of the item name letters on the alchemy result screen. Measured 07.12 over 44 frames (Tester):
                blue ~(42,118,172), green ~(45,149,92); yellow effect lines ~(233,212,81) - not a name.
                red ~(152,47,77) - one frame ("Ice Bite"). No violet/white in the sample - we do not guess (None)."""
        if not rgb:
            return None
        r, g, b = rgb[:3]
        if b >= 140 and b - r >= 90 and b - g >= 30:
            return "blue"
        if g >= 120 and g - r >= 70 and g - b >= 30:
            return "green"
        if r >= 120 and r - g >= 70 and r - b >= 40:
            return "red"                                  # 07.12: "Ice Bite" (03.12 08:08) ~(152,47,77)
        return None

    def _line_rgb(self, ws):
        """Average colour of the line's letters (pixels brighter than the background) over the last reading frame."""
        try:
            scr = getattr(self, "_last_grab", None)
            if scr is None or not ws:
                return None
            x0 = min(w["x"] for w in ws)
            y0 = min(w["y"] for w in ws)
            x1 = max(w["x"] + w["w"] for w in ws)
            y1 = max(w["y"] + w["h"] for w in ws)
            a = scr.crop(int(x0), int(y0), int(x1 - x0) + 1, int(y1 - y0) + 1)
            if a is None:
                return None
            px = np.asarray(a).reshape(-1, 3)
            px = px[px.max(1) > 110]
            return [int(v) for v in np.median(px, 0)] if len(px) >= 10 else None
        except Exception:
            return None

    def _alch_read_won(self, h, nick):
        """Result screen (before "Confirm"): what was won. We always save the frame (shots/alch_result_*) so that
                reading can be refined; if not read - we write "result not read", we do not guess. Result -> self._alch_won[nick]."""
        g = "l2m"
        won = None
        try:
            from . import guide
            from .itemcat import norm_name
            shot_p = None
            try:
                shot_p = self.log.shot(self.ctx.grab(), "alch_result")
            except Exception:
                pass
            seen = []                                                 # 07.12: what recognition saw - next to the frame
            skip = re.compile(r"результат|подтвердить|коснитесь|алхими|прогноз|слот|получен|ингредиент|предмет|отмена|"
                              r"сбросить|начать|шанс|^\d+$")
            found = []
            for att in range(7):
                # 05.12 [account]: "Confirm" is already there, but the won diamond still flashes and the name is not drawn -
                # we read up to 4 times with a pause until the name appears
                if att:
                    self.log.sleep(1.3)
                lines = self.words(g, h, region=(0.15, 0.12, 0.85, 0.80), fast=True)
                seen.append([[t, self._line_rgb(_ws)] for t, _ws in lines][:20])
                found = []
                after_head = False
                for t, _ws in lines:
                    t = re.sub(r"\s+", " ", (t or "").strip())
                    # 08.12 20:17: a server announcement over the name ("... is summoned in the location Giran.") was taken for
                    # the item. Notes and announcements are sentences with a full stop; the item is "• +7 Name •" (10 frames)
                    sentence = t.endswith(".")
                    head = "получен предм" in t.lower()               # "... process completed, item received" - the next line is the item
                    t = re.sub(r"^[^\w+]+|[^\w)]+$", "", t)           # "• +8 Lightning Leather Gloves •" - without dots at the edges
                    if head or len(t) < 4 or skip.search(t.lower()):
                        after_head = head
                        continue
                    if sentence or re.search(r"преследован|остановлен|смены|отмены цели|в локации", t.lower()):
                        continue                                      # 07.12 23:22: yellow note between the title and the item; keep waiting for the item
                    m = re.match(r"^\+(\d+)\s+(.+)$", t)
                    plus, name = (int(m.group(1)), m.group(2)) if m else (0, t)
                    gd = guide.lookup(name)
                    first = after_head and bool(re.search(r"[А-Яа-яЁёA-Za-z]{3}", name))   # a word, not "47,559"
                    after_head = False
                    if not (m or gd or first):
                        # without "+N", not from the reference and not right under the "item received" line - not an item.
                        # 07.12 [account]: "Magic technique manual (...)" - a book: no "+N", not in the reference, shown only in
                        # the first frame - it was dropped and the result came out "not read"
                        continue
                    rk = gd[1] if gd else None
                    if not rk:
                        try:
                            rk = self._itemcat().rank(norm_name(name))
                        except Exception:
                            rk = None
                    if not rk:
                        rk = self.rank_by_color(self._line_rgb(_ws))   # 07.12: the item is not in the references - grade by letter colour
                    found.append((plus, name.strip(), rk))
                if not found:
                    # 06.12 [account]: the blue name "+8 Avadon Boots" overlaid on the yellow effect line - ordinary OCR does not
                    # see it. We keep only blue pixels (yellow is dark in the blue channel) and read this mask
                    try:
                        from PIL import Image
                        x, y, w, hh = self.rect(h)
                        a = np.asarray(self.ctx.grab().crop(x, y, w, hh))
                        H, W = a.shape[:2]
                        band = a[int(H * 0.25):int(H * 0.36), int(W * 0.2):int(W * 0.8), :3].astype(np.int16)
                        mk = (band[..., 2] > 150) & (band[..., 2] - band[..., 0] > 70)
                        img = Image.fromarray(np.where(mk, 0, 255).astype(np.uint8)).convert("RGB")
                        img = img.resize((img.width * 2, img.height * 2))
                        for ln in (self.ctx.ocr.read(img) if self.ctx.ocr and self.ctx.ocr.available else []):
                            t = re.sub(r"\s+", " ", (ln.get("text") or "").strip())
                            t = re.sub(r"^[^\w+]+|[^\w)]+$", "", t)
                            m = re.match(r"^\+(\d+)\s+(.+)$", t)
                            if not m and re.fullmatch(r"[А-Яа-яЁё][А-Яа-яЁё ]{4,40}", t):
                                # 07.12 [account]: "Hermunkus Ring" - without "+N" and not from the reference; blue letters in the name
                                # strip are the won item
                                m = re.match(r"^()(.+)$", t)
                            if m and len(m.group(2)) >= 4 and (not m.group(1) or guide.lookup(m.group(2).strip())):
                                nm = m.group(2).strip()
                                gd = guide.lookup(nm)
                                rk = gd[1] if gd else None
                                if not rk:
                                    try:
                                        rk = self._itemcat().rank(norm_name(nm))
                                    except Exception:
                                        rk = None
                                found.append((int(m.group(1) or 0), nm, rk or "blue"))     # blue text = blue grade
                                break
                    except Exception as e_:
                        if isinstance(e_, Stopped):
                            raise

                if found:
                    break
            if not found:
                # 06.12 [account]: won "Crystal (bound)" - not equipment, without "+N" and not in the reference, so the line
                # was dropped ("not read"). The name is in the strip right under the title (above it there may be a yellow
                # line "Pursuit stopped..."): we take the first suitable line of the strip as the item name
                note = re.compile(r"преследован|остановлен|смены|отмены цели|коснитесь|результат|успешно|завершен|получен|в локации")
                for t, _ws in self.words(g, h, region=(0.2, 0.22, 0.8, 0.40), fast=True):
                    t = re.sub(r"\s+", " ", (t or "").strip())
                    sentence = t.endswith(".")                        # a note or a server announcement, not a name
                    t = re.sub(r"^[^\w+]+|[^\w)]+$", "", t)
                    if sentence or len(t) < 4 or skip.search(t.lower()) or note.search(t.lower()):
                        continue
                    found.append((0, t, None))
                    break
            if shot_p:
                try:
                    with open(os.path.splitext(shot_p)[0] + ".json", "w", encoding="utf-8") as f_:
                        json.dump({"nick": nick, "attempts": seen, "found": found}, f_, ensure_ascii=False)
                except Exception:
                    pass
            if found:
                won = ", ".join((f"{n} +{p}" if p else n) + self.RANK_EMOJI.get(r or "", "") for p, n, r in found[:3])
        except Exception as e:
            self.log(T("l2m.skills.collector_l2m_the_alchemy_result", nick=nick, e=e), level="warn")
        slot = self._alch_slot(h)
        self.log(T('l2m.skills.collector_l2m_alchemy_result_slot', nick=nick, v=won or T("l2m.skills.not_read"), v2=slot or '?'))
        self.__dict__.setdefault("_alch_won", {}).setdefault(nick, []).append(won)
        self.__dict__.setdefault("_alch_slots", {}).setdefault(nick, []).append(slot)
    def _alch_result(self, h, nick):
        """Alchemy result screen: we tap until "Confirm" appears, and press it. True - done."""
        g = "l2m"
        if True:
            # "Touch the screen…" -> tap -> grey "Confirm". 29.11 14:25: waited 3.5 min without a tap - the caption
            # was read "after the screen calmed", but the animation does not calm. Now: a quick read of the bottom of the screen
            # without waiting for calm every ~1.5 s and a tap on the caption's place (or under the circles), once per ~3 s
            t0, last_tap = time.time(), 0.0
            tap_pt = self._at(h, (960, 940))
            while time.time() - t0 < 240:
                self.log.check_stop()
                self.log.sleep(1.5)
                lines = self.words(g, h, region=(0.25, 0.75, 0.75, 1.0), fast=True)
                c = self.phrase(lines, ("подтвердить",), exact=True)
                if c:
                    self._alch_read_won(h, nick)
                    self.click(c[0][1], c[0][2], f"L2M {nick}: алхимия - «Подтвердить» (предмет получен)")
                    self.nap(1.0)
                    return True
                tap = self.phrase(lines, ("коснитесь экрана", "коснитесь"))
                if tap:
                    tap_pt = (tap[0][1], tap[0][2])
                if time.time() - last_tap > 3.0 and time.time() - t0 > 2.0:
                    self.ctx.inp.click(int(tap_pt[0]), int(tap_pt[1]), hover=True, after=0.1)
                    last_tap = time.time()
                    if int(time.time() - t0) % 15 < 2:
                        self.log(T("l2m.skills.collector_alchemy_tap_result"))
        return False
    def _alch_stuck(self, h):
        """Alchemy result screen: one grey "Confirm" at the bottom centre, without "Cancel"/price (your answer 29.11:
                the agent presses it itself - the item is already received, the button only closes the screen)."""
        g = "l2m"
        lines = self.words(g, h, fast=True)
        t = self.full_text(lines)
        if "результаты алхимии" in t or "коснитесь экрана, чтобы увидеть" in t:
            # 29.11 14:29: the run was stopped on the result animation - we bring it to "Confirm" and keep working
            self.log(T("l2m.skills.collector_l2m_the_window_is"))
            return self._alch_result(h, getattr(self, "_nick", ""))
        if re.search(r"отмена|цена|купить|в наличии", t):
            return False
        x, y, w, hh = self.rect(h)
        c = [q for q in self.phrase(lines, ("подтвердить",), exact=True)
             if abs(q[1] - (x + w / 2)) < w * 0.12 and q[2] > y + hh * 0.85]
        if not c:
            return False
        self.click(c[0][1], c[0][2], "L2M: алхимия - «Подтвердить» (окно осталось на результате)")
        self.nap(1.5)
        return True
    def _alch_leftover(self, h, nick):
        """None - circles empty (an ordinary visit). Otherwise the forecast is already set ("Repeat forecast" at the bottom):
                'start' - golden glow AND in the top (3rd) circle one of the targets; 'prog' - everything else."""
        g = "l2m"
        if not self.phrase(self.words(g, h, region=(0.0, 0.85, 0.6, 1.0)), ("повторить прогноз",)):
            return None
        gf = self._alch_gold(h)
        name, hit = "", None
        if gf >= 0.2:
            # 05.12: under load the tooltip click did not work, the name was not read -> "not on target" -> reset of the SUCCESSFUL
            # set (only "Start" remained in the circles). We read up to 3 times; not read at all - we do NOT touch the set
            for att in range(3):
                self.click(*self._at(h, ALCH["top"]), "алхимия: смотрю, что выпало в 3-м круге")   # only the tooltip
                self.log.sleep(0.25 + 0.4 * att)
                name = self.full_text(self.words(g, h, region=(0.30, 0.05, 0.70, 0.45), fast=True)).lower()
                self.click(*self._at(h, ALCH["tap"]), "алхимия: убираю подсказку")
                self.log.sleep(0.5)
                hit = next((n for _, n in ALCH_TARGETS if n in name or " ".join(n.split()[:3]) in name), None)
                if hit or len(re.sub(r"[^а-яa-z]", "", name)) >= 6:
                    break
        if hit:
            self.log(T("l2m.skills.collector_l2m_alchemy_the_previous", nick=nick, hit=hit, gf=gf))
            return "start"
        if gf >= 0.2 and len(re.sub(r"[^а-яa-z]", "", name)) < 6:
            self.log(T("l2m.skills.collector_l2m_alchemy_a_golden", nick=nick, gf=gf, v=name[:40]), level="warn")
            return "unknown"
        self.log(T("l2m.skills.collector_l2m_alchemy_the_previous", nick=nick, gf=gf, hit=name[:40]))
        return "prog"
    def _alch_cell_name(self, h, cx, cy):
        """A single click on a cell - only a tooltip with the name (your answer 29.11). We take ONE name line
                closest to the tooltip place: starts with "+N " or a letter, without brackets and "receives" (chat messages
                covered the tooltip: "garbled text +1 Cerberus belt", 29.11). The tooltip did not change
                after the click - we reread. Not read cleanly - "" (we do not use the cell)."""
        x, y, w, hh = self.rect(h)
        self.click(cx, cy, "алхимия: смотрю название предмета")          # safe - without a question
        # frames 29.11 12:39: the tooltip is a dark plate ABOVE the cell (sometimes 2 lines) and fades in under a
        # second; in the cell itself "Add" appears - it is not a name
        exp_y = cy - hh * 0.085
        bad = re.compile(r"получа|[<>\[\]]|сервер|добав|повторите|этаж|зона")
        name = ""
        for att in range(3):
            self.log.sleep(0.25)
            top = (cy - y - hh * 0.17) / hh            # a 2-line tooltip is higher than the ordinary one
            lines = self.words("l2m", h, region=(0.72, max(0.0, top), 1.0, min(1.0, top + 0.13)), fast=True)
            rows, wsd = [], {}
            for t, ws in lines:
                t = t.strip()
                if not ws or bad.search(t.lower()) or len(t) < 2:
                    continue
                rows.append((sum(q["y"] + q["h"] / 2 for q in ws) / len(ws), t))
                wsd[t] = ws
            rows.sort()
            anchors = [(abs(ry - exp_y), i) for i, (ry, t) in enumerate(rows)
                       if self.TIP_OK.match(t) and len(t) >= 6]
            if not anchors:
                name = ""
                continue
            # 29.11 12:55: "+4 … gloves" / "of justice (bound)" - lines of one tooltip are glued together,
            # otherwise the enchant was lost and +4 went as "unenchanted"
            i0 = i1 = min(anchors)[1]
            # 29.11 13:4x: chat ("garbled text") and the "All" tab stuck to the name - we glue only
            # lines of THE SAME colour as the main one
            fr_ = getattr(self, "_last_grab", None)
            rk0 = self._tip_rank(h, [wsd[rows[i0][1]]], fr_)
            same = lambda i: self._tip_rank(h, [wsd[rows[i][1]]], fr_) == rk0
            gap = hh * 0.05                           # 29.11 13:13: lines "+6 two-handed sword" / "of the guardian
                                                      # (bound)" were ~37 px apart - the old threshold 38 broke them
            while i0 > 0 and rows[i0][0] - rows[i0 - 1][0] < gap and same(i0 - 1):
                i0 -= 1
            while i1 + 1 < len(rows) and rows[i1 + 1][0] - rows[i1][0] < gap and same(i1 + 1):
                i1 += 1
            name = " ".join(t for _, t in rows[i0:i1 + 1])
            m_ = re.search(r"\+\d+\s+[а-яё]", name)
            if m_ and m_.start() > 0:
                name = name[m_.start():]                    # we cut off garbage before "+N name"
            self._last_rank = self._tip_rank(h, [ws for t, ws in lines if t.strip() in
                                                 {tt for _, tt in rows[i0:i1 + 1]}], fr_)
            if name and name != getattr(self, "_last_tip", None):
                break
        self._last_tip = name
        return name
    def _tip_rank(self, h, wss, frame=None):
        """Item rank by name letter colour: blue/red/purple/green/grey (frames 29.11: blue ~(55,92,122),
                hue ~205°; "Sprout of Growth (Event)" - white -> grey). Not measured - None."""
        import colorsys
        try:
            x, y, w, hh = self.rect(h)
            # 30.11: we take the colour from THE SAME frame OCR read: the tooltip fades in <1 s, on a fresh frame under the letters
            # lay red trousers +5 - "Symbol of Fatality" (blue) was read as red and discarded
            src = frame if frame is not None else self.ctx.grab()
            a = np.asarray(src.crop(x, y, w, hh)).astype(np.int16)
        except Exception:
            return None
        if a.ndim != 3:
            return None
        H, W = a.shape[:2]
        sx, sy = W / max(1, w), H / max(1, hh)
        px = []
        for ws in wss:
            for q in ws:
                x0, y0 = int((q["x"] - x) * sx), int((q["y"] - y) * sy)
                c = a[max(0, y0):max(0, y0) + int(q["h"] * sy) + 1, max(0, x0):max(0, x0) + int(q["w"] * sx) + 1]
                if c.size:
                    px.append(c.reshape(-1, 3))
        if not px:
            return None
        p = np.concatenate(px)
        mx, mn = p.max(1), p.min(1)
        bright = p[mx > 110]
        if len(bright) < 5:
            return None
        col = p[(mx > 110) & (mx - mn > 45)]
        if len(col) < max(5, len(bright) * 0.25):
            return "grey"                                     # white/grey letters
        r, g, b = (col.mean(0) / 255).tolist()
        hue = colorsys.rgb_to_hsv(r, g, b)[0] * 360
        if 175 <= hue < 250:
            return "blue"
        if 250 <= hue < 330:
            return "purple"
        if 80 <= hue < 175:
            return "green"
        if hue >= 330 or hue < 25:
            return "red"
        return "other"
    def _itemcat(self):
        if getattr(self, "_cat", None) is None:
            from .itemcat import ItemCatalog, norm_name
            self._cat = ItemCatalog(os.path.dirname(self.mem_path), "l2m")
        return self._cat
    @staticmethod
    def _alch_cat(low):
        """Item kind: 'j' jewellery/symbol, 'w' weapon, 'a' armour, 'n' not an item. The reference outranks regexes."""
        from . import guide
        g = guide.lookup(low)
        if g:
            return "j" if g[0] in ("j", "s") else g[0]
        if NOT_GEAR_RX.search(low):
            return "n"
        if JEWEL_RX.search(low):
            return "j"
        if WEAPON_RX.search(low):
            return "w"
        return "a"
    @staticmethod
    def _alch_sub_rank(base, plus):
        """Replacing jewellery +1 in circles 1-2: 0 - +6 Cronvist boots/Hermunkus cloak, 1 - armour +5, 2 - weapon +7.
                Symbol/jewellery +1 is 'j', not a replacement. Otherwise None."""
        low = base.lower()
        if plus == 6 and any(low.startswith(x) for x in ALCH_PLUS6_AS_JEWEL):
            return 0
        c = L2MMixin._alch_cat(low)
        if plus == 5 and c == "a":
            return 1
        if plus == 7 and c == "w":
            return 2
        return None
    def _alch_kind(self, name, jewel, gear, plus=0):
        """Where the item goes (your rules 01.12; only the blue rank - it is checked above):
                circles 1-2: 'j' - jewellery/symbol +1; 'a' - armour +5 / weapon +7 / Cronvist boots and Hermunkus cloak +6;
                circles 3-5: 'g' - armour/weapon/book +0; 'f' - reserve: jewellery +0, if 'g' is not enough;
                None - everything else (jewellery and items +2..+4 in 3-5 - NEVER; +5 and above not by the rule; scrolls, materials)."""
        m = re.match(r"^\+(\d+)\s", name)
        np_ = max(int(m.group(1)) if m else 0, plus or 0)
        low = name.lower()
        low = re.sub(r"^\+\d+\s+", "", low)
        if self._alch_sub_rank(low, np_) is not None:
            return "a"
        c = self._alch_cat(low)
        if c == "n" or np_ >= 5:
            return None
        if c == "j":
            if np_ == 1:
                return "j" if len(jewel) < 2 else None
            return "f" if np_ == 0 else None
        if np_ == 0:
            return "g" if len(gear) < 3 else None
        return None
    @staticmethod
    def bag_grid(scr):
        """Bag cell grid PER FRAME (1920x1080): ((4 columns), (6 rows)) in the same coordinates as ALCH["cols"/"rows"],
                or None. Cells are grey tiles on an almost black background, with dark gaps ~10 px between them. Needed so as not to depend on
                hard-coded numbers (29.11: a row step of 106 instead of 110 cost several broken cycles)."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        g = a.astype(np.float32).mean(2)

        def runs(mask):
            out, st = [], None
            for i, v in enumerate(mask):
                if v and st is None:
                    st = i
                if not v and st is not None:
                    out.append((st, i - 1))
                    st = None
            if st is not None:
                out.append((st, len(mask) - 1))
            return out

        def mids(rs, lo, hi):          # tiles = intervals between the gaps, ~100 px
            pr = [(rs[i][1] + 1, rs[i + 1][0] - 1) for i in range(len(rs) - 1)]
            return [(a_ + b_) / 2.0 for a_, b_ in pr if 85 <= b_ - a_ + 1 <= 115 and lo <= (a_ + b_) / 2 <= hi]
        x0, x1 = int(1425 * k), int(1500 * k)
        rs = runs((g[int(200 * k):int(930 * k), x0:x1] <= 22).mean(1) > 0.9)
        rows = [(m + 200 * k) / k for m in mids(rs, 0, 1e9)]
        if len(rows) != 6:
            return None
        y0, y1 = int((rows[0] - 40) * k), int((rows[0] + 40) * k)
        cr = runs((g[y0:y1, int(1380 * k):int(1920 * k)] <= 22).mean(0) > 0.9)
        cols = [(m + 1380 * k) / k for m in mids(cr, 0, 1e9)]
        if len(cols) != 4:
            return None
        return tuple(int(round(c + 5)) for c in cols), tuple(int(round(r + 6)) for r in rows)
    @staticmethod
    def _cell_color(scr, cx, cy, hf=38):
        """Share of coloured (saturated) pixels of the cell icon (centre in 1920x1080 scale): material stacks are grey - ~0,
                items (even silver rings) - 0.06 and more. None - the frame is small."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        c = a[int((cy - hf) * k):int((cy + hf) * k), int((cx - hf) * k):int((cx + hf) * k)].astype(np.float32)
        if c.size == 0:
            return None
        mx, mn = c.max(2), c.min(2)
        sat = np.where(mx > 40, (mx - mn) / np.maximum(mx, 1), 0)
        return float((sat > 0.25).mean())
    @staticmethod
    def _cell_count_white(scr, cx, cy):
        """Share of white pixels in the cell corner where a material stack has its number (centre in 1920x1080 scale)."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        c = a[int((cy + 22) * k):int((cy + 48) * k), int((cx + 10) * k):int((cx + 50) * k)].astype(np.int16)
        if c.size == 0:
            return None
        return float((c.min(2) > 190).mean())
    @staticmethod
    def _mark_frac(scr, cx, cy):
        """Share of orange-gold pixels of the "+N" mark in the cell's bottom right corner (centre cx,cy in 1920x1080 scale).
                Checked 29.11 on a full-size bag screenshot: with a mark 0.09-0.15, without a mark (books, gloves,
                materials) 0.0. OCR reads digits unstably (the "Add" frame on top) - colour is more reliable."""
        a = np.asarray(scr)
        if a.ndim != 3:
            return None
        H, W = a.shape[:2]
        if W < 1500:                                   # small frame (film) - the mark blends in, we do not judge
            return None
        k = W / 1920.0
        x0, x1 = int((cx + 15) * k), int((cx + 48) * k)
        y0, y1 = int((cy + 22) * k), int((cy + 48) * k)
        c = a[max(0, y0):y1, max(0, x0):x1].astype(np.int16)
        if c.size == 0:
            return None
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        return float(((R > 200) & (G > 150) & (G < 235) & (B < 170) & (R - B > 70)).mean())
    @staticmethod
    def _mark_in_circle(scr, cx, cy):
        """"+N" mark at an alchemy circle (full-size screenshot 29.11: bottom right of the icon, +8..+34 / +5..+30 px)."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        c = a[int((cy + 5) * k):int((cy + 30) * k), int((cx + 8) * k):int((cx + 34) * k)].astype(np.int16)
        if c.size == 0:
            return None
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        return float(((R > 200) & (G > 150) & (G < 235) & (B < 170) & (R - B > 70)).mean())
    def _alch_verify_circles(self, h, nick, plan):
        """The LAST BARRIER before the forecast and "Start" (the items will vanish): in circles 1-2 there must be an enchant mark
                (+1), in 3-5 - as planned (unenchanted - no mark). Mismatch - False, the caller clears everything.
                29.11 14:25: alchemy went with +1 0 0 0 0 - now impossible."""
        if getattr(self, "_cell_mark_off", False):
            return True
        x, y, w, hh = self.rect(h)
        scr = self.ctx.grab().crop(x, y, w, hh)
        for i, (cx, cy) in enumerate(ALCH["circles"][:len(plan)]):
            mf = self._mark_in_circle(scr, cx, cy)
            if mf is None:
                return True                                    # frame is small (tests/film) - we do not judge
            want = i < 2 or bool(getattr(self, "_alch_want_plus", {}).get(i))
            has = mf >= 0.04
            if has != want:
                self.log(T('l2m.skills.collector_l2m_alchemy_circle_has', nick=nick, v=i + 1, v2=T("common.present") if has else T("common.no"), v3=T("l2m.skills.should_be") if want else T("l2m.skills.should_absent")), level="warn")
                return False
        return True
    def _cell_plus_ex(self, h, cx, cy, snap=None):
        """Cell enchant: 0 - no mark; N - read; -1 - there is a mark but the digit is not readable (we do not take it)."""
        mf = None
        try:
            if getattr(self, "_cell_mark_off", False):      # tests on frames where the marks do not match the mock
                raise RuntimeError
            x, y, w, hh = self.rect(h)
            # snap - the bag frame before tooltips: the name plate covers the marks of neighbouring cells (29.11 17:39: a "+7" sword
            # was read as +0 while a tooltip hung - only the last barrier at the circle caught it)
            scr = snap if snap is not None else self.ctx.grab().crop(x, y, w, hh)
            mf = self._mark_frac(scr, (cx - x) * 1920.0 / w, (cy - y) * 1080.0 / hh)
        except Exception:
            mf = None
        if mf is not None and mf < 0.04:
            return 0
        mk = None
        if mf is not None:
            from .itemcat import MarkDigits
            if getattr(self, "_marks", None) is None:
                self._marks = MarkDigits(os.path.dirname(self.mem_path))
            mk = self._marks.mask(scr, (cx - x) * 1920.0 / w, (cy - y) * 1080.0 / hh)
            d = self._marks.read(mk)
            if d is not None:
                return d                                      # by the reference: more reliable than OCR (29.11 OCR did not see "+1")
        for sc in (4, 3, 5):
            pv = self._cell_plus(h, cx, cy, scale=sc)
            if pv:
                if mk is not None:
                    try:
                        self._marks.learn(pv, mk)             # OCR read confidently - we remember the digit reference
                    except Exception:
                        pass
                return pv
        return -1 if mf is not None else 0
    def _cell_plus(self, h, cx, cy, scale=4):
        """Enchant in the bottom right corner of a bag cell, at a large scale: 0 - no "+N"."""
        x, y, w, hh = self.rect(h)
        r = ((cx - x - w * 0.005) / w, (cy - y + hh * 0.005) / hh, (cx - x + w * 0.03) / w, (cy - y + hh * 0.045) / hh)
        try:
            lines = self.words("l2m", h, region=r, scale=scale, fast=True)   # the bag is motionless - no waiting for calm
        except Exception:
            return 0
        for t, _ in lines:
            m = re.search(r"\+\s?(\d{1,2})", t)
            if m:
                return int(m.group(1))
        return 0
    def _cell_locked(self, scr, pt):
        """A locked item (red background, "E" and a lock - 29.11): never touched. Red - along the cell EDGE
                (a dark item icon in the centre); on 29.11 frames locked ones have 0.3-0.64, others 0-0.1."""
        a = np.asarray(scr)
        H, W = a.shape[:2]
        cx, cy = int(pt[0] * W / 1920), int(pt[1] * H / 1080)
        r = int(46 * W / 1920)
        c = a[max(0, cy - r):cy + r, max(0, cx - r):cx + r].astype(np.int16)
        if c.shape[0] < 2 * r or c.shape[1] < 2 * r:
            return False
        m = np.ones(c.shape[:2], bool)
        k = int(r * 0.55)
        m[r - k:r + k, r - k:r + k] = False
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        return float((((R - G) > 25) & ((R - B) > 15) & (R > 60))[m].mean()) > 0.2
    def _alch_plan(self, h, nick):
        """2 jewellery "+1" into circles 1-2; into 3-5 - only items/books +0 (reserve - jewellery +0)
                (smaller enchant first; not jewellery, not locked). First - the icon reference (no clicks);
                unfamiliar ones - by a single click (tooltip), in random order and with pauses; enchanted +2..+4 are clicked only if
                there are not enough without them. None - not enough items."""
        import random
        from .itemcat import ItemCatalog, norm_name
        g = "l2m"
        x, y, w, hh = self.rect(h)
        scr = self.ctx.grab().crop(x, y, w, hh)
        # 29.11: small "+4"/"+6" under the cells were lost at ordinary scale - we read the bag larger
        lines = self.words(g, h, region=(0.73, 0.2, 1.0, 0.85), scale=OCR_SCALE[g] + 1)
        cat = self._itemcat()
        jewel, gear, spare = [], [], []                      # spare: (plus, cx, cy, name)
        alt = []                                             # +6 Cronvist boots / Hermunkus cloak - replacement for jewellery +1
        jcount = lambda: min(2, len(jewel) + len(alt))
        unknown, unknown_hi, unknown_six = [], [], []
        H, W = (np.asarray(scr).shape[:2] if scr is not None else (hh, w))
        half = 40 * W / 1920

        meta = {}                                            # (cx, cy) -> cell number, enchant, name without "+N"

        def put(cx, cy, name, plus, src, idx):
            # 29.11 13:35: the reference's "+1 turquoise ring" went into the 2nd circle, while the cell held a ring WITHOUT
            # enchant - the icon is the same for +0 and +1. We take the enchant only from the cell ITSELF: a large read of the corner,
            # the bag caption; "+N" from the tooltip - only if the tooltip is from this cell (src="tip")
            base = re.sub(r"^\+\d+\s+", "", name)
            m = re.match(r"^\+(\d+)\s", name)
            pv = self._cell_plus_ex(h, cx, cy, snap=scr)
            if pv < 0 and src == "tip" and m:
                pv = int(m.group(1))                              # the digit was not recognised by the reference - we take it from the cell's tooltip
            if pv < 0:
                self.log(T("l2m.skills.collector_l2m_has_an_enchant", nick=nick, name=name))   # lesson-ok: the enchant level decides the item's fate - the number is mandatory
                return
            p = pv
            special = self._alch_sub_rank(base, p) is not None
            if p >= 5 and not special:                       # 29.11 15:30: "+8 Avadon gloves" almost went into a circle - from the cell
                return                                       # we read the enchant, and +5 and above we NEVER take (except +6 jewellery replacements)
            if any(base.startswith(re.sub(r"^\+\d+\s+", "", t[1])) or re.sub(r"^\+\d+\s+", "", t[1]) in base
                   for t in ALCH_TARGETS):
                self.log(T("l2m.skills.collector_l2m_is_a_forecast", nick=nick, base=base))
                return
            from . import guide
            gd = guide.lookup(base)
            if gd and gd[1] and gd[1] != "blue":              # official reference: not blue - we never take
                self.log(T("l2m.skills.collector_l2m_is_rank_by", nick=nick, base=base, v=gd[1]))
                return
            k = self._alch_kind(base, jewel, gear, p)
            disp = f"+{p} {base}" if p else base
            meta[(cx, cy)] = {"idx": idx, "plus": p, "base": base, "special": k == "a"}
            if k == "a":
                alt.append((cx, cy, disp))
                alt.sort(key=lambda a_: self._alch_sub_rank(re.sub(r"^\+\d+\s+", "", a_[2]), meta[(a_[0], a_[1])]["plus"]))
            elif k == "j":
                jewel.append((cx, cy, disp))
            elif k == "g":
                gear.append((cx, cy, disp))
            elif k == "f":
                # reserve order: jewellery/belt +0 (0.5) before items +1..+4
                spare.append((0.5 if p == 0 else p, cx, cy, disp))

        gcols, grows = ALCH["cols"], ALCH["rows"]
        try:                                                 # the grid - per frame; hard-coded numbers are only a reserve
            bg = None if getattr(self, "_cell_mark_off", False) else self.bag_grid(scr)
            if bg and (max(abs(a_ - b_) for a_, b_ in zip(bg[0], gcols)) > 12
                       or max(abs(a_ - b_) for a_, b_ in zip(bg[1], grows)) > 12):
                self.log(T("l2m.skills.collector_l2m_the_bag_grid", nick=nick, bg=bg), level="warn")
                gcols, grows = bg
        except Exception:
            pass
        cells = [(rx, ry) for ry in grows for rx in gcols]
        trace = []                                           # per-cell breakdown - for the log on a shortage
        for idx, (rx, ry) in enumerate(cells):
                cx, cy = self._at(h, (rx, ry))
                if scr is not None and (self._slot_empty(scr, w, hh, (rx, ry)) or self._cell_locked(scr, (rx, ry))):
                    trace.append(f"{idx}:пусто/замок")
                    continue
                # caption at the bottom of the cell: "+N" - enchant, a digit without "+" - a material stack
                lab = [q["t"] for _, ws in lines for q in ws
                       if abs(q["x"] + q["w"] / 2 - cx) < w * 0.03 and 0 < q["y"] - cy < hh * 0.065]
                plus = next((int(m.group(1)) for t in lab for m in [re.match(r"^\+(\d+)$", t)] if m), 0)
                stack = any(re.search(r"\d", t) and not t.lstrip().startswith("+") for t in lab)
                if not stack and scr is not None and not getattr(self, "_cell_mark_off", False):
                    # materials - a black-and-white icon without an enchant mark: we recognise by colour too, not only by caption (OCR loses the caption)
                    # grey items (gloves, greaves) are colourless like materials - we tell them apart by WHITE quantity digits
                    # in the cell corner: stacks 0.15+, items 0 (checked on 4 frames; 29.11 17:18 gloves = "stack")
                    mf0 = self._mark_frac(scr, rx, ry)
                    wf0 = self._cell_count_white(scr, rx, ry)
                    stack = wf0 is not None and wf0 >= 0.05 and (mf0 is None or mf0 < 0.04)
                if stack:
                    # 29.11 15:59: "+7" was read as "(7)" (without "+") and taken for a material stack - the bag walk
                    # broke off at the 4th cell. A stack has no (orange) enchant mark - with a mark it is an item
                    # and second: materials are grey (b/w), their coloured pixels ~0; an item (even a silver ring) has >0.05
                    try:
                        mfr = None if getattr(self, "_cell_mark_off", False) else self._mark_frac(scr, rx, ry)
                        cf = None if getattr(self, "_cell_mark_off", False) else self._cell_color(scr, rx, ry)
                    except Exception:
                        mfr, cf = None, None
                    if (mfr is not None and mfr >= 0.04) or (cf is not None and cf >= 0.03):
                        stack = False
                if stack:
                    trace.append(f"{idx}:СТОПКА{lab} - стоп")
                    break                                    # your rule 29.11: usable (coloured) ones - only at the TOP
                                                             # of the bag, up to the first material stack; further on b/w
                if plus >= 5 and plus not in (5, 6, 7):
                    trace.append(f"{idx}:+{plus}")
                    continue                                 # +5 and above (+8 - never) we do not touch; +6 - a possible jewellery replacement
                icon_pt = (rx * W / 1920, ry * H / 1080)
                area = ItemCatalog.area(scr, *icon_pt, half) if scr is not None else None
                name = cat.match(area)
                rk = cat.rank(name) if name else None
                trace.append(f"{idx}:{name or '?'}/{rk or '?'}/+{plus}")
                if name and rk:
                    if rk in self.RANK_OK:
                        put(cx, cy, name, plus, "cat", idx)
                else:
                    if plus not in (5, 7):                   # +5/+7 - only candidates to replace jewellery (unknown_six)
                        (unknown if plus < 2 else unknown_hi).append((cx, cy, icon_pt, plus, idx))
                    if plus in (5, 6, 7):
                        unknown_six.append((cx, cy, icon_pt, plus, idx))   # a possible replacement for jewellery +1

        def look(cells, spare_ok):
            random.shuffle(cells)                            # not in a row - like a human
            for cx, cy, icon_pt, plus, idx in cells:
                self.log.check_stop()
                if jcount() >= 2 and len(gear) + (len(spare) if spare_ok else 0) >= 3:
                    return
                self.log.sleep(random.uniform(0.6, 1.6))
                self._last_rank = None
                name = self._alch_cell_name(h, cx, cy)
                self._alch_tip_shown = True
                if not name:
                    continue
                rk = getattr(self, "_last_rank", None)
                # 30.11: a rank error is expensive (a red item in alchemy). We check the tooltip rank against the reference:
                # a mismatch - we do not use it and do not write it to the reference until you sort it out
                known = cat.rank(norm_name(name))
                if known and rk and known != rk:
                    self.log(T("l2m.skills.collector_l2m_the_tooltip_gives", nick=nick, name=name, rk=rk, known=known), level="warn")
                    continue
                if scr is not None:                          # into the reference - WITHOUT "+N" (the icon does not depend on the enchant)
                    cat.add(ItemCatalog.icon(scr, *icon_pt, half), re.sub(r"^\+\d+\s+", "", name), rk)
                if rk not in self.RANK_OK:
                    self.log(T("l2m.skills.collector_l2m_is_rank_only", nick=nick, name=name, v=rk or '?'))
                    continue
                put(cx, cy, name, plus, "tip", idx)

        if jcount() < 2 or len(gear) < 3:
            look(unknown, False)                         # first we look for a full 3 without enchant
        if jcount() < 2 and unknown_six:
            look(unknown_six, False)                     # no jewellery +1 - we look among +6 Cronvist boots / Hermunkus cloak
        spare.sort(key=lambda s_: s_[0])
        fill = gear[:3] + [(cx, cy, n) for _, cx, cy, n in spare][:3 - len(gear[:3])]
        ok = jcount() >= 2 and len(fill) >= 3
        chosen = ((jewel + alt)[:2] + fill[:3]) if ok else None
        self._alch_dump(scr, trace, chosen, jewel + alt, gear, spare)
        try:                                                 # storekeeper: how many materials are left in this window
            if getattr(self, "crew", None):
                self.crew.store.note(nick, len(jewel) + len(alt), len(gear), len(spare), ok)
        except Exception:
            pass
        if ok:
            if len(gear) < 3:
                self.log(T("l2m.skills.fill_with_jewelry", nick=nick, gear=len(gear), names=', '.join((n for (_, _, n) in fill[len(gear):]))))
            self._alch_cells, self._alch_meta = cells, meta
            return chosen
        self.log(T("l2m.skills.bag_trace", trace='; '.join(trace)))
        self.log(T("l2m.skills.collector_l2m_not_enough_items", nick=nick, v=len(jewel), v2=len(fill)))
        self._alch_short = True
        return None
    def _alch_dump(self, scr, trace, chosen, jewel, gear, spare):
        """Black box: EVERY bag analysis - a full frame + a decision table (shots/alch_plan_HHMMSS.png/.json).
                Any failure is investigated from them without guessing; kept for 7 days, like the other shots."""
        try:
            import json
            from PIL import Image
            d = os.path.join(os.path.dirname(self.mem_path), "shots")
            os.makedirs(d, exist_ok=True)
            stem = os.path.join(d, time.strftime("alch_plan_%H%M%S"))
            Image.fromarray(np.clip(np.asarray(scr), 0, 255).astype(np.uint8)).save(stem + ".png")
            with open(stem + ".json", "w", encoding="utf-8") as f:
                json.dump({"cells": trace, "jewel": [j[2] for j in jewel], "gear": [g_[2] for g_ in gear],
                           "spare": [sp[3] for sp in spare], "plan": [c[2] for c in chosen] if chosen else None},
                          f, ensure_ascii=False, indent=1)
        except Exception:
            pass
    def _alch_place(self, h, nick, plan):
        """Double click - into the next circle. Every name is a question until learned (the items will vanish).
                The bag does NOT shift (frame 29.11 13:54: a placed item stays in place with an orange tick).
                Before each click we check the enchant in the cell: circles 1-2 only +1, otherwise we stop and clear everything."""
        self._alch_placed = 0
        cells = getattr(self, "_alch_cells", None)
        meta = getattr(self, "_alch_meta", {}) or {}
        items = [(cx, cy, name, meta.get((cx, cy))) for cx, cy, name in plan]
        self._alch_want_plus = {i: bool(mt and mt.get("plus")) for i, (_, _, _, mt) in enumerate(items)}
        # 29.11 16:02: the tooltip of the last clicked cell (a plate above it) covered the enchant marks of the neighbouring row -
        # "+1" was read as "+0", circle 1 refused. We remove the tooltip with the same safe click as in _alch_leftover
        if getattr(self, "_alch_tip_shown", False):
            self.click(*self._at(h, ALCH["tap"]), "алхимия: убираю подсказку")
            self.log.sleep(0.5)
            self._alch_tip_shown = False
        for i, (cx, cy, name, mt) in enumerate(items):
            self.log.check_stop()
            if cells and mt:
                cx, cy = self._at(h, cells[mt["idx"]])
                need = mt["plus"] if (i >= 2 or mt.get("special")) else 1     # circles 1-2: +1 (or +6 for replacement boots/cloak)
                pv = self._cell_plus_ex(h, cx, cy)
                if pv < 0 or pv != need:
                    self.log.sleep(0.5)                       # the cursor/frame could have covered the mark - we read once more
                    pv = self._cell_plus_ex(h, cx, cy)
                if pv != need:
                    self.log(T("l2m.skills.collector_l2m_alchemy_the_cell", nick=nick, v=i + 1, pv=pv, need=need, name=name), level="warn")
                    return False
            short = re.sub(r"[^\w+ ]", "", name)[:40]
            if not self.dclick(cx, cy, f"L2M {nick}: алхимия, круг {i + 1} - «{name}»", "l2m", h, "алхимия",
                               f"ингредиент {short}", "paid"):
                self.log(T("l2m.skills.collector_l2m_not_placing_into", nick=nick, name=name))
                try:
                    if self._itemcat().forget((mt or {}).get("base") or name):
                        self.log(T("l2m.skills.collector_item_reference_removed_will", name=name))
                except Exception:
                    pass
                return False
            self._alch_placed = i + 1
            self.log.sleep(0.6)
        return True
    def _alch_reset(self, h, nick):
        """Reset the set in the circles (the circle with an arrow at the bottom left). Did not help - we clear by double click on the circles."""
        g = "l2m"
        self._alch_close_dialogs(h)
        self.click(*self._at(h, ALCH["reset"]), f"L2M {nick}: алхимия - сброс старого набора", g, h, "алхимия",
                   "сброс набора", "nav")
        self.log.sleep(1.2)
        # the "Reset ingredient cells?" window (frame 29.11 22:00): buttons "Cancel" / orange "Reset" at the bottom of the window;
        # the title also contains "Reset" - we take only the lower part (buttons ~65% of the height)
        lines = self.words(g, h, region=(0.30, 0.58, 0.75, 0.74))
        if self.phrase(lines, ("отмена",), exact=True):
            c = self.phrase(lines, ("сбросить",), exact=True)
            bx, by = (c[0][1], c[0][2]) if c else self._at(h, ALCH["reset_ok"])
            self.click(bx, by, f"L2M {nick}: алхимия - «Сбросить» (окно подтверждения)", g, h, "алхимия",
                       "сбросить ячейки", "nav")
            self.log.sleep(1.5)
        if self.phrase(self.words(g, h, region=(0.0, 0.85, 0.6, 1.0)), ("повторить прогноз",)):
            self.log(T("l2m.skills.collector_l2m_after_the_reset", nick=nick), level="warn")
            self._alch_placed = 5
            self._alch_clear(h, nick)
    def _alch_clear(self, h, nick):
        """Return what was placed from the circles to the bag: DOUBLE click on the item in a circle (you saw on 29.11 - a single one
                does not remove it). Only the circles where the agent put something during this visit."""
        self._alch_close_dialogs(h)                     # 29.11: clicks on the circles went into the open forecast window
        n = getattr(self, "_alch_placed", 5)
        for cx, cy in ALCH["circles"][:n][::-1]:
            ax, ay = self._at(h, (cx, cy))
            self.log(T("l2m.skills.collector_alchemy_removing_an_item"))
            self.ctx.inp.dclick(int(ax), int(ay))
            self.log.sleep(0.8)
        self._alch_placed = 0
    def _alch_close_dialogs(self, h):
        """Close the target-search and forecast windows (cross/"Cancel") before touching the circles or leaving."""
        g = "l2m"
        for _ in range(3):
            lines = self.words(g, h)
            t = self.full_text(lines)
            if "поиск сотворяемых" in t:
                cc = self.phrase(lines, CANCEL, exact=True)
                if cc:
                    self.click(cc[0][1], cc[0][2], "алхимия: закрываю поиск цели («Отмена»)")
                else:
                    self.esc()
            elif "настройки условий завершения" in t or "автоматический прогноз сотворения" in t:
                self.click(*self._at(h, ALCH["dlg_close"]), "алхимия: закрываю окно прогноза (крестик)")
            else:
                return
            self.log.sleep(1.0)
    def _alch_targets(self, h, nick):
        """Forecast targets - anew each time (the game resets them). 29.11 14:13: it took ~16 s per target - sped up:
                the "Click here…" places and the search fields are remembered from the first target, we read only the left half of the window
                (the list), pauses are shorter (there is no lag in this window)."""
        g = "l2m"
        x, y, w, hh = self.rect(h)
        c = self.phrase(self.words(g, h, region=(0.0, 0.85, 0.5, 1.0)), ("автоматический прогноз", "автоматический"))
        if not c or not self.click(c[0][1], c[0][2], f"L2M {nick}: «Автоматический прогноз»", g, h, "алхимия",
                                   "автоматический прогноз", "nav"):
            return False
        self.log.sleep(0.8)
        left = (0.0, 0.0, 0.55, 1.0)
        add_pt = fld_pt = None
        listed = self.full_text(self.words(g, h, region=left))     # what was in the list before our additions
        for word, name in ALCH_TARGETS:
            self.log.check_stop()
            # 29.11 15:16: after the "cross" the targets stay in the window (all 5 are already in the list, no "Click here" line) -
            # we do not add those already added a second time
            base = " ".join(name.replace("+8", "").split()[:2])
            if base and base in listed:
                self.log(T("l2m.skills.collector_l2m_the_target_is", nick=nick, name=name))
                continue
            if add_pt is None:
                add = self.phrase(self.words(g, h, region=left), ("нажмите здесь", "чтобы добавить"))
                if not add:
                    self.log(T("l2m.skills.collector_l2m_alchemy_there_is", nick=nick),
                             level="warn")
                    return False
                add_pt = (add[0][1], add[0][2])
            self.click(*add_pt, "алхимия: добавить цель прогноза", g, h, "алхимия", "добавить цель", "nav")
            self.log.sleep(0.5)
            if fld_pt is None:
                fld = self.phrase(self.words(g, h, region=left), ("введите ключевое", "введите"))
                fld_pt = (fld[0][1], fld[0][2]) if fld else None
            if fld_pt:
                self.click(*fld_pt, "алхимия: поле поиска цели", g, h, "алхимия", "поиск цели", "nav")
                self.log.sleep(0.2)
            self.ctx.inp.type_text(word)
            self.log.sleep(0.7)
            lines = self.words(g, h, region=left)
            rows = [cc for cc in self.phrase(lines, (name,)) if cc[1] < x + w * 0.5]
            if not rows and len(name.split()) > 3:
                # a long name wraps onto 2 lines ("+8 leather gloves" / "of lightning") - by the first words
                pre = " ".join(name.split()[:3])
                rows = [cc for cc in self.phrase(lines, (pre,)) if cc[1] < x + w * 0.5]
                rows = [cc for cc in rows if self.full_text([(t, ws) for t, ws in lines if ws and
                        abs(ws[0]["y"] - cc[2]) < hh * 0.05]).find(name.split()[-1][:4]) >= 0] or rows[:1]
            if not rows:
                self.log(T("l2m.skills.collector_l2m_the_target_was", nick=nick, name=name), level="warn")
                cc = self.phrase(self.words(g, h), CANCEL, exact=True)
                if cc:
                    self.click(cc[0][1], cc[0][2], "алхимия: «Отмена» поиска")
                add_pt = fld_pt = None                       # the window could have moved - we find it again
                continue
            tx, ty = self._at(h, (ALCH["target_col3_x"], (rows[0][2] - y) * 1080 / hh))
            self.click(tx, ty, f"алхимия: «{name}» - 3-я ячейка", g, h, "алхимия", f"цель {name}", "nav")
            self.log.sleep(0.4)
            ad = self.phrase(self.words(g, h, region=left), ("добавить",), exact=True)
            ad = [a for a in ad if abs(a[2] - ty) < hh * 0.06] or ad
            if ad:
                self.click(ad[0][1], ad[0][2], f"алхимия: «Добавить» - {name}", g, h, "алхимия", "добавить", "nav")
                self.log.sleep(0.5)
        return True
    def _alch_prognosis(self, h, nick):
        """"Golden" -> "Automatic crafting forecast" -> wait until the game stops on the target by itself."""
        g = "l2m"
        lines = self.words(g, h)
        gold = self.phrase(lines, ("золотой",), exact=True)
        if gold:
            self.click(gold[0][1], gold[0][2], "алхимия: условие «Золотой»", g, h, "алхимия", "золотой", "nav")
            self.nap(0.8)
        else:
            self.log(T("l2m.skills.collector_l2m_alchemy_there_is", nick=nick), level="warn")
            return False
        # the button is at the bottom right of the window; NOT the window title with the same text (29.11 the agent aimed at the title)
        x, y, w, hh = self.rect(h)
        run = self.phrase(self.words(g, h, region=(0.70, 0.78, 1.0, 0.95)),
                          ("автоматический прогноз сотворения", "прогноз сотворения", "автоматический прогноз"))
        bx, by = (run[0][1], run[0][2]) if run else (None, None)
        if bx is None:
            rx, ry = self._at(h, ALCH["run_btn"])
            ox = self._orange_span(h, ry, rx)
            if ox:
                bx, by = ox, ry
        if bx is None or not (bx > x + w * 0.7 and by > y + hh * 0.78):
            self.log(T("l2m.skills.collector_l2m_alchemy_no_orange", nick=nick), level="warn")
            return False
        if not self.click(bx, by, f"L2M {nick}: «Автоматический прогноз сотворения» (оранжевая кнопка внизу)", g, h,
                          "алхимия", "прогноз сотворения", "paid"):
            return False
        t0 = beat = time.time()
        self.log(T("l2m.skills.collector_l2m_alchemy_the_forecast", nick=nick))
        while time.time() - t0 < 90 * 60:                   # there is no adena limit; the time limit is so as not to hang forever
            self.log.sleep(2.0)
            if time.time() - beat >= 60:                    # 08.12: a silent wait looked like a hang - the watchdog restarted the agent
                beat = time.time()
                self.log(T("l2m.skills.collector_l2m_alchemy_still_waiting", nick=nick, mins=int((beat - t0) // 60)))
            # without waiting for calm: while it spins the screen does not calm - reading noticeably slowed the stop
            t = self.full_text(self.words(g, h, fast=True))
            if "происходит остановка" in t or "цель прогноза появля" in t:
                # gold - by the glow COLOUR: the texts at a golden aura differ ("Dazzling golden…", "Sacred…",
                # 29.11); golden ~27-30% orange in the circle centre, white - 0%
                gf = self._alch_gold(h)
                if gf < 0.2:
                    self.log(T("l2m.skills.collector_l2m_the_forecast_stopped", nick=nick, gf=gf),
                             level="warn")
                    return False
                self.log(T("l2m.skills.collector_l2m_alchemy_the_golden", nick=nick, secs=int(time.time() - t0)))
                return True
            # 29.11 15:14: the red tooltip "Not enough ..." flashes right while the circle spins (the forecast is running,
            # adena 2 billion) - it is not a refusal. Adena is lacking only if the forecast is not running and the text says "adena"
            if ("недостаточно" in t and "адены" in t and "идет автоматический" not in t
                    and "остановить прогноз" not in t):
                self.log(T("l2m.skills.collector_l2m_alchemy_not_enough", nick=nick), level="warn")
                return False
        self.log(T("l2m.skills.collector_l2m_alchemy_90_min", nick=nick), level="warn")
        return False
    def _alch_gold(self, h):
        """Share of golden (orange) in the centre of the transformation circle."""
        import numpy as np
        x, y, w, hh = self.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if a is None:
            return 0.0
        a = np.asarray(a)
        H, W = a.shape[:2]
        c = a[int(380 * H / 1080):int(700 * H / 1080), int(760 * W / 1920):int(1160 * W / 1920)].astype(np.int16)
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        return float(((R > 180) & (G > 90) & (G < 200) & (B < 90) & (R - B > 110)).mean())
    def _alch_start(self, h, nick):
        g = "l2m"
        x, y, w, hh = self.rect(h)
        self._alch_keep = False                              # True - do NOT touch the golden set in the circles (we start on the next visit)
        dlg, seen = False, ""
        for att in range(2):
            st = self.phrase(self.words(g, h, region=(0.5, 0.85, 1.0, 1.0)), ("начать",))
            if not st or not self.click(st[0][1], st[0][2], f"L2M {nick}: алхимия - «Начать»" + (" (ещё раз: окна нет)" if att else ""),
                                        g, h, "алхимия", "начать", "nav"):
                return False
            # 30.11: the "Start the alchemy process?" window does not appear at once; before we waited 1.2 s, did not find the text - Esc and clearing
            # the circles, the golden set was lost after 339 s of forecast. Now we wait for the window up to 6 s, press "Start" once more, once
            t0 = time.time()
            while time.time() - t0 < min(15.0, 6.0 * self._k(h)):     # 05.12: under load the window opened later than 6 s and covered the screen
                self.log.sleep(0.8)
                seen = self.full_text(self.words(g, h, fast=True)).lower()
                if "начать процесс алхимии" in seen:
                    dlg = True
                    break
            if dlg:
                break
        if not dlg:
            shot = self.log.shot(self.ctx.grab(), "collector_alch_start")
            self.log(T("l2m.skills.collector_l2m_alchemy_the_confirmation", nick=nick, v=seen[:100]), level="warn", shot=shot)
            self._alch_keep = True
            return False
        if not self.confirm_paid(g, h, f"L2M {nick}: алхимия (предметы исчезнут)", 0, "начать", ("цена",),
                                 need=("начать процесс алхимии",)):
            self._alch_keep = True
            return False
        if self._alch_result(h, nick):
            return True
        self.log(T("l2m.skills.collector_l2m_alchemy_confirm_did", nick=nick), level="warn")
        return False
    def l2m_shop(self, h, nick):
        if self.shop_done(nick):
            self.log(T("l2m.skills.collector_l2m_the_shop_is", nick=nick))
            return 0
        self._shop_complete = False
        n = self._l2m_shop(h, nick)
        if self._shop_complete:
            self.shop_mark(nick, n)
            try:                                             # an observation for the reconciler: the goods were there (bought) / everything is already sold
                if getattr(self, "crew", None):
                    self.crew.time.add(nick, "bought" if n else "sold")
            except Exception:
                pass
        return n
    def _l2m_shop(self, h, nick):
        """L2M shop by the 29.11 demonstration recording: the icon at the top -> (news window: "Do not show again today") ->
                "Adena" -> in each sub-section from the recording "Buy all" -> "Buy". The checkmarks in the "Buy all" window are your set
                in the game, the agent does NOT change them. Only adena pays: a check of the price and the tab, real money - "Cancel"."""
        g = "l2m"
        x, y, w, hh = self.rect(h)
        ix, iy = L2M_SHOP_ICON
        if not self.click(x + w * ix / 1920, y + hh * iy / 1080, f"L2M {nick}: значок магазина (верхняя панель)",
                          g, h, "магазин", "значок магазина", "nav"):
            return 0
        lines, t = None, ""
        for _ in range(int(4 * self._k(h)) + 2):
            lines = self.words(g, h)
            t = self.full_text(lines)
            if "магазин алмазов" in t or "больше не показывать" in t:
                break
            self.log.sleep(1.0)
        else:
            self.trace("магазин_не_открылся", lines, lossless=True)
            self.log(T("l2m.skills.collector_l2m_the_shop_did", nick=nick), level="warn")
            return 0
        # the news window loads 1-2 s later than the shop itself (29.11 [account]): we wait until the screen calms
        pace = getattr(self.ctx, "pace", None)
        if pace:
            pace.stable(self.rect(h), h, timeout=4.0)
        tab_ok = False
        for _ in range(3):
            lines = self.words(g, h)
            if self.close_news(g, h, lines):
                continue
            if self.tab(g, h, "адены"):
                tab_ok = True
                break
            self.log.sleep(1.0)
        if not tab_ok:
            self.trace("нет_вкладки_адены", self.words(g, h), lossless=True)
            self.log(T("l2m.skills.collector_l2m_did_not_find", nick=nick), level="warn")
            self.back(g, h, 3)
            return 0
        bought = 0
        sub_ok = 0                                      # sub-sections where the outcome is clear: bought or everything already bought
        for key, name in L2M_SHOP_SUBS:
            self.log.check_stop()
            lines = self.words(g, h)
            t = self.full_text(lines)
            if not any(k in t for k, _ in L2M_SHOP_SUBS):  # the wrong tab - we buy nothing
                self.log(T("l2m.skills.collector_l2m_this_is_not", nick=nick), level="warn")
                break
            c = self.phrase(lines, (key,), region=(x + w * 0.83, y, x + w, y + hh))
            if not c:
                self.log(T("l2m.skills.collector_l2m_sub_section_not", nick=nick, name=name))
                continue
            if not self.click(c[0][1], c[0][2], f"L2M {nick} магазин: «{name}»", g, h, "магазин", name.lower(), "nav"):
                continue
            self.log.sleep(1.0)
            b = self.phrase(self.words(g, h), ("купить все", "купить всё"))
            if not b:
                self.log(T("l2m.skills.collector_l2m_there_is_no", nick=nick, name=name))
                continue
            b = sorted(b, key=lambda c: -c[2])[0]
            if not self.click(b[1], b[2], f"L2M {nick} «{name}»: «Купить все»", g, h, "магазин",
                              f"купить все ({name.lower()})", "nav"):
                continue
            self.log.sleep(1.0)
            if "цена" not in self.full_text(self.words(g, h)):
                self.log(T("l2m.skills.collector_l2m_no_purchase_window", nick=nick, name=name))
                self.stats.setdefault("paid", []).append(f"L2M {nick}: {name} - уже всё куплено")
                sub_ok += 1
                continue
            if self._buy_disabled(g, h):
                # 29.11 19:36: everything is already bought - the "Buy all" window still opens, but "Buy" is grey (the list has no marks)
                self.log(T("l2m.skills.collector_l2m_the_buy_button", nick=nick, name=name))
                self.stats.setdefault("paid", []).append(f"L2M {nick}: {name} - уже всё куплено")
                cancel = self.phrase(self.words(g, h), CANCEL, exact=True)
                if cancel:
                    self.click(cancel[0][1], cancel[0][2], f"L2M {nick} «{name}»: окно «Купить все» - «Отмена»")
                else:
                    self.esc()
                sub_ok += 1
                continue
            # the price may not be read (golden digits on dark): the check is this "Buy all" window with "Price",
            # the "Adena" tab is checked above, there is no real money (confirm_paid checks it)
            if self.confirm_paid(g, h, f"L2M {nick}: {name} за адены", 0, "купить", ("цена",), need=("купить все", "цена")):
                bought += 1
                if not getattr(self, "_bag_full", False):      # with a full bag the purchase could have failed - we do not mark
                    sub_ok += 1
            elif getattr(self, "_paid_why", "") == "no_button" and not getattr(self, "_bag_full", False):
                # the "Buy all" window opened, but "Buy" is missing/grey - everything is already bought (30.11: one account did not get into the memory)
                self.log(T("l2m.skills.collector_l2m_buy_is_unavailable", nick=nick, name=name))
                sub_ok += 1
        self._shop_complete = sub_ok == len(L2M_SHOP_SUBS)
        self.back(g, h, 3)                              # the exit arrow - into the world
        return bought
    def _buy_disabled(self, g, h):
        """In the "Buy all" window the "Buy" button is grey: nothing to buy (all bought, the day's limit exhausted)."""
        b = self.phrase(self.words(g, h), ("купить",), exact=True)
        return bool(b) and not self.active(b[0][4])
    def paid_l2m(self, h, nick, only=None, lines=None):
        g = "l2m"
        if self.on(g, "shop") and only in (None, "магазин") and self.go(g, h, "магазин", lines=lines if only else None):
            if self.tab(g, h, "адены"):
                c = self.phrase(self.words(g, h), ("купить все", "купить всё"))
                if c:
                    if self.click(c[0][1], c[0][2], f"L2M {nick} магазин: открыть «Купить все» (адены)", g, h, "магазин", "купить все", "nav"):
                        self.confirm_paid(g, h, f"L2M {nick}: покупка за адены", 1_000_000, "купить", ("цена",))
            self.back(g, h, 2)

    def l2m_restart_schedule(self, h, nick):
        """05.12: the schedule ended (the saving screen said "Auto-hunting in progress"). The window is already awake in the world after collecting:
                menu -> "schedule" (by the same path as the collector sections, the menu is read by captions) -> "Start" -> wait for the caption
                "Automatic schedule in progress". The launch engine (l2m_world) does not fit here: under load it does not recognise
                the open menu and presses ≡ in a loop (05.12 16:48). True - the schedule started."""
        g = "l2m"
        if not self.go(g, h, "расписание"):
            return False
        # 05.12 16:58: quick_world by the anchor took the schedule screen for the world (the HUD at the top is the same) - we check by the screen text
        t1 = time.time()
        on_sched = False
        while time.time() - t1 < min(8.0, 4.0 * self._k(h)):
            self.log.sleep(1.0)
            txt = self.full_text(self.words(g, h, fast=True)).lower().replace("ё", "е")
            if "начало расписания" in txt or "настройки зоны охоты" in txt or "добавьте желаемую зону" in txt:
                on_sched = True
                break
        if not on_sched:
            self.log(T("l2m.skills.collector_l2m_the_schedule_screen", nick=nick), level="warn")
            return False
        _, cpos = self.r.games[g].frame(self.win, h)
        bx, by = cpos(1595, 981)                             # "Start" on the schedule screen (as in the launch scenario)
        if not self.click(bx, by, f"L2M {nick}: расписание - «Начать»", g, h, "расписание", "начать", "nav"):
            return False
        t0 = time.time()
        reclicked = False
        # 05.12 17:13: in a full run (≈13 windows, OCR 3+ s) the "schedule in progress" caption flashes and there is no time to
        # read it. Success = the caption OR the schedule screen closed; finally it is confirmed by the saving screen (the check
        # after sleep reads "Auto-hunting in progress" and on failure starts again). Did not close - press "Start" once more.
        while time.time() - t0 < min(20.0, 10.0 * self._k(h)):
            self.log.sleep(1.2)
            txt = self.full_text(self.words(g, h, fast=True)).lower().replace("ё", "е")
            if "расписание в процессе" in txt:
                self.log(T("l2m.skills.collector_l2m_the_schedule_is", nick=nick))
                return True
            still = "начало расписания" in txt or "настройки зоны охоты" in txt or "добавьте желаемую зону" in txt
            if not still and time.time() - t0 > 2.0:
                self.log(T("l2m.skills.collector_l2m_the_schedule_screen", nick=nick))
                return True
            if still and not reclicked and time.time() - t0 > 5.0:
                reclicked = True
                self.click(bx, by, f"L2M {nick}: расписание - «Начать» (ещё раз)", g, h, "расписание", "начать", "nav")
        self.log(T("l2m.skills.collector_l2m_after_start_the", nick=nick), level="warn")
        self.back(g, h, 2)                                   # we do not leave the schedule screen open - otherwise sleep presses on it
        return False
