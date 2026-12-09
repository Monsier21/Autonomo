"""Netmarble launcher for RF Online and Vampir: navigation, account choice, launch and load check.
Moved from core/launchers.py verbatim (the "Netmarble launcher" stage); Launchers gets these methods through NetmarbleMixin."""
from autonomo.i18n import T  # noqa: E402
import os  # noqa: F401
import re  # noqa: F401
import subprocess  # noqa: F401
import time  # noqa: F401

import psutil  # noqa: F401

from core.errors import GameUpdating, Stopped  # noqa: F401

NETMARBLE_EXE = "netmarble launcher.exe"
NETMARBLE_PROCS = ("netmarble launcher.exe",)            # launcher processes (close after launching the games)
NETMARBLE_PATH = r"C:\Program Files\Netmarble\Netmarble Launcher\Netmarble Launcher.exe"


class NetmarbleMixin:
    def nav_wait(self, lh, step, max_sec):
        t0 = time.time()
        self.log.sleep(0.4)
        while time.time() - t0 < max_sec:
            is_list = bool(self.find_rel(lh, "nl_list", 30))
            if step == 1 and is_list:
                self.log.sleep(0.3)
                return
            if step != 1 and not is_list:
                self.log.sleep(0.8)
                return
            self.log.sleep(0.15)

    def cur_acc_vampir(self):
        if self.find_screen("acc_brinisbar", 110):
            return "brinisbar"
        if self.find_screen("acc_hanniba", 110):
            return "hanniba"
        return ""

    def rf_acc(self, lh):
        if self.find_rel(lh, "rfl_brin", 30):
            return "brinisbar"
        if self.find_rel(lh, "rfl_hann", 30):
            return "hanniba"
        return ""

    def other_clients(self, g):
        """Windows of another game of the same launcher (Netmarble: RF and Vampir)."""
        try:
            return set(self.win.windows_of(exe_name=self.games[g].d["exe"]))
        except Exception:
            return set()

    def settle_launcher(self, lh, min_age=15):
        """A just-launched launcher is still loading the game list - clicks on it land in the wrong place.
                We wait until the launcher process is at least min_age seconds old."""
        st = self.win.proc_start(lh)
        age = time.time() - st if st else 999
        if age < min_age:
            self.log(T("launchers.netmarble.launcher.launch_the_launcher_has_just", v=int(min_age - age) + 1))
            self.log.sleep(min_age - age + 1)

    def rf_nav(self, lh):
        for i, (x, y, ms) in enumerate([(40, 28, 3.5), (185, 228, 3.5)], 1):
            self.dismiss_dialog("перед навигацией RF")
            self.win.activate(lh)
            self.lclick(lh, x, y)
            self.log(T("launchers.netmarble.launcher.launch_rf_launcher_navigation", x=x, y=y))
            self.nav_wait(lh, i, ms)
        t3 = time.time()
        while time.time() - t3 < 30 and not self.rf_acc(lh):
            self.log.sleep(0.7)

    def switch_account(self, lh, cur, xy, read):
        for i in range(1, 5):
            self.dismiss_dialog("перед переключением")
            self.win.activate(lh)
            self.lclick(lh, *xy)
            self.log(T("launchers.netmarble.launcher.launch_a_click_on_the", i=i))
            nc = ""
            t5 = time.time()
            while time.time() - t5 < 7:
                self.log.sleep(0.3)
                nc = read()
                if nc and nc != cur:
                    break
            if nc and nc != cur:
                self.log.sleep(0.8)
            self.dismiss_dialog("после переключения")
            nc = read()
            if nc and nc != cur:
                return True
        self.log(T("launchers.netmarble.launcher.launch_could_not_switch_the"), level="warn")
        return False

    # ---------- Netmarble: RF Online ----------
    def launch_rf(self, clients, save_map, want=(1, 2), need=None):
        need = need or len(want)   # need is greater than len(want) - topping up one account while others are already open
        if len(clients()) >= need:
            self.log(T("launchers.netmarble.launcher.launch_rf_the_needed_clients"))
            return True
        lh = self.find_launcher(NETMARBLE_EXE, 800, 500, 60, NETMARBLE_PATH)
        if not lh:
            self.log(T("launchers.netmarble.launcher.launch_rf_the_netmarble_launcher"), level="error")
            return False
        self.settle_launcher(lh)
        self.win.activate(lh)
        self.log.sleep(0.8)
        self.rf_nav(lh)
        done = set()
        for idx in (1, 2):
            cur = self.rf_acc(lh)
            key = cur or f"акк{idx}"
            self.log(T("launchers.netmarble.rf_account", key=key, off='' if idx in want else T("launchers.netmarble.disabled_in_app")))
            if key not in done and idx in want:
                r = self.rf_launch_checked(lh, key, clients, save_map, quick=(idx == 2))
                if r == "wrong":
                    # the launcher stood on another game's page: we go to the RF page again and repeat this account
                    self.log.sleep(3)
                    self.rf_nav(lh)
                    cur = self.rf_acc(lh)
                    key = cur or key
                    r = self.rf_launch_checked(lh, key, clients, save_map, quick=(idx == 2))
                done.add(key)
                self.log(T("launchers.netmarble.launcher.launch_rf_clients_open", v=len(clients())))
            if idx == 1 and 2 not in want:
                break
            if idx == 1 and not self.switch_account(lh, cur, (382, 792), lambda: self.rf_acc(lh)):
                break
        t2 = time.time()
        while time.time() - t2 < 60 and len(clients()) < need:
            self.dismiss_dialog("финал RF")
            self.log.sleep(1)
        self.log(T("launchers.netmarble.launcher.launch_rf_clients_in_total", v=len(clients())))
        return len(clients()) >= need

    def rf_launch_checked(self, lh, key, clients, save_map, quick=False):
        """Launching an RF account with a check for "another application patch" (the "Check" button closes the window - we launch again)."""
        g = self.games["rf"]
        no_win = 0
        vprev = self.other_clients("vampir")
        if not self.vram_ok(f"RF {key}"):
            return False
        for att in range(1, 21):
            prev = set(clients())
            self.dismiss_dialog("перед запуском RF " + key)
            self.win.activate(lh)
            self.lclick(lh, 225, 888)
            self.log(T("launchers.netmarble.rf_pressed", key=key, rep=T("launchers.netmarble.retry_n", att=att) if att > 1 else ''))
            self.log.sleep(2.5)
            dlg = self.dismiss_dialog("после запуска RF " + key)
            h = 0
            t1 = time.time()
            while time.time() - t1 < 45 and not h:
                new = [w for w in clients() if w not in prev]
                if new:
                    h = new[0]
                    break
                if self.other_clients("vampir") - vprev:
                    self.log(T("launchers.netmarble.launcher.launch_rf_the_launcher_opened"), level="warn")
                    return "wrong"
                if dlg and time.time() - t1 > 8:
                    # "Game launched" and no new window: this RF account was already open
                    self.log(T("launchers.netmarble.launcher.launch_rf_is_already_launched", key=key))
                    return True
                self.dismiss_dialog("ожидание окна RF " + key)
                self.log.sleep(1)
            if not h:
                no_win += 1
                if no_win >= 3:
                    self.log(T("launchers.netmarble.launcher.launch_rf_the_window_did", key=key, no_win=no_win), level="error")
                    return False
                self.log(T("launchers.netmarble.launcher.launch_rf_window_updating", key=key), level="warn")
                self.log.sleep(5)
                continue
            save_map("rf", key, h)
            if quick:
                self.log(T("launchers.netmarble.launcher.launch_rf_the_window_appeared", key=key, v=int(time.time() - t1)))
                return True
            # 09.12: the first window takes the patch («Начать загрузку») and reaches the login screen - only then the second one
            st = self.patch_gate("rf", h, key, t1)
            if st in ("ok", ""):
                self.log(T("launchers.netmarble.rf_loading", key=key, what=T("launchers.netmarble.loading_ok") if st else T("launchers.netmarble.loading_unknown"), secs=int(time.time() - t1)))
                return True
            if st == "patch":
                self.log(T("launchers.netmarble.launcher.launch_rf_the_launcher_is", key=key), level="warn")
                self.win.activate(h)
                _, cpos = g.frame(self.win, h)
                self.inp.click(*cpos(1288, 911))
                t3 = time.time()
                while time.time() - t3 < 10 and self.win.exists(h):
                    self.log.sleep(0.5)
                if self.win.exists(h):
                    self.win.close(h)
                    self.log.sleep(2)
                # 09.12: the launcher was patching for an hour - every repeat met the same screen. Postpone the game
                pp = ((g.states.get("rf_patch") or {}).get("steps") or [{}])[0].get("postpone") or {}
                if pp.get("why"):
                    raise GameUpdating(pp.get("min", 30), pp["why"])
            else:
                self.log(T("launchers.netmarble.launcher.launch_rf_the_window_closed", key=key), level="warn")
            self.log.sleep(20)
        self.log(T("launchers.netmarble.launcher.launch_rf_never_started_in", key=key), level="error")
        return False

    # ---------- the first window takes the patch, the next one waits (09.12) ----------
    def _win_text(self, scr, h):
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return ""
        from core import vision
        x, y, w, hh = self.win.rect(h)
        return vision.norm_text(" | ".join(l["text"] for l in ocr.read(scr.pil(x, y, w, hh))))

    def patch_gate(self, gid, h, key, t_launch=None):
        """09.12: on a patch day RF / Vampir ask for the patch in the window that opened FIRST; a second window launched meanwhile
                breaks both ("patch of another application", "cannot start the game during the patch install" - the window closes).
                So before the next launch the first window is brought past the patch: the "download" button is pressed and we wait
                for a "patch is behind" screen (game.yaml patch_gate.ready). Returns "ok", "closed", "patch" (another window /
                the launcher is patching) or "" (nothing recognised - as before, we go on)."""
        g = self.games[gid]
        pg = g.d.get("patch_gate") or {}
        rx = {k: re.compile(pg[k], re.I) for k in ("ask", "busy", "conflict") if pg.get(k)}
        t0 = t_launch or time.time()
        limit = float(pg.get("max_min", 25)) * 60
        clicks, last_click, ok_since, said = 0, 0.0, None, 0.0
        while True:
            self.log.check_stop()
            el = time.time() - t0
            if not self.win.exists(h):
                return "closed"
            g.normalize(self.win, h)
            scr = self.grab()
            txt = self._win_text(scr, h)
            progress = re.search(r"\d\s*%", txt)
            if "ask" in rx and rx["ask"].search(txt) and not (clicks and progress):
                # the title may stay during the download: with a percentage on the screen we only wait (a second press
                # could hit "cancel / pause" of the progress panel)
                ok_since = None
                if time.time() - last_click > 20:
                    if clicks >= 4:
                        raise GameUpdating(30, T("launchers.netmarble.patch_first_stuck", game=g.title, key=key))
                    self.win.activate(h)
                    _, cpos = g.frame(self.win, h)
                    self.inp.click(*cpos(*pg["click"]))
                    clicks += 1
                    last_click = time.time()
                    self.log(T("launchers.netmarble.patch_first_click", game=g.title, key=key), level="warn")
            elif "conflict" in rx and rx["conflict"].search(txt):
                return "patch"
            else:
                n, _ = g.detect(scr, self.win, h, pg.get("ready") or None)
                busy = "busy" in rx and rx["busy"].search(txt)
                if n and not busy:
                    ok_since = ok_since or time.time()
                    if time.time() - ok_since >= 4:
                        if clicks:
                            self.log(T("launchers.netmarble.patch_first_done", game=g.title, key=key, secs=int(el)))
                        return "ok"
                else:
                    ok_since = None
                    if not clicks and (el > 180 or (not busy and el > 120)):
                        return ""                    # no patch asked: the old behaviour (the game run decides), never a long wait
            if el > limit:
                raise GameUpdating(30, T("launchers.netmarble.patch_first_timeout", game=g.title, key=key, min=int(limit // 60)))
            if clicks and time.time() - said > 60:
                said = time.time()
                self.log(T("launchers.netmarble.patch_first_wait", game=g.title, key=key, min=int(el // 60)))
            self.log.sleep(2)

    # ---------- Netmarble: Vampir ----------
    def launch_vampir(self, clients, save_map, want=(1, 2), need=None, names=None):
        need = need or len(want)
        if len(clients()) >= need:
            self.log(T("launchers.netmarble.launcher.launch_the_needed_vampir_clients"))
            return True
        lh = self.find_launcher(NETMARBLE_EXE, 800, 500, 60, NETMARBLE_PATH)
        if not lh:
            self.log(T("launchers.netmarble.launcher.launch_the_netmarble_launcher_window"), level="error")
            return False
        self.settle_launcher(lh)
        self.win.activate(lh)
        self.log.sleep(0.8)
        for i, (x, y, ms) in enumerate([(43, 28, 3.5), (221, 454, 3.0)], 1):
            self.dismiss_dialog("перед навигацией")
            self.win.activate(lh)
            self.lclick(lh, x, y)
            self.log(T("launchers.netmarble.launcher.launch_launcher_navigation", x=x, y=y))
            self.nav_wait(lh, i, ms)
        t3 = time.time()
        while time.time() - t3 < 30 and not self.cur_acc_vampir():
            self.log.sleep(0.7)
        if names:
            return self._launch_vampir_named(lh, clients, save_map, want, need, names)
        done = set()
        for idx in (1, 2):
            cur = self.cur_acc_vampir()
            key = cur or f"акк{idx}"
            self.log(T("launchers.netmarble.account", key=key, off='' if idx in want else T("launchers.netmarble.disabled_in_app")))
            if key not in done and idx in want:
                if not self.vram_ok(f"Vampir {key}"):
                    break
                before = len(clients())
                prev = set(clients())
                self.dismiss_dialog("перед запуском " + key)
                self.win.activate(lh)
                self.lclick(lh, 265, 891)
                self.log(T("launchers.netmarble.launcher.launch_pressed_for", key=key))
                self.log.sleep(2.5)
                self.dismiss_dialog("после запуска " + key)
                t1 = time.time()
                while time.time() - t1 < 45 and len(clients()) <= before:
                    self.dismiss_dialog("ожидание окна " + key)
                    self.log.sleep(1)
                done.add(key)
                for w in clients():
                    if w not in prev:
                        save_map("vampir", key, w)
                        if idx == 1 and 2 in want:
                            self._vampir_gate(w, key)
                        break
                self.log(T("launchers.netmarble.launcher.launch_clients_open", v=len(clients())))
            if idx == 1 and 2 not in want:
                break
            if idx == 1 and not self.switch_account(lh, cur, (383, 799), self.cur_acc_vampir):
                break
        t2 = time.time()
        while time.time() - t2 < 60 and len(clients()) < need:
            self.dismiss_dialog("финал")
            self.log.sleep(1)
        self.log(T("launchers.netmarble.launcher.launch_clients_in_total", v=len(clients())))
        return len(clients()) >= need

    def _vampir_gate(self, w, key):
        """The next Vampir window only after this one is past «Загрузить» (patch_gate)."""
        if self.patch_gate("vampir", w, key) == "patch":
            raise GameUpdating(30, T("launchers.netmarble.patch_other", game="Vampir", key=key))

    def _launch_vampir_named(self, lh, clients, save_map, want, need, names):
        """05.12: launching Vampir by the profile NICK. Before, the profile was determined by order (first/second), and when the nick anchor in
                the launcher was not recognised, the agent switched "blindly" and launched the wrong account (one profile instead of the other).
                Here "Launch game" is pressed only when exactly the needed nick is recognised in the launcher; failed - we do not launch."""
        from core.cycle import nick_key
        for slot in sorted(want):
            nick = names.get(slot) or ""
            tkey = nick_key(nick)
            ok = False
            for att in range(1, 4):
                cur = self.cur_acc_vampir()
                if cur and nick_key(cur) == tkey:
                    ok = True
                    break
                self.log(T('launchers.netmarble.launcher.launch_the_launcher_shows_is', v=cur or T("launchers.netmarble.unidentified"), nick=nick, att=att))
                self.dismiss_dialog("перед переключением")
                self.win.activate(lh)
                # profile icons in the launcher: the selected one is expanded into a row with the nick, the second is an icon beside it. Profile 1 on the left (58,799),
                # profile 2 on the right (383,799); a click on the expanded row of the selected profile is harmless (05.12: the former click
                # always at (383,799) from the "profile 2 selected" state landed on its own row and changed nothing)
                self.lclick(lh, *((58, 799) if slot == 1 else (383, 799)))
                t5 = time.time()
                while time.time() - t5 < 7:
                    self.log.sleep(0.3)
                    now = self.cur_acc_vampir()
                    if now and now != cur:
                        break
                self.log.sleep(0.8)
                self.dismiss_dialog("после переключения")
            if not ok:
                self.log(T("launchers.netmarble.launcher.launch_could_not_select_the", nick=nick),
                         level="warn")
                continue
            if not self.vram_ok(f"Vampir {nick}"):
                break
            before = len(clients())
            prev = set(clients())
            self.dismiss_dialog("перед запуском " + nick)
            self.win.activate(lh)
            self.lclick(lh, 265, 891)
            self.log(T("launchers.netmarble.launcher.launch_pressed_for", key=nick))
            self.log.sleep(2.5)
            self.dismiss_dialog("после запуска " + nick)
            t1 = time.time()
            while time.time() - t1 < 45 and len(clients()) <= before:
                self.dismiss_dialog("ожидание окна " + nick)
                self.log.sleep(1)
            for w in clients():
                if w not in prev:
                    save_map("vampir", cur, w)
                    if slot != max(want):
                        self._vampir_gate(w, nick)
                    break
            self.log(T("launchers.netmarble.launcher.launch_clients_open", v=len(clients())))
        t2 = time.time()
        while time.time() - t2 < 60 and len(clients()) < need:
            self.dismiss_dialog("финал")
            self.log.sleep(1)
        self.log(T("launchers.netmarble.launcher.launch_clients_in_total", v=len(clients())))
        return len(clients()) >= need
