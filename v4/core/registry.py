"""Account registry: which launcher profiles (1, 2) are enabled for each game. Stored in the app ("PC" page).

If the app is unavailable or the game is not yet marked up - we work as before: both profiles are enabled.
On the first launch the layout is taken from the first version's diamonds.txt (#1/#2 = profile 1/2) - once.
"""
import os
import time

from .layout import GAMES


def game_id(name):
    n = (name or "").lower().replace(" ", "")
    for key in GAMES:
        if n.startswith(key):
            return key
    return None


class Registry:
    def __init__(self, api, base, log):
        self.api, self.log = api, log
        self.flag = os.path.join(base, "registry_seeded.txt")
        self.rows, self.t = None, 0.0

    def seed_from_diamonds(self, path):
        """One-time initial marking from diamonds.txt (it overwrites nothing on the server)."""
        if os.path.exists(self.flag) or not os.path.exists(path):
            return
        items = []
        with open(path, encoding="utf-8-sig", errors="ignore") as f:
            for line in f:
                p = [x.strip() for x in line.split("|")]
                if len(p) < 4 or line.lstrip().startswith("#"):
                    continue
                slot = 1 if "#1" in p[3] else 2 if "#2" in p[3] else None
                if slot:
                    items.append({"game": p[0], "nickname": p[1], "slot": slot})
        r = self.api._req("POST", "/api/agent/accounts/seed", {"items": items}) if items else None
        if isinstance(r, dict):
            with open(self.flag, "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") + f" размечено: {r.get('set', 0)}\n")
            self.log(f"реестр аккаунтов: начальная разметка из diamonds.txt ({r.get('set', 0)} аккаунтов)")
            self.t = 0

    def refresh(self, max_age=60):
        if time.time() - self.t < max_age:
            return
        r = self.api._req("GET", "/api/agent/accounts") if self.api else None
        if isinstance(r, list):
            self.rows = r
            self.t_ok = time.time()
            if getattr(self, "on_rows", None):
                try:
                    self.on_rows(r)
                except Exception as e:
                    self.log(f"реестр аккаунтов: очередь не обновлена ({e!r})", level="warn")
        self.t = time.time()

    def _game_rows(self, g):
        self.refresh()
        return [r for r in (self.rows or []) if game_id(r.get("game")) == g and r.get("slot") in (1, 2)]

    def slots(self, g):
        rows = self._game_rows(g)
        if self.rows is None or (not rows and not os.path.exists(self.flag)):
            return [1, 2]                 # the app is unavailable or there was no marking yet - as before
        return sorted(r["slot"] for r in rows if r.get("enabled", True))

    def watch(self, g):
        """Nicks of "I open it myself" accounts (profile 0): the agent does not launch them but checks and repairs them the same way."""
        return [r.get("nickname") for r in self._game_rows0(g) if r.get("slot") == 0 and r.get("enabled", True)]

    def _game_rows0(self, g):
        self.refresh()
        return [r for r in (self.rows or []) if game_id(r.get("game")) == g]

    def name(self, g, c):
        for r in self._game_rows(g):
            if r["slot"] == c:
                return r.get("nickname")
        return None

    # ---------- offline farming: the window is closed on purpose, the agent does not open it until the term ----------
    @staticmethod
    def _ts(v):
        if not v:
            return 0.0
        try:
            import datetime as dt
            return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0

    def _local_path(self):
        return os.path.join(os.path.dirname(self.flag), "offline.json")

    def _local(self):
        """Offline set by the agent while the server has not confirmed it (or the server is unavailable): {"g|nick": [until, when]}."""
        if not hasattr(self, "_loc"):
            import json
            try:
                with open(self._local_path(), encoding="utf-8") as f:
                    from .shared import NickMap
                    self._loc = NickMap(json.load(f))
            except (OSError, ValueError, TypeError):
                from .shared import NickMap
                self._loc = NickMap()
        return self._loc

    def _save_local(self):
        import json
        try:
            with open(self._local_path(), "w", encoding="utf-8") as f:
                json.dump(self._loc, f, ensure_ascii=False)
        except OSError:
            pass

    def offline(self, g):
        """{nick: until (unix)} for game g - only the active ones."""
        self.refresh()
        now = time.time()
        out = {}
        for r in self._game_rows0(g):
            u = self._ts(r.get("offline_until"))
            if u > now:
                out[r.get("nickname")] = u
        loc = self._local()
        for k, v in list(loc.items()):
            u, at, synced = (list(v) + [False])[:3]
            gg, n = k.split("|", 1)
            if u <= now:
                loc.pop(k)
                self._save_local()
                continue
            if not synced and time.time() - getattr(self, "_push_t", 0) > 60:
                self._push_t = time.time()             # the server was unavailable - try at most once a minute
                if self._push(gg, n, u, at, v[3] if len(v) > 3 else ""):
                    v[2] = synced = True
                    self._save_local()
            # the server already knows - from now on trust it (and your "return" in the app)
            if synced and getattr(self, "t_ok", 0) > at + 5:
                loc.pop(k)
                self._save_local()
                continue
            if gg == g:
                out.setdefault(n, u)
        return out

    def is_off(self, g, nick):
        return bool(nick) and nick in self.offline(g)

    def _row(self, g, nick):
        return next((r for r in self._game_rows0(g) if r.get("nickname") == nick), None)

    def set_offline(self, g, nick, hours, reason=""):
        """Set (hours) or clear (None) offline. It takes effect at once in the agent, on the server - for the app."""
        loc = self._local()
        key = f"{g}|{nick}"
        if hours:
            u = time.time() + hours * 3600
            loc[key] = [u, time.time(), False, reason]
            if self._push(g, nick, u, time.time(), reason):
                loc[key][2] = True
        else:
            loc.pop(key, None)
            r = self._row(g, nick)
            if r:
                r["offline_until"] = None
            if r and self.api:
                self.api._req("PUT", "/api/agent/accounts/offline", {"id": r.get("id"), "hours": None})
        self._save_local()
        return loc.get(key, [0])[0]

    def _push(self, g, nick, until, at, reason=""):
        """Report offline to the server (for the app). True - the server accepted."""
        r = self._row(g, nick)
        if not r or not self.api:
            return False
        left = (until - time.time()) / 3600
        if left <= 0:
            return False
        res = self.api._req("PUT", "/api/agent/accounts/offline",
                            {"id": r.get("id"), "hours": round(left, 3), "reason": reason or "закрыто вами"})
        if isinstance(res, dict) and res.get("ok"):
            r["offline_until"] = res.get("offline_until")
            return True
        return False

    def all_accounts(self, g):
        """[(nick, profile)] of the game's enabled accounts (profiles 0, 1, 2) - without regard to offline."""
        return [(r.get("nickname"), r.get("slot")) for r in self._game_rows0(g)
                if r.get("slot") in (0, 1, 2) and r.get("enabled", True) and r.get("nickname")]

    def order(self, g):
        """The game's nicks in the order of the app's queue (1, 2, 3...); without a number - last."""
        rows = [r for r in (self.rows or []) if game_id(r.get("game")) == g and r.get("slot") in (0, 1, 2)]
        return [r.get("nickname") for r in sorted(rows, key=lambda r: (r.get("ord") or 99, r.get("slot") or 0))]

    def seed_order(self, g, names):
        """Once: the queue from config.ini to the accounts that have no numbers yet."""
        from .launchers import Launchers
        rows = [r for r in (self.rows or []) if game_id(r.get("game")) == g and r.get("slot") in (0, 1, 2)]
        if not rows or any(r.get("ord") for r in rows):
            return 0
        items = []
        for r in rows:
            c = Launchers.canon(None, r.get("nickname"), names)
            if c in names:
                items.append({"id": r.get("id"), "ord": names.index(c) + 1})
        res = self.api._req("POST", "/api/agent/accounts/order", {"items": items}) if items and self.api else None
        if isinstance(res, dict) and res.get("set"):
            self.log(f"реестр аккаунтов: очередь {g} взята из config.ini ({res['set']} аккаунтов) - дальше меняется в приложении")
            self.t = 0
        return len(items)

    # ---------- offline reserve (exact time from the game screen) ----------
    def _left_path(self):
        return os.path.join(os.path.dirname(self.flag), "offline_left.json")

    def _left(self):
        import json
        try:
            from .shared import NickMap
            with open(self._left_path(), encoding="utf-8") as f:
                return NickMap(json.load(f))
        except (OSError, ValueError, TypeError):
            from .shared import NickMap
            return NickMap()

    def set_offline_left(self, g, title_nick, minutes):
        """A nick from the window title (written with different letters) -> the app account; remember and report to the app."""
        import json
        from .cycle import nick_key
        r = next((r for r in self._game_rows0(g) if nick_key(r.get("nickname")) == nick_key(title_nick)), None)
        nick = r.get("nickname") if r else title_nick
        d = self._left()
        d[f"{g}|{nick}"] = [int(minutes), time.time()]
        with open(self._left_path(), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        if r and self.api:
            self.api._req("PUT", "/api/agent/accounts/offline_left", {"id": r.get("id"), "minutes": int(minutes)})
        return nick

    def offline_left(self, g, nick, max_age=36 * 3600):
        """Minutes of offline reserve if read recently; otherwise None."""
        v = self._left().get(f"{g}|{nick}")
        if not v or time.time() - v[1] > max_age:
            return None
        return v[0]
