"""L2M: сон окна (режим экономии энергии), расписание, чтение алмазов L2M.
Перенесено из core/cycle.py дословно (этап 2 шаг 4d); Runner получает эти методы через L2MRunnerMixin."""
import time  # noqa: F401
from core import vision  # noqa: F401
from core.errors import Stopped  # noqa: F401
from core.shared import nick_key  # noqa: F401


class L2MRunnerMixin:
    def launch_l2m_missing(self, miss, why, wait=60, catch=True):
        """Единственное место запуска недостающих L2M из шестерёнки Purple (полный цикл, проверка, запуск):
        по очереди персонажей; каждое новое окно сразу доводится до охоты и сна (on_new)."""
        g = "l2m"
        self.log(f"Lineage2M ({why}): нет окон {', '.join(miss)} - запускаю из шестерёнки по очереди")
        self.launched = True
        try:
            self.launch.launch_l2m_profile2(lambda: self.raw_clients(g), miss, lambda h: self.win_nick(g, h),
                                            on_new=lambda h: self.run_client(g, h, 3))
        except Exception as e:
            if isinstance(e, Stopped) or not catch:
                raise
            self.log(f"Lineage2M ({why}): запуск из шестерёнки не удался: {e!r}", level="error")
        t0 = time.time()                       # ники в заголовках новых окон появляются не сразу
        keys = {nick_key(n) for n in miss}
        while time.time() - t0 < wait and keys - {nick_key(self.win_nick(g, h)) for h in self.raw_clients(g)}:
            self.log.sleep(3)

    def l2m_schedule_lost(self, h, asleep):
        """Расписание L2M кончилось: на экране экономии (asleep) «Идет автоохота» без «Автоматическое расписание в
        процессе»; в бодрствующем мире - та же надпись «Идет автоохота». Не прочитали - считаем, что всё в порядке."""
        try:
            if not (getattr(self.ctx, "ocr", None) and self.ctx.ocr.available):
                return False
            x, y, w, hh = self.win.rect(h)
            for att in range(4 if asleep else 1):
                txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(self.ctx.grab().pil(x, y, w, hh))))
                if not asleep:
                    return "идет автоохот" in txt and "расписание в процессе" not in txt
                if self.l2m_idle_eco(txt):
                    return True
                if "расписание в процессе" in txt:
                    return False                  # расписание точно идёт
                # 05.12 17:03: сразу после перехода в экономию экран ещё рисуется - один снимок промахнулся (в кадре
                # потом «Идет автоохота»); читаем несколько раз
                self.log.sleep(1.0)
            return False
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            return False

    def l2m_sleep_if_awake(self, h, resched=None):
        """L2M дошёл до охоты по расписанию, но окно не спит (рисует мир, грузит видеокарту) - сразу включаем
        экономию энергии, до перехода к следующему окну. Уже спящее (почти чёрное) окно не трогаем."""
        from plugins.l2m import diamonds as L2
        try:
            x, y, w, hh = self.win.rect(h)
            a = self.ctx.grab().crop(x, y, w, hh)
            asleep = a is not None and L2.asleep(a)
            guard = getattr(self, "_resched", False)
            known = self.__dict__.setdefault("_l2m_lost", {}).pop(h, False)     # узнали при пробуждении окна (wake)
            lost = known
            ok = True
            if not (lost and not guard):
                ok = True if asleep else self.l2m_to_sleep(h)
                # 05.12 16:44: в бодрствующем мире надписи «Идет автоохота» нет - она только на экране экономии: после
                # перехода в экономию (или если окно уже спало) читаем этот экран
                lost = bool(ok) and not guard and self.l2m_schedule_lost(h, True)
            if lost and not guard:
                # расписание кончилось: запускаем заново. Если это стало известно при пробуждении - прямо из бодрствующего
                # окна, без лишнего цикла «сон - пробуждение»
                self.log(f"Lineage2M окно {h}: расписание кончилось (на экране экономии было «Идет автоохота») - запускаю заново"
                         + (" прямо из бодрствующего окна" if known else ""))
                self._resched = True
                try:
                    if resched is not None:
                        # 05.12 16:52: движок запуска (run_client) зацикливался на ≡ - запускаем из сборщика через меню
                        if asleep or not known:
                            self.wake("l2m", h, force=True)      # окно на экране экономии - будим
                            self.__dict__.setdefault("_l2m_lost", {}).pop(h, None)
                        okr = bool(resched())
                        self.l2m_to_sleep(h)
                        return okr
                    return bool(self.run_client("l2m", h, 1)[0])
                finally:
                    self._resched = False
            return ok
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"Lineage2M окно {h}: не удалось включить экономию энергии ({e!r})", level="warn")
            return False

    def read_l2m_diamond(self, idx, game, nick, h):
        """Одно окно L2M: поставить на место, разбудить если спит, прочитать число дважды (должно совпасть), отправить."""
        from plugins.l2m import diamonds as L2
        tag = f"алмазы {game} / {nick}: "
        gd = self.games["l2m"]
        self.win.activate(h)
        self.log.sleep(0.4)
        gd.normalize(self.win, h)

        def snap():
            x, y, w, hh = self.win.rect(h)
            a = self.ctx.grab().crop(x, y, w, hh)
            return a if a is not None else None

        img = snap()
        if img is None:
            return tag + "НЕТ ОКНА"
        val, why = L2.read_image(img)
        if val is None and L2.asleep(img):
            self.read_offline_left("l2m", h)          # спящий экран: заодно точный запас офлайна
            self.wake("l2m", h)
            img = snap()
        reads = []
        for i in range(8):                       # до ~6 с: всплывающие сообщения могут закрыть панель
            img = snap() if i or val is None else img
            v, why = L2.read_image(img) if img is not None else (None, "нет снимка")
            if v is not None:
                reads.append(v)
                if len(reads) >= 2 and reads[-1] == reads[-2]:
                    break
            self.log.sleep(0.35 if v is not None else 0.8)
        if len(reads) < 2 or reads[-1] != reads[-2]:
            if getattr(self, "_quiet_dia", False):       # во время цикла: не сбой, дочитаем позже
                return tag + "НЕ РАСПОЗНАНО, ничего не отправлено"
            shot = self._diamond_shot(img, "l2m") if img is not None else None
            self.log(f"{tag}не прочитано ({why}; чтения {reads})", level="warn", shot=shot)
            self._diamond_http("PUT", "/api/diamonds/fail", {"game": game, "nickname": nick, "reason": "число не распознано"})
            return tag + "НЕ РАСПОЗНАНО, ничего не отправлено"
        amount = reads[-1]

        def reread():
            im = snap()
            return L2.read_image(im)[0] if im is not None else None
        return self._diamond_send(idx, game, nick, amount, reread=reread, shot=lambda: snap())

    @staticmethod
    def l2m_idle_eco(txt):
        """Экран экономии энергии L2M без идущего расписания: «Режим экономии энергии» + «Идет автоохота», но нет
        «Автоматическое расписание в процессе» (txt - уже нормализованный текст окна)."""
        return ("эконом" in txt and "автоохот" in txt and "расписание в процессе" not in txt)

    def l2m_to_sleep(self, h, tries=4):
        """L2M охотится по расписанию, но окно не спит: молния слева -> батарейка «Включить режим экономии энергии».
        Сразу после запуска расписания персонаж телепортируется/бежит, и игра клики не принимает - поэтому:
        ждём, пока картинка успокоится, жмём батарейку только если окно экономии действительно открылось,
        проверяем по потемнению и повторяем до tries раз. Окно не бросаем проснувшимся."""
        from plugins.l2m import diamonds as L2
        gd = self.games["l2m"]

        def dark():
            """Сон - тёмный экран на двух снимках подряд (мир на миг темнеет при закрытии сумки/окон)."""
            x, y, w, hh = self.win.rect(h)
            a = self.ctx.grab().crop(x, y, w, hh)
            if a is None or not L2.asleep(a):
                return False
            self.log.sleep(0.5)
            a = self.ctx.grab().crop(x, y, w, hh)
            return a is not None and L2.asleep(a)

        def panel():
            """Открыто ли окно «Включить режим экономии энергии» (оно тоже затемняет мир - темнота ещё не сон)."""
            if not (getattr(self.ctx, "ocr", None) and self.ctx.ocr.available):
                return None
            x, y, w, hh = self.win.rect(h)
            txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(
                self.ctx.grab().pil(x + 560, y + hh - 1080 + 300, 800, 480))))
            # окно экономии - по его кнопке «Включить режим экономии энергии». Надпись «Автоматическое расписание
            # в процессе» для этого не годится: она есть и в обычном мире, по центру экрана
            return "включить" in txt and ("эконом" in txt or "энерги" in txt)

        def calm(limit=8.0):
            """Персонаж после запуска расписания телепортируется/бежит - ждём, пока картинка успокоится.
            Мир анимирован всегда: «спокойно» = меняется ровно (общая проверка темпа), а не «не меняется»
            (раньше здесь ждали неподвижную картинку - и почти всегда зря все 8 с)."""
            p = getattr(self.ctx, "pace", None)
            if p:
                p.stable(self.win.rect(h), h, timeout=2.0)
                return
            self.log.sleep(1.0)

        def battery(att):
            _, cpos = gd.frame(self.win, h)
            self.ctx.inp.click(*cpos(960, 545))       # батарейка в центре
            t0 = time.time()
            k = self.ctx.pace.factor(h) if getattr(self.ctx, "pace", None) else 1.0
            while time.time() - t0 < 4 * k:
                self.log.sleep(0.4)
                if dark() and panel() is not True:
                    self.log(f"проверка: Lineage2M окно {h} - переведено в режим экономии энергии"
                             + (f" (с {att}-й попытки)" if att > 1 else ""))
                    self.log.sleep(0.5)
                    self.read_offline_left("l2m", h)
                    return True
            return False

        for att in range(1, tries + 1):
            self.log.check_stop()
            self.win.activate(h)
            self.log.sleep(0.4)
            pn = panel()
            if pn:                                    # окно экономии уже открыто (открылось с опозданием) - молнию
                if battery(att):                      # не жмём: второй клик его закрыл бы
                    return True
                continue
            if dark():
                self.log(f"проверка: Lineage2M окно {h} - режим экономии энергии включён")
                self.read_offline_left("l2m", h)
                return True
            calm(8.0 if att == 1 else 4.0)
            _, cpos = gd.frame(self.win, h)
            self.ctx.inp.click(*cpos(54, 484))        # молния слева
            opened = False
            t0 = time.time()
            k = self.ctx.pace.factor(h) if getattr(self.ctx, "pace", None) else 1.0
            while time.time() - t0 < 5 * k and not opened:
                self.log.sleep(0.5)
                p2 = panel()
                opened = True if p2 is None else p2
            if not opened and att < 3:
                self.log(f"проверка: Lineage2M окно {h} - окно экономии не открылось (попытка {att}), повторю")
                self.log.sleep(1.5)
                continue
            if battery(att):
                return True
        scr = self.ctx.grab()
        shot = self.log.shot(scr, "unknown_l2m_sleep")
        self.log(f"проверка: Lineage2M окно {h} - экономию энергии включить не удалось за {tries} попытки", level="warn", shot=shot)
        self.ctx.on_unknown(gd, 0, shot, "")
        return False
