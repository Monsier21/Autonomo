"""Offline schedule: which rules are due.

A rule from the app: {"id", "time": "HH:MM", "days": [1..7] (1 - Monday), "enabled", "accounts": [{game, nick}] | []}.
Fires once a day, within WINDOW_MIN minutes after its time (the PC may have been busy or restarting).
"""
import time

WINDOW_MIN = 30


def due(rules, now, fired):
    """now - time.struct_time (the PC's local time); fired - {rule id: "YYYY-MM-DD" of the last firing}."""
    today = time.strftime("%Y-%m-%d", now)
    wd = now.tm_wday + 1                       # 1 - Monday
    mins = now.tm_hour * 60 + now.tm_min
    out = []
    for r in rules or []:
        try:
            if not r.get("enabled", True):
                continue
            days = r.get("days") or [1, 2, 3, 4, 5, 6, 7]
            if wd not in days:
                continue
            hh, mm = str(r["time"]).split(":")
            at = int(hh) * 60 + int(mm)
            if not (0 <= mins - at < WINDOW_MIN):
                continue
            if fired.get(str(r["id"])) == today:
                continue
            out.append(r)
        except Exception:
            continue
    return out
