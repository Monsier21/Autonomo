"""L2M: window sleep (energy-saving mode), schedule, reading L2M diamonds.
Moved from core/cycle.py verbatim (stage 2 step 4d); the Runner gets these methods through L2MRunnerMixin."""
from autonomo.i18n import T  # noqa: E402
import time  # noqa: F401
from core import vision  # noqa: F401
from core.errors import GameUpdating, Stopped  # noqa: F401
from core.shared import nick_key  # noqa: F401


class L2MRunnerMixin:
    def launch_l2m_missing(self, miss, why, wait=60, catch=True):
        """The only place that launches missing L2M windows from the Purple gear (full cycle, check, launch):
                in character queue order; each new window is brought to hunting and sleep at once (on_new)."""
        g = "l2m"
        self.log(T("l2m.runner.lineage2m_no_windows_for_launching", why=why, v=', '.join(miss)))
        self.launched = True
        try:
            self.launch.launch_l2m_profile2(lambda: self.raw_clients(g), miss, lambda h: self.win_nick(g, h),
                                            on_new=lambda h: self.run_client(g, h, 3))
        except GameUpdating as e:
            self.postpone_game(g, e)                       # 09.12: the server is closed / patching - the windows wait
            return
        except Exception as e:
            if isinstance(e, Stopped) or not catch:
                raise
            self.log(T("l2m.runner.lineage2m_launching_from_the_gear", why=why, e=e), level="error")
        t0 = time.time()                       # nicks in the titles of new windows do not appear at once
        keys = {nick_key(n) for n in miss}
        while time.time() - t0 < wait and keys - {nick_key(self.win_nick(g, h)) for h in self.raw_clients(g)}:
            self.log.sleep(3)

    def l2m_schedule_lost(self, h, asleep):
        """The L2M schedule ended: on the saving screen (asleep) "Auto-hunting in progress" without "Automatic schedule in
                progress"; in the awake world - the same "Auto-hunting in progress" caption. Not read - we assume all is fine."""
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
                    return False                  # the schedule is definitely running
                # 05.12 17:03: right after switching to saving mode the screen is still being drawn - one snapshot missed (the frame had
                # "Auto-hunting in progress" later); we read several times
                self.log.sleep(1.0)
            return False
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            return False

    def l2m_sleep_if_awake(self, h, resched=None):
        """L2M reached hunting by schedule but the window does not sleep (draws the world, loads the video card) - turn on
                energy saving at once, before moving to the next window. An already sleeping (almost black) window is not touched."""
        from plugins.l2m import diamonds as L2
        try:
            x, y, w, hh = self.win.rect(h)
            a = self.ctx.grab().crop(x, y, w, hh)
            asleep = a is not None and L2.asleep(a)
            guard = getattr(self, "_resched", False)
            known = self.__dict__.setdefault("_l2m_lost", {}).pop(h, False)     # recognised on waking the window (wake)
            lost = known
            ok = True
            if not (lost and not guard):
                ok = True if asleep else self.l2m_to_sleep(h)
                # 05.12 16:44: in the awake world there is no "Auto-hunting in progress" caption - it is only on the saving screen: after
                # switching to saving (or if the window was already asleep) we read this screen
                lost = bool(ok) and not guard and self.l2m_schedule_lost(h, True)
            if lost and not guard:
                # the schedule ended: start again. If this became known on waking - right from the awake
                # window, without an extra "sleep - wake" cycle
                self.log(T("l2m.runner.schedule_ended", h=h, awake=T("l2m.runner.from_awake") if known else ''))
                self._resched = True
                try:
                    if resched is not None:
                        # 05.12 16:52: the launch engine (run_client) looped on ≡ - launch from the Collector via the menu
                        if asleep or not known:
                            self.wake("l2m", h, force=True)      # the window is on the saving screen - wake it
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
            self.log(T("l2m.runner.lineage2m_window_could_not_turn", h=h, e=e), level="warn")
            return False

    def read_l2m_diamond(self, idx, game, nick, h):
        """One L2M window: put in place, wake if asleep, read the number twice (must match), send."""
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
            self.read_offline_left("l2m", h)          # sleeping screen: also the exact offline reserve
            self.wake("l2m", h)
            img = snap()
        reads = []
        for i in range(8):                       # up to ~6 s: popup messages may cover the panel
            img = snap() if i or val is None else img
            v, why = L2.read_image(img) if img is not None else (None, "нет снимка")
            if v is not None:
                reads.append(v)
                if len(reads) >= 2 and reads[-1] == reads[-2]:
                    break
            self.log.sleep(0.35 if v is not None else 0.8)
        if len(reads) < 2 or reads[-1] != reads[-2]:
            if getattr(self, "_quiet_dia", False):       # during the cycle: not a failure, we will read later
                return tag + "НЕ РАСПОЗНАНО, ничего не отправлено"
            shot = self._diamond_shot(img, "l2m") if img is not None else None
            self.log(T("l2m.runner.not_read_readings", tag=tag, why=why, reads=reads), level="warn", shot=shot)
            self._diamond_http("PUT", "/api/diamonds/fail", {"game": game, "nickname": nick, "reason": "число не распознано"})
            return tag + "НЕ РАСПОЗНАНО, ничего не отправлено"
        amount = reads[-1]

        def reread():
            im = snap()
            return L2.read_image(im)[0] if im is not None else None
        return self._diamond_send(idx, game, nick, amount, reread=reread, shot=lambda: snap())

    @staticmethod
    def l2m_idle_eco(txt):
        """L2M energy-saving screen without a running schedule: "Energy saving mode" + "Auto-hunting in progress", but no
                "Automatic schedule in progress" (txt - the already normalised window text)."""
        return ("эконом" in txt and "автоохот" in txt and "расписание в процессе" not in txt)

    def l2m_to_sleep(self, h, tries=4):
        """L2M hunts by schedule but the window does not sleep: the lightning on the left -> the battery "Turn on energy saving mode".
                Right after the schedule starts the character teleports/runs, and the game does not accept clicks - so:
                wait for the picture to settle, press the battery only if the saving window really opened,
                check by darkening and repeat up to tries times. The window is not left awake."""
        from plugins.l2m import diamonds as L2
        gd = self.games["l2m"]

        def dark():
            """Sleep - a dark screen on two consecutive snapshots (the world darkens for a moment when closing the bag/windows)."""
            x, y, w, hh = self.win.rect(h)
            a = self.ctx.grab().crop(x, y, w, hh)
            if a is None or not L2.asleep(a):
                return False
            self.log.sleep(0.5)
            a = self.ctx.grab().crop(x, y, w, hh)
            return a is not None and L2.asleep(a)

        def panel():
            """Is the "Turn on energy saving mode" window open (it also darkens the world - darkness is not yet sleep)."""
            if not (getattr(self.ctx, "ocr", None) and self.ctx.ocr.available):
                return None
            x, y, w, hh = self.win.rect(h)
            txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(
                self.ctx.grab().pil(x + 560, y + hh - 1080 + 300, 800, 480))))
            # the saving window - by its "Turn on energy saving mode" button. The caption "Automatic schedule
            # in progress" does not fit: it is also in the ordinary world, at the screen centre
            return "включить" in txt and ("эконом" in txt or "энерги" in txt)

        def calm(limit=8.0):
            """After the schedule starts the character teleports/runs - wait for the picture to settle.
                        The world is always animated: "calm" = changes evenly (the common pace check), not "does not change"
                        (before, a motionless picture was awaited here - and almost always all 8 s in vain)."""
            p = getattr(self.ctx, "pace", None)
            if p:
                p.stable(self.win.rect(h), h, timeout=2.0)
                return
            self.log.sleep(1.0)

        def battery(att):
            _, cpos = gd.frame(self.win, h)
            self.ctx.inp.click(*cpos(960, 545))       # battery in the centre
            t0 = time.time()
            k = self.ctx.pace.factor(h) if getattr(self.ctx, "pace", None) else 1.0
            while time.time() - t0 < 4 * k:
                self.log.sleep(0.4)
                if dark() and panel() is not True:
                    self.log(T("l2m.runner.power_save_set", h=h, att=T("l2m.runner.from_attempt", att=att) if att > 1 else ''))
                    self.log.sleep(0.5)
                    self.read_offline_left("l2m", h)
                    return True
            return False

        for att in range(1, tries + 1):
            self.log.check_stop()
            self.win.activate(h)
            self.log.sleep(0.4)
            pn = panel()
            if pn:                                    # the saving window is already open (it opened late) - the lightning
                if battery(att):                      # is not pressed: a second click would close it
                    return True
                continue
            if dark():
                self.log(T("l2m.runner.check_lineage2m_window_the_energy", h=h))
                self.read_offline_left("l2m", h)
                return True
            calm(8.0 if att == 1 else 4.0)
            _, cpos = gd.frame(self.win, h)
            self.ctx.inp.click(*cpos(54, 484))        # lightning on the left
            opened = False
            t0 = time.time()
            k = self.ctx.pace.factor(h) if getattr(self.ctx, "pace", None) else 1.0
            while time.time() - t0 < 5 * k and not opened:
                self.log.sleep(0.5)
                p2 = panel()
                opened = True if p2 is None else p2
            if not opened and att < 3:
                self.log(T("l2m.runner.check_lineage2m_window_the_saving", h=h, att=att))
                self.log.sleep(1.5)
                continue
            if battery(att):
                return True
        scr = self.ctx.grab()
        shot = self.log.shot(scr, "unknown_l2m_sleep")
        self.log(T("l2m.runner.check_lineage2m_window_could_not", h=h, tries=tries), level="warn", shot=shot)
        self.ctx.on_unknown(gd, 0, shot, "")
        return False
