"""AI agents "Failure Analysis" and "Predictor" - read the agent journal (logs/*.jsonl).

Failure Analysis: after each run it groups warnings/errors (without window numbers and times), takes the 3 most
important and sends: what broke, why and what to fix. Causes come from known patterns; for unfamiliar ones it
asks the local neural network. The report is also in analyst_last.json (handy for debugging).

Predictor: once a day (together with the summary) it looks at 14 days of history: when and in which game failures are most frequent,
which windows die/freeze more often, whether maintenance repeats on the same weekday. It warns in advance
and proposes hours for extra window checks (the agent runs them itself).
"""
from autonomo.i18n import T  # noqa: E402
import collections
import datetime as dt
import glob
import json
import os
import re

from autonomo.platform import events as evt
from .layout import NAME_RX

KNOWN = [  # (pattern, cause, what to fix)
    (r"экран не узнан", "незнакомый экран (новое окно/событие игры)",
     "Оператор спросит вас в приложении (уровень «Предлагает»); после ответа запомнит"),
    (r"окно экономии не открылось|экономию энергии включить не удалось",
     "персонаж ещё бежал/телепортировался после запуска расписания", "агент повторяет сам; если часто - увеличить паузу"),
    (r"ник.*не прочит|строка \d+ - \?|не переключил", "Purple не успел переключить аккаунт или ник не прочитался",
     "смотрите снимок purple_row*; при повторах - увеличить ожидание после OK"),
    (r"галочки встали не так", "Purple не успел отметить галочку", "агент исправляет в том же окне"),
    (r"шестер[её]нк.*не открыл", "окно шестерёнки не открылось", "смотрите снимок purple_gear_fail*"),
    (r"в шестер[её]нке не нашёл|не нашёл этот аккаунт",
     "строка аккаунта в шестерёнке не опознана (ник у кнопки или метка почты не прочитались)",
     "смотрите снимок purple_nick_notfound и строки «выбираю строку …» в журнале"),
    (r"Purple просит войти заново|пароль", "аккаунт давно не входил - Purple просит пароль",
     "зайдите в этот аккаунт вручную один раз"),
    (r"окно игры не открылось", "аккаунт выбран, но игра не запустилась", "смотрите снимок purple_no_window"),
    (r"ПРОВАЛ", "клиент не дошёл до охоты", "смотрите снимок fail_* в журнале прогона"),
    (r"НЕ РАСПОЗНАНО|не прочитано", "число алмазов не прочиталось", "смотрите снимок в diamond_shots"),
    (r"нет окна|окно не найдено|НЕТ ОКНА", "окно аккаунта не открыто", "проверьте, запущен ли аккаунт"),
    (r"нейросеть недоступна|Ollama", "локальная нейросеть не отвечает", "агент перезапускает Ollama сам"),
]


def _norm(msg):
    m = re.sub(r"\d+", "#", msg)
    m = re.sub(r"«[^»]{20,}»", "«…»", m)
    return m[:140]


def read_log(base, since, until=None):
    """Journal lines (dict) from since to until (datetime)."""
    out = []
    d = since.date()
    while d <= (until or dt.datetime.now()).date():
        p = os.path.join(base, "logs", d.strftime("%Y-%m-%d") + ".jsonl")
        if os.path.exists(p):
            with open(p, encoding="utf-8", errors="ignore") as f:
                for ln in f:
                    try:
                        e = json.loads(ln)
                        t = dt.datetime.fromisoformat(e["ts"])
                    except (ValueError, KeyError):
                        continue
                    if t >= since and (until is None or t <= until):
                        e["_t"] = t
                        out.append(e)
        d += dt.timedelta(days=1)
    return out


class Analyst:
    def __init__(self, base, ai, log, say):
        self.base, self.ai, self.log, self.say = base, ai, log, say

    def analyse(self, events):
        bad = [e for e in events if e.get("level") in ("warn", "error") and "run.stopped" not in evt.codes_of(e)]
        groups = collections.OrderedDict()
        for e in bad:
            k = _norm(e["msg"])
            g = groups.setdefault(k, {"n": 0, "err": False, "example": e["msg"], "shot": e.get("shot")})
            g["n"] += 1
            g["err"] |= e.get("level") == "error"
            g["shot"] = g["shot"] or e.get("shot")
        top = sorted(groups.values(), key=lambda g: (not g["err"], -g["n"]))[:3]
        items = []
        unknown = []
        for g in top:
            hit = next(((c, f) for rx, c, f in KNOWN if re.search(rx, g["example"], re.I)), None)
            item = {"problem": g["example"][:160], "count": g["n"], "cause": hit[0] if hit else "",
                    "fix": hit[1] if hit else "", "shot": g["shot"]}
            items.append(item)
            if not hit:
                unknown.append(item)
        if unknown and self.ai:
            try:
                if self.ai.status()[0]:
                    q = ("Ты помогаешь отлаживать агента, который управляет окнами MMORPG (запуск, вход, автоохота, сон). "
                         "Для каждой проблемы из журнала дай вероятную причину и что поправить, коротко по-русски. "
                         'Ответ JSON: {"items": [{"cause": "...", "fix": "..."}]} в том же порядке.\n'
                         + "\n".join(f"{i + 1}. {u['problem']} (раз: {u['count']})" for i, u in enumerate(unknown)))
                    ans = self.ai.ask(q, None, timeout=120) or {}
                    for u, a in zip(unknown, ans.get("items", [])):
                        u["cause"] = str(a.get("cause", ""))[:200] + " (ИИ)"
                        u["fix"] = str(a.get("fix", ""))[:200]
            except Exception as e:
                self.log(T("analyst.failure_analysis_the_neural_network", e=e), level="warn")
        return items, len(bad)

    def after_run(self, title, started, ok):
        try:
            events = read_log(self.base, started)
            items, nbad = self.analyse(events)
            with open(os.path.join(self.base, "analyst_last.json"), "w", encoding="utf-8") as f:
                json.dump({"run": title, "at": dt.datetime.now().isoformat(timespec="seconds"), "warnings": nbad,
                           "items": items}, f, ensure_ascii=False, indent=1, default=str)
            if not items:
                return
            lines = [f"🔎 Почему сбой · {title}", ""]
            for it in items[:3]:
                prob = re.sub(r"^(" + NAME_RX + r"|запуск " + NAME_RX + r"):?\s*", "", it["problem"])[:90]
                lines.append(f"• {prob}" + (f" ×{it['count']}" if it["count"] > 1 else ""))
                if it["cause"]:
                    lines.append(f"  → {it['cause'][:110]}")
            if len(items) > 3:
                lines.append(f"…ещё {len(items) - 3}, подробности в журнале прогона")
            # urgent (straight to Telegram) - only if there were errors; warnings alone - into the morning summary
            has_err = any(e.get("level") == "error" for e in events)
            self.say("analyst:" + title + ":" + _norm(items[0]["problem"])[:60], "\n".join(lines), has_err and not ok)
        except Exception as e:
            self.log(T("analyst.failure_analysis_error", e=e), level="warn")


class Predictor:
    def __init__(self, base, log, say):
        self.base, self.log, self.say = base, log, say
        self.path = os.path.join(base, "predictor.json")

    def study(self, days=14):
        now = dt.datetime.now()
        ev = read_log(self.base, now - dt.timedelta(days=days))
        fails = [e for e in ev if "client.failed" in evt.codes_of(e)]
        by_hour = collections.Counter(e["_t"].hour for e in fails)
        by_game = collections.Counter(evt.param(e, "title") for e in fails)
        deaths = collections.Counter()
        for e in ev:
            if "client.dead" in evt.codes_of(e):
                deaths[(evt.param(e, "title"), str(evt.param(e, "client_no")), e["_t"].date())] += 1
        dead_days = collections.Counter((g, c) for g, c, _ in deaths)
        maint = collections.Counter()
        for e in ev:
            m = re.search(r"(?:техработы|Разведчик).*?(" + NAME_RX + ")", e.get("msg", ""))
            if m and "техработ" in e.get("msg", ""):
                maint[(m.group(1), e["_t"].strftime("%a"), e["_t"].hour)] += 1
        warns = []
        hot = [h for h, n in by_hour.most_common(3) if n >= 3]
        if hot:
            warns.append("Сбои чаще всего около " + ", ".join(f"{h:02d}:00" for h in hot)
                         + " - добавлю проверку окон через 20 минут после этого времени.")
        for (g, c), n in dead_days.items():
            if n >= 3:
                warns.append(f"{g} клиент {c}: персонажа убивают {n} дн. из {days} - стоит сменить точку охоты/расписание.")
        for g, n in by_game.most_common(2):
            if n >= 4:
                warns.append(f"{g}: {n} провалов за {days} дн. - самое слабое место, смотрите «Разбор сбоев».")
        for (g, wd, h), n in maint.items():
            if n >= 2:
                warns.append(f"{g}: техработы повторяются ({wd}, около {h:02d}:00) - в это время окна не трогаю.")
        res = {"at": now.isoformat(timespec="seconds"), "fails": len(fails), "hot_hours": hot, "warnings": warns}
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        return res

    def extra_checks(self):
        """Hour:minute of the extra window checks (20 min after the "hot" hours), at most 2 per day."""
        try:
            with open(self.path, encoding="utf-8") as f:
                hot = json.load(f).get("hot_hours", [])
        except (OSError, ValueError):
            return []
        return [f"{h:02d}:20" for h in hot[:2]]

    def daily(self):
        try:
            r = self.study()
            if r["warnings"]:
                self.say("predictor:" + dt.date.today().isoformat(),
                         T("analyst.predictor_report", items='\n'.join('• ' + w for w in r['warnings'])), False)
            self.log(T("analyst.predictor_failures_in_14_days", v=r['fails'], v2=len(r['warnings'])))
        except Exception as e:
            self.log(T("analyst.predictor_error", e=e), level="warn")
