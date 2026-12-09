"""Offline farming: the account's window is closed on purpose - the game farms without a window (L2M 12 h, RF and Vampir 8 h).

While an account is "offline" the agent does not open it (full cycle, check, watchdog), does not read its diamonds and does not
count it as a failure. When the term ends (or you pressed "return" in the app) the agent starts a check itself,
and the window opens as after a crash.

How an account gets offline:
  1) by itself: the window vanished, the agent was doing nothing at that time, and you were working at the PC (mouse/keyboard) -
     so you closed it. Offline is set at once, the app asks "offline or a crash?";
     the window vanished while you were away from the PC - a crash, the agent brings it up with a check as before;
  2) the "Closed windows → offline" button (tray and app): all windows that are absent now go offline;
  3) in the app on the account: "💤 offline N h" / "return".
"""
from autonomo.i18n import T  # noqa: E402
import ctypes
import re
import time

from .layout import GAMES



def user_idle_sec():
    """How many seconds there has been no mouse/keyboard input (GetLastInputInfo)."""
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    try:
        lii = LII()
        lii.cbSize = ctypes.sizeof(LII)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 10 ** 6
        return (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000.0
    except Exception:
        return 10 ** 6


class OfflineWatch:
    def __init__(self, runner, registry, api, log, notify, submit, busy, hours, idle=user_idle_sec):
        self.r, self.reg, self.api, self.log = runner, registry, api, log
        self.notify, self.submit, self.busy = notify, submit, busy
        self.hours = hours                  # {game: hours}
        self.idle = idle
        self.seen = {}                      # (g, nick) -> the window existed last time
        self.off_before = None              # {(g, nick)} offline last time
        self.pending = []                   # questions in the app: [{"id", "g", "nick"}]
        self.busy_end = 0.0
        self.cleared = {}                   # (g, nick) -> when the "offline ended" mark was removed
        self.lost = {}                      # (g, nick) -> when the window vanished while the agent was busy
        self.back_on = {}                   # (g, nick) -> since when the window of an "offline" account is open again

    # ---------- is the account's window there ----------
    def present(self, g, nick, slot):
        """True/False - the window exists/not; None - unknown (a game without a nick in the title and with no entry in the launch map)."""
        ws = self.r.raw_clients(g)
        if not self.r.plugin(g).title_has_nick:
            if slot not in (1, 2):
                return None                  # "I open it myself" without a nick in the title - cannot be told apart
            h = self.r.map_window(g, nick, ws)
            if h:
                return True
            return False if self._map_known(g, nick) else None
        from .cycle import nick_key
        k = nick_key(nick)
        return any(nick_key(self.r.win_nick(g, h)) == k for h in ws)

    def _map_known(self, g, nick):
        try:
            import configparser
            with open(self.r.map_file, "rb") as fb:
                head = fb.read(3)
            enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            cp = configparser.ConfigParser()
            cp.read(self.r.map_file, encoding=enc)
            return bool(cp.get(self.r.games[g].exe.lower(), nick.lower(), fallback=""))
        except Exception:
            return False

    def accounts(self):
        for g in GAMES:
            for nick, slot in self.reg.all_accounts(g):
                yield g, nick, slot

    def until_text(self, u):
        return time.strftime("%H:%M", time.localtime(u))

    # ---------- offline ----------
    def put(self, g, nick, why):
        h = self.hours.get(g, 8)
        left = self.reg.offline_left(g, nick) if hasattr(self.reg, "offline_left") else None
        if left:
            h = left / 60                       # the exact time from the game screen, not an approximate one
            why += f", запас по игре {left // 60} ч {left % 60} мин"
        u = self.reg.set_offline(g, nick, h, why)
        self.log(T("offline.offline_farming_not_opening_until", v=self.r.short(g), nick=nick, why=why, v2=self.until_text(u)))
        return u

    def mark_closed(self, source="кнопка"):
        """"Closed windows → offline": for all enabled accounts whose windows are absent now. -> [(g, nick, until)]."""
        out = []
        for g, nick, slot in self.accounts():
            if self.reg.is_off(g, nick):
                continue
            if self.present(g, nick, slot) is False:
                out.append((g, nick, self.put(g, nick, f"закрыто вами ({source})")))
        if out:
            self.notify(T("offline.report", n=len(out), groups='\n'.join(self.group(out))))
        else:
            self.notify(T("offline.offline_farming_no_closed_windows"))
        for g, n, u in out:
            self.seen[(g, n)] = False
        return out

    def ask(self, g, nick, u):
        """A question in the app: did the agent understand correctly that you closed the window."""
        if not self.api:
            return
        h = self.hours.get(g, 8)
        opts = [{"id": "offline", "label": f"💤 Да, офлайн {h} ч", "action": "offline", "args": {}},
                {"id": "relaunch", "label": "🔁 Это вылет - открыть снова", "action": "relaunch", "args": {}}]
        r = self.api._req("POST", "/api/agent/ai/decisions", {
            "agent": "offline", "key": f"{g}:{nick}", "mode": "suggest",
            "question": (f"{self.r.short(g)} {nick}: окно закрылось, пока вы были за ПК - похоже, вы отправили его в офлайн-кач. "
                         f"Не открываю до {self.until_text(u)}. Верно?"),
            "answer": {"action": "offline", "args": {}, "why": "окно закрылось при вашей активности за ПК",
                       "options": opts, "suggested": "offline", "ask": True}}, timeout=20)
        rid = r.get("id") if isinstance(r, dict) else None
        if rid:
            self.pending.append({"id": rid, "g": g, "nick": nick})

    def poll_answers(self):
        left = []
        for p in self.pending:
            d = self.api._req("GET", f"/api/agent/ai/decisions/{p['id']}") if self.api else None
            if not isinstance(d, dict) or d.get("status") not in ("right", "fixed", "wrong"):
                left.append(p)
                continue
            act = "offline" if d["status"] == "right" else ((d.get("correction") or {}).get("action") or "relaunch")
            if act == "relaunch":
                self.reg.set_offline(p["g"], p["nick"], None)
                self.log(T("offline.offline_farming_you_answered_this", v=self.r.short(p['g']), v2=p['nick']))
                self.submit("check", "вы ответили: это вылет")
        self.pending = left

    # ---------- every 15 s ----------
    # ---------- exact offline time from the game window when you go offline yourself ----------
    # RF "Exit the game?": "Offline mode time 12:56:24"; Vampir "Offline mode": "Remaining 4 h. 54 min.";
    # L2M energy saving: "Remaining 9 h. 18 min." (the agent itself also reads this window when putting to sleep)
    LEFT_RE = [
        (re.compile(r"режима вне игры.{0,15}?(\d{1,2})\s?[:.]\s?(\d{2})\s?[:.]\s?(\d{2})"), "hms"),   # 07.12: the clock icon is read as "8"/"x" before the time
        (re.compile(r"осталось[:\s]*(?:(\d{1,2})\s*ч\.?)?\s*(?:(\d{1,2})\s*мин)?"), "hm"),
    ]

    def parse_left(self, txt):
        for rx, kind in self.LEFT_RE:
            if kind == "hms":
                m = rx.search(txt)
                if m:
                    return int(m.group(1)) * 60 + int(m.group(2))
                continue
            # 07.12 Vampir: the sleep screen has two "Remaining": the dungeon time "(Remaining 44 min. 36 s.)" and the offline reserve
            # "Remaining 4 h. 25 min.". A timer with seconds is not offline; of the rest we take the one that has hours
            cands = []
            for m in rx.finditer(txt):
                if not (m.group(1) or m.group(2)):
                    continue
                if re.match(r"[.\s]*\d{1,2}\s*с\b", txt[m.end():m.end() + 8]):
                    continue                                   # "... min. 36 s." - the dungeon timer
                cands.append((1 if m.group(1) else 0, int(m.group(1) or 0) * 60 + int(m.group(2) or 0)))
            if cands:
                return sorted(cands, key=lambda c: -c[0])[0][1]
        return None

    def nick_of(self, g, h):
        """Account of a window: L2M/Vampir - the nick in the title; with no nick in the title - by the launch map."""
        if self.r.plugin(g).title_has_nick:
            return self.r.win_nick(g, h)
        ws = self.r.raw_clients(g)
        for nick, slot in self.reg.all_accounts(g):
            if self.r.map_window(g, nick, ws) == h:
                return nick
        return None

    def watch_dialog(self):
        """You are at the PC and a game window is in the foreground: if it shows the go-offline window - remember the exact time."""
        try:
            import ctypes
            h = ctypes.windll.user32.GetForegroundWindow()
        except Exception:
            return
        g = next((g for g in GAMES if h in set(self.r.raw_clients(g))), None)
        ocr = self.r.ctx.ocr
        if not g or not (ocr and ocr.available):
            return
        x, y, w, hh = self.r.win.rect(h)
        # a question window in the centre: a narrow strip - recognition is fast (~0.1 s)
        pil = self.r.ctx.grab().pil(x + int(w * 0.28), y + int(hh * 0.30), int(w * 0.44), int(hh * 0.36))
        txt = " ".join(l["text"] for l in ocr.read(pil)).lower().replace("ё", "е")
        if not any(k in txt for k in ("вне игры", "автономн", "без подключения")):
            return
        mins = self.parse_left(txt)
        nick = self.nick_of(g, h) if mins else None
        if mins and nick and 1 <= mins <= 24 * 60:
            key = (g, nick, mins // 5)
            if key != getattr(self, "_last_left", None):
                self._last_left = key
                name = self.reg.set_offline_left(g, nick, mins)
                self.log(T("offline.offline_farming_the_offline_reserve", v=self.r.short(g), name=name, v2=mins // 60, v3=mins % 60))

    def tick(self):
        now = time.time()
        b = self.busy()
        if b:
            self.busy_end = now

        quiet_agent = not b and now - self.busy_end > 90      # the agent itself closed and launched nothing
        user_here = self.idle() < 180
        off_now = set()
        for g, nick, slot in self.accounts():
            if self.reg.is_off(g, nick):
                # 09.12: RF windows fell at 07:48 (you were at the PC -> "closed by you", offline until 15:48), then you / the app
                # launched them again - the mark stayed: the app showed «💤1» for an open window, the diamond run skipped the
                # account ("no window on purpose"). A window that is open for 2 min while the agent is quiet = the account is online
                if quiet_agent and self.present(g, nick, slot) is True:
                    t_on = self.back_on.setdefault((g, nick), now)
                    if now - t_on >= 120:
                        self.back_on.pop((g, nick), None)
                        self.reg.set_offline(g, nick, None)
                        self.seen[(g, nick)] = True
                        self.log(T("offline.window_back_mark_removed", v=self.r.short(g), nick=nick))
                        continue
                else:
                    self.back_on.pop((g, nick), None)
                off_now.add((g, nick))
                continue
            p = self.present(g, nick, slot)
            if p is None:
                continue
            was = self.seen.get((g, nick))
            self.seen[(g, nick)] = p
            key = (g, nick)
            if p:
                self.lost.pop(key, None)
            elif was and not quiet_agent:
                # 29.11: the window vanished while the agent was busy (a run/check) or <90 s after it - before, this was silently
                # lost (seen already False) and the offline app never saw it. We remember it and decide when the agent goes quiet
                self.lost[key] = now
            elif not was and key in self.lost and quiet_agent and now - self.lost[key] < 3 * 3600:
                was = True                                  # the window vanished before we could decide - decide now
                self.lost.pop(key, None)
            if was and not p and quiet_agent:
                if user_here:
                    u = self.put(g, nick, "окно закрыто вами")
                    off_now.add((g, nick))
                    self.notify(T("offline.offline_until_you_closed_the", v=self.r.short(g), nick=nick, v2=self.until_text(u)))
                else:
                    self.log(T("offline.offline_farming_the_window_disappeared", v=self.r.short(g), nick=nick),
                             level="warn")
        # offline ended (or you pressed "return") - the check will open the windows
        if self.off_before is not None:
            back = [(g, n) for g, n in self.off_before - off_now]
            # the window is already open (offline was set and returned at once) - no check needed, the windows are not touched
            slots = {(g, n): sl for g, n, sl in self.accounts()}
            back = [(g, n) for g, n in back if self.present(g, n, slots.get((g, n))) is not True]
            if back:
                names = ", ".join(f"{self.r.short(g)} {n}" for g, n in back)
                # 30.11: we no longer open windows ourselves - launch only on your command (before, the check was postponed because
                # "you are at the PC", while Telegram said "opening")
                self.log(T("offline.offline_farming_ended_for_not", names=names))
                self.notify(T("offline.offline_ended_not_opening_the", names=names))
                for g, n in back:
                    self.seen.pop((g, n), None)
        self.off_before = off_now
        self.clear_ended(off_now, now)
        if self.pending:
            self.poll_answers()

    def clear_ended(self, off_now, now):
        """Offline ended and you brought the window up yourself: remove the red mark in the app (the offline_ended field)."""
        for g, nick, slot in self.accounts():
            row = self.reg._row(g, nick)
            if not row or not row.get("offline_ended") or (g, nick) in off_now:
                continue
            if now - self.cleared.get((g, nick), 0) < 600 or self.present(g, nick, slot) is not True:
                continue
            self.cleared[(g, nick)] = now
            self.reg.set_offline(g, nick, None)
            self.log(T("offline.offline_farming_the_window_is", v=self.r.short(g), nick=nick))

    def dialog_loop(self):
        """Every 2 s, only while you are at the PC, the agent does nothing and a game window is in the foreground:
                the go-offline window is usually open for a few seconds - it may be missed once per 15 s."""
        while True:
            time.sleep(2)
            try:
                if not self.busy() and self.idle() < 30:
                    self.watch_dialog()
            except Exception as e:
                if not getattr(self, "_dlg_err", False):
                    self._dlg_err = True
                    import traceback
                    where = " | ".join(l.strip() for l in traceback.format_exc().strip().splitlines()[-4:-1])
                    self.log(T("offline.offline_farming_the_offline_window", e=e, v=where[:300]), level="warn")

    def loop(self):
        import threading
        threading.Thread(target=self.dialog_loop, daemon=True).start()
        time.sleep(20)
        while True:
            try:
                self.tick()
            except Exception as e:
                self.log(T("offline.offline_farming_observation_error", e=e), level="warn")
            time.sleep(15)

    def lines(self):
        """Lines for the Telegram summaries: "💤 L2M until 01:16: <nick>, <nick>, <nick>" (by game and time)."""
        return self.group([(g, n, u) for g in GAMES for n, u in self.reg.offline(g).items()])

    def group(self, items):
        groups = {}
        for g, n, u in sorted(items, key=lambda x: x[2]):
            groups.setdefault((g, self.until_text(u)), []).append(n)
        return [f"💤 {self.r.short(g)} до {t}: {', '.join(ns)}" for (g, t), ns in groups.items()]
