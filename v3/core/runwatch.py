"""Сравнение прогона Сборщика с прошлыми: сигнал, если после очередной правки стало заметно хуже.
Запись: {ts, secs, accounts, noreact, warns, mode}. Сравнение - по секундам на окно и «игра не отреагировала» на окно,
с медианой последних 5 прогонов того же вида. Мало истории (меньше 3) - молчим."""
import json
import os
import statistics
import time

KEEP = 40


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def compare(history, rec, kind):
    """-> список строк-замечаний (пусто - всё как обычно). history - прежние записи (без rec)."""
    same = [r for r in history if r.get("kind") == kind and r.get("accounts")][-5:]
    if len(same) < 3 or not rec.get("accounts"):
        return []
    out = []
    per = rec["secs"] / rec["accounts"]
    med = statistics.median(r["secs"] / r["accounts"] for r in same)
    if med > 0 and per > med * 1.4:
        out.append(f"дольше обычного: {per:.0f} с на окно против {med:.0f} с (медиана последних {len(same)})")
    nr = rec.get("noreact", 0) / rec["accounts"]
    nmed = statistics.median(r.get("noreact", 0) / r["accounts"] for r in same)
    if nr > nmed * 2 + 1:
        out.append(f"чаще «игра не отреагировала»: {nr:.1f} на окно против {nmed:.1f}")
    wr = rec.get("warns", 0) / rec["accounts"]
    wmed = statistics.median(r.get("warns", 0) / r["accounts"] for r in same)
    if wr > wmed * 2 + 2:
        out.append(f"больше предупреждений: {wr:.1f} на окно против {wmed:.1f}")
    return out


def record(path, rec, kind):
    """Дописать прогон; вернуть замечания по сравнению с прошлыми."""
    hist = load(path)
    notes = compare(hist, dict(rec, kind=kind), kind)
    hist.append(dict(rec, kind=kind, ts=time.strftime("%Y-%m-%d %H:%M")))
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(hist[-KEEP:], f, ensure_ascii=False, indent=1)
    except OSError:
        pass
    return notes
