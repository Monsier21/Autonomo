"""Три помощника команды, которые НЕ трогают игры и не нагружают ПК: только пишут/читают маленькие файлы.

* LogReader («Разборщик логов») - после каждого прогона Сборщика читает журнал за прогон, группирует предупреждения,
  отмечает повторяющиеся из прогона в прогон, пишет отчёт в reports/ и копит кадры плана алхимии для проверочного набора.
* Storekeeper («Кладовщик») - ведёт по окнам запас материалов алхимии (бижутерия +1, вещи без заточки): на сколько
  циклов хватит, и предупреждает заранее.
* TimeKeeper («Сверщик времени») - по отметкам «в этот момент в магазине было что покупать / всё уже продано»
  вычисляет время обновления магазина (в игре таймера нет). Подсказывает его Сборщику для памяти магазина."""
import glob
import json
import os
import re
import shutil
import time

DAY = 86400


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(path, data):
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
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


# ---------------- Разборщик логов ----------------
class LogReader:
    """После прогона: что нового и что повторяется. Только читает журнал logs/<дата>.jsonl."""
    KEEP_RUNS = 30
    REPEAT_RUNS = 3                 # предупреждение в стольких прогонах подряд - «повторяется»
    START, END = "СБОРЩИК НАГРАД начат", "СБОРЩИК НАГРАД закончен"
    IGNORE = ("Тестировщик", "Разведчик", "деплой")

    def __init__(self, base, log, say):
        self.base = base
        self.log, self.say = log, say
        self.state_path = os.path.join(base, "crew_state.json")
        self.reports = os.path.join(base, "reports")

    @staticmethod
    def key(msg):
        """Предупреждение без чисел и имён окон - чтобы одно и то же в разных окнах считалось одним."""
        m = re.sub(r"\b(L2M|Vampir|RF|l2m|rf)\s+[^\s:«»(),-]+", r"\1 *", msg)
        m = re.sub(r"\d+", "#", m)
        return m.strip()[:100]

    def _records(self, t0):
        out = []
        for day in sorted({time.strftime("%Y-%m-%d", time.localtime(t0)), time.strftime("%Y-%m-%d")}):
            try:
                with open(os.path.join(self.base, "logs", day + ".jsonl"), encoding="utf-8") as f:
                    for line in f:
                        try:
                            out.append(json.loads(line))
                        except ValueError:
                            continue
            except OSError:
                pass
        return out

    def run_records(self, t0):
        """Записи журнала от последнего «начат» (не раньше t0 - 60 с) до «закончен»."""
        t_from = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0 - 60))
        recs = [r for r in self._records(t0) if str(r.get("ts", "")) >= t_from]
        start = max((i for i, r in enumerate(recs) if self.START in str(r.get("msg", ""))), default=0)
        recs = recs[start:]
        end = next((i for i, r in enumerate(recs) if self.END in str(r.get("msg", ""))), len(recs) - 1)
        return recs[:end + 1]

    def analyse(self, recs):
        warns = {}
        facts = {"cycles": 0, "diamonds": [], "shop_skipped": 0, "waits": "", "spin": []}
        for r in recs:
            m = str(r.get("msg", ""))
            if any(w in m for w in self.IGNORE):
                continue
            if r.get("level") in ("warn", "error"):
                warns.setdefault(self.key(m), {"n": 0, "example": m[:160], "level": r.get("level")})["n"] += 1
            ms = re.search(r"золотая цель выпала за (\d+) с", m)
            if ms:
                facts["spin"].append(int(ms.group(1)))      # время круток - отдельной графой, в «шум» не идёт (ваше решение 06.12)
            mm = re.search(r"алхимий: (\d+)", m)
            if mm:
                facts["cycles"] += int(mm.group(1))
            if "алмазы" in m and ("отправлено" in m or "НЕ РАСПОЗНАНО" in m):
                facts["diamonds"].append(m.split("алмазы", 1)[1][:60].strip())
            if "магазин уже обработан" in m:
                facts["shop_skipped"] += 1
            if "плёнка: прогон" in m:
                facts["waits"] = m.split("плёнка:", 1)[1].strip()[:200]
        return warns, facts

    def after_run(self, t0, force_report=False):
        recs = self.run_records(t0)
        if not recs:
            return None
        warns, facts = self.analyse(recs)
        st = _load(self.state_path, {"runs": []})
        runs = st.setdefault("runs", [])
        last = runs[-(self.REPEAT_RUNS - 1):]
        repeat = sorted(k for k in warns if len(last) == self.REPEAT_RUNS - 1 and all(k in r.get("keys", []) for r in last))
        new = sorted(k for k in warns if not any(k in r.get("keys", []) for r in runs))
        runs.append({"at": time.strftime("%Y-%m-%d %H:%M", time.localtime(t0)), "keys": sorted(warns)})
        st["runs"] = runs[-self.KEEP_RUNS:]
        chronic = self.update_ledger(st, warns, runs[-1]["at"])
        _save(self.state_path, st)
        lines = [f"Отчёт по прогону {time.strftime('%Y-%m-%d %H:%M', time.localtime(t0))}",
                 f"Алхимия: циклов {facts['cycles']}; алмазы: {'; '.join(facts['diamonds']) or 'нет данных'}"]
        if facts["shop_skipped"]:
            lines.append(f"Магазин пропущен по памяти: {facts['shop_skipped']} раз(а)")
        if facts["spin"]:
            lines.append(f"Крутки алхимии: {len(facts['spin'])} шт., {sum(facts['spin'])} с всего (самая долгая {max(facts['spin'])} с)")
        if facts["waits"]:
            lines.append(f"Скорость: {facts['waits']}")
        if repeat:
            lines.append(f"\nПОВТОРЯЕТСЯ ({self.REPEAT_RUNS} прогона подряд):")
            lines += [f"• {warns[k]['example']}  (×{warns[k]['n']} за прогон)" for k in repeat]
        if chronic:
            lines.append(f"\nХРОНИЧЕСКОЕ - требует правки (≥{self.CHRONIC_MIN} из последних {self.CHRONIC_WINDOW} прогонов; "
                         "полный список: reports/OPEN_ISSUES.md):")
            lines += [f"• {e['example']}  ({e['seen']} из {len(e['flags'])})" for _, e in chronic[:8]]
        if new:
            lines.append("\nНОВОЕ (раньше не было):")
            lines += [f"• {warns[k]['example']}" for k in new if k not in repeat]
        chron_keys = {k for k, _ in chronic}
        rest = [k for k in warns if k not in repeat and k not in new and k not in chron_keys]
        if rest:
            lines.append("\nЗнакомое (уже было, не критично):")
            lines += [f"• {warns[k]['example']}  (×{warns[k]['n']})" for k in rest[:12]]
        cand = self._collect_candidates(recs, t0)
        if cand:
            lines.append(f"\nКадры алхимии на проверку: {cand} (папка training/golden_candidates)")
        text = "\n".join(lines)
        try:
            os.makedirs(self.reports, exist_ok=True)
            with open(os.path.join(self.reports, time.strftime("run_%Y%m%d_%H%M%S.txt", time.localtime(t0))), "w",
                      encoding="utf-8") as f:
                f.write(text)
        except OSError:
            pass
        if repeat or new or force_report:
            short = [f"🔎 Разбор прогона: повторяется {len(repeat)}, нового {len(new)}"]
            short += [f"• {warns[k]['example'][:110]}" for k in (repeat + new)[:5]]
            self.say("crew:run:" + time.strftime("%Y%m%d%H", time.localtime(t0)), "\n".join(short), False)
        self.log(f"разборщик: отчёт готов (повторяется {len(repeat)}, нового {len(new)}, всего видов {len(warns)})")
        return text

    CHRONIC_WINDOW = 10
    CHRONIC_MIN = 3

    def update_ledger(self, st, warns, at):
        """Книга проблем: по каждому предупреждению - в каких из последних прогонов оно было. «Знакомое, не критично»
        годами скрывало то, что повторяется каждый второй прогон. Хроническое (≥3 из 10) выводится отдельно и пишется в
        reports/OPEN_ISSUES.md: это очередь на исправление, а не шум. Исчезло на 10 прогонов подряд - убирается само."""
        led = st.setdefault("ledger", {})
        for k in set(led) | set(warns):
            e = led.setdefault(k, {"first": at, "flags": [], "example": ""})
            e["flags"] = (e["flags"] + [1 if k in warns else 0])[-self.CHRONIC_WINDOW:]
            if k in warns:
                e["example"] = warns[k]["example"]
                e["last"] = at
            e["seen"] = sum(e["flags"])
            if not e["seen"] and len(e["flags"]) >= self.CHRONIC_WINDOW:
                del led[k]
        chronic = sorted(((k, e) for k, e in led.items() if e["seen"] >= self.CHRONIC_MIN),
                         key=lambda kv: -kv[1]["seen"])
        try:
            os.makedirs(self.reports, exist_ok=True)
            with open(os.path.join(self.reports, "OPEN_ISSUES.md"), "w", encoding="utf-8") as f:
                f.write(f"# Открытые проблемы (обновлено {at})\n\nХроническое: было минимум в {self.CHRONIC_MIN} из последних "
                        f"{self.CHRONIC_WINDOW} прогонов. Чинить в первую очередь, до новых функций.\n\n")
                for k, e in chronic:
                    f.write(f"- [{e['seen']}/{len(e['flags'])}] с {e['first']}: {e['example']}\n")
                if not chronic:
                    f.write("Хронического нет.\n")
        except OSError:
            pass
        return chronic

    def _collect_candidates(self, recs, t0):
        """Прогон остановился из-за нехватки предметов - кадр плана алхимии кладём в «кандидаты» (вы смотрите и,
        если это новый случай, добавляете в проверочный набор tests/data/golden)."""
        if not any("для алхимии не хватает предметов" in str(r.get("msg", "")) for r in recs):
            return 0
        dst = os.path.join(self.base, "training", "golden_candidates")
        n = 0
        for png in sorted(glob.glob(os.path.join(self.base, "shots", "alch_plan_*.png"))):
            if os.path.getmtime(png) < t0 - 60:
                continue
            stem = os.path.splitext(png)[0]
            try:
                os.makedirs(dst, exist_ok=True)
                for ext in (".png", ".json"):
                    if os.path.exists(stem + ext) and not os.path.exists(os.path.join(dst, os.path.basename(stem) + ext)):
                        shutil.copy2(stem + ext, dst)
                n += 1
            except OSError:
                break
        return n


class Crew:
    """Один объект для agent.py: все три помощника."""

    def __init__(self, base, log, say, default_reset=(6, 0)):
        self.time = TimeKeeper(base, default_reset)
        self.store = Storekeeper(base, log, say)
        self.reader = LogReader(base, log, say)

    def after_run(self, t0):
        try:
            self.reader.after_run(t0)
        except Exception as e:                                   # помощник никогда не ломает сбор
            self.reader.log(f"разборщик: отчёт не собран ({e!r})", level="warn")
