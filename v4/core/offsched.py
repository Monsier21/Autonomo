"""Расписание офлайна: какие правила пора выполнить.

Правило из приложения: {"id", "time": "ЧЧ:ММ", "days": [1..7] (1 - понедельник), "enabled", "accounts": [{game, nick}] | []}.
Срабатывает один раз в день, в течение WINDOW_MIN минут после своего времени (ПК мог быть занят или перезапускаться).
"""
import time

WINDOW_MIN = 30


def due(rules, now, fired):
    """now - time.struct_time (местное время ПК); fired - {id правила: "ГГГГ-ММ-ДД" последнего срабатывания}."""
    today = time.strftime("%Y-%m-%d", now)
    wd = now.tm_wday + 1                       # 1 - понедельник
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
