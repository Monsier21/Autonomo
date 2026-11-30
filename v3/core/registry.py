"""Реестр аккаунтов: какие профили лаунчера (1, 2) у каждой игры включены. Хранится в приложении (страница «ПК»).

Если приложение недоступно или игра ещё не размечена - работаем как раньше: оба профиля включены.
При первом запуске раскладка берётся из diamonds.txt первой версии (#1/#2 = 1-й/2-й профиль) - один раз.
"""
import os
import time

GAME_IDS = {"rf": "rf", "vampir": "vampir", "l2m": "l2m"}


def game_id(name):
    n = (name or "").lower().replace(" ", "")
    for key in ("rf", "vampir", "l2m"):
        if n.startswith(key):
            return key
    return None


class Registry:
    def __init__(self, api, base, log):
        self.api, self.log = api, log
        self.flag = os.path.join(base, "registry_seeded.txt")
        self.rows, self.t = None, 0.0

    def seed_from_diamonds(self, path):
        """Однократная начальная разметка из diamonds.txt (ничего не перезаписывает на сервере)."""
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
            return [1, 2]                 # приложение недоступно или разметки ещё не было - как раньше
        return sorted(r["slot"] for r in rows if r.get("enabled", True))

    def watch(self, g):
        """Ники аккаунтов «открываю сам» (профиль 0): агент их не запускает, но проверяет и чинит так же."""
        return [r.get("nickname") for r in self._game_rows0(g) if r.get("slot") == 0 and r.get("enabled", True)]

    def _game_rows0(self, g):
        self.refresh()
        return [r for r in (self.rows or []) if game_id(r.get("game")) == g]

    def name(self, g, c):
        for r in self._game_rows(g):
            if r["slot"] == c:
                return r.get("nickname")
        return None

    # ---------- офлайн-кач: окно закрыто намеренно, агент его не открывает до срока ----------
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
        """Офлайн, поставленный агентом, пока сервер его не подтвердил (или сервер недоступен): {"g|ник": [до, когда]}."""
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
        """{ник: до (unix)} для игры g - только действующие."""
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
                self._push_t = time.time()             # сервер был недоступен - пробуем не чаще раза в минуту
                if self._push(gg, n, u, at, v[3] if len(v) > 3 else ""):
                    v[2] = synced = True
                    self._save_local()
            # сервер уже знает - дальше верим ему (и вашему «вернуть» в приложении)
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
        """Поставить (hours) или снять (None) офлайн. Сразу действует у агента, на сервере - для приложения."""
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
        """Сообщить офлайн серверу (для приложения). True - сервер принял."""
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
        """[(ник, профиль)] включённых аккаунтов игры (профили 0, 1, 2) - без учёта офлайна."""
        return [(r.get("nickname"), r.get("slot")) for r in self._game_rows0(g)
                if r.get("slot") in (0, 1, 2) and r.get("enabled", True) and r.get("nickname")]

    def order(self, g):
        """Ники игры в порядке очереди из приложения (1, 2, 3...); без номера - в конце."""
        rows = [r for r in (self.rows or []) if game_id(r.get("game")) == g and r.get("slot") in (0, 1, 2)]
        return [r.get("nickname") for r in sorted(rows, key=lambda r: (r.get("ord") or 99, r.get("slot") or 0))]

    def seed_order(self, g, names):
        """Один раз: очередь из config.ini тем аккаунтам, у кого номера ещё нет."""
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

    # ---------- запас офлайна (точное время с экрана игры) ----------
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
        """Ник из заголовка окна (Мұха) -> аккаунт приложения (Муха); запомнить и сообщить приложению."""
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
        """Минуты запаса офлайна, если прочитаны недавно; иначе None."""
        v = self._left().get(f"{g}|{nick}")
        if not v or time.time() - v[1] > max_age:
            return None
        return v[0]
