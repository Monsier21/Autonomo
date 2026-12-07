"""Табло качества: метрики прогона по журналу агента (logs/*.jsonl) по четырём целям команды -
быстрая (время цикла и этапов), точная (сколько раз агент угадывал, а не знал), обучаемая (новые правила
и применённые выученные ответы), автономная (сколько раз понадобился человек). Плюс «слабые места» -
самые частые угадывания, чтобы чинить самое дорогое первым."""
import datetime as dt
import json
import os
import re

from .layout import GAMES, LOG_TITLE, SHORT_BY_LOG, TITLE, game

GUESS = {                       # точность: каждое такое событие - агент не узнал, а угадал или повторил
    "blind": r"вслепую",
    "retry": r"попытка [2-9] из|с \d-й попытки|повторю|вторая попытка|ещё раз",
    "unknown": r"экран не узнан",
    "ai": r"^ИИ Оператор:",
    "fail": r"ПРОВАЛ",
}
# узнал по тексту - НЕ угадывание (экран сна L2M узнаётся только текстом, выбор персонажа текстом раньше картинки):
# считается отдельно, для справки
TEXT = r"по тексту\)"
LEARN = {
    "new": r"предложил новую картинку|связь исправлена|выучил|выучен|запомнил",
    "reused": r"как вы ответили в прошлый раз|из памяти|по прошлому опыту",
}
HUMAN = {                       # автономность: человек понадобился
    "asked": r"жду вашего ответа|спрашиваю вас",
    "stop": r"прогон остановлен",
    "manual": r"вручную|сами\b|зайдите",        # только в предупреждениях/ошибках
}
STAGES = [                      # этап длится от своей отметки до следующей отметки (или конца прогона)
    *[(game(g).get("stage_name", TITLE[g]), rf"^--- {re.escape(LOG_TITLE[g])}: попытка 1 из") for g in GAMES],
    *[tuple(m) for g in GAMES for m in (game(g).get("stage_marks") or [])],
    ("алмазы", r"^алмазы: (читаю|\d+ прочитаны во время цикла)"),
]
ENDS = [r"ПОЛНЫЙ ЦИКЛ v3 закончен", r"^алмазы: отправлено \d+ из"]
CLIENT_OK = re.compile(r"^(" + "|".join(re.escape(x) for x in LOG_TITLE.values()) + r") клиент \d+: ГОТОВО за (\d+) с")
SHORT = SHORT_BY_LOG


def _ts(s):
    try:
        return dt.datetime.fromisoformat(str(s)[:19])
    except ValueError:
        return None


def read_entries(logdir, t0, t1=None):
    """Записи журнала с t0 по t1 (datetime), из файлов этих суток (прогон может перейти через полночь)."""
    t1 = t1 or dt.datetime.now()
    out, day = [], t0.date()
    while day <= t1.date():
        p = os.path.join(logdir, f"{day.isoformat()}.jsonl")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    t = _ts(e.get("ts"))
                    if t and t0 <= t <= t1:
                        e["_t"] = t
                        out.append(e)
        day += dt.timedelta(days=1)
    return out


def weak_key(msg):
    """Одинаковые по смыслу события - один ключ: числа и тексты с экрана убираем, имена экранов оставляем."""
    m = re.sub(r"«[^»]*»", "«…»", msg)
    m = re.sub(r"\(\d+ с\)", "", m)
    m = re.sub(r"(?<![A-Za-zА-Яа-яЁё_])\d+(?![A-Za-zА-Яа-яЁё_])", "#", m)   # l2m_tap2, Lineage2M - не трогаем
    m = re.sub(r"\s+", " ", m).strip()
    return m[:120]


def compute(entries):
    """Метрики прогона: {"secs", "stages": {этап: с}, "clients": {игра: средн. с}, "guess": {...},
    "learn": {...}, "human": {...}, "weak": [[ключ, раз], ...]}."""
    res = {"guess": {k: 0 for k in GUESS}, "learn": {k: 0 for k in LEARN}, "human": {k: 0 for k in HUMAN}, "text": 0}
    if not entries:
        return dict(res, secs=0, stages={}, clients={}, weak=[])
    t_first, t_last = entries[0]["_t"], entries[-1]["_t"]
    res["secs"] = int((t_last - t_first).total_seconds())
    weak, marks, seen, cl = {}, [], set(), {}
    for e in entries:
        msg, lvl = str(e.get("msg", "")), e.get("level", "info")
        if re.search(TEXT, msg):
            res["text"] += 1
        for k, rx in GUESS.items():
            if re.search(rx, msg):
                res["guess"][k] += 1
                wk = weak_key(msg)
                weak[wk] = weak.get(wk, 0) + 1
                break
        for k, rx in LEARN.items():
            if re.search(rx, msg):
                res["learn"][k] += 1
                break
        for k, rx in HUMAN.items():
            if k == "manual" and lvl not in ("warn", "error"):
                continue
            if re.search(rx, msg):
                res["human"][k] += 1
                break
        for name, rx in STAGES:
            if name not in seen and re.search(rx, msg):
                seen.add(name)
                marks.append((e["_t"], name))
        if any(re.search(rx, msg) for rx in ENDS):
            marks.append((e["_t"], None))
        m = CLIENT_OK.search(msg)
        if m:
            cl.setdefault(SHORT[m.group(1)], []).append(int(m.group(2)))
    stages = {}
    for i, (t, name) in enumerate(marks):
        if name is None:
            continue
        nxt = marks[i + 1][0] if i + 1 < len(marks) else t_last
        stages[name] = stages.get(name, 0) + int((nxt - t).total_seconds())
    res["stages"] = stages
    res["clients"] = {g: round(sum(v) / len(v)) for g, v in cl.items()}
    res["weak"] = sorted(([k, n] for k, n in weak.items()), key=lambda x: -x[1])[:10]
    return res


def for_run(logdir, t0, t1=None):
    try:
        return compute(read_entries(logdir, t0, t1))
    except Exception:
        return None


def backfill(api, logdir, log=None):
    """Метрики для прошлых прогонов (до табло): по журналу, один раз. Время сервера - в местное."""
    n = 0
    for r in api.runs_without_metrics() or []:
        try:
            t0 = dt.datetime.fromisoformat(str(r["started_at"]).replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
            t1 = dt.datetime.fromisoformat(str(r["finished_at"]).replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
        except (KeyError, ValueError):
            continue
        m = for_run(logdir, t0, t1)
        if m and m.get("secs"):
            api.put_metrics(r["id"], m)
            n += 1
    if log and n:
        log(f"табло: посчитал метрики прошлых прогонов ({n})")
    return n
