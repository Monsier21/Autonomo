"""Scenarios: a full cycle of three games, a smart check (watchdog), starting the diamond reading."""
from autonomo.i18n import T  # noqa: E402
import configparser
import contextlib
import json
import re
import os
from urllib.parse import urlencode

import numpy as np
import subprocess
import time

from . import vision
from .engine import ClientRun, GameDef
from .launchers import NETMARBLE_EXE, Launchers
from plugins.launchers.netmarble.launcher import NETMARBLE_PROCS
from plugins.launchers.purple.launcher import PURPLE_EXE, PURPLE_PROCS

from .layout import GAMES          # games = plugins/<game> folders with layout.yaml (order - order)

from .shared import nick_key, _LOOK   # noqa: F401  (a single definition for all runs - core/shared.py)
from .errors import GameTimeout, GameUpdating, Stopped
from plugins.l2m.runner import L2MRunnerMixin
from plugins.vampir.runner import VampirRunnerMixin
from plugins.rf.diamonds import RFDiamondsMixin
from plugins.vampir.diamonds import VampirDiamondsMixin
from plugins.launchers.purple.launcher import profiles_from_cfg


class Context:
    """Everything the engine needs: windows, mouse, screen snapshot, OCR, journal, reaction to an unknown screen."""

    def __init__(self, win, inp, log, ocr, notify):
        self.win, self.inp, self.log, self.ocr = win, inp, log, ocr
        self.notify = notify             # function (text, photo) -> sending to Telegram
        self.unknown_sent = set()
        self.ai_unknown = None           # AI operator for unfamiliar screens: (game, client, window, snapshot) -> did it do anything
        from .pace import Pace
        self.pace = Pace(self.grab, log, log.sleep)   # window response: "pressed -> made sure" in all runs

    def grab(self):
        return vision.grab()

    def on_unknown(self, game, c, shot, txt):
        key = (game.id if game else "launcher", c)
        if key in self.unknown_sent:
            return
        self.unknown_sent.add(key)
        title = game.title if game else "лаунчер"
        self.notify(T("cycle.unknown_screen", title=title, client=T("cycle.client_suffix", c=c) if c else '', text=T("cycle.screen_text", txt=txt[:300]) if txt else ''), shot)


class Runner(L2MRunnerMixin, VampirRunnerMixin, RFDiamondsMixin, VampirDiamondsMixin):
    # offline farming (overridden by the agent): defaults at class level
    watch_all = None
    is_off = staticmethod(lambda g, n: False)
    offline_lines = staticmethod(lambda: [])

    def __init__(self, base, ctx, cfg):
        self.base = base
        self.ctx = ctx
        self.log = ctx.log
        self.win = ctx.win
        self.cfg = cfg
        self.games = {g: GameDef(os.path.join(base, "plugins", g, "game.yaml")) for g in GAMES}
        self.launch = Launchers(ctx, vision.load_anchors(os.path.join(base, "plugins", "launchers", "anchors")), self.games)
        # switch: the agent does not touch the Purple account menus (profile change, launching profile-2 accounts)
        self.launch.pu_switch_on = cfg.get("purple", "switch_profiles", fallback="off").strip().lower() in ("on", "1", "yes")
        self.launch.PU_PROFILES = profiles_from_cfg(cfg)       # Purple profiles - only from config.ini, they are not in the code
        if self.launch.pu_switch_on and len(self.launch.PU_PROFILES) < 2:
            self.log(T("cycle.purple_switch_profiles_on_but"),
                     level="warn")
            self.launch.pu_switch_on = False
        # all L2M accounts in the gear of one Purple account (NickName): launch by rows, without changing the profile
        self.launch.rows_mode = cfg.get("purple", "rows_mode", fallback="on").strip().lower() in ("on", "1", "yes")
        if self.launch.rows_mode and 1 not in self.launch.PU_PROFILES:
            self.log(T("cycle.purple_config_ini_purple_has"), level="warn")
        # order of L2M characters for launches and checks (top to bottom)
        self.l2m_order = [x.strip() for x in cfg.get("l2m", "characters", fallback=cfg.get("l2m", "order", fallback="")).split(",") if x.strip()]
        self.launch.l2m_order = self.l2m_order
        try:
            self.launch.launch_ahead = int(cfg.get("purple", "launch_ahead", fallback="1").strip() or 1)
        except ValueError:
            self.launch.launch_ahead = 1
        self.launch.notify = ctx.notify
        # launch with an eye on video memory: the next window only if at least min_free_vram_mb is free
        from .resources import VramGate
        self.launch.vram_gate = VramGate(self.log, ctx.notify, cfg.getint("resources", "min_free_vram_mb", fallback=1500),
                                         cfg.getint("resources", "vram_wait_sec", fallback=180), park=self.park_idle)
        self.launch.vram_gate.took_file = os.path.join(base, "vram_took.json")
        self.launch.accounts = lambda: (getattr(self, "registry_rows", lambda: [])() or [])
        self.maintenance = lambda g: None     # the Scout puts here "is maintenance of game g going now"
        self.on_postpone = lambda g, minutes, why: None   # the Scout: a patch/closed server seen at launch -> a window like maintenance
        self.slots = lambda g: [1, 2]         # account registry: which launcher profiles (1, 2) are enabled
        self.watch = lambda g: []             # registry: "I open it myself" nicks - the agent does not launch them but handles them the same way
        self.watch_all = None                 # the same ignoring offline farming (for diamond goals: numbers do not shift)
        self.is_off = lambda g, n: False      # offline farming: the window is closed on purpose - do not open, do not read, not a failure
        self.offline_lines = lambda: []       # lines "💤 ... offline until" for the summaries
        self.diamonds_app = lambda *a: None   # agent: marks of the app's "Update diamonds" button (pending / done)
        self.slot_name = lambda g, c: None    # registry: the account nick of profile c
        self.map_file = cfg.get("paths", "clients_map", fallback=os.path.join(base, "clients_map.ini"))

    # ---------- client windows ----------
    def plugin(self, g):
        """Game plugin (plugins/<game>/plugin.py) - through it the Runner does whatever is specific to each game."""
        from autonomo.plugins import get
        p = get(g, log=getattr(self, "log", None))
        if p is None:
            raise RuntimeError(f"нет плагина игры {g}")
        return p

    def win_nick(self, g, h):
        """Nick from the window title (Vampir: "VAMPIR - Nick", L2M: "Lineage2M l Nick"); RF has no nick in the title."""
        return self.plugin(g).nick_from_title(self.win.title(h)) or ""

    def order_key(self, g, nick):
        """Position of the nick in the character order (for L2M - [l2m] characters in config.ini); unknown ones go last."""
        order = getattr(self, "l2m_order", None)
        if not self.plugin(g).ordered_by_nick or not order:
            return 0
        from .launchers import Launchers
        c = Launchers.canon(None, nick, order) if nick else ""
        return order.index(c) if c in order else 99

    def watch_windows(self, g, all_=False):
        """[(nick, window or 0)] for the "I open it myself" accounts of this game (all_ - including those in offline farming)."""
        src = self.watch_all if all_ and self.watch_all else self.watch
        names = sorted(src(g), key=lambda n: self.order_key(g, n))
        if not names:
            return []
        ws = self.raw_clients(g)
        keys = {h: nick_key(self.win_nick(g, h)) for h in ws}
        out, used = [], set()
        for n in names:
            k = nick_key(n)
            h = next((w for w in ws if w not in used and keys[w] and keys[w] == k), 0)
            if h:
                used.add(h)
            out.append((n, h))
        return out

    def clients(self, g):
        """Windows the agent controls itself (launch, profiles 1-2): all windows of the game except the "I open it myself" ones."""
        ws = self.raw_clients(g)
        mine = {h for _, h in self.watch_windows(g) if h}
        return [h for h in ws if h not in mine]

    def watch_pass(self, g):
        """Full cycle for "I open it myself" windows: bring each to farming. [(nick, ok, seconds, reason)]."""
        out = []
        plug = self.plugin(g)
        if plug.can_launch_missing(self):
            miss = [n for n, h in self.watch_windows(g) if not h]
            if miss:
                plug.launch_missing(self, miss, "полный цикл")
        for i, (n, h) in enumerate(self.watch_windows(g), 3):
            if not h:
                out.append((n, False, 0, "окно не открылось" if plug.can_launch_missing(self) else "окно не открыто - откройте вручную"))
                continue
            t = time.time()
            ok, r = self.run_client(g, h, i)
            out.append((n, ok, int(time.time() - t), "" if ok else r.fail_reason))
            self.log(T('cycle.in_s', title=self.games[g].title, n=n, watch_label=plug.watch_label, v=T("common.done_caps") if ok else T("common.failed_caps"), v2=int(time.time() - t)))
        return out

    def raw_clients(self, g):
        gd = self.games[g].d
        if gd.get("title_prefix"):
            return self.win.windows_of(title_prefix=gd["title_prefix"], skip_exes=tuple(gd.get("skip_exes", [])),
                                       only_exe=gd.get("exe"))
        return self.win.windows_of(exe_name=gd["exe"])

    def ordered(self, g):
        return sorted(self.clients(g), key=lambda h: (self.win.proc_start(h), h))

    def get_win(self, g, c, exclude=(), single=False):
        ws = [h for h in self.ordered(g) if h not in exclude]
        if self.plugin(g).ordered_by_nick:
            # L2M: the window of profile c - by the nick in the title (after a restart the window order changes)
            try:
                nk = self.slot_name(g, c)
            except Exception:
                nk = None
            if nk:
                h = next((w for w in self.raw_clients(g) if w not in exclude
                          and nick_key(self.win_nick(g, w)) == nick_key(nk)), 0)
                if h:
                    return h
                # no window with this nick: we may take only a window WITHOUT a nick (not in the world yet) - but never
                # the window of another character (before, a new account without a nick turned another into "client 1" and that one got lost)
                return next((w for w in ws if not self.win_nick(g, w).strip()), 0)
        titles = self.games[g].d.get("titles")
        if titles:
            for h in ws:
                if titles[c - 1] in self.win.title(h):
                    return h
        if exclude or single:       # the only enabled account - take the first window found
            return ws[0] if ws else 0
        return ws[c - 1] if c <= len(ws) else 0

    def save_map(self, g, key, h):
        """The "account -> window" map for reading diamonds in v1 (RF windows have identical titles)."""
        if not h or not key or key.startswith("акк"):
            return
        try:
            cp = configparser.ConfigParser()
            cp.optionxform = str
            enc = "ascii"
            if os.path.exists(self.map_file):
                with open(self.map_file, "rb") as fb:
                    head = fb.read(3)
                # v1 (AutoHotkey) writes this file in UTF-16 - read and write in the same encoding
                enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig" if head == b"\xef\xbb\xbf" else "utf-8")
                cp.read(self.map_file, encoding=enc)
            sec = self.games[g].exe.lower()
            if not cp.has_section(sec):
                cp.add_section(sec)
            cp.set(sec, key.lower(), f"{h},{self.win.pid(h)}")
            with open(self.map_file, "w", encoding=("utf-16" if enc == "utf-16" else "ascii"), errors="ignore") as f:
                cp.write(f, space_around_delimiters=False)
            self.log(T("cycle.window_map_window", key=key, h=h))
        except Exception as e:
            self.log(T("cycle.window_map_not_written", e=e), level="warn")

    # ---------- close the launchers after launching the games ----------
    # (key in launchers_close.json, process names, launcher id; the launcher's games - by plugin.launcher)
    LAUNCHERS = ((NETMARBLE_EXE, NETMARBLE_PROCS, "netmarble"), (PURPLE_EXE, PURPLE_PROCS, "purple"))

    def close_launchers(self):
        """Launchers are needed only to start the games: after launching we close them (less memory and video card load).
                Safe: if closing a launcher suddenly closed the game windows too - we never close that launcher again."""
        if self.cfg.get("launchers", "close_after", fallback="on") == "off":
            return
        import psutil
        path = os.path.join(self.base, "launchers_close.json")
        try:
            with open(path, encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
        for key, names, lid in self.LAUNCHERS:
            games = [g for g in GAMES if self.plugin(g).launcher == lid]
            if state.get(key) == "unsafe":
                continue
            procs = [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in names]
            if not procs:
                continue
            before = {g: set(self.clients(g)) for g in games}
            try:
                for p in procs:
                    p.terminate()
            except psutil.AccessDenied:
                self.log(T("cycle.launcher_no_rights_to_close", key=key), level="warn")
                continue
            except psutil.NoSuchProcess:
                pass
            self.log.sleep(12)
            lost = [g for g in games if before[g] - set(self.clients(g))]
            if lost:
                state[key] = "unsafe"
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(state, f)
                msg = (f"⚠️ Закрытие лаунчера {key} закрыло и окна {', '.join(self.short(g) for g in lost)}. "
                       "Больше этот лаунчер не закрываю; окна сейчас подниму проверкой.")
                self.log(msg, level="warn")
                self.ctx.notify(msg, None)
                self.launch_lost = True
            else:
                self.log(T("cycle.launcher_closed_the_game_windows", key=key))

    def launch_game(self, g, want=(1, 2), need=None, names=None):
        """Launch the game windows with its launcher (the game plugin knows which one and how)."""
        self.launched = True
        return self.plugin(g).launch(self, want, need, names)

    def closed_profile_slots(self, g, want, ws, missing):
        """Which of the profiles want (slots) have no window: by the profile nick and the titles of open windows ws. -> ([slots], {slot: nick});
                empty if the nicks were not determined or the count did not match missing (then the launch goes the old way, by window count)."""
        open_keys = {nick_key(self.acc_name(g, h)) for h in ws}
        names = {sl: self.slot_name(g, sl) for sl in want}
        miss = [sl for sl in want if names[sl] and nick_key(names[sl]) not in open_keys]
        if all(names.values()) and len(miss) == missing:
            return miss, names
        return [], names

    def launch_closed(self, g, slots_by_nick, why):
        """RF / Vampir: launch CLOSED accounts from the launcher on command (app, tray); open windows are not touched.
                slots_by_nick: {nick: profile 1|2}. The new window is brought to farming at once (as in the full cycle). Returns the nicks
                whose window did not appear."""
        before = set(self.raw_clients(g))
        want = sorted(set(slots_by_nick.values()))
        self.log(T("cycle.launching_the_closed_accounts_from", title=self.games[g].title, why=why, v=', '.join(slots_by_nick)))
        try:
            self.launch_game(g, want, need=len(self.clients(g)) + len(want),
                             names={sl: n for n, sl in slots_by_nick.items()})
        except GameUpdating as e:
            self.postpone_game(g, e)
            return list(slots_by_nick)
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("cycle.launching_from_the_launcher_failed", title=self.games[g].title, why=why, e=e), level="error")
        new = [h for h in self.raw_clients(g) if h not in before]
        done = set()
        for h in new:
            nm = nick_key(self.acc_name(g, h))
            c = next((sl for n, sl in slots_by_nick.items() if nick_key(n) == nm), None)
            if c is None and len(new) == 1 and len(slots_by_nick) == 1:
                c = next(iter(slots_by_nick.values()))
            if c is None:
                continue
            try:
                self.run_client(g, h, c)
            except GameUpdating as e:
                self.postpone_game(g, e)
                break
            done.add(c)
        return [n for n, sl in slots_by_nick.items() if sl not in done]

    # ---------- window: wake / minimise (one place for all runs) ----------

    def wake(self, g, h, force=False):
        """Window to the foreground and into place; asleep (dark screen) - a drag across the centre and wait for the picture.
                Used by diamond reading, the Collector and the checks."""
        from . import l2m_diamonds as L2
        was_min = self.win.is_min(h)
        self.win.activate(h)
        if was_min:
            self.settle_restored(h)                  # the window was minimised: wait until it stops lagging, and only then work
        self.log.sleep(0.4)
        self.games[g].normalize(self.win, h)
        x, y, w, hh = self.win.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if not force and (a is None or not L2.asleep(a)):
            return False
        plug = self.plugin(g)
        plug.on_wake_asleep(self, h)                 # L2M: the saving screen shows whether the schedule was running
        cx, cy = x + w // 2, y + hh // 2
        self.ctx.inp.swipe(cx, cy, cx + int(w * plug.wake_swipe), cy, steps=30, dur=0.45)
        t0 = time.time()
        self.log.sleep(0.4)
        k = self.ctx.pace.factor(h) if getattr(self.ctx, "pace", None) else 1.0
        while time.time() - t0 < 3 * k and not force:
            a = self.ctx.grab().crop(x, y, w, hh)
            if a is not None and not L2.asleep(a):
                break
            self.log.sleep(0.2)
        self.log.sleep(2.0 if force else 0.5)
        return True

    def park_games(self):
        """Games whose windows are minimised after work ([windows] minimize in config.ini)."""
        return {x.strip() for x in self.cfg.get("windows", "minimize", fallback="").split(",") if x.strip()}

    def park(self, g, h):
        """Minimise a window that went through all skills and fell asleep (to the taskbar): a minimised window takes no video memory and
                does not load the video card. We do not take focus (SW_SHOWMINNOACTIVE). wake() restores it, waiting for a calm picture.
                True - minimised."""
        if g not in self.park_games() or not self.win.exists(h) or self.win.is_min(h):
            return False
        self.win.minimize(h)
        return True

    def park_idle(self):
        """Free video memory before launching the next window: minimise the windows that are already done (went through run_client)
                but were restored for a check/diamonds. Windows that are still loading are not touched. -> how many were minimised."""
        from .resources import vram_free_mb
        before = vram_free_mb()
        n = 0
        for g in self.park_games():            # a window that is still loading does not exist at this moment: launching goes one at a time
            if g not in self.games:
                continue
            for h in self.raw_clients(g):
                if self.park(g, h):
                    n += 1
        self._vram_diag(n)
        if n:
            self.log(T("cycle.windows_minimised_finished_ones_freeing", n=n))
            self.log.sleep(3)                        # the driver needs time to give back the memory
            after = vram_free_mb()
            if before is not None and after is not None:      # measurement: does a minimised window really give back video memory
                self.log(T("cycle.windows_video_memory_free_mb", before=before, after=after, v=after - before))
        return n

    def _vram_diag(self, parked):
        """Who holds video memory when there is not enough: how many windows are open/minimised and whether the Ollama model sits in video memory.
                Without this it is hard to tell whether minimising will help (01.12: ~570 MB free, and there was nothing to minimise)."""
        try:
            tot = mn = 0
            for g in self.games:
                for h in self.raw_clients(g):
                    tot += 1
                    mn += 1 if self.win.is_min(h) else 0
            ai = ""
            try:
                import json as _j
                import urllib.request as _u
                url = self.cfg.get("ai", "url", fallback="http://localhost:11434").rstrip("/")
                with _u.urlopen(url + "/api/ps", timeout=3) as r:
                    ms = _j.load(r).get("models") or []
                ai = "; Ollama в видеопамяти: " + (", ".join(f"{m.get('name')} {int(m.get('size_vram', 0)) // 2**20} МБ" for m in ms) or "нет")
            except (OSError, ValueError):
                ai = "; Ollama: не ответила"
            self.log(T("cycle.resources_game_windows_of_them", tot=tot, mn=mn, parked=parked, ai=ai))
        except (OSError, AttributeError, TypeError, ValueError, KeyError):
            pass

    def settle_restored(self, h):
        """A just-restored window draws the old/black picture and lags for ~1-3 s: wait for a calm picture (longer if the game
                lags) so as not to click an unfinished screen."""
        t0 = time.time()
        pace = getattr(self.ctx, "pace", None)
        if pace:
            limit = min(12.0, 5.0 * pace.factor(h))
            while time.time() - t0 < limit:          # stable is limited to 2 s - after restoring we wait longer, in rounds
                if pace.stable(self.win.rect(h), h, timeout=2.0):
                    break
        else:
            self.log.sleep(2.0)
        dt = time.time() - t0
        if dt > 3:
            self.log(T("cycle.window_calmed_down_in_s", h=h, dt=dt))

    def park_all(self):
        """After a run - minimise the game windows from [windows] minimize. Before any action the agent restores the window (wake /
                win.activate). One place, called after each run."""
        n = 0
        for g in self.park_games():
            if g not in self.games:
                continue
            for h in self.raw_clients(g):
                if self.park(g, h):
                    n += 1
        if n:
            self.log(T("cycle.game_windows_are_minimised_less", n=n))

    def _target(self, h):
        """Clicks inside the block are checked against window h (input.target); a fake input without it - no check."""
        t = getattr(self.ctx.inp, "target", None)
        return t(h) if t else contextlib.nullcontext()

    def run_client(self, g, h, c):
        self.log.ctx = {"game": g, "client": c}
        try:
            with self._target(h):
                plug = self.plugin(g)
                plug.before_run_client(self, h)          # L2M: the window sleeps (saving screen) - wake it first
                r = ClientRun(self.games[g], h, c, self.ctx)
                ok = r.run()
                if ok:
                    self.diamond_inline(g, h)            # full cycle: the window is awake - read the diamonds at once
                if ok:
                    plug.after_run_client(self, h)       # L2M: saving mode right away
                if ok:
                    self.__dict__.setdefault("_done_wins", set()).add(h)
                    self.park(g, h)                      # went through the skills and sleeps - minimise (video memory for the next windows)
                return ok, r
        finally:
            self.log.ctx = {}

    def diamond_inline(self, g, h):
        """During the full cycle: the window has just reached farming - read its diamonds at once, without a separate
                pass with a second wake-up. L2M is not asleep yet (read without waking and falls asleep afterwards),
                RF/Vampir are woken once and go back to power saving at once. Not read - the end of the cycle will finish it."""
        st = getattr(self, "_dia", None)
        if not st or st.get("busy"):
            return
        st["busy"] = True
        try:
            for idx, game, nick, exe, match, kind in st["targets"]:
                if kind != g or idx in st["done"] or self.is_off(kind, nick):
                    continue
                if self.target_window(kind, match, nick) != h:
                    continue
                plug = self.plugin(kind)
                line = plug.read_diamonds(self, idx, game, nick, h, inline=True)
                good = "отправлено:" in line or "проба:" in line or "отложено:" in line
                if not good and "НЕ РАСПОЗНАНО" in line and plug.diamonds_defer_unseen_inline:
                    self.log(T("cycle.diamonds_not_visible_during_the", game=game, nick=nick))
                    return
                self.log(T("cycle.line_during_cycle", line=line.replace(' | ', ' ').split(' {"')[0]), level="info" if good else "warn")
                if good:
                    st["done"][idx] = line
                if plug.diamonds_settle_after_inline:
                    self.settle_window(kind, h, fresh=True)
                return
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("cycle.diamonds_during_the_cycle_i", g=g, e=e), level="warn")
        finally:
            st["busy"] = False

    # ---------- full cycle of one game ----------
    def game_full(self, g):
        gd = self.games[g]
        want = list(self.slots(g))
        single = len(want) == 1
        status = {c: False for c in want}
        last_fail = None
        self.info = getattr(self, "info", {})
        self.info[g] = {}
        for att in (1, 2, 3):
            self.log(T("cycle.attempt_of_3", title=gd.title, att=att))
            if not self.launch_game(g, want):
                self.log(T("cycle.fewer_windows_than_needed_continuing", title=gd.title), level="warn")
            used, hmap = [], {}
            if self.plugin(g).windows_appear_late:   # L2M windows appear not at once
                t0 = time.time()
                while time.time() - t0 < 120 and len(self.clients(g)) < 1:
                    self.log.sleep(1.5)
            for c in want:
                h = self.get_win(g, c, exclude=used if c == 2 and self.plugin(g).second_window_distinct else (), single=single)
                if c == 2 and h in used:
                    h = 0
                if not h:
                    self.log(T("cycle.client_window_not_found", title=gd.title, c=c), level="error")
                    status[c] = False
                    continue
                used.append(h)
                hmap[c] = h
                t = time.time()
                ok, r = self.run_client(g, h, c)
                status[c] = ok
                if not ok:
                    last_fail = r
                self.info[g][c] = (self.acc_name(g, h), ok, int(time.time() - t), att, "" if ok else r.fail_reason)
                self.log(T("cycle.client_ready" if ok else "cycle.client_failed", title=gd.title, client_no=c, secs=int(time.time() - t), att=att))
            if all(status.values()):
                break
            if att == 3:
                break
            ok_wins = [hmap[c] for c in want if status[c] and hmap.get(c)]
            for c in want:
                if not status[c]:
                    h = self.get_win(g, c, exclude=ok_wins, single=single)
                    if h in ok_wins:
                        h = 0
                    if h:
                        self.log(T("cycle.restart_closing_client", title=gd.title, c=c))
                        self.win.kill_process_of(h)
                        self.log.sleep(3)
            self.log.sleep(8)
            status = {c: False for c in want}
        return status, last_fail

    # ---------- full cycle of three games ----------
    def games_sequence(self):
        """Game order in the full cycle: from the scenario builder ("Morning"), otherwise RF, Vampir, Lineage2M; missing ones go last."""
        order = [g for g in (getattr(self, "order_games", None) or []) if g in GAMES]
        return order + [g for g in GAMES if g not in order]

    def full_cycle(self, only=None, source="вручную", diamonds=True):
        self.log.cleanup()
        t_all = time.time()
        self.log(T("cycle.full_cycle_start", source=source, only=T("cycle.only_suffix", only=only) if only else ''))
        self._dia, self._dia_done = None, {}
        if not only:
            try:
                self.sync_diamond_targets()
                self._dia = {"targets": self.diamond_targets(), "done": {}, "busy": False}
            except Exception as e:
                self.log(T("cycle.diamonds_during_the_cycle_are", e=e), level="warn")
        summary, ready, total, fails = [], 0, 0, []
        for g in self.games_sequence():
            if only and only != g:
                continue
            if g in getattr(self, "skip_games", ()):
                self.log(T("cycle.switched_off_in_the_scenario", title=self.games[g].title))
                summary.append(f"⏸ {self.short(g)}: выключена в сценарии")
                continue
            want = list(self.slots(g))
            nwatch = len(list(self.watch(g)))
            if not want and not nwatch:
                self.log(T("cycle.all_accounts_are_off_in", title=self.games[g].title))
                summary.append(f"⏸ {self.short(g)}: все аккаунты выключены или в офлайн-каче")
                continue
            mw = self.maintenance(g)
            if mw:
                self.log(T("cycle.maintenance_until_skipping", title=self.games[g].title, v=time.strftime('%H:%M', time.localtime(mw['end']))))
                summary.append(f"🛠 {self.short(g)}: техработы до {time.strftime('%H:%M', time.localtime(mw['end']))}, пропущено "
                               "(после окончания запущу проверку)")
                total += len(want) + nwatch
                continue
            # limit per game, min (config.ini [cycle] limit_rf / limit_vampir / limit_l2m; 0 - no limit). By the journals
            # 02-04.12: RF and Vampir normally take 1-3 min (a hung Vampir on 04.12 ate 20 min), L2M with 9 windows 20-23 min
            dflt = self.plugin(g).cycle_limit_min
            try:
                limit = int(self.cfg.get("cycle", f"limit_{g}", fallback=str(dflt)))
            except (ValueError, TypeError, AttributeError):
                limit = dflt
            self.log.deadline = time.time() + limit * 60 if limit > 0 else None      # time limit per game
            try:
                st, lf = self.game_full(g) if want else ({}, None)
            except GameUpdating as e:
                self.log.deadline = None
                summary.append(self.postpone_game(g, e))
                total += len(want) + nwatch
                continue
            except GameTimeout:
                self.log(T("cycle.did_not_fit_in_min", title=self.games[g].title, limit=limit),
                         level="error")
                st, lf = {c: False for c in want}, None
                self.info[g] = {c: (self.slot_name(g, c) or f"клиент {c}", False, limit * 60, 3,
                                    f"лимит времени {limit} мин") for c in want}
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                self.log(T("cycle.error_in_game", g=g, e=e), level="error")
                st, lf = {c: False for c in want}, None
            finally:
                self.log.deadline = None
            total += len(want)
            ready += sum(1 for v in st.values() if v)
            parts, n_ok, n_all = [], 0, 0
            for c in want:
                nm, ok, secs, att, why = self.info.get(g, {}).get(c, (f"клиент {c}", False, 0, 3, "окно не найдено"))
                n_all += 1
                n_ok += 1 if ok else 0
                if not ok:
                    parts.append(f"{nm}: {why}")
            try:
                wp = self.watch_pass(g)
            except GameUpdating as e:
                parts.append(self.postpone_game(g, e))
                wp = []
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                self.log(T("cycle.error_in_the_i_open", g=g, e=e), level="error")
                wp = []
            total += len(wp)
            ready += sum(1 for x in wp if x[1])
            n_all += len(wp)
            n_ok += sum(1 for x in wp if x[1])
            parts += [f"{n}: {why}" for n, ok, secs, why in wp if not ok]
            # one line per game; by names - only what failed
            summary.append(f"{'✅' if n_ok == n_all else '❌'} {self.short(g)} {n_ok}/{n_all}"
                           + ("" if not parts else "\n   " + "\n   ".join(parts)))
            if lf:
                fails.append(lf)
            self.log.sleep(1)
        if self._dia:
            self._dia_done = self._dia["done"]
        self._dia = None
        secs = int(time.time() - t_all)
        text = "\n".join(summary + self.offline_lines())
        self.log(T("cycle.full_cycle_v3_finished_in", secs=secs, ready=ready, total=total))
        head = (f"{'✅' if ready == total else '⚠️'} Полный цикл · {ready}/{total} · {secs // 60} мин {secs % 60:02d} с"
                + ("" if source.startswith("по кнопке") else f"\n{source}"))
        last = fails[-1] if fails else None
        self.ctx.notify(head + "\n\n" + text, last.fail_shot if last else None)
        with open(os.path.join(self.base, "last_run.txt"), "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + text + "\n")
        self.close_launchers()
        if not only and diamonds:
            self.diamonds_after_cycle()
        return ready, total, text

    # ---------- diamond reading targets: "I open it myself" accounts ----------
    AUTO_MARK = "# --- ниже пишет агент v3: аккаунты «открываю сам» (не редактировать вручную) ---"

    def sync_diamond_targets(self):
        """Appends to the first version's diamonds.txt the lines for the "I open it myself" accounts so that their diamonds are read too.
                Its own lines (above the mark) are untouched. The window is found by the nick from the window title (as the game writes it, with letters that may differ from the app),
                and the number goes to the app under the app's nick. The line order is stable - v1's target numbers do not shift."""
        path = os.path.join(os.path.dirname(self.base), "diamonds.txt")
        titles_path = os.path.join(self.base, "diamond_titles.json")
        try:
            with open(path, encoding="utf-8-sig") as f:
                text = f.read()
        except OSError:
            return
        try:
            with open(titles_path, encoding="utf-8") as f:
                seen = json.load(f)
        except (OSError, ValueError):
            seen = {}
        own = text.split(self.AUTO_MARK)[0].rstrip("\n")
        own_keys = {(p[0].strip().lower(), nick_key(p[1])) for p in
                    (ln.split("|") for ln in own.splitlines() if ln.strip() and not ln.lstrip().startswith("#")) if len(p) >= 5}
        lines = []
        for g in GAMES:
            if not self.plugin(g).title_has_nick:
                continue                    # RF has no nick in the window title - such windows cannot be told apart
            gd = self.games[g]
            rows = [r for r in (getattr(self, "registry_rows", lambda: [])() or [])
                    if r.get("slot") == 0 and r.get("enabled", True) and r.get("game")]
            for n, h in self.watch_windows(g, all_=True):
                if h:
                    seen[f"{g}:{n}"] = self.win_nick(g, h)
                title = seen.get(f"{g}:{n}")
                game_name = next((r["game"] for r in rows if r.get("nickname") == n), None)
                if not title or not game_name or (game_name.lower(), nick_key(n)) in own_keys:
                    continue
                lines.append(f"{game_name}|{n}|{gd.exe}|{title}|{g}")
        new = own + "\n" + (("\n" + self.AUTO_MARK + "\n" + "\n".join(sorted(lines)) + "\n") if lines else "")
        if new != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
            self.log(T("cycle.diamonds_targets_updated_accounts_i", v=len(lines)))
        with open(titles_path, "w", encoding="utf-8") as f:
            json.dump(seen, f, ensure_ascii=False)

    def diamond_targets(self):
        """Targets from the first version's diamonds.txt: [(number, game, nick, exe, how to find the window, type)] - the number as v1 counts it."""
        path = os.path.join(os.path.dirname(self.base), "diamonds.txt")
        out = []
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                p = [x.strip() for x in line.split("|")]
                if len(p) < 5:
                    continue
                out.append((len(out) + 1, p[0], p[1], p[2], p[3], p[4]))
        return out

    def map_window(self, kind, nick, ws):
        """The account's window by the launch map (clients_map.ini: nick -> window,pid) - if the window is still alive and the pid is the same."""
        try:
            with open(self.map_file, "rb") as fb:
                head = fb.read(3)
            enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            cp = configparser.ConfigParser()
            cp.read(self.map_file, encoding=enc)
            sec = self.games[kind].exe.lower()
            alive = lambda v: (lambda p: int(p[0]) in ws and (len(p) < 2 or not p[1].strip()
                                                              or str(self.win.pid(int(p[0]))) == p[1].strip()))(v.split(","))
            v = cp.get(sec, nick.lower(), fallback="")
            if v and alive(v):
                return int(v.split(",")[0])
            # 09.12: RF Brinisbar was launched by hand - its window is not in the map, so the agent took it for closed
            # (the "offline" mark stayed, the diamond run skipped it). Only one window is nobody's and only this account
            # has no window - it is this account's window; written to the map
            items = cp.items(sec) if cp.has_section(sec) else []
            owned = {int(x.split(",")[0]) for _, x in items if alive(x)}
            free = [w for w in ws if w not in owned]
            orphans = {k for k, x in items if not alive(x)} | {nick.lower()}
            if len(free) == 1 and orphans == {nick.lower()}:
                self.save_map(kind, nick, free[0])
                return free[0]
        except Exception:
            pass
        return 0

    def target_window(self, kind, match, nick=None):
        """Target window: by the nick in the title, otherwise by the launch map (which window belongs to which account),
                and only if there is nothing - by the launch number (#N). The launch order changes after a client restart,
                so identical titles (RF) cannot be matched by #N alone - the numbers would go to the wrong account."""
        if kind not in self.games:
            return 0
        ws = self.raw_clients(kind)
        num = 0
        for s in match.split(";"):
            s = s.strip()
            if s.startswith("#"):
                num = int(s[1:] or 0)
            elif s:
                h = next((w for w in ws if s in self.win.title(w)), 0)
                if h:
                    return h
        if nick and self.plugin(kind).window_map:
            h = self.map_window(kind, nick, ws)
            if h:
                return h
        own = self.ordered(kind)
        return own[num - 1] if 0 < num <= len(own) else 0

    def settle_window(self, g, h, fresh=False):
        """After reading diamonds - put the window back to sleep/saving at once, before moving to the next (otherwise all windows
                wake at once and the PC chokes)."""
        try:
            plug = self.plugin(g)
            r = plug.settle_fast(self, h)              # L2M: the schedule icon is visible at once - go into saving mode without extra activation
            if r is not None:
                return r
            st, what = self.client_state(g, h)
            if plug.log_settle_state:
                self.log(T("cycle.putting_to_rest_window_screen", title=self.games[g].title, h=h, v=str(what)[:60], st=st))   # 06.12: the first RF window left no trace
            r = plug.settle_by_state(self, h, st, what)
            if r is not None:
                return r
            if st == "?" and fresh:
                # the window reached farming seconds ago (the cycle confirmed it) - the screen is just not recognised after reading
                # (the diamond panel, a popup). The schedule cannot be run again: RF "Start scouting" does not change
                # (29.11 - two false "FAILURES" and ~90 s wasted). We leave it - the game will fall asleep by itself.
                self.log(T("cycle.diamonds_window_has_just_reached", title=self.games[g].title, h=h))
                return True
            if st == "bad" or (st == "?" and plug.unknown_state_runs_client):
                # "?" - the window woke up but the screen is not recognised (for example, the RF schedule ended and the character just
                # stands in the world): before, it was left as is - the window did not sleep. Now we lead it to sleep the usual way.
                if st == "?":
                    self.log(T("cycle.diamonds_window_screen_not_recognised", title=self.games[g].title, h=h))
                ok, _ = self.run_client(g, h, 1)
                return ok
            return True
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("cycle.diamonds_window_could_not_be", h=h, e=e), level="warn")
            return False

    # ---------- L2M diamonds: read by the agent itself (digit templates), without the first version ----------
    def _v1_settings(self):
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str
        try:
            cp.read(os.path.join(os.path.dirname(self.base), "settings.ini"), encoding="utf-8-sig")
        except Exception:
            pass
        return cp["settings"] if cp.has_section("settings") else {}

    def _last_path(self):
        return os.path.join(os.path.dirname(self.base), "diamonds_last.ini")

    def _last_rw(self, idx, value=None):
        """diamonds_last.ini is shared with v1 (it writes UTF-16): read/write the previous value of target idx."""
        path = self._last_path()
        enc = "utf-8"
        text = "[last]\n"
        try:
            raw = open(path, "rb").read()
            enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            text = raw.decode(enc)
        except OSError:
            pass
        lines = text.splitlines()
        key = f"t{idx}="
        old = next((l[len(key):].strip() for l in lines if l.strip().lower().startswith(key)), "")
        if value is None:
            return old
        lines = [l for l in lines if not l.strip().lower().startswith(key)]
        if not any(l.strip().lower() == "[last]" for l in lines):
            lines.insert(0, "[last]")
        lines.append(f"{key}{value}")
        with open(path, "w", encoding=("utf-16" if enc == "utf-16" else "utf-8")) as f:
            f.write("\n".join(lines) + "\n")
        return old

    def _diamond_http(self, method, path, body):
        import requests
        st = self._v1_settings()
        tok = st.get("DiamondsToken", "")
        if not tok:
            return 0, "нет токена"
        # PUT "set the number" - safe to repeat. The backend sometimes answers for longer than 10 s (30.11 12:10-12:16: three sends
        # in a row ReadTimeout, then fast again): wait up to 25 s and try up to 3 more times with a pause.
        last = 0, ""
        # 06.12 21:51-22:10: the app did not answer - three windows at 3 x 25 s (~4 min of the run wasted). If the app has already
        # not answered in this run (5 min), try once and briefly; resend the unsent number at the end of the run.
        slow = time.time() < getattr(self, "_app_slow_until", 0)
        tries, tmo = (1, 6) if slow else (3, 25)
        for att in range(tries):
            try:
                r = requests.request(method, st.get("DiamondsUrl", "http://localhost:4000").replace("//localhost", "//127.0.0.1").rstrip("/") + path,
                                     data=json.dumps(body, ensure_ascii=False).encode("utf-8"), timeout=tmo,
                                     headers={"X-Diamonds-Token": tok, "Content-Type": "application/json"})
                self._app_slow_until = 0
                return r.status_code, r.text[:200]
            except Exception as e:
                last = 0, f"ошибка запроса: {e!r}"[:200]
                self._app_slow_until = time.time() + 300
                if att < tries - 1:
                    self.log(T("cycle.diamonds_the_app_did_not", name=e.__class__.__name__, v=att + 2, tries=tries), level="warn")
                    self.log.sleep(4.0)
        return last

    def flush_pending_diamonds(self):
        """End of the run: resend the diamond numbers that did not go out (the app was silent). -> (sent, left)."""
        pend = getattr(self, "_dia_pending", None) or {}
        if not pend:
            return 0, 0
        self._app_slow_until = 0                           # by the end of the run the app may have come back - full attempts
        sent = 0
        for key, body in list(pend.items()):
            code, text = self._diamond_http("PUT", "/api/diamonds", body)
            if code == 200:
                sent += 1
                pend.pop(key, None)
                self.log(T("cycle.diamonds_re_sent_at_the", v=body['game'], v2=body['nickname'], v3=body['amount']))
            else:
                self.log(T("cycle.diamonds_not_sent_even_at", v=body['game'], v2=body['nickname'], code=code, v3=text[:80]),
                         level="warn")
                if code == 0:
                    break                                  # the app is still silent - we do not torment the rest
        return sent, len(pend)

    def _diamond_shot(self, img, tag):
        try:
            from PIL import Image
            import numpy as np
            d = os.path.join(self.base, "shots")          # agent snapshots: kept for 7 days
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, time.strftime("%Y%m%d-%H%M%S") + f"_diamond_fail_{tag}.png")
            Image.fromarray(np.clip(img, 0, 255).astype("uint8")).save(p)
            return p
        except Exception:
            return None

    def read_diamond_for(self, g, h, nick):
        """Diamonds of ONE window right after reward collection (morning run, "Collect rewards"): the same way as the "Update diamonds"
                button - read from the panel, check twice, send only the number to the app. None - no target."""
        for idx, game, nk, exe, match, kind in self.diamond_targets():
            if kind != g or nick_key(nk) != nick_key(nick):
                continue
            if self.is_off(kind, nick):
                return None
            return self.plugin(kind).read_diamonds(self, idx, game, nk, h)
        return None


    def _ocr_text(self, pil, lang=None):
        ocr = self.ctx.ocr
        if lang == "en":
            if getattr(self, "_ocr_en", None) is None:
                self._ocr_en = vision.Ocr("en-US")
                if self._ocr_en.lang != "en-US":
                    self._ocr_en = False
            ocr = self._ocr_en or ocr
        if not ocr or not ocr.available:
            return ""
        return "\n".join(l["text"] for l in ocr.read(pil))

    @staticmethod
    def diamond_suspicious(amount, last):
        """0 or a drop by more than half (from 20+) - may be a reading error (a sale also happens - we do not block)."""
        try:
            lv = int(str(last)) if last not in (None, "") else None
        except ValueError:
            lv = None
        if amount == 0:
            return "0" + (f" (было {lv})" if lv else "")
        if lv and lv >= 20 and amount < lv / 2:
            return f"упало с {lv} до {amount}"
        return ""

    ZERO_REREADS = 5

    def _app_amount(self, game, nick):
        """(how much is now recorded in the app, date of the last sale). Not found - (None, None)."""
        query = urlencode({"game": game, "nickname": nick})
        code, text = self._diamond_http("GET", "/api/agent/diamonds/current?" + query, {})
        if code != 200:
            return None, None
        try:
            data = json.loads(text)
            return float(data["amount"]), data.get("last_sale")
        except (ValueError, KeyError, TypeError):
            return None, None

    def _diamond_zero_unexplained(self, idx, game, nick, current, reread, shot):
        """Read 0 but there is no sale or edit in the app: re-read, do not send, ask in Telegram."""
        tag = f"алмазы {game} / {nick}: "
        reads = []
        for _ in range(self.ZERO_REREADS if reread else 0):
            self.log.sleep(1.0)
            try:
                reads.append(reread())
            except (OSError, ValueError, TypeError, AttributeError):
                reads.append(None)
        other = [v for v in reads if v not in (None, 0)]
        confirmed = not other and reads.count(0) >= 2
        if current is None:
            why = "приложение не ответило"
        else:
            why = f"в приложении {current:g}"
        if other:
            why += f"; при перечитывании {other[-1]}"
        elif not confirmed:
            why += "; перечитать не удалось"
        img = shot() if shot else None
        sh = self._diamond_shot(img, game.lower()[:3]) if img is not None else None
        self.log(T("cycle.suspicious_0_of_reading_not", tag=tag, why=why, reads=reads), level="warn", shot=sh)
        self._diamond_http("PUT", "/api/diamonds/fail",
                           {"game": game, "nickname": nick, "reason": f"подозрительный 0: {why}"})
        if confirmed and current is not None:
            asked = self.__dict__.setdefault("_zero_asked", {})
            day = time.strftime("%Y-%m-%d")
            if asked.get(idx) != day:
                asked[idx] = day
                self.ctx.notify(T("cycle.the_game_reads_0_diamonds", game=game, nick=nick, current=current), sh)
        return tag + f"⚠️ подозрительный 0 ({why}) - не отправлен"

    def _diamond_send(self, idx, game, nick, amount, reread=None, shot=None):
        tag = f"алмазы {game} / {nick}: "
        last = self._last_rw(idx)
        sus = self.diamond_suspicious(amount, last)
        if amount == 0:
            # zero is judged not by our own previous reading but by the app: there it is 0 after a sale or your edit
            current, last_sale = self._app_amount(game, nick)
            if current != 0:
                return self._diamond_zero_unexplained(idx, game, nick, current, reread, shot)
            sus = ""
            self.log(T("cycle.zero_explained", tag=tag, sale=T("cycle.last_sale", d=last_sale[:10]) if last_sale else ''))
        if sus and reread:
            # a doubtful number - re-read once more after a second; if different - do not send at all
            self.log.sleep(1.0)
            try:
                again = reread()
            except Exception:
                again = None
            if again != amount:
                img = shot() if shot else None
                sh = self._diamond_shot(img, game.lower()[:3]) if img is not None else None
                self.log(T("cycle.doubtful_the_repeated_reading_gave", tag=tag, sus=sus, again=again), level="warn", shot=sh)
                self._diamond_http("PUT", "/api/diamonds/fail",
                                   {"game": game, "nickname": nick, "reason": f"сомнительно: {sus}, перечитал {again}"})
                return tag + f"⚠️ НЕ РАСПОЗНАНО: {sus}, повторное чтение {again} - не отправлено"
        if sus:
            img = shot() if shot else None
            sh = self._diamond_shot(img, game.lower()[:3]) if img is not None else None
            # a repeatable reading error passes "re-read, matched" (RF "1 068" -> 10): we hold the first such reading,
            # send only if the same number was seen in the next run too
            held = getattr(self, "_sus_held", None)
            if held is None:
                held = self._sus_held = {}
            if reread and held.get(idx) != amount:
                held[idx] = amount
                self.log(T("cycle.doubtful_holding_will_send_if", tag=tag, sus=sus), level="warn", shot=sh)
                return tag + f"⚠️ сомнительно: {sus} - не отправлено до подтверждения в следующем прогоне"
            held.pop(idx, None)
            self.log(T("cycle.doubtful_confirmed_by_a_repeated", tag=tag, sus=sus), level="warn", shot=sh)
        if last and last != str(amount):
            self.log(T("cycle.was_now", tag=tag, last=last, amount=amount))
        self._last_rw(idx, amount)
        if str(self._v1_settings().get("DiamondsDryRun", "1")).strip() == "1":
            return tag + f"проба: прочитано {amount} (не отправлено)"
        body_ = {"game": game, "nickname": nick, "amount": amount}
        code, text = self._diamond_http("PUT", "/api/diamonds", body_)
        if code == 200:
            (getattr(self, "_dia_pending", None) or {}).pop(f"{game}|{nick}", None)
            return tag + f"отправлено: {amount}" + (f" ⚠️ проверьте: {sus}" if sus else "") + f" | {code} {text}"
        if code == 0:                                      # the app did not answer - not a reading error: resend at the end of the run
            self.__dict__.setdefault("_dia_pending", {})[f"{game}|{nick}"] = body_
            return tag + f"отложено: {amount} - приложение не ответило, дошлю в конце прогона"
        return tag + f"ОШИБКА отправки: {code} {text}"

    def read_diamonds(self, from_app=True, pre=None):
        """Diamonds of all targets from diamonds.txt - entirely inside the agent, one window at a time:
                read -> put the window back to sleep at once -> next. Only one window is awake at a time.
                Only the amount goes to the app (PUT /api/diamonds)."""
        pre = pre or {}
        try:
            if not pre:
                self.sync_diamond_targets()
        except Exception as e:
            self.log(T("cycle.diamonds_did_not_update_the", e=e), level="warn")
        if from_app:
            self.diamonds_app("pending")         # button in the app: "in progress"
        targets = self.diamond_targets()
        t0 = time.time()
        res = [pre[t[0]] for t in targets if t[0] in pre]
        targets = [t for t in targets if t[0] not in pre]
        if pre:
            self.log(T("cycle.diamonds_read_during_the_cycle", v=len(res), v2=len(targets)))
        else:
            self.log(T("cycle.diamonds_reading_windows_one_by", v=len(targets)))
        # L2M - in character order ([l2m] characters); the target number (idx) does not change - past values do not get mixed up
        targets = sorted(targets, key=lambda t: (self.plugin(t[5]).ordered_by_nick,
                                                 self.order_key(t[5], t[2]) if self.plugin(t[5]).ordered_by_nick else t[0]))
        for idx, game, nick, exe, match, kind in targets:
            self.log.check_stop()
            if kind not in self.games:
                line = f"алмазы {game} / {nick}: ОШИБКА, неизвестная игра {kind}"
                res.append(line)
                self.log(line, level="warn")
                continue
            if self.is_off(kind, nick):
                self.log(T("cycle.diamonds_offline_farming_the_window", game=game, nick=nick))
                continue
            h = self.target_window(kind, match, nick)
            if not h:
                line = f"алмазы {game} / {nick}: НЕТ ОКНА"
                self._diamond_http("PUT", "/api/diamonds/fail", {"game": game, "nickname": nick, "reason": "окно игры не найдено"})
            else:
                try:
                    line = self.plugin(kind).read_diamonds(self, idx, game, nick, h)
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    line = f"алмазы {game} / {nick}: ОШИБКА чтения ({e!r})"[:300]
            res.append(line)
            self.log(line.replace(" | ", " ").split(' {"')[0], level="info" if ("отправлено:" in line or "отложено:" in line) else "warn")
            if h:
                self.settle_window(kind, h)
        try:
            self.flush_pending_diamonds()                  # those not sent (the app was silent) - once more at the end
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        sent = sum(1 for l in res if "отправлено:" in l)
        secs = int(time.time() - t0)
        self.log(T("cycle.diamonds_sent_of_in_min", sent=sent, v=len(res), v2=secs // 60, v3=secs % 60))
        if from_app:
            self.diamonds_app("done", sent, len(res))
        self.diamond_lines = self.diamond_report(res) + self.offline_lines()
        return sent, len(res), f"алмазы: отправлено {sent} из {len(res)} за {secs // 60} мин {secs % 60} с"

    def diamond_report(self, res):
        """Reading lines ("алмазы <game> / <nick>: отправлено: N ...") -> Telegram lines: a server per line (total, growth, net)."""
        vals, errs = {}, []
        # account server (from the app): a game has several servers - lines like "L2M <nick> 5: …" and "L2M <nick> 2: …"
        srv, per_game = {}, {}
        for r in (getattr(self, "registry_rows", lambda: [])() or []):
            gk, sv = str(r.get("game", "")).lower(), str(r.get("server") or "").strip()
            srv[(gk, nick_key(str(r.get("nickname", ""))))] = sv
            per_game.setdefault(gk, set()).add(sv)
        for l in res:
            m = re.match(r"алмазы (.+?) / (.+?): (.*)", l)
            if not m:
                continue
            g = next((self.short(k) for k in GAMES if self.plugin(k).app_name.lower() == m.group(1).lower()), m.group(1))
            sv = srv.get((m.group(1).lower(), nick_key(m.group(2))), "")
            if sv and len(per_game.get(m.group(1).lower(), ())) > 1:
                g = f"{g} {sv}"
            st = m.group(3)
            if st.startswith("отправлено:"):
                n = st.split(':')[1].split()[0]
                warn = " ⚠️" if "⚠️ проверьте" in st else ""
                vals.setdefault(g, []).append((m.group(2), int(n) if n.isdigit() else None, warn))
                if warn:
                    errs.append(f"⚠️ {g} {m.group(2)}: {st.split('проверьте:')[1].split(' | ')[0].strip()} - проверьте в игре")
            else:
                errs.append(f"❌ {g} {m.group(2)}: {st.split(',')[0].lower()}")
        # "RF: <nick> 374 · <nick> 120" - one line per game, errors separately
        # 10.12: per server - total and growth since the previous reading, accounts on the next line
        prev_path = os.path.join(self.base, "diamond_prev.json")
        try:
            with open(prev_path, encoding="utf-8") as f:
                prev = json.load(f)
        except (OSError, ValueError):
            prev = {}
        fmt = lambda n: str(n)
        ratios = self._net_ratios()
        sgn = lambda d: f"+{fmt(d)}" if d >= 0 else f"−{fmt(-d)}"
        dl_lines = []
        for g, v in vals.items():
            tot, dsum, parts = 0, 0, []
            for nick, n, warn in v:
                if n is None:
                    parts.append(f"{nick} ?{warn}")
                    continue
                key = f"{g}|{nick}"
                d = n - prev[key] if isinstance(prev.get(key), int) else 0
                prev[key] = n
                tot += n
                dsum += d
                parts.append(f"{nick} {fmt(n)} {sgn(d)}{warn}")
            rt = self._net_ratio_for(ratios, g)
            net = f" → чистыми {f'{tot * rt:.2f}'.rstrip('0').rstrip('.').replace('.', ',')}" if rt else ""
            dl_lines.append(f"{g}: {fmt(tot)} ({sgn(dsum)}){net}")          # the same shape as in the morning digest
            if len(parts) > 1:
                dl_lines.append("   " + " · ".join(parts))
        try:
            with open(prev_path, "w", encoding="utf-8") as f:
                json.dump(prev, f, ensure_ascii=False)
        except OSError:
            pass
        return dl_lines + errs

    def _net_ratios(self):
        """{server or game name (lower): net/gross} from the app digest (the fee is set per game in the app); {} if unreachable."""
        import requests
        out = {}
        try:
            st = self._v1_settings()
            tok = st.get("DiamondsToken", "")
            if not tok:
                return out
            r = requests.get(st.get("DiamondsUrl", "http://localhost:4000").replace("//localhost", "//127.0.0.1").rstrip("/") + "/api/agent/digest",
                             timeout=8, headers={"X-Diamonds-Token": tok})
            for g in (r.json().get("games") or []):
                if float(g.get("gross") or 0) > 0:
                    out[("g", str(g["game"]).lower())] = float(g["net"]) / float(g["gross"])
                for x in g.get("servers") or []:
                    if float(x.get("gross") or 0) > 0:
                        out[("s", str(x["server"]).lower())] = float(x["net"]) / float(x["gross"])
        except Exception:
            pass
        return out

    @staticmethod
    def _net_ratio_for(ratios, label):
        lab = label.lower()
        for (k, name), v in ratios.items():
            if k == "s" and lab.endswith(name):
                return v
        for (k, name), v in ratios.items():
            if k == "g" and (name.startswith(lab) or lab.startswith(name)):
                return v
        return None

    def diamonds_after_cycle(self):
        """After the full cycle - the same reading one window at a time, the result to Telegram."""
        self.log.sleep(3)
        sent, total, summary = self.read_diamonds(from_app=False, pre=getattr(self, "_dia_done", {}))
        self.ctx.notify('\n'.join([T("cycle.diamonds_head", icon='💎' if sent == total else '⚠️', sent=sent, total=total), ''] + getattr(self, 'diamond_lines', [])))

    # ---------- smart check: healthy windows are not touched ----------
    # "all works" / "bad" screens and texts - in the game plugin (good_screens, bad_screens, good_text, bad_text)

    def client_state(self, g, h):
        gd = self.games[g]
        plug = self.plugin(g)
        self.win.activate(h)
        self.log.sleep(0.7)
        gd.normalize(self.win, h)
        for _ in range(2):
            scr = self.ctx.grab()
            n, _ = gd.detect(scr, self.win, h, list(plug.good_screens) + list(plug.bad_screens))
            if n in plug.good_screens:
                return "ok", n
            if n:
                return "bad", n
            self.log.sleep(0.8)
        # pictures not recognised - read the window text
        if self.ctx.ocr and self.ctx.ocr.available:
            x, y, w, hh = self.win.rect(h)
            txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(scr.pil(x, y, w, hh))))
            r = plug.state_from_text(self, txt)     # L2M: "Auto-hunting in progress" - the schedule ended
            if r:
                return r
            for t in plug.good_text:
                if t in txt:
                    return "ok", "текст: " + t
            for t in plug.bad_text:
                if t in txt:
                    return "bad", "текст: " + t
            return "?", txt[:200]
        return "?", ""

    # ---------- offline reserve: how long the game lets you farm without a window (exact time from the game screen) ----------
    OFFLINE_RE = re.compile(r"осталось[:\s]*(?:(\d{1,2})\s*ч\.?)?\s*(?:(\d{1,2})\s*мин)?")
    on_offline_left = None              # (game, nick from the title, minutes) -> save (set by the agent)

    def read_offline_left(self, g, h):
        """L2M in saving mode shows "Remaining 9 h. 18 min." by the "Play without a network connection" button.
                We read and remember it for the account: the agent then sets offline farming for this time (not an approximate 12 h)."""
        if not (getattr(self.ctx, "ocr", None) and self.ctx.ocr.available):
            return None
        try:
            x, y, w, hh = self.win.rect(h)
            txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(
                self.ctx.grab().pil(x + w // 2, y + hh // 2, w - w // 2, hh - hh // 2), 2)))
            m = self.OFFLINE_RE.search(txt)
            if not m or not (m.group(1) or m.group(2)):
                return None
            mins = int(m.group(1) or 0) * 60 + int(m.group(2) or 0)
            if not 1 <= mins <= 24 * 60:
                return None
            nick = self.win_nick(g, h)
            last = getattr(self, "_left_seen", {})
            if last.get((g, nick)) != mins:              # into the journal - only when the reserve changed
                self.log(T("cycle.offline_farming_offline_reserve_h", v=self.short(g), nick=nick, v2=mins // 60, v3=mins % 60))
            last[(g, nick)] = mins
            self._left_seen = last
            if self.on_offline_left:
                self.on_offline_left(g, nick, mins)
            return mins
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            return None

    def postpone_game(self, g, e):
        """GameUpdating: the game is patching or its server is closed - no more attempts now. The game goes into a window like
                maintenance (the next cycles skip it, a check runs after it ends). Returns the summary line."""
        until = time.strftime("%H:%M", time.localtime(time.time() + e.minutes * 60))
        self.log(T("cycle.game_updating_postponed", title=self.games[g].title, why=e.why, until=until), level="warn")
        try:
            self.on_postpone(g, e.minutes, e.why)
        except Exception as x:
            if isinstance(x, Stopped):
                raise
            self.log(T("cycle.postpone_not_saved", title=self.games[g].title, e=x), level="error")
        return T("cycle.game_updating_line", game=self.short(g), why=e.why, until=until)

    def short(self, g):
        """Short game name for messages (RF, Vampir, L2M) - from the plugin."""
        return self.plugin(g).short or g

    def why(self, what):
        """What was on the screen -> a clear explanation for a message (texts - in the game plugins)."""
        for g in GAMES:
            w = self.plugin(g).why.get(what)
            if w:
                return w
        return None

    def acc_name(self, g, h):
        """Window account name for messages: from the title (Vampir, L2M) or from the launch map (RF)."""
        try:
            n = self.plugin(g).nick_from_title(self.win.title(h))
            if n is not None:
                return n or "?"
            cp = configparser.ConfigParser()
            with open(self.map_file, "rb") as fb:
                head = fb.read(3)
            # the map is also written by the first version (AutoHotkey, UTF-16) - read in whatever encoding it is in
            enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            cp.read(self.map_file, encoding=enc)
            sec = self.games[g].exe.lower()
            if cp.has_section(sec):
                for k, v in cp.items(sec):
                    if v.split(",")[0] == str(h):
                        return k.capitalize()
        except Exception:
            pass
        # no nick in the title and no window in the map: by launch order window 1 = registry profile 1
        try:
            ws = self.ordered(g)
            if h in ws and ws.index(h) < 2:
                n = self.slot_name(g, ws.index(h) + 1)
                if n:
                    return n
        except Exception:
            pass
        return f"окно {h}"

    def check_all(self, source="сторож", head_lines=None):
        """Check of all windows. Healthy ones are not touched; the awakened are put to sleep; kicked/dead/missing are repaired.
                The Telegram message: one line per window that something was done to, plus a list of untouched ones."""
        self.log.cleanup()
        self.launched = False
        self.log(T("cycle.check_of_clients", source=source))
        ready, total, fails = 0, 0, []
        lines, quiet, problems = [], [], 0
        for g in GAMES:
            gd = self.games[g]
            want = list(self.slots(g))
            wl = self.watch_windows(g)
            if not want and not wl:
                continue                       # all accounts of the game are switched off in the app - the windows are not touched
            mw = self.maintenance(g)
            if mw:
                # the server is closed - repairing is useless (it would only kick again); when it ends the agent starts a check itself
                total += len(want) + len(wl)
                ready += len(self.clients(g))
                lines.append(f"🛠 {self.short(g)}: техработы до {time.strftime('%H:%M', time.localtime(mw['end']))} - окна не трогаю")
                continue
            ws = self.clients(g)
            todo = []          # (window, explanation)
            total += len(want) + len(wl)
            miss = [n for n, h in wl if not h]
            plug = self.plugin(g)
            if miss and plug.can_launch_missing(self):
                # the windows of the second Purple profile's accounts are launched by the agent itself (crashed during the day - opens at the check)
                plug.launch_missing(self, miss, "проверка", wait=90)
                wl2 = self.watch_windows(g)
                for n, h in wl2:
                    if n not in miss:
                        continue
                    if h:
                        todo.append((h, "окна не было (вылетело) → запущено заново, расписание включено"))
                    else:
                        problems += 1
                        lines.append(f"❌ {self.short(g)} {n}: окна не было, запустить не удалось")
                wl = [(n, h) for n, h in wl2 if n not in miss]
                ws = [h for h in ws if h not in {h2 for _, h2 in wl2 if h2}]
            else:
                for n in miss:
                    problems += 1
                    lines.append(f"❌ {self.short(g)} {n}: окно закрыто - откройте вручную")
            for h in sorted(ws + [h for _, h in wl if h], key=lambda w: self.order_key(g, self.win_nick(g, w))):
                name = f"{self.short(g)} {self.acc_name(g, h)}"
                st, what = self.client_state(g, h)
                fix = plug.check_fix(self, h, name, st, what)   # the game's own: Vampir - saving/respawn, L2M - saving
                if fix and fix[0] == "ready":
                    ready += 1
                    lines.append(fix[1])
                elif fix and fix[0] == "todo":
                    todo.append((h, fix[1]))
                elif st == "bad":
                    self.log(T("cycle.check_screen_repairing", name=name, what=what))
                    why = self.why(what) or f"экран «{what.replace('текст: ', '')}» → вернул в работу"
                    todo.append((h, why))
                else:
                    ready += 1
                    if st == "?" and plug.report_unknown_check:
                        shot = self.log.shot(self.ctx.grab(), f"unknown_check_{g}")
                        self.log(T("cycle.check_screen_unknown", name=name, what=T("cycle.check_what", what=what) if what else ''),
                                 level="warn", shot=shot)
                        self.ctx.on_unknown(gd, 0, shot, what)
                        lines.append(f"❔ {name}: экран не узнал, не трогал (снимок отдельно)")
                    else:
                        quiet.append(name)
            missing = len(want) - len(ws) if want else 0
            if missing > 0:
                self.log(T("cycle.check_windows_of_2_launching", title=gd.title, v=len(ws)))
                before = set(ws)
                lg_want, lg_need, lg_names = want, None, None
                if plug.launch_by_profile_slots:
                    # 05.12: before, the launcher pressed "Launch game" for the first profile even if its window was already open (a duplicate, 45 s
                    # wasted, and then profile switching did not work): launch only the profiles without a window
                    miss_slots, names = self.closed_profile_slots(g, want, ws, missing)
                    if miss_slots:
                        lg_want, lg_need = miss_slots, len(ws) + len(miss_slots)
                        lg_names = {sl: names[sl] for sl in miss_slots}
                        self.log(T("cycle.check_no_windows_for_launching", title=gd.title, v=', '.join((names[sl] for sl in miss_slots))))
                try:
                    self.launch_game(g, lg_want, need=lg_need, names=lg_names)
                except GameUpdating as e:
                    lines.append(self.postpone_game(g, e))
                    continue                           # the patch/closed server blocks every window of the game - nothing to repair now
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    self.log(T("cycle.check_launching_failed", title=gd.title, e=e), level="error")
                t0 = time.time()
                new = []
                while time.time() - t0 < 120:
                    new = [h for h in self.clients(g) if h not in before]
                    if len(new) >= missing:
                        break
                    self.log.sleep(2)
                todo += [(h, "окна не было (вылетело) → запущено заново, расписание включено") for h in new]
                if len(new) < missing:
                    problems += 1
                    lines.append(f"❌ {self.short(g)}: окна не было, запустить не удалось")
            for i, (h, why) in enumerate(todo, 1):
                try:
                    ok, r = self.run_client(g, h, i)
                except GameUpdating as e:
                    lines.append(self.postpone_game(g, e))
                    break
                name = f"{self.short(g)} {self.acc_name(g, h)}"
                if ok:
                    ready += 1
                    lines.append(f"✅ {name}: {why}")
                else:
                    problems += 1
                    fails.append(r)
                    lines.append(f"❌ {name}: {why.split(' → ')[0]} → починить НЕ получилось ({r.fail_reason})")
        ready = min(ready, total)
        if self.launched:
            self.close_launchers()
        self.log(T("cycle.check_finished_working_of", ready=ready, total=total))
        acted = bool(lines)
        if acted or head_lines or source not in ("сторож", "после чтения алмазов"):
            head = f"{'✅' if ready == total else '⚠️'} Проверка · {ready}/{total}" + (
                "" if source.startswith("по кнопке") else f" · {source}")
            body = list(head_lines or [])
            if lines:
                body += [""] + lines
            if quiet:
                body += [f"остальные {len(quiet)} спят и фармят"]
            off = self.offline_lines()
            if off:
                body += off
            last = fails[-1] if fails else None
            self.ctx.notify(head + "\n" + "\n".join(body), last.fail_shot if last else None)
        summary = "; ".join(l[2:] for l in lines) or "всё в порядке, ничего не трогал"
        return ready, total, summary
