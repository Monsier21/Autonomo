"""Quality board: run metrics from the agent journal (logs/*.jsonl) by the team's four goals -
fast (cycle and stage time), accurate (how many times the agent guessed rather than knew), learnable (new rules
and applied learned answers), autonomous (how many times a human was needed). Plus "weak spots" -
the most frequent guesses, to fix the most expensive first."""
from autonomo.i18n import T  # noqa: E402
import datetime as dt
import json
import os
import re

from autonomo.platform import events
from .layout import GAMES, LOG_TITLE, SHORT_BY_LOG, TITLE, game

# Categories are event codes (autonomo/platform/events.py), not message wording.
GUESS = {                       # accuracy: each such event - the agent did not recognise but guessed or repeated
    "blind": "guess.blind",
    "retry": "guess.retry",
    "unknown": "guess.unknown_screen",
    "ai": "guess.ai",
    "fail": "client.fail",
}
# recognised by text - NOT a guess (the L2M sleep screen is recognised only by text, character selection by text before the picture):
# counted separately, for reference
TEXT = "guess.by_text"
LEARN = {
    "new": "learn.new",
    "reused": "learn.reused",
}
HUMAN = {                       # autonomy: a human was needed
    "asked": "human.asked",
    "stop": "run.stopped",
    "manual": "human.manual",   # only in warnings/errors
}
# Stage start marks: the client-attempt event of a game (title from layout) + game-owned message patterns (layout stage_marks)
STAGES = [(game(g).get("stage_name", TITLE[g]), LOG_TITLE[g]) for g in GAMES]
STAGE_MARKS = [tuple(m) for g in GAMES for m in (game(g).get("stage_marks") or [])]   # (name, regex on the message)
ENDS = ["run.cycle_end", "diamonds.done"]
SHORT = SHORT_BY_LOG


def _ts(s):
    try:
        return dt.datetime.fromisoformat(str(s)[:19])
    except ValueError:
        return None


def read_entries(logdir, t0, t1=None):
    """Journal records from t0 to t1 (datetime), from the files of those days (a run may cross midnight)."""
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
    """Events equal in meaning - one key: numbers and screen texts are removed, screen names are kept."""
    m = re.sub(r"«[^»]*»", "«…»", msg)
    m = re.sub(r"\(\d+ с\)", "", m)
    m = re.sub(r"(?<![A-Za-zА-Яа-яЁё_])\d+(?![A-Za-zА-Яа-яЁё_])", "#", m)   # l2m_tap2, Lineage2M - not touched
    m = re.sub(r"\s+", " ", m).strip()
    return m[:120]


def compute(entries):
    """Run metrics: {"secs", "stages": {stage: s}, "clients": {game: avg s}, "guess": {...},
        "learn": {...}, "human": {...}, "weak": [[key, times], ...]}."""
    res = {"guess": {k: 0 for k in GUESS}, "learn": {k: 0 for k in LEARN}, "human": {k: 0 for k in HUMAN}, "text": 0}
    if not entries:
        return dict(res, secs=0, stages={}, clients={}, weak=[])
    t_first, t_last = entries[0]["_t"], entries[-1]["_t"]
    res["secs"] = int((t_last - t_first).total_seconds())
    weak, marks, seen, cl = {}, [], set(), {}
    for e in entries:
        msg, lvl = str(e.get("msg", "")), e.get("level", "info")
        codes = events.codes_of(e)
        if TEXT in codes:
            res["text"] += 1
        for k, code in GUESS.items():
            if code in codes:
                res["guess"][k] += 1
                if TEXT not in codes:         # recognised-by-text lines are not "weak spots" (the app used to filter them by wording)
                    wk = weak_key(msg)
                    weak[wk] = weak.get(wk, 0) + 1
                break
        for k, code in LEARN.items():
            if code in codes:
                res["learn"][k] += 1
                break
        for k, code in HUMAN.items():
            if k == "manual" and lvl not in ("warn", "error"):
                continue
            if code in codes:
                res["human"][k] += 1
                break
        if "client.attempt" in codes and events.param(e, "att") == 1:
            title = events.param(e, "title")
            for name, t in STAGES:
                if t == title and name not in seen:
                    seen.add(name)
                    marks.append((e["_t"], name))
        if "diamonds.start" in codes and "алмазы" not in seen:
            seen.add("алмазы")
            marks.append((e["_t"], "алмазы"))
        for name, rx in STAGE_MARKS:
            if name not in seen and re.search(rx, msg):
                seen.add(name)
                marks.append((e["_t"], name))
        if any(c in codes for c in ENDS):
            marks.append((e["_t"], None))
        if "client.ready" in codes and events.param(e, "title") in SHORT:
            cl.setdefault(SHORT[events.param(e, "title")], []).append(int(events.param(e, "secs")))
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
    """Metrics for past runs (before the board): from the journal, once. Server time - to local."""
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
        log(T("metrics.dashboard_calculated_metrics_of_past", n=n))
    return n
