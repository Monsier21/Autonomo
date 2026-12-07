"""Autonomo этап 2: прогон окна по плагину игры даёт ТЕ ЖЕ нажатия, что и прежний Collector._one.
Каждая запись показом прогоняется дважды (по-старому и по плагину) - последовательность шагов, лишние действия и итог
должны совпасть."""
import os

import pytest

from core.rehearsal import KNOWN_DIVERGENT, rehearse

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REC = os.path.join(BASE, "training", "recordings")
PLUGIN_GAMES = ("l2m", "rf", "vampir")
RECS = sorted(d for d in os.listdir(REC) if d.split("_")[0] in PLUGIN_GAMES and d != "_superseded"
              and any(f.endswith(".jpg") for f in os.listdir(os.path.join(REC, d)))) \
    if os.path.isdir(REC) else []          # запись без кадров (rf_20261127_154859 - только steps.json) не проигрывается


def _trace(w):
    return [d if not isinstance(d, dict) else (d.get("kind"), d.get("why")) for d in w.done], list(w.extra), w.cur


@pytest.mark.parametrize("rec", RECS)
def test_plugin_window_run_matches_legacy(rec, monkeypatch):
    import core.routine as R
    calls = []
    orig = R.run_window
    monkeypatch.setattr(R, "run_window", lambda *a, **k: calls.append(1) or orig(*a, **k))
    _rep1, w1 = rehearse(os.path.join(REC, rec), BASE)
    assert not calls                                   # по-старому - плагин не трогали
    _rep2, w2 = rehearse(os.path.join(REC, rec), BASE, autonomo=True)
    if "offline" not in rec:                           # офлайн идёт мимо прогона окна (send_offline)
        assert calls, "прогон по плагину не включился"
    assert _trace(w2) == _trace(w1)
    if w1.cur == 0 and rec in KNOWN_DIVERGENT:
        pytest.skip(f"запись не проигрывается и по-старому ({KNOWN_DIVERGENT[rec]}) - сверять нечего")
    assert w1.cur > 0                                  # запись реально проигралась, а не обе пустые
