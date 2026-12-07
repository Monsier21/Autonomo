"""L2M: team helpers that know only L2M. Moved from core/crew.py verbatim (stage 2 step 4f).
* TimeKeeper - the L2M shop refresh time from the observations "had something to buy / all sold".
* Storekeeper - the stock of L2M alchemy materials per window."""
import os
import time

from autonomo.platform.store import atomic_write_json, read_json

DAY = 86400


def _load(path, default):
    return read_json(path, default)


def _save(path, data):
    try:
        atomic_write_json(path, data, indent=1)
    except OSError:
        pass


# ---------------- Timekeeper ----------------
class TimeKeeper:
    """Shop refresh time by observations. An observation: (time, kind): "bought" - bought (so the goods were there, the shop
        refreshed), "sold" - all already sold. Between neighbouring observations a<b: b=bought -> the refresh was in (a, b];
        b=sold -> there was no refresh in (a, b]. The intersection of all constraints over minutes of the day (UTC) gives the admissible window;
        we take its START - an error in this direction is harmless (an extra visit to the shop, not missed purchases)."""
    MAX_OBS = 120
    MIN_OBS = 4
    MAX_SHIFT = 180                 # minutes: how far the estimate may differ from the default value

    def __init__(self, base, default=(6, 0)):
        self.path = os.path.join(base, "shop_times.json")
        self.default = default

    def add(self, nick, kind, ts=None):
        d = _load(self.path, {})
        obs = d.setdefault("obs", [])
        obs.append({"nick": nick, "ts": int(ts or time.time()), "kind": kind})
        d["obs"] = obs[-self.MAX_OBS:]
        _save(self.path, d)

    def feasible(self):
        """Admissible minutes of the day (UTC) for the refresh time: (set(range(1440)) after constraints, their count)."""
        obs = sorted(_load(self.path, {}).get("obs", []), key=lambda o: o["ts"])
        per = {}
        for o in obs:
            per.setdefault(o["nick"], []).append(o)
        ok = set(range(1440))
        n = 0
        for seq in per.values():
            for a, b in zip(seq, seq[1:]):
                gap = b["ts"] - a["ts"]
                if gap <= 0 or gap >= DAY:
                    continue                                    # a full-day gap always contains a refresh - not informative
                span = {((a["ts"] + 60 * k) % DAY) // 60 for k in range(1, gap // 60 + 1)}   # minutes (a, b] around the circle
                ok = ok & span if b["kind"] == "bought" else ok - span
                n += 1
        return ok, n

    def estimate(self):
        """(hour, minute, how, window width in minutes). Little data or a contradiction - the default value."""
        ok, n = self.feasible()
        dh, dm = self.default
        if n < self.MIN_OBS or not ok or len(ok) > 720:
            return dh, dm, "по умолчанию", None
        mins = sorted(ok)                                       # arcs on a circle of 1440 minutes
        arcs, cur = [], [mins[0]]
        for m in mins[1:]:
            if m == cur[-1] + 1:
                cur.append(m)
            else:
                arcs.append(cur)
                cur = [m]
        arcs.append(cur)
        if len(arcs) > 1 and arcs[0][0] == 0 and arcs[-1][-1] == 1439:     # an arc through midnight
            arcs[0] = arcs[-1] + arcs[0]
            arcs.pop()
        dmin = dh * 60 + dm
        arc = next((a for a in arcs if dmin in a), None) or max(arcs, key=len)
        start = arc[0] % 1440
        # Protection against a "running away" estimate: "sold" also happens simply because the account bought everything earlier, so
        # the window cannot drift from the usual time further than MAX_SHIFT. Otherwise every "sold" visit would move
        # the estimate forward, the "day done" marks would lose value and the smart queue would start run after run (30.11).
        shift = min((start - dmin) % 1440, (dmin - start) % 1440)
        if shift > self.MAX_SHIFT:
            return dh, dm, "по умолчанию (наблюдения противоречат)", None
        return start // 60, start % 60, "по наблюдениям", len(arc)

    def reset_utc(self):
        h, m, _, _ = self.estimate()
        return h, m

    def describe(self):
        h, m, how, width = self.estimate()
        return f"обновление магазина ≈ {h:02d}:{m:02d} UTC ({how}" + (f", окно {width} мин)" if width else ")")


# ---------------- Storekeeper ----------------
class Storekeeper:
    """Stock of alchemy materials per window. The data comes from bag analyses (_alch_plan): how many jewellery +1 and items were found."""

    def __init__(self, base, log, say):
        self.path = os.path.join(base, "stock.json")
        self.log, self.say = log, say

    def note(self, nick, jewel, gear, spare, enough):
        """Bag analysis: jewel - jewellery +1, gear - items with no enhancement, spare - enhanced up to +4 (suitable as a reserve)."""
        jew = int(jewel)
        gr = int(gear) + int(spare)
        cycles = min(jew // 2, gr // 3)
        d = _load(self.path, {})
        prev = d.get(nick, {})
        d[nick] = {"at": time.strftime("%Y-%m-%d %H:%M"), "ts": int(time.time()), "jewel": jew, "gear": int(gear),
                   "spare": int(spare), "cycles": cycles, "enough": bool(enough)}
        _save(self.path, d)
        # the alchemy cycle itself produces new materials (jewellery +1 at the output), so "for 1 cycle" is an underestimate
        # (29.11 19:04: estimate 1, actually 4 cycles). We warn only when there is not enough even for one cycle.
        if cycles == 0 and (prev.get("cycles", 9) > 0 or not prev):
            what = "бижутерии +1" if jew < 2 else "вещей для кругов 3-5"
            self.log(f"кладовщик: {nick} - материалов алхимии не хватает даже на один цикл: {what} "
                     f"(бижутерия +1: {jew}, вещей: {gr})", level="warn")
            self.say(f"stock:{nick}:{time.strftime('%Y-%m-%d')}",
                     f"📦 {nick}: для алхимии не хватает материалов - {what} "
                     f"(бижутерия +1: {jew}, вещей: {gr}).", False)

    def summary(self):
        d = _load(self.path, {})
        return [f"{n}: циклов {v.get('cycles')} (бижутерия +1: {v.get('jewel')}, вещей: "
                f"{v.get('gear', 0) + v.get('spare', 0)}) на {v.get('at')}" for n, v in sorted(d.items())]
