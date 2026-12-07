"""Сборщик, Lineage2M: карты и души, алхимия, магазин адены. Методы подмешиваются в Collector."""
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
            self.log(f"сборщик: L2M {nick} открытие карт - закончили по вашему ответу")
            self.back("l2m", h, 3)
            return 0
    def l2m_cards(self, h, nick, items=(CARDS,)):
        """Открытие карт и душ L2M (записи 29.11) за ОДИН заход в сумку: значок сумки -> поиск «Карта» (остаются
        только карты, где бы они ни лежали) -> первая клетка двойным щелчком -> экраны призыва до «Выход» -> пока
        не кончатся -> в том же поле «Душ» -> души (пропуская «соски») -> сумка закрывается один раз."""
        g = "l2m"
        where0 = f"открытие {items[0][1]}"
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
                # 01.12 08:30: после «Сезонного пропуска» раздел остался открытым, значок сумки не сработал и «Карта» печаталась
                # в пустоту. Один повтор: закрыть разделы, нажать значок сумки ещё раз (только после настоящей неудачи - счётчик
                # мест читается не всегда, по нему «сумка не открылась» не решаем)
                self.log(f"сборщик: L2M {nick} - «{word}» не ввелось: закрываю разделы и открываю сумку заново (одна попытка)",
                         level="warn")
                self.back(g, h, 3)
                self.click(*self._at(h, L2M_BAG["icon"]), f"L2M {nick}: сумка (значок вверху, повтор)", g, h, where0, "сумка", "nav")
                self.log.sleep(1.0)
                n = self._open_word(h, nick, word, what)
            if n is None:                                   # поиск не ввёлся и со второго раза - дальше не идём
                self._verify(g, h, nick, f"{what}: открыть все", False, f"«{word}» не ввелось в поиск сумки")
                break
            empties += 1 if self._word_empty else 0
            self._verify(g, h, nick, f"{what}: открыть все", bool(self._word_empty),
                         f"открыто {n}, поиск пуст" if self._word_empty else
                         f"открыто {n}, но пустой поиск не подтверждён" + (" (сумка полна)" if getattr(self, "_bag_full", False) else ""))
            total += n
        if empties == len(items) and not getattr(self, "_bag_full", False):
            self.packs_mark(nick, tuple(w for w, _ in items))   # карт/душ в сумке больше нет - запоминаем
        cnt = self._bag_count(h) or cnt
        if cnt:
            self._bag_free = cnt[1] - cnt[0]
            self.log(f"сборщик: L2M {nick} - в сумке занято {cnt[0]} из {cnt[1]} (свободно {self._bag_free})")
            self._bag_state_put(nick, used=cnt[0], cap=cnt[1])
        self.click(*self._at(h, L2M_BAG["close"]), "закрываю сумку")
        self.nap(1.0)
        return total
    def _bag_settle(self, h, timeout=None):
        """Ждать, пока список предметов сумки перестанет меняться (два кадра подряд почти одинаковы). Обычно 0.3-0.5 с."""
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
    def _open_word(self, h, nick, word, what):
        """В открытой сумке: поиск word и открыть все найденные (по первой клетке; у душ - первой без «сосок»).
        None - слово в поиск не ввелось."""
        g = "l2m"
        x, y, w, hh = self.rect(h)
        where = f"открытие {what}"
        lw = word.lower()
        field = (0.78, 0.13, 0.86, 0.21)                     # строка поиска сумки (доли окна)
        txt = self.full_text(self.words(g, h, region=field))
        if lw not in txt.replace(" ", ""):
            if not self.click(*self._at(h, L2M_BAG["search"]), f"L2M {nick}: строка поиска в сумке", g, h, where,
                              "строка поиска", "nav"):
                return None
            if True:        # стираем ВСЕГДА: прочитанный текст поля может быть пустым, а слово прошлого поиска («Карта») там
                # там другой текст (например, «Карта»). 29.11 16:47: щелчок ставит курсор ВНУТРИ слова, одни Backspace
                # стирали только левую часть («Душта») - сначала в конец, потом стираем назад и вперёд
                self.ctx.inp.key_vk(0x23, 1)                 # End
                self.ctx.inp.key_vk(0x08, 20)                # Backspace
                self.ctx.inp.key_vk(0x2E, 10)                # Delete - на случай остатка справа
            self.ctx.inp.type_text(word)
            ok_ = False
            for _ in range(3):                              # поле обновляется не сразу; курсор мешает чтению кусочка
                self.log.sleep(0.8)
                if lw in self.full_text(self.words(g, h, region=field)).replace(" ", ""):
                    ok_ = True
                    break
                bag_lines = [t for t, ws in self.words(g, h) if ws and ws[0]["x"] > x + w * 0.74 and ws[0]["y"] < y + hh * 0.3]
                if any(lw in t.replace(" ", "") for t in bag_lines):
                    ok_ = True
                    break
            if not ok_:
                self.log(f"сборщик: L2M {nick} - «{word}» в поиск сумки не ввелось - {what} не открываю", level="warn")
                self.trace(f"поиск_{lw}", self.words(g, h), lossless=True)
                return None
        opened = 0
        skip = set()                                         # клетки с книгами умений («Память Души») - не юзаем
        for n in range(30):
            self.log.check_stop()
            if getattr(self, "_bag_full", False):
                break
            self._bag_settle(h)                              # список после поиска/открытия пачки ещё мог не обновиться
            before = self.ctx.grab().crop(x, y, w, hh)
            slot = 0
            if what == "душ" and before is not None:
                # в поиске «Душ» первой всегда лежат «соски» (заряды души, 153K) - их не трогаем: первая клетка без них
                slot = self._first_not_soulshot(before, skip)
            fx, fy = self._at(h, self._slot_pt(slot))
            if before is not None and self._slot_empty(before, w, hh, self._slot_pt(slot)):
                # список после поиска / после открытия пачки обновляется не сразу: «пусто» признаём, только если
                # и через 1.5 с, и ещё через 2 с клетка по-прежнему пустая (ложное «больше нет» оставляло души/карты)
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
                    self.log(f"сборщик: L2M {nick} - {what} в сумке больше нет" + (f" (открыто {opened})" if opened else ""))
                    self._word_empty = True
                    break
                fx, fy = self._at(h, self._slot_pt(slot))
                self.log(f"сборщик: L2M {nick} - {what}: список дообновился - клетка не пустая, открываю")
            one_ = "карта" if what == "карт" else "душа"   # подпись и ключ обучения (у карт - как раньше, выучено)
            if not self.dclick(fx, fy, f"L2M {nick}: {one_} в клетке {slot + 1} - открыть",
                               g, h, where, "открыть карту" if what == "карт" else "открыть душу", "claim"):
                break
            self.log.sleep(0.4)
            self.words(g, h, region=(0.15, 0.10, 0.85, 0.25), fast=True)     # красная строка «Нельзя использовать... сумка переполнена»
            if getattr(self, "_bag_full", False):
                self.log(f"сборщик: L2M {nick} - {what}: сумка переполнена, открыть нечем - не тапаю экран призыва")
                break
            dlg = self.full_text(self.words(g, h, region=(0.2, 0.2, 0.8, 0.8), fast=True))
            if "изучить" in dlg or "изучи" in dlg and "умени" in dlg:
                # 06.12: поиск «Душ» цепляет книгу «Память Души» - диалог «Изучить умение?»: отмена, клетку пропускаем
                c = self.phrase(self.words(g, h, region=(0.2, 0.2, 0.8, 0.8)), CANCEL, exact=True)
                self.log(f"сборщик: L2M {nick} - клетка {slot + 1}: книга умения (диалог «Изучить»), не юзаю - «Отмена»", level="warn")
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
                self._bag_settle(h)                          # экран мог ещё не смениться - смотрим второй раз
                after = self.ctx.grab().crop(x, y, w, hh)
            if before is not None and after is not None and not self._big_change(before, after):
                self.log(f"сборщик: L2M {nick} - {what} в сумке больше нет")
                self._word_empty = True
                break
            if not self._cards_result(g, h, nick):
                break
            opened += 1
        if opened:
            self.log(f"сборщик: L2M {nick} - открыто ({what}): {opened}")
        return opened
    def _cards_result(self, g, h, nick):
        """Экраны призыва после открытия пачки: кнопки внизу по центру - до «Выход» (назад в сумку)."""
        x, y, w, hh = self.rect(h)
        bottom = (x, y + hh * 0.84, x + w, y + hh)
        empty = 0
        empty_t0 = None                                      # с какого момента кнопок нет (терпение - по времени)
        bag_seen = 0
        for _ in range(25):
            self.log.check_stop()
            lines = self.words(g, h, region=(0.0, 0.84, 1.0, 1.0))
            t = self.full_text(lines)
            if any(k in t for k in ("алмаз", "купить", "приобрести", "грн", "uah")):
                c = self.phrase(lines, CANCEL, exact=True)
                self.log(f"сборщик: L2M {nick} - при открытии карт что-то про оплату - «Отмена», стоп", level="warn")
                if c:
                    self.click(c[0][1], c[0][2], "открытие карт: оплата - «Отмена»")
                return False
            rep = self.phrase(lines, ("повтор", "повто"), region=bottom)
            if rep:
                cx = self._orange_span(h, rep[0][2], rep[0][1]) or rep[0][1]
                self.click(cx, rep[0][2], f"L2M {nick}: «Повтор» (ещё такие же)", g, h, "открытие карт", "повтор", "claim")
                empty = 0
                continue
            for ph, lab in ((("показать все", "показа"), "показать все"),
                            (("перейти к результату", "перейти", "результату"), "перейти к результату")):
                c = self.phrase(lines, ph, region=bottom)
                if c:
                    cx = self._orange_span(h, c[0][2], c[0][1]) or c[0][1]   # центр кнопки, а не прочитанного куска
                    self.click(cx, c[0][2], f"L2M {nick}: «{lab}»", g, h, "открытие карт", lab, "nav")
                    break
            else:
                c = self.phrase(lines, ("выход",), exact=True, region=bottom)
                if c:
                    self.click(c[0][1], c[0][2], f"L2M {nick}: «Выход» - пачка открыта", g, h, "открытие карт", "выход", "nav")
                    self.nap(1.0)
                    return True
                # надпись не прочиталась, но внизу по центру оранжевая кнопка (на экранах призыва это только
                # «Показать все» / «Перейти к результату» / «Повтор»)
                ox = self._orange_span(h, y + hh * 0.905, x + w * 0.5)
                if ox and abs(ox - (x + w * 0.5)) < w * 0.12:
                    self.click(ox, y + hh * 0.905, f"L2M {nick}: оранжевая кнопка внизу (надпись не прочиталась)", g, h,
                               "открытие карт", "оранжевая кнопка призыва", "nav")
                    empty = 0
                    continue
                # 06.12 Муха: после пачки сумка снова на экране (без «Выход») - «Все NNN/128»: пачка открыта
                full_t = self.full_text(self.words(g, h, region=(0.55, 0.0, 1.0, 0.2), fast=True))
                if re.search(r"\d{2,3}\s*/\s*1\d{2}", full_t):
                    bag_seen += 1
                    if bag_seen >= 2:
                        self.log(f"сборщик: L2M {nick} - сумка снова на экране, пачка открыта")
                        return True
                else:
                    bag_seen = 0
                empty += 1                                   # анимация - кнопок ещё нет
                empty_t0 = empty_t0 or time.time()
                if empty in (2, 4):                          # как вы в записи: тап внизу по центру - промотать анимацию
                    self.click(x + w * 0.48, y + hh * 0.905, f"L2M {nick}: тап - промотать анимацию призыва", g, h,
                               "открытие карт", "тап анимация", "nav")
                    continue
                if empty >= 6 and time.time() - empty_t0 >= 15:      # анимация призыва - до ~15 с: терпение временем
                    self.log(f"сборщик: L2M {nick} - экран призыва без кнопок, выхожу", level="warn")
                    try:
                        self.trace("призыв_без_кнопок", lines, lossless=True)   # 06.12: Өтто - 4 прогона из 4; что на экране - не видно
                    except Exception as e_:
                        if isinstance(e_, Stopped):
                            raise
                    return False
                self.log.sleep(1.0)
                continue
            empty = 0
            empty_t0 = None
        return False
    @staticmethod
    def _slot_pt(k):
        p, c = L2M_BAG["pitch"], L2M_BAG["cols"]
        return L2M_BAG["first"][0] + p * (k % c), L2M_BAG["first"][1] + p * (k // c)
    @staticmethod
    def _slot_empty(a, w, hh, pt=None):
        """Клетка сумки пустая: ровный тёмный фон (разброс яркости ~2), у предмета - 50+ (запись 29.11)."""
        import numpy as np
        a = np.asarray(a)
        H, W = a.shape[:2]
        pt = pt or L2M_BAG["first"]
        cx, cy, r = int(pt[0] * W / 1920), int(pt[1] * H / 1080), max(6, int(22 * W / 1920))
        return float(a[cy - r:cy + r, cx - r:cx + r].astype(np.int16).std()) < 15
    def _is_soulshot(self, a, k):
        """В клетке k - «соски» (заряды души): совпадение с образцом anchors/l2m/soulshot.png (капсула 0.9,
        кристаллы душ 0.2-0.3 - порог 0.5, три масштаба)."""
        import numpy as np
        from PIL import Image
        if type(self)._SOULSHOT is None:                    # образцы: фиолетовые и золотые «соски» (29.11)
            import glob
            ps = sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "anchors", "soulshot*.png")))
            type(self)._SOULSHOT = [np.asarray(Image.open(p).convert("L")).astype(float) for p in ps] or False
        if type(self)._SOULSHOT is False:
            return k == 0                                  # нет образца - как вы сказали: соски всегда первые
        a = np.asarray(a)
        H, W = a.shape[:2]
        sc = W / 1920
        cx, cy = self._slot_pt(k)
        cx, cy, r = int(cx * sc), int(cy * H / 1080), int(46 * sc)
        cell = np.asarray(Image.fromarray(a[max(0, cy - r):cy + r, max(0, cx - r):cx + r].astype(np.uint8)).convert("L")).astype(float)
        best = -1.0
        for t0, zs in ((t0, zs) for t0 in type(self)._SOULSHOT for zs in (0.9, 1.0, 1.1)):   # масштаб плавает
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
        """Красный шар в клетке k (29.11 21:54, ваше правило: не юзаем): иконка в среднем сильно красная,
        у кристалла души (фиолетовый), «сосков» (фиолетовые/золотые) его нет."""
        import numpy as np
        a = np.asarray(a)
        H, W = a.shape[:2]
        cx, cy = self._slot_pt(k)
        cx, cy, r = int(cx * W / 1920), int(cy * H / 1080), max(8, int(24 * W / 1920))
        c = a[max(0, cy - r):cy + r, max(0, cx - r):cx + r].astype(np.int16)
        if c.ndim != 3 or c.size == 0:
            return False
        m = c.reshape(-1, 3).mean(0)                          # красный шар: среднее ~(158, 76, 69); остальные R ~80-110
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
        """Экран заметно сменился (открылся призыв), а не просто подсказка у предмета."""
        import numpy as np
        a, b = np.asarray(a)[::8, ::8].astype(np.int16), np.asarray(b)[::8, ::8].astype(np.int16)
        return a.shape == b.shape and float(abs(a - b).mean()) > thr
    def _orange_span(self, h, cy, x_hint):
        """Центр оранжевой кнопки в строке cy рядом с x_hint (надпись + значок + «1/1»): оранжевые столбцы,
        разрывы до 30 px (буквы, значок) - одна кнопка."""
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
    # ---------- Алхимия L2M ----------
    def l2m_alchemy(self, h, nick):
        """Алхимия по записям 29.11 и вашим правилам: круги 1-2 - бижутерия «+1», круги 3-5 - вещи без заточки;
        «+8» и выше - НИКОГДА. Цели прогноза (5 вещей +8, 3-я ячейка) добавляются каждый раз; условие - «Золотой»;
        «Автоматический прогноз сотворения» крутится до цели (лимита адены нет - как вы сказали); затем «Начать».
        Повторяем, пока хватает предметов. Каждое новое название предмета - вопрос вам (алхимия их уничтожает)."""
        g = "l2m"
        if self.alch_skip(nick):
            self.log(f"сборщик: L2M {nick} - в прошлый раз для алхимии не хватало предметов, новых не получали - не захожу")
            return 0
        self._alch_short = False
        if not self.go(g, h, "алхимия"):
            return 0
        self.log.sleep(1.5)
        self._bag_full = False          # алхимия сама освобождает место (5 предметов -> 1); флаг от прежних экранов не мешает
        if getattr(self, "_bag_free", None) is not None and self._bag_free < 1:
            # 29.11 22:07 (ваш ответ): при полной сумке алхимию начать нельзя - не тратим минуты на прогноз
            self.log(f"сборщик: L2M {nick} - сумка полна (свободно {self._bag_free}): алхимию пропускаю до освобождения места",
                     level="warn")
            self.back(g, h, 3)
            return 0
        done = 0
        # 29.11: алхимия может открыться с уже положенными предметами и готовым прогнозом (прошлый заход).
        # Ваше правило: в 3-м (верхнем) круге нужная +8 на золотом - «Начать», иначе - «Автоматический прогноз».
        left = self._alch_leftover(h, nick)
        if left == "unknown":
            self._alch_keep = True
            self.back(g, h, 3)
            return 0
        if left == "prog" and ALCH_RESET_LEFTOVER:
            # прошлый набор не на цели - не продолжаем, сбрасываем и собираем свой. Набор на золотой цели ("start")
            # УДАЧНЫЙ - его не трогаем, жмём «Начать» (29.11 22:28: сброс удачного набора - ошибка)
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
                    self.log(f"сборщик: L2M {nick} - удачный набор не стартовал - сбрасываю и собираю свой")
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
                    self._alch_clear(h, nick)             # золотой набор (_alch_keep) не убираем: «Начать» в следующий заход
                break
            done += 1
            self._alch_tally(nick)
        self.back(g, h, 3)
        if done:
            self.log(f"сборщик: L2M {nick} - алхимий: {done}")
        if getattr(self, "_alch_short", False) and not getattr(self, "_bag_full", False):
            self.alch_short_mark(nick)                       # набрать нечем - до новой выдачи не заходим
        else:
            self._alch_short_clear(nick)
        return done
    def _alch_tally(self, nick):
        """Итог по аккаунту для отчёта: stats["alch"][nick] = {"tries": N, "won": [что выиграли в каждой крутке или None]}."""
        won = (getattr(self, "_alch_won", {}) or {}).get(nick, [])
        slots = (getattr(self, "_alch_slots", {}) or {}).get(nick, [])
        d = self.stats.setdefault("alch", {}).setdefault(nick, {"tries": 0, "won": [], "slots": []})
        d["tries"] += 1
        d["won"].append(won[-1] if won else None)
        d.setdefault("slots", []).append(slots[-1] if slots else None)
    @staticmethod
    def alch_slot_from(rgb):
        """Экран результата алхимии: номер (1-5) слота, который выпал (его ромб обведён голубым). rgb - картинка окна игры
        (H x W x 3). Пять ромбов стоят с шагом 0,16 ширины, средний (3-й) - по центру. None - рамка не найдена."""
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
            self.log(f"сборщик: слот результата алхимии не определён: {e}", level="warn")
            return None

    RANK_EMOJI = {"blue": "🟦", "red": "🟥", "purple": "🟪", "green": "🟩", "white": "⬜"}

    @staticmethod
    def rank_by_color(rgb):
        """Грейд по цвету букв названия на экране результата алхимии. Замер 07.12 по 44 кадрам (Тестировщик):
        синий ~(42,118,172), зелёный ~(45,149,92); жёлтые строки эффектов ~(233,212,81) - не название.
        красный ~(152,47,77) - один кадр («Ледяной Укус»). Фиолетового/белого в выборке нет - не угадываем (None)."""
        if not rgb:
            return None
        r, g, b = rgb[:3]
        if b >= 140 and b - r >= 90 and b - g >= 30:
            return "blue"
        if g >= 120 and g - r >= 70 and g - b >= 30:
            return "green"
        if r >= 120 and r - g >= 70 and r - b >= 40:
            return "red"                                  # 07.12: «Ледяной Укус» (03.12 08:08) ~(152,47,77)
        return None

    def _line_rgb(self, ws):
        """Средний цвет букв строки (пиксели ярче фона) по последнему кадру чтения."""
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
        """Экран результата (перед «Подтвердить»): что выиграли. Кадр сохраняем всегда (shots/alch_result_*), чтобы
        уточнять чтение; не прочитали - пишем «результат не прочитан», а не гадаем. Итог -> self._alch_won[nick]."""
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
            seen = []                                                 # 07.12: что распознавание видело - рядом с кадром
            skip = re.compile(r"результат|подтвердить|коснитесь|алхими|прогноз|слот|получен|ингредиент|предмет|отмена|"
                              r"сбросить|начать|шанс|^\d+$")
            found = []
            for att in range(7):
                # 05.12 Thyone: «Подтвердить» уже есть, а выигранный ромб ещё вспыхивает и название не нарисовано -
                # читаем до 4 раз с паузой, пока название не появится
                if att:
                    self.log.sleep(1.3)
                lines = self.words(g, h, region=(0.15, 0.12, 0.85, 0.80), fast=True)
                seen.append([[t, self._line_rgb(_ws)] for t, _ws in lines][:20])
                found = []
                for t, _ws in lines:
                    t = re.sub(r"\s+", " ", (t or "").strip())
                    t = re.sub(r"^[^\w+]+|[^\w)]+$", "", t)           # «• +8 Кожаные Перчатки Молнии •» - без точек по краям
                    if len(t) < 4 or skip.search(t.lower()):
                        continue
                    m = re.match(r"^\+(\d+)\s+(.+)$", t)
                    plus, name = (int(m.group(1)), m.group(2)) if m else (0, t)
                    gd = guide.lookup(name)
                    if not (m or gd):
                        continue                                     # без «+N» и не из справочника - не предмет
                    rk = gd[1] if gd else None
                    if not rk:
                        try:
                            rk = self._itemcat().rank(norm_name(name))
                        except Exception:
                            rk = None
                    if not rk:
                        rk = self.rank_by_color(self._line_rgb(_ws))   # 07.12: вещи нет в справочниках - грейд по цвету букв
                    found.append((plus, name.strip(), rk))
                if not found:
                    # 06.12 06aHa: синее название «+8 Сапоги Авадона» наложено на жёлтую строку эффекта - обычный OCR его не
                    # видит. Оставляем только синие пиксели (жёлтый в синем канале тёмный) и читаем эту маску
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
                                # 07.12 Hanniba: «Кольцо Гермункуса» - без «+N» и не из справочника; синие буквы в полосе
                                # названия - это и есть выигранный предмет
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
                                found.append((int(m.group(1) or 0), nm, rk or "blue"))     # синий текст = синий грейд
                                break
                    except Exception as e_:
                        if isinstance(e_, Stopped):
                            raise

                if found:
                    break
            if not found:
                # 06.12 Brinisbar: выиграли «Кристалл (привяз.)» - не снаряжение, без «+N» и нет в справочнике, поэтому строку
                # отбрасывали («не прочитан»). Название стоит в полосе сразу под заголовком (над ним может быть жёлтая
                # строка «Преследование остановлено...»): берём первую подходящую строку полосы как название предмета
                note = re.compile(r"преследован|остановлен|смены|отмены цели|коснитесь|результат|успешно|завершен|получен")
                for t, _ws in self.words(g, h, region=(0.2, 0.22, 0.8, 0.40), fast=True):
                    t = re.sub(r"\s+", " ", (t or "").strip())
                    t = re.sub(r"^[^\w+]+|[^\w)]+$", "", t)
                    if len(t) < 4 or skip.search(t.lower()) or note.search(t.lower()):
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
            self.log(f"сборщик: L2M {nick} - результат алхимии не разобран: {e}", level="warn")
        slot = self._alch_slot(h)
        self.log(f"сборщик: L2M {nick} - результат алхимии: {won or 'не прочитан'}, слот {slot or '?'}")
        self.__dict__.setdefault("_alch_won", {}).setdefault(nick, []).append(won)
        self.__dict__.setdefault("_alch_slots", {}).setdefault(nick, []).append(slot)
    def _alch_result(self, h, nick):
        """Экран результата алхимии: тапаем, пока не появится «Подтвердить», и жмём её. True - готово."""
        g = "l2m"
        if True:
            # «Коснитесь экрана…» -> тап -> серая «Подтвердить». 29.11 14:25: ждали 3,5 мин без тапа - надпись
            # читалась «после успокоения экрана», а анимация не успокаивается. Теперь: быстрое чтение низа экрана
            # без ожидания покоя каждые ~1.5 с и тап в место надписи (или под кругами), раз в ~3 с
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
                        self.log("сборщик: алхимия: тап - результат")
        return False
    def _alch_stuck(self, h):
        """Экран результата алхимии: одна серая «Подтвердить» внизу по центру, без «Отмена»/цены (ваш ответ 29.11:
        агент жмёт сам - предмет уже получен, кнопка только закрывает экран)."""
        g = "l2m"
        lines = self.words(g, h, fast=True)
        t = self.full_text(lines)
        if "результаты алхимии" in t or "коснитесь экрана, чтобы увидеть" in t:
            # 29.11 14:29: прогон остановили на анимации результата - доводим до «Подтвердить» и работаем дальше
            self.log("сборщик: L2M: окно на результате алхимии - дотапываю до «Подтвердить»")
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
        """None - круги пустые (обычный заход). Иначе прогноз уже стоит («Повторить прогноз» внизу):
        'start' - свечение золотое И в верхнем (3-м) круге одна из целей; 'prog' - всё остальное."""
        g = "l2m"
        if not self.phrase(self.words(g, h, region=(0.0, 0.85, 0.6, 1.0)), ("повторить прогноз",)):
            return None
        gf = self._alch_gold(h)
        name, hit = "", None
        if gf >= 0.2:
            # 05.12: под нагрузкой щелчок-подсказка не отрабатывал, название не читалось -> «не на цели» -> сброс УДАЧНОГО
            # набора (в кругах оставалось только «Начать»). Читаем до 3 раз; не прочиталось совсем - набор НЕ трогаем
            for att in range(3):
                self.click(*self._at(h, ALCH["top"]), "алхимия: смотрю, что выпало в 3-м круге")   # только подсказка
                self.log.sleep(0.25 + 0.4 * att)
                name = self.full_text(self.words(g, h, region=(0.30, 0.05, 0.70, 0.45), fast=True)).lower()
                self.click(*self._at(h, ALCH["tap"]), "алхимия: убираю подсказку")
                self.log.sleep(0.5)
                hit = next((n for _, n in ALCH_TARGETS if n in name or " ".join(n.split()[:3]) in name), None)
                if hit or len(re.sub(r"[^а-яa-z]", "", name)) >= 6:
                    break
        if hit:
            self.log(f"сборщик: L2M {nick} - алхимия: прошлый прогноз уже на цели «{hit}» (золото {gf:.2f}) - «Начать»")
            return "start"
        if gf >= 0.2 and len(re.sub(r"[^а-яa-z]", "", name)) < 6:
            self.log(f"сборщик: L2M {nick} - алхимия: золотой набор в кругах, но название 3-го круга не прочиталось "
                     f"(золото {gf:.2f}, текст «{name[:40]}») - набор не трогаю, вернусь в следующий заход", level="warn")
            return "unknown"
        self.log(f"сборщик: L2M {nick} - алхимия: прошлый прогноз не на цели (золото {gf:.2f}, «{name[:40]}») - «Автоматический прогноз»")
        return "prog"
    def _alch_cell_name(self, h, cx, cy):
        """Одиночный щелчок по клетке - только подсказка с названием (ваш ответ 29.11). Берём ОДНУ строку-название
        ближе всего к месту подсказки: начинается с «+N » или с буквы, без скобок и «получает» (сообщения чата
        закрывали подсказку: «иквии 066ta (ћри< з.) (библи +1 пояс цербера», 29.11). Подсказка не сменилась
        после щелчка - перечитываем. Не читается чисто - "" (клетку не используем)."""
        x, y, w, hh = self.rect(h)
        self.click(cx, cy, "алхимия: смотрю название предмета")          # safe - без вопроса
        # кадры 29.11 12:39: подсказка - тёмная плашка НАД клеткой (бывает в 2 строки) и гаснет меньше чем за
        # секунду; в самой клетке появляется «Добавить» - это не название
        exp_y = cy - hh * 0.085
        bad = re.compile(r"получа|[<>\[\]]|сервер|добав|повторите|этаж|зона")
        name = ""
        for att in range(3):
            self.log.sleep(0.25)
            top = (cy - y - hh * 0.17) / hh            # 2-строчная подсказка выше обычной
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
            # 29.11 12:55: «+4 … перчатки» / «правосудия (привяз.)» - строки одной подсказки склеиваем,
            # иначе терялась заточка и +4 шла как «без заточки»
            i0 = i1 = min(anchors)[1]
            # 29.11 13:4x: к названию прилипали чат («еарас6;э6-й урб5€нь).») и вкладка «Все» - клеим только
            # строки ТОГО ЖЕ цвета, что и основная
            fr_ = getattr(self, "_last_grab", None)
            rk0 = self._tip_rank(h, [wsd[rows[i0][1]]], fr_)
            same = lambda i: self._tip_rank(h, [wsd[rows[i][1]]], fr_) == rk0
            gap = hh * 0.05                           # 29.11 13:13: строки «+6 двуручный меч» / «хранителя
                                                      # (привяз.)» шли через ~37 px - старый порог 38 их рвал
            while i0 > 0 and rows[i0][0] - rows[i0 - 1][0] < gap and same(i0 - 1):
                i0 -= 1
            while i1 + 1 < len(rows) and rows[i1 + 1][0] - rows[i1][0] < gap and same(i1 + 1):
                i1 += 1
            name = " ".join(t for _, t in rows[i0:i1 + 1])
            m_ = re.search(r"\+\d+\s+[а-яё]", name)
            if m_ and m_.start() > 0:
                name = name[m_.start():]                    # мусор перед «+N название» отрезаем
            self._last_rank = self._tip_rank(h, [ws for t, ws in lines if t.strip() in
                                                 {tt for _, tt in rows[i0:i1 + 1]}], fr_)
            if name and name != getattr(self, "_last_tip", None):
                break
        self._last_tip = name
        return name
    def _tip_rank(self, h, wss, frame=None):
        """Ранг предмета по цвету букв названия: blue/red/purple/green/grey (кадры 29.11: синие ~(55,92,122),
        оттенок ~205°; «Росток Развития (Ивент)» - белый -> grey). Не измерили - None."""
        import colorsys
        try:
            x, y, w, hh = self.rect(h)
            # 30.11: цвет берём с ТОГО кадра, что читал OCR: подсказка гаснет за <1 с, на свежем кадре под буквами
            # лежали красные штаны +5 - «Символ Фатальности» (синий) читался как красный и отбрасывался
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
            return "grey"                                     # белые/серые буквы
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
        """Вид предмета: 'j' бижутерия/символ, 'w' оружие, 'a' броня, 'n' не вещь. Справочник - главнее регулярок."""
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
        """Замена бижутерии +1 в кругах 1-2: 0 - +6 сапоги Кронвиста/плащ Гермункуса, 1 - броня +5, 2 - оружие +7.
        Символ/бижутерия +1 - это 'j', не замена. Иначе None."""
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
        """Куда предмет (ваши правила 01.12; только синий ранг - его проверяют выше):
        круги 1-2: 'j' - бижутерия/символ +1; 'a' - броня +5 / оружие +7 / сапоги Кронвиста и плащ Гермункуса +6;
        круги 3-5: 'g' - броня/оружие/книга +0; 'f' - запас: бижутерия +0, если 'g' не хватает;
        None - всё остальное (бижутерия и вещи +2..+4 в 3-5 - НИКОГДА; +5 и выше не по правилу; свитки, материалы)."""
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
        """Сетка клеток сумки ПО КАДРУ (1920x1080): ((4 столбца), (6 строк)) в тех же координатах, что ALCH["cols"/"rows"],
        или None. Клетки - серые плитки на почти чёрном фоне, между ними тёмные щели ~10 px. Нужна, чтобы не зависеть от
        вбитых чисел (29.11: шаг строк 106 вместо 110 стоил нескольких сорванных циклов)."""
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

        def mids(rs, lo, hi):          # плитки = промежутки между щелями, ~100 px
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
        """Доля цветных (насыщенных) пикселей значка клетки (центр в шкале 1920x1080): стопки материалов серые - ~0,
        предметы (даже серебряные кольца) - 0.06 и больше. None - кадр мелкий."""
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
        """Доля белых пикселей в углу клетки, где у стопки материалов стоит число (центр в шкале 1920x1080)."""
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
        """Доля оранжево-золотых пикселей метки «+N» в правом нижнем углу клетки (центр cx,cy в шкале 1920x1080).
        Проверено 29.11 на полноразмерном скрине сумки: с меткой 0.09-0.15, без метки (книги, перчатки,
        материалы) 0.0. Цифры OCR читает нестабильно (рамка «Добавить» поверх) - цвет надёжнее."""
        a = np.asarray(scr)
        if a.ndim != 3:
            return None
        H, W = a.shape[:2]
        if W < 1500:                                   # мелкий кадр (плёнка) - метка сливается, не судим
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
        """Метка «+N» у круга алхимии (полноразмерный снимок 29.11: справа снизу от иконки, +8..+34 / +5..+30 px)."""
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
        """ПОСЛЕДНИЙ БАРЬЕР перед прогнозом и «Начать» (предметы исчезнут): в кругах 1-2 должна быть метка заточки
        (+1), в 3-5 - как по плану (без заточки - метки нет). Не сошлось - False, вызывающий всё убирает.
        29.11 14:25: ушла алхимия +1 0 0 0 0 - теперь невозможно."""
        if getattr(self, "_cell_mark_off", False):
            return True
        x, y, w, hh = self.rect(h)
        scr = self.ctx.grab().crop(x, y, w, hh)
        for i, (cx, cy) in enumerate(ALCH["circles"][:len(plan)]):
            mf = self._mark_in_circle(scr, cx, cy)
            if mf is None:
                return True                                    # кадр мелкий (тесты/плёнка) - не судим
            want = i < 2 or bool(getattr(self, "_alch_want_plus", {}).get(i))
            has = mf >= 0.04
            if has != want:
                self.log(f"сборщик: L2M {nick} - алхимия: в круге {i + 1} {'есть' if has else 'нет'} метки заточки, "
                         f"а по правилу должна {'быть' if want else 'отсутствовать'} - не запускаю, убираю", level="warn")
                return False
        return True
    def _cell_plus_ex(self, h, cx, cy, snap=None):
        """Заточка клетки: 0 - метки нет; N - прочитали; -1 - метка есть, а цифра не читается (не берём)."""
        mf = None
        try:
            if getattr(self, "_cell_mark_off", False):      # тесты на кадрах, где метки не совпадают с моком
                raise RuntimeError
            x, y, w, hh = self.rect(h)
            # snap - кадр сумки до подсказок: плашка названия закрывает метки соседних клеток (29.11 17:39: «+7» меч
            # прочитан как +0, пока висела подсказка, - поймал только последний барьер у круга)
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
                return d                                      # по эталону: надёжнее OCR (29.11 OCR «+1» не видел)
        for sc in (4, 3, 5):
            pv = self._cell_plus(h, cx, cy, scale=sc)
            if pv:
                if mk is not None:
                    try:
                        self._marks.learn(pv, mk)             # OCR прочитал уверенно - запоминаем эталон цифры
                    except Exception:
                        pass
                return pv
        return -1 if mf is not None else 0
    def _cell_plus(self, h, cx, cy, scale=4):
        """Заточка в нижнем правом углу клетки сумки, крупным масштабом: 0 - нет «+N»."""
        x, y, w, hh = self.rect(h)
        r = ((cx - x - w * 0.005) / w, (cy - y + hh * 0.005) / hh, (cx - x + w * 0.03) / w, (cy - y + hh * 0.045) / hh)
        try:
            lines = self.words("l2m", h, region=r, scale=scale, fast=True)   # сумка неподвижна - без ожидания покоя
        except Exception:
            return 0
        for t, _ in lines:
            m = re.search(r"\+\s?(\d{1,2})", t)
            if m:
                return int(m.group(1))
        return 0
    def _cell_locked(self, scr, pt):
        """Вещь с замком (красный фон, «E» и замок - 29.11): не трогаем никогда. Красный - по КРАЮ клетки
        (в центре тёмный значок вещи); на кадрах 29.11 у замковых 0.3-0.64, у прочих 0-0.1."""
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
        """2 бижутерии «+1» в круги 1-2; в 3-5 - только вещи/книги +0 (запас - бижутерия +0)
        (меньшая заточка первой; не бижутерия, не с замком). Сначала - справочник значков (без щелчков);
        незнакомые - одиночным щелчком (подсказка), вразнобой и с паузами; точёные +2..+4 щёлкаем только если
        без них не хватает. None - не хватает предметов."""
        import random
        from .itemcat import ItemCatalog, norm_name
        g = "l2m"
        x, y, w, hh = self.rect(h)
        scr = self.ctx.grab().crop(x, y, w, hh)
        # 29.11: мелкие «+4»/«+6» под клетками при обычном масштабе терялись - читаем сумку крупнее
        lines = self.words(g, h, region=(0.73, 0.2, 1.0, 0.85), scale=OCR_SCALE[g] + 1)
        cat = self._itemcat()
        jewel, gear, spare = [], [], []                      # spare: (plus, cx, cy, name)
        alt = []                                             # +6 сапоги Кронвиста / плащ Гермункуса - замена бижутерии +1
        jcount = lambda: min(2, len(jewel) + len(alt))
        unknown, unknown_hi, unknown_six = [], [], []
        H, W = (np.asarray(scr).shape[:2] if scr is not None else (hh, w))
        half = 40 * W / 1920

        meta = {}                                            # (cx, cy) -> номер клетки, заточка, название без «+N»

        def put(cx, cy, name, plus, src, idx):
            # 29.11 13:35: «+1 бирюзовое кольцо» из справочника легло во 2-й круг, а в клетке было кольцо БЕЗ
            # заточки - значок у +0 и +1 одинаковый. Заточку берём только из САМОЙ клетки: крупное чтение угла,
            # подпись сумки; «+N» из подсказки - только если подсказка от этой клетки (src="tip")
            base = re.sub(r"^\+\d+\s+", "", name)
            m = re.match(r"^\+(\d+)\s", name)
            pv = self._cell_plus_ex(h, cx, cy, snap=scr)
            if pv < 0 and src == "tip" and m:
                pv = int(m.group(1))                              # цифру не узнали по эталону - берём из подсказки клетки
            if pv < 0:
                self.log(f"сборщик: L2M {nick} - у «{name}» метка заточки есть, цифра не читается - пропускаю")   # lesson-ok: уровень заточки решает судьбу предмета - число обязательно
                return
            p = pv
            special = self._alch_sub_rank(base, p) is not None
            if p >= 5 and not special:                       # 29.11 15:30: «+8 перчатки авадона» чуть не легли в круг - из клетки
                return                                       # читаем заточку, и +5 и выше не берём НИКОГДА (кроме +6 бижу-замен)
            if any(base.startswith(re.sub(r"^\+\d+\s+", "", t[1])) or re.sub(r"^\+\d+\s+", "", t[1]) in base
                   for t in ALCH_TARGETS):
                self.log(f"сборщик: L2M {nick} - «{base}» - это цель прогноза (+8), в круги не кладу")
                return
            from . import guide
            gd = guide.lookup(base)
            if gd and gd[1] and gd[1] != "blue":              # официальный справочник: не синий - не берём никогда
                self.log(f"сборщик: L2M {nick} - «{base}» по справочнику ранг {gd[1]}, не синий - пропускаю")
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
                # порядок запаса: бижу/пояс +0 (0.5) раньше вещей +1..+4
                spare.append((0.5 if p == 0 else p, cx, cy, disp))

        gcols, grows = ALCH["cols"], ALCH["rows"]
        try:                                                 # сетка - по кадру; вбитые числа только запас
            bg = None if getattr(self, "_cell_mark_off", False) else self.bag_grid(scr)
            if bg and (max(abs(a_ - b_) for a_, b_ in zip(bg[0], gcols)) > 12
                       or max(abs(a_ - b_) for a_, b_ in zip(bg[1], grows)) > 12):
                self.log(f"сборщик: L2M {nick} - сетка сумки по кадру {bg} отличается от прежней - беру по кадру", level="warn")
                gcols, grows = bg
        except Exception:
            pass
        cells = [(rx, ry) for ry in grows for rx in gcols]
        trace = []                                           # разбор по клеткам - для лога при нехватке
        for idx, (rx, ry) in enumerate(cells):
                cx, cy = self._at(h, (rx, ry))
                if scr is not None and (self._slot_empty(scr, w, hh, (rx, ry)) or self._cell_locked(scr, (rx, ry))):
                    trace.append(f"{idx}:пусто/замок")
                    continue
                # подпись внизу клетки: «+N» - заточка, цифра без «+» - стопка материалов
                lab = [q["t"] for _, ws in lines for q in ws
                       if abs(q["x"] + q["w"] / 2 - cx) < w * 0.03 and 0 < q["y"] - cy < hh * 0.065]
                plus = next((int(m.group(1)) for t in lab for m in [re.match(r"^\+(\d+)$", t)] if m), 0)
                stack = any(re.search(r"\d", t) and not t.lstrip().startswith("+") for t in lab)
                if not stack and scr is not None and not getattr(self, "_cell_mark_off", False):
                    # материалы - ч/б значок без метки заточки: узнаём и по цвету, не только по подписи (OCR подпись теряет)
                    # серые вещи (перчатки, поножи) бесцветны, как и материалы, - различаем по БЕЛЫМ цифрам количества
                    # в углу клетки: у стопок 0.15+, у вещей 0 (проверено на 4 кадрах; 29.11 17:18 перчатки = «стопка»)
                    mf0 = self._mark_frac(scr, rx, ry)
                    wf0 = self._cell_count_white(scr, rx, ry)
                    stack = wf0 is not None and wf0 >= 0.05 and (mf0 is None or mf0 < 0.04)
                if stack:
                    # 29.11 15:59: «+7» прочиталось как «(7)» (без «+») и принялось за стопку материалов - обход сумки
                    # оборвался на 4-й клетке. У стопки метки заточки (оранжевой) нет - с меткой это предмет
                    # и второе: материалы - серые (ч/б), у них цветных пикселей ~0; у предмета (даже серебряного кольца) >0.05
                    try:
                        mfr = None if getattr(self, "_cell_mark_off", False) else self._mark_frac(scr, rx, ry)
                        cf = None if getattr(self, "_cell_mark_off", False) else self._cell_color(scr, rx, ry)
                    except Exception:
                        mfr, cf = None, None
                    if (mfr is not None and mfr >= 0.04) or (cf is not None and cf >= 0.03):
                        stack = False
                if stack:
                    trace.append(f"{idx}:СТОПКА{lab} - стоп")
                    break                                    # ваше правило 29.11: годные (цветные) - только ВВЕРХУ
                                                             # сумки, до первой стопки материалов; дальше ч/б
                if plus >= 5 and plus not in (5, 6, 7):
                    trace.append(f"{idx}:+{plus}")
                    continue                                 # +5 и выше (+8 - никогда) не трогаем; +6 - возможная замена бижу
                icon_pt = (rx * W / 1920, ry * H / 1080)
                area = ItemCatalog.area(scr, *icon_pt, half) if scr is not None else None
                name = cat.match(area)
                rk = cat.rank(name) if name else None
                trace.append(f"{idx}:{name or '?'}/{rk or '?'}/+{plus}")
                if name and rk:
                    if rk in self.RANK_OK:
                        put(cx, cy, name, plus, "cat", idx)
                else:
                    if plus not in (5, 7):                   # +5/+7 - только кандидаты в замену бижутерии (unknown_six)
                        (unknown if plus < 2 else unknown_hi).append((cx, cy, icon_pt, plus, idx))
                    if plus in (5, 6, 7):
                        unknown_six.append((cx, cy, icon_pt, plus, idx))   # возможная замена бижутерии +1

        def look(cells, spare_ok):
            random.shuffle(cells)                            # не подряд - как человек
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
                # 30.11: ошибка в ранге - дорогая (красная вещь в алхимии). Ранг подсказки сверяем со справочником:
                # расхождение - не используем и в справочник не пишем, пока вы не разберёте
                known = cat.rank(norm_name(name))
                if known and rk and known != rk:
                    self.log(f"сборщик: L2M {nick} - «{name}»: подсказка даёт ранг {rk}, справочник - {known}; "
                             "расхождение - предмет не использую", level="warn")
                    continue
                if scr is not None:                          # в справочник - БЕЗ «+N» (значок от заточки не зависит)
                    cat.add(ItemCatalog.icon(scr, *icon_pt, half), re.sub(r"^\+\d+\s+", "", name), rk)
                if rk not in self.RANK_OK:
                    self.log(f"сборщик: L2M {nick} - «{name}» - ранг {rk or '?'}, в алхимию только синие - пропускаю")
                    continue
                put(cx, cy, name, plus, "tip", idx)

        if jcount() < 2 or len(gear) < 3:
            look(unknown, False)                         # сначала ищем полные 3 без заточки
        if jcount() < 2 and unknown_six:
            look(unknown_six, False)                     # бижутерии +1 нет - ищем среди +6 сапоги Кронвиста / плащ Гермункуса
        spare.sort(key=lambda s_: s_[0])
        fill = gear[:3] + [(cx, cy, n) for _, cx, cy, n in spare][:3 - len(gear[:3])]
        ok = jcount() >= 2 and len(fill) >= 3
        chosen = ((jewel + alt)[:2] + fill[:3]) if ok else None
        self._alch_dump(scr, trace, chosen, jewel + alt, gear, spare)
        try:                                                 # кладовщик: сколько материалов осталось в этом окне
            if getattr(self, "crew", None):
                self.crew.store.note(nick, len(jewel) + len(alt), len(gear), len(spare), ok)
        except Exception:
            pass
        if ok:
            if len(gear) < 3:
                self.log(f"сборщик: L2M {nick} - вещей +0 только {len(gear)}, добираю бижутерией +0: "
                         + ", ".join(n for _, _, n in fill[len(gear):]))
            self._alch_cells, self._alch_meta = cells, meta
            return chosen
        self.log("сборщик: разбор сумки: " + "; ".join(trace))
        self.log(f"сборщик: L2M {nick} - для алхимии не хватает предметов (бижутерия +1: {len(jewel)}/2, "
                 f"вещи/книги/бижутерия только +0 для 3-5: {len(fill)}/3)")
        self._alch_short = True
        return None
    def _alch_dump(self, scr, trace, chosen, jewel, gear, spare):
        """Чёрный ящик: КАЖДЫЙ разбор сумки - полный кадр + таблица решений (shots/alch_plan_ЧЧММСС.png/.json).
        Любой сбой разбирается по ним без догадок; хранится 7 дней, как остальные снимки."""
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
        """Двойной щелчок - в следующий круг. Каждое название - вопрос, пока не выучено (предметы исчезнут).
        Сумка НЕ сдвигается (кадр 29.11 13:54: положенный предмет остаётся на месте с оранжевой галочкой).
        Перед каждым щелчком сверяем заточку в клетке: круги 1-2 только +1, иначе останавливаемся и всё убираем."""
        self._alch_placed = 0
        cells = getattr(self, "_alch_cells", None)
        meta = getattr(self, "_alch_meta", {}) or {}
        items = [(cx, cy, name, meta.get((cx, cy))) for cx, cy, name in plan]
        self._alch_want_plus = {i: bool(mt and mt.get("plus")) for i, (_, _, _, mt) in enumerate(items)}
        # 29.11 16:02: подсказка последней щёлкнутой клетки (плашка над ней) закрывала метки заточки соседнего ряда -
        # «+1» читалось как «+0», круг 1 отказывал. Убираем подсказку тем же безопасным щелчком, что в _alch_leftover
        if getattr(self, "_alch_tip_shown", False):
            self.click(*self._at(h, ALCH["tap"]), "алхимия: убираю подсказку")
            self.log.sleep(0.5)
            self._alch_tip_shown = False
        for i, (cx, cy, name, mt) in enumerate(items):
            self.log.check_stop()
            if cells and mt:
                cx, cy = self._at(h, cells[mt["idx"]])
                need = mt["plus"] if (i >= 2 or mt.get("special")) else 1     # круги 1-2: +1 (или +6 у сапог/плаща-замены)
                pv = self._cell_plus_ex(h, cx, cy)
                if pv < 0 or pv != need:
                    self.log.sleep(0.5)                       # курсор/рамка могли перекрыть метку - читаем ещё раз
                    pv = self._cell_plus_ex(h, cx, cy)
                if pv != need:
                    self.log(f"сборщик: L2M {nick} - алхимия: в клетке для круга {i + 1} заточка +{pv}, а нужна "
                             f"+{need} («{name}») - не кладу, убираю положенное", level="warn")
                    return False
            short = re.sub(r"[^\w+ ]", "", name)[:40]
            if not self.dclick(cx, cy, f"L2M {nick}: алхимия, круг {i + 1} - «{name}»", "l2m", h, "алхимия",
                               f"ингредиент {short}", "paid"):
                self.log(f"сборщик: L2M {nick} - «{name}» в алхимию не кладу (не одобрено)")
                try:
                    if self._itemcat().forget((mt or {}).get("base") or name):
                        self.log(f"сборщик: справочник предметов - «{name}» убрал (прочитаю заново)")
                except Exception:
                    pass
                return False
            self._alch_placed = i + 1
            self.log.sleep(0.6)
        return True
    def _alch_reset(self, h, nick):
        """Сбросить набор в кругах (кружок со стрелкой слева внизу). Не помогло - убираем двойным щелчком по кругам."""
        g = "l2m"
        self._alch_close_dialogs(h)
        self.click(*self._at(h, ALCH["reset"]), f"L2M {nick}: алхимия - сброс старого набора", g, h, "алхимия",
                   "сброс набора", "nav")
        self.log.sleep(1.2)
        # окно «Сбросить ячейки ингредиентов?» (кадр 29.11 22:00): кнопки «Отмена» / оранжевая «Сбросить» внизу окна;
        # заголовок тоже содержит «Сбросить» - берём только нижнюю часть (кнопки ~65% высоты)
        lines = self.words(g, h, region=(0.30, 0.58, 0.75, 0.74))
        if self.phrase(lines, ("отмена",), exact=True):
            c = self.phrase(lines, ("сбросить",), exact=True)
            bx, by = (c[0][1], c[0][2]) if c else self._at(h, ALCH["reset_ok"])
            self.click(bx, by, f"L2M {nick}: алхимия - «Сбросить» (окно подтверждения)", g, h, "алхимия",
                       "сбросить ячейки", "nav")
            self.log.sleep(1.5)
        if self.phrase(self.words(g, h, region=(0.0, 0.85, 0.6, 1.0)), ("повторить прогноз",)):
            self.log(f"сборщик: L2M {nick} - после сброса набор остался - убираю круги вручную", level="warn")
            self._alch_placed = 5
            self._alch_clear(h, nick)
    def _alch_clear(self, h, nick):
        """Вернуть положенное из кругов в сумку: ДВОЙНОЙ щелчок по предмету в круге (вы видели 29.11 - одиночный
        не убирает). Только круги, куда агент что-то положил в этом заходе."""
        self._alch_close_dialogs(h)                     # 29.11: щелчки по кругам шли в открытое окно прогноза
        n = getattr(self, "_alch_placed", 5)
        for cx, cy in ALCH["circles"][:n][::-1]:
            ax, ay = self._at(h, (cx, cy))
            self.log(f"сборщик: алхимия: убираю предмет из круга")
            self.ctx.inp.dclick(int(ax), int(ay))
            self.log.sleep(0.8)
        self._alch_placed = 0
    def _alch_close_dialogs(self, h):
        """Закрыть окна поиска цели и прогноза (крестик/«Отмена»), прежде чем трогать круги или выходить."""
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
        """Цели прогноза - каждый раз заново (игра их сбрасывает). 29.11 14:13: было ~16 с на цель - ускорено:
        места «Нажмите здесь…» и поля поиска запоминаем с первой цели, читаем только левую половину окна
        (список), паузы короче (лагов в этом окне нет)."""
        g = "l2m"
        x, y, w, hh = self.rect(h)
        c = self.phrase(self.words(g, h, region=(0.0, 0.85, 0.5, 1.0)), ("автоматический прогноз", "автоматический"))
        if not c or not self.click(c[0][1], c[0][2], f"L2M {nick}: «Автоматический прогноз»", g, h, "алхимия",
                                   "автоматический прогноз", "nav"):
            return False
        self.log.sleep(0.8)
        left = (0.0, 0.0, 0.55, 1.0)
        add_pt = fld_pt = None
        listed = self.full_text(self.words(g, h, region=left))     # что в списке до наших добавлений
        for word, name in ALCH_TARGETS:
            self.log.check_stop()
            # 29.11 15:16: цели после «крестика» остаются в окне (все 5 уже в списке, строки «Нажмите здесь» нет) -
            # уже добавленные не добавляем второй раз
            base = " ".join(name.replace("+8", "").split()[:2])
            if base and base in listed:
                self.log(f"сборщик: L2M {nick} - цель «{name}» уже в списке")
                continue
            if add_pt is None:
                add = self.phrase(self.words(g, h, region=left), ("нажмите здесь", "чтобы добавить"))
                if not add:
                    self.log(f"сборщик: L2M {nick} - алхимия: нет «Нажмите здесь, чтобы добавить целевой предмет»",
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
                # длинное название переносится на 2 строки («+8 кожаные перчатки» / «молнии») - по первым словам
                pre = " ".join(name.split()[:3])
                rows = [cc for cc in self.phrase(lines, (pre,)) if cc[1] < x + w * 0.5]
                rows = [cc for cc in rows if self.full_text([(t, ws) for t, ws in lines if ws and
                        abs(ws[0]["y"] - cc[2]) < hh * 0.05]).find(name.split()[-1][:4]) >= 0] or rows[:1]
            if not rows:
                self.log(f"сборщик: L2M {nick} - цель «{name}» в поиске не нашлась - пропускаю её", level="warn")
                cc = self.phrase(self.words(g, h), CANCEL, exact=True)
                if cc:
                    self.click(cc[0][1], cc[0][2], "алхимия: «Отмена» поиска")
                add_pt = fld_pt = None                       # окно могло сместиться - найдём заново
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
        """«Золотой» -> «Автоматический прогноз сотворения» -> ждать, пока игра сама не остановится на цели."""
        g = "l2m"
        lines = self.words(g, h)
        gold = self.phrase(lines, ("золотой",), exact=True)
        if gold:
            self.click(gold[0][1], gold[0][2], "алхимия: условие «Золотой»", g, h, "алхимия", "золотой", "nav")
            self.nap(0.8)
        else:
            self.log(f"сборщик: L2M {nick} - алхимия: кнопки «Золотой» нет - прогноз не запускаю", level="warn")
            return False
        # кнопка - внизу справа окна; НЕ заголовок окна с тем же текстом (29.11 агент целился в заголовок)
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
            self.log(f"сборщик: L2M {nick} - алхимия: оранжевой кнопки прогноза внизу справа нет - не запускаю", level="warn")
            return False
        if not self.click(bx, by, f"L2M {nick}: «Автоматический прогноз сотворения» (оранжевая кнопка внизу)", g, h,
                          "алхимия", "прогноз сотворения", "paid"):
            return False
        t0 = time.time()
        self.log(f"сборщик: L2M {nick} - алхимия: прогноз крутится до золотой цели (может быть долго)")
        while time.time() - t0 < 90 * 60:                   # лимита адены нет; время - чтобы не висеть вечно
            self.log.sleep(2.0)
            # без ожидания покоя: пока крутится, экран не успокаивается - чтение тормозило заметно остановку
            t = self.full_text(self.words(g, h, fast=True))
            if "происходит остановка" in t or "цель прогноза появля" in t:
                # золото - по ЦВЕТУ свечения: тексты у золотой ауры разные («Ослепительная золотая…», «Священная…»,
                # 29.11); золотое ~27-30% оранжевого в центре круга, белое - 0%
                gf = self._alch_gold(h)
                if gf < 0.2:
                    self.log(f"сборщик: L2M {nick} - прогноз остановился, но свечение не золотое ({gf:.2f}) - не начинаю",
                             level="warn")
                    return False
                self.log(f"сборщик: L2M {nick} - алхимия: золотая цель выпала за {int(time.time() - t0)} с")
                return True
            # 29.11 15:14: красная подсказка «Недостаточно ...» мелькает прямо во время вращения круга (прогноз при этом идёт,
            # адены 2 млрд) - это не отказ. Адены не хватает, только если прогноз не идёт и в тексте «адены»
            if ("недостаточно" in t and "адены" in t and "идет автоматический" not in t
                    and "остановить прогноз" not in t):
                self.log(f"сборщик: L2M {nick} - алхимия: не хватает адены", level="warn")
                return False
        self.log(f"сборщик: L2M {nick} - алхимия: прогноз 90 мин без цели - останавливаюсь", level="warn")
        return False
    def _alch_gold(self, h):
        """Доля золотого (оранжевого) в центре круга перевоплощения."""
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
        self._alch_keep = False                              # True - золотой набор в кругах НЕ трогать (стартуем в след. заход)
        dlg, seen = False, ""
        for att in range(2):
            st = self.phrase(self.words(g, h, region=(0.5, 0.85, 1.0, 1.0)), ("начать",))
            if not st or not self.click(st[0][1], st[0][2], f"L2M {nick}: алхимия - «Начать»" + (" (ещё раз: окна нет)" if att else ""),
                                        g, h, "алхимия", "начать", "nav"):
                return False
            # 30.11: окно «Начать процесс алхимии?» появляется не сразу; раньше ждали 1,2 с, не нашли текст - Esc и очистка
            # кругов, золотой набор после 339 с прогноза пропадал. Теперь ждём окно до 6 с, один раз жмём «Начать» повторно
            t0 = time.time()
            while time.time() - t0 < min(15.0, 6.0 * self._k(h)):     # 05.12: под нагрузкой окно открылось позже 6 с и перекрыло экран
                self.log.sleep(0.8)
                seen = self.full_text(self.words(g, h, fast=True)).lower()
                if "начать процесс алхимии" in seen:
                    dlg = True
                    break
            if dlg:
                break
        if not dlg:
            shot = self.log.shot(self.ctx.grab(), "collector_alch_start")
            self.log(f"сборщик: L2M {nick} - алхимия: окно подтверждения не появилось (на экране: «{seen[:100]}») - "
                     "набор в кругах оставляю, начну в следующий заход", level="warn", shot=shot)
            self._alch_keep = True
            return False
        if not self.confirm_paid(g, h, f"L2M {nick}: алхимия (предметы исчезнут)", 0, "начать", ("цена",),
                                 need=("начать процесс алхимии",)):
            self._alch_keep = True
            return False
        if self._alch_result(h, nick):
            return True
        self.log(f"сборщик: L2M {nick} - алхимия: «Подтвердить» не появилось", level="warn")
        return False
    def l2m_shop(self, h, nick):
        if self.shop_done(nick):
            self.log(f"сборщик: L2M {nick} - магазин уже обработан после обновления, не открываю")
            return 0
        self._shop_complete = False
        n = self._l2m_shop(h, nick)
        if self._shop_complete:
            self.shop_mark(nick, n)
            try:                                             # наблюдение для сверщика: товар был (купили) / всё уже продано
                if getattr(self, "crew", None):
                    self.crew.time.add(nick, "bought" if n else "sold")
            except Exception:
                pass
        return n
    def _l2m_shop(self, h, nick):
        """Магазин L2M по записи показом 29.11: значок вверху -> (окно новостей: «Сегодня больше не показывать») ->
        «Адены» -> в каждом подразделе из записи «Купить все» -> «Купить». Отметки в окне «Купить все» - ваш набор
        в игре, агент их НЕ меняет. Платит только адена: проверка цены и вкладки, реальные деньги - «Отмена»."""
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
            self.log(f"сборщик: L2M {nick} - магазин не открылся (значок вверху)", level="warn")
            return 0
        # окно новостей подгружается на 1-2 с позже самого магазина (29.11 Hanniba): ждём, пока экран успокоится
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
            self.log(f"сборщик: L2M {nick} - вкладку «Адены» не нашёл (след сохранён)", level="warn")
            self.back(g, h, 3)
            return 0
        bought = 0
        sub_ok = 0                                      # подразделы, где исход ясен: куплено или уже всё куплено
        for key, name in L2M_SHOP_SUBS:
            self.log.check_stop()
            lines = self.words(g, h)
            t = self.full_text(lines)
            if not any(k in t for k, _ in L2M_SHOP_SUBS):  # не та вкладка - ничего не покупаем
                self.log(f"сборщик: L2M {nick} - это не вкладка «Адены» (нет её подразделов) - не покупаю", level="warn")
                break
            c = self.phrase(lines, (key,), region=(x + w * 0.83, y, x + w, y + hh))
            if not c:
                self.log(f"сборщик: L2M {nick} - подраздел «{name}» не найден")
                continue
            if not self.click(c[0][1], c[0][2], f"L2M {nick} магазин: «{name}»", g, h, "магазин", name.lower(), "nav"):
                continue
            self.log.sleep(1.0)
            b = self.phrase(self.words(g, h), ("купить все", "купить всё"))
            if not b:
                self.log(f"сборщик: L2M {nick} «{name}»: кнопки «Купить все» нет")
                continue
            b = sorted(b, key=lambda c: -c[2])[0]
            if not self.click(b[1], b[2], f"L2M {nick} «{name}»: «Купить все»", g, h, "магазин",
                              f"купить все ({name.lower()})", "nav"):
                continue
            self.log.sleep(1.0)
            if "цена" not in self.full_text(self.words(g, h)):
                self.log(f"сборщик: L2M {nick} «{name}»: окна покупки нет - видимо, всё уже куплено")
                self.stats.setdefault("paid", []).append(f"L2M {nick}: {name} - уже всё куплено")
                sub_ok += 1
                continue
            if self._buy_disabled(g, h):
                # 29.11 19:36: всё уже куплено - окно «Купить все» всё равно открывается, но «Купить» серая (список без отметок)
                self.log(f"сборщик: L2M {nick} «{name}»: кнопка «Купить» серая - всё уже куплено")
                self.stats.setdefault("paid", []).append(f"L2M {nick}: {name} - уже всё куплено")
                cancel = self.phrase(self.words(g, h), CANCEL, exact=True)
                if cancel:
                    self.click(cancel[0][1], cancel[0][2], f"L2M {nick} «{name}»: окно «Купить все» - «Отмена»")
                else:
                    self.esc()
                sub_ok += 1
                continue
            # цена может не прочитаться (цифры золотом на тёмном): проверка - это окно «Купить все» с «Цена»,
            # вкладка «Адены» проверена выше, реальных денег нет (их проверяет confirm_paid)
            if self.confirm_paid(g, h, f"L2M {nick}: {name} за адены", 0, "купить", ("цена",), need=("купить все", "цена")):
                bought += 1
                if not getattr(self, "_bag_full", False):      # при полной сумке покупка могла не пройти - не отмечаем
                    sub_ok += 1
            elif getattr(self, "_paid_why", "") == "no_button" and not getattr(self, "_bag_full", False):
                # окно «Купить все» открылось, но «Купить» нет/серая - всё уже куплено (30.11: Мұха не попадал в память)
                self.log(f"сборщик: L2M {nick} «{name}»: «Купить» недоступна - считаю, что всё куплено")
                sub_ok += 1
        self._shop_complete = sub_ok == len(L2M_SHOP_SUBS)
        self.back(g, h, 3)                              # стрелка выхода - в мир
        return bought
    def _buy_disabled(self, g, h):
        """В окне «Купить все» кнопка «Купить» серая: покупать нечего (всё куплено, лимит дня исчерпан)."""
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
        """05.12: расписание кончилось (на экране экономии было «Идет автоохота»). Окно уже бодрствует в мире после сбора:
        меню -> «расписание» (тем же путём, что разделы сборщика, меню читается по подписям) -> «Начать» -> ждём надпись
        «Автоматическое расписание в процессе». Движок запуска (l2m_world) сюда не годится: под нагрузкой он не узнаёт
        открытое меню и жмёт ≡ по кругу (06aHa 16:48). True - расписание пошло."""
        g = "l2m"
        if not self.go(g, h, "расписание"):
            return False
        # 05.12 16:58: quick_world по якорю принимал экран расписания за мир (HUD сверху тот же) - проверяем по тексту экрана
        t1 = time.time()
        on_sched = False
        while time.time() - t1 < min(8.0, 4.0 * self._k(h)):
            self.log.sleep(1.0)
            txt = self.full_text(self.words(g, h, fast=True)).lower().replace("ё", "е")
            if "начало расписания" in txt or "настройки зоны охоты" in txt or "добавьте желаемую зону" in txt:
                on_sched = True
                break
        if not on_sched:
            self.log(f"сборщик: L2M {nick} - экран расписания не открылся, «Начать» не жму", level="warn")
            return False
        _, cpos = self.r.games[g].frame(self.win, h)
        bx, by = cpos(1595, 981)                             # «Начать» на экране расписания (как в сценарии запуска)
        if not self.click(bx, by, f"L2M {nick}: расписание - «Начать»", g, h, "расписание", "начать", "nav"):
            return False
        t0 = time.time()
        reclicked = False
        # 05.12 17:13: в полном прогоне (≈13 окон, OCR 3+ с) надпись «расписание в процессе» мелькает и её не успевают
        # прочитать. Успех = надпись ИЛИ экран расписания закрылся; окончательно подтверждает экран экономии (проверка
        # после сна читает «Идет автоохота» и при неудаче запускает ещё раз). Не закрылся - жмём «Начать» ещё раз.
        while time.time() - t0 < min(20.0, 10.0 * self._k(h)):
            self.log.sleep(1.2)
            txt = self.full_text(self.words(g, h, fast=True)).lower().replace("ё", "е")
            if "расписание в процессе" in txt:
                self.log(f"сборщик: L2M {nick} - расписание запущено заново")
                return True
            still = "начало расписания" in txt or "настройки зоны охоты" in txt or "добавьте желаемую зону" in txt
            if not still and time.time() - t0 > 2.0:
                self.log(f"сборщик: L2M {nick} - экран расписания закрылся после «Начать», расписание пошло (подтвердит экран экономии)")
                return True
            if still and not reclicked and time.time() - t0 > 5.0:
                reclicked = True
                self.click(bx, by, f"L2M {nick}: расписание - «Начать» (ещё раз)", g, h, "расписание", "начать", "nav")
        self.log(f"сборщик: L2M {nick} - после «Начать» экран расписания не закрылся", level="warn")
        self.back(g, h, 2)                                   # не оставляем экран расписания открытым - иначе сон жмёт по нему
        return False
