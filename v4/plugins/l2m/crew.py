"""L2M: помощники команды, которые знают только L2M. Перенесено из core/crew.py дословно (этап 2 шаг 4f).
* TimeKeeper («Сверщик времени») - время обновления магазина L2M по наблюдениям «было что купить / всё продано».
* Storekeeper («Кладовщик») - запас материалов алхимии L2M по окнам."""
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


# ---------------- Сверщик времени ----------------
class TimeKeeper:
    """Время обновления магазина по наблюдениям. Наблюдение: (время, kind): «bought» - купили (значит, товар был, магазин
    обновился), «sold» - всё уже продано. Между соседними наблюдениями a<b: b=bought -> обновление было в (a, b];
    b=sold -> обновления в (a, b] не было. Пересечение всех ограничений по минутам суток (UTC) даёт допустимое окно;
    берём его НАЧАЛО - ошибка в эту сторону безвредна (лишний заход в магазин, а не пропущенные покупки)."""
    MAX_OBS = 120
    MIN_OBS = 4
    MAX_SHIFT = 180                 # минут: насколько оценка может отличаться от значения по умолчанию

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
        """Допустимые минуты суток (UTC) для времени обновления: (set(range(1440)) после ограничений, их число)."""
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
                    continue                                    # суточный разрыв всегда содержит обновление - не информативно
                span = {((a["ts"] + 60 * k) % DAY) // 60 for k in range(1, gap // 60 + 1)}   # минуты (a, b] по кругу
                ok = ok & span if b["kind"] == "bought" else ok - span
                n += 1
        return ok, n

    def estimate(self):
        """(час, минута, как, ширина окна в минутах). Мало данных или противоречие - значение по умолчанию."""
        ok, n = self.feasible()
        dh, dm = self.default
        if n < self.MIN_OBS or not ok or len(ok) > 720:
            return dh, dm, "по умолчанию", None
        mins = sorted(ok)                                       # дуги на круге из 1440 минут
        arcs, cur = [], [mins[0]]
        for m in mins[1:]:
            if m == cur[-1] + 1:
                cur.append(m)
            else:
                arcs.append(cur)
                cur = [m]
        arcs.append(cur)
        if len(arcs) > 1 and arcs[0][0] == 0 and arcs[-1][-1] == 1439:     # дуга через полночь
            arcs[0] = arcs[-1] + arcs[0]
            arcs.pop()
        dmin = dh * 60 + dm
        arc = next((a for a in arcs if dmin in a), None) or max(arcs, key=len)
        start = arc[0] % 1440
        # Защита от «убегающей» оценки: «продано» бывает и просто потому, что аккаунт всё купил раньше, поэтому
        # окно не может уезжать от привычного времени дальше MAX_SHIFT. Иначе каждый заход «продано» двигал бы
        # оценку вперёд, отметки «сутки пройдены» обесценивались и умная очередь запускала прогон за прогоном (30.11).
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


# ---------------- Кладовщик ----------------
class Storekeeper:
    """Запас материалов алхимии по окнам. Данные дают разборы сумки (_alch_plan): сколько нашли бижутерии +1 и вещей."""

    def __init__(self, base, log, say):
        self.path = os.path.join(base, "stock.json")
        self.log, self.say = log, say

    def note(self, nick, jewel, gear, spare, enough):
        """Разбор сумки: jewel - бижутерии +1, gear - вещей без заточки, spare - точёных до +4 (годятся в запас)."""
        jew = int(jewel)
        gr = int(gear) + int(spare)
        cycles = min(jew // 2, gr // 3)
        d = _load(self.path, {})
        prev = d.get(nick, {})
        d[nick] = {"at": time.strftime("%Y-%m-%d %H:%M"), "ts": int(time.time()), "jewel": jew, "gear": int(gear),
                   "spare": int(spare), "cycles": cycles, "enough": bool(enough)}
        _save(self.path, d)
        # цикл алхимии сам рождает новые материалы (бижутерия +1 на выходе), поэтому «на 1 цикл» - заниженная оценка
        # (29.11 19:04: оценка 1, фактически 4 цикла). Предупреждаем только когда не хватает даже на один цикл.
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
