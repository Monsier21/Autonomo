"""Comparing a Collector run with previous ones: a signal if after the latest edit it became noticeably worse.
Record: {ts, secs, accounts, noreact, warns, mode}. The comparison is by seconds per window and "the game did not react" per window,
against the median of the last 5 runs of the same kind. Little history (fewer than 3) - silence."""
import statistics
import time

from .store import atomic_write_json, read_json

KEEP = 40


def load(path):
    d = read_json(path, [])
    return d if isinstance(d, list) else []


def compare(history, rec, kind):
    """-> a list of remark lines (empty - all as usual). history - the earlier records (without rec)."""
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
    """Append a run; return remarks from the comparison with previous ones."""
    hist = load(path)
    notes = compare(hist, dict(rec, kind=kind), kind)
    hist.append(dict(rec, kind=kind, ts=time.strftime("%Y-%m-%d %H:%M")))
    try:
        atomic_write_json(path, hist[-KEEP:], indent=1)
    except OSError:
        pass
    return notes
