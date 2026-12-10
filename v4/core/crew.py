"""Three team helpers that do NOT touch the games and do not load the PC: they only write/read small files.

* LogReader ("Log Analyst") - after each Collector run reads the run's journal, groups the warnings,
  marks those repeating from run to run, writes a report to reports/ and accumulates alchemy-plan frames for the verification set.
* Storekeeper - keeps per window the stock of alchemy materials (jewellery +1, items with no enhancement): how many
  cycles it will last, and warns in advance.
* TimeKeeper - from the marks "at this moment the shop had something to buy / everything was sold"
  works out the shop refresh time (the game has no timer). Passes it to the Collector for the shop memory."""
from autonomo.i18n import T  # noqa: E402
import glob
import json
import os
import re
import shutil
import time

from autonomo.platform import events
from .layout import GAMES, NAME_RX

DAY = 86400

from plugins.l2m.crew import Storekeeper, TimeKeeper  # noqa: E402,F401  (L2M helpers - in the L2M plugin)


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


# ---------------- Log Analyst ----------------
class LogReader:
    """After a run: what is new and what repeats. Only reads the journal logs/<date>.jsonl."""
    KEEP_RUNS = 30
    REPEAT_RUNS = 3                 # a warning in this many runs in a row - "repeating"
    START, END = "collector.start", "collector.end"
    IGNORE = ("src.tester", "src.scout", "src.deploy")

    def __init__(self, base, log, say):
        self.base = base
        self.log, self.say = log, say
        self.state_path = os.path.join(base, "crew_state.json")
        self.reports = os.path.join(base, "reports")

    @staticmethod
    def key(msg):
        """A warning without numbers and window names - so that the same thing in different windows counts as one."""
        m = re.sub(r"\b(" + NAME_RX + r"|" + "|".join(GAMES) + r")\s+[^\s:«»(),-]+", r"\1 *", msg)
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
        """Journal records from the last "started" (not earlier than t0 - 60 s) to "finished"."""
        t_from = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0 - 60))
        recs = [r for r in self._records(t0) if str(r.get("ts", "")) >= t_from]
        start = max((i for i, r in enumerate(recs) if self.START in events.codes_of(r)), default=0)
        recs = recs[start:]
        end = next((i for i, r in enumerate(recs) if self.END in events.codes_of(r)), len(recs) - 1)
        return recs[:end + 1]

    def analyse(self, recs):
        warns = {}
        facts = {"cycles": 0, "diamonds": [], "shop_skipped": 0, "waits": "", "spin": []}
        for r in recs:
            m = str(r.get("msg", ""))
            codes = events.codes_of(r)
            if any(c in codes for c in self.IGNORE):
                continue
            if r.get("level") in ("warn", "error"):
                warns.setdefault(self.key(m), {"n": 0, "example": m[:160], "level": r.get("level")})["n"] += 1
            if "alch.spin" in codes:
                facts["spin"].append(int(events.param(r, "secs")))      # roll time as a separate column, does not go into "noise" (your decision 06.12)
            if "alch.cycles" in codes:
                facts["cycles"] += int(events.param(r, "n"))
            if "diamonds.result" in codes:
                facts["diamonds"].append(m.split("алмазы", 1)[1][:60].strip())
            if "shop.skipped" in codes:
                facts["shop_skipped"] += 1
            if "film.summary" in codes:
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
        self.log(T("crew.log_reader_the_report_is", v=len(repeat), v2=len(new), v3=len(warns)))
        return text

    CHRONIC_WINDOW = 10
    CHRONIC_MIN = 3

    def update_ledger(self, st, warns, at):
        """Problem book: for each warning - in which of the last runs it occurred. "Familiar, not critical"
                for years hid what repeats every second run. A chronic one (≥3 of 10) is shown separately and written to
                reports/OPEN_ISSUES.md: this is a queue for fixing, not noise. Gone for 10 runs in a row - removed by itself."""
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

    CANDIDATES_KEEP_DAYS = 7

    def _prune_candidates(self, dst):
        """Copies made by the agent itself: remove alch_plan_* older than CANDIDATES_KEEP_DAYS (only inside dst)."""
        limit = time.time() - self.CANDIDATES_KEEP_DAYS * 86400
        for path in glob.glob(os.path.join(dst, "alch_plan_*")):
            try:
                if os.path.splitext(path)[1] in (".png", ".json") and os.path.getmtime(path) < limit:
                    os.remove(path)
            except OSError:
                pass

    def _collect_candidates(self, recs, t0):
        """The run stopped for lack of items - the alchemy plan frame goes into "candidates" (you look and,
                if it is a new case, add it to the verification set tests/data/golden)."""
        dst = os.path.join(self.base, "training", "golden_candidates")
        self._prune_candidates(dst)
        if not any("alch.no_items" in events.codes_of(r) for r in recs):
            return 0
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
    """One object for agent.py: all three helpers."""

    def __init__(self, base, log, say, default_reset=(6, 0)):
        self.time = TimeKeeper(base, default_reset)
        self.store = Storekeeper(base, log, say)
        self.reader = LogReader(base, log, say)

    def after_run(self, t0):
        try:
            self.reader.after_run(t0)
        except Exception as e:                                   # a helper never breaks collection
            self.reader.log(T("crew.log_reader_the_report_was", e=e), level="warn")
