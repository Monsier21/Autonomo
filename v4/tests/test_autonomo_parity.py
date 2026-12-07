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


def _js(o):
    """Для сравнения с эталоном: множество - отсортированным списком (порядок set меняется от запуска к запуску)."""
    return sorted(o) if isinstance(o, (set, frozenset)) else repr(o)


def _trace(w):
    return [d if not isinstance(d, dict) else (d.get("kind"), d.get("why")) for d in w.done], list(w.extra), w.cur


GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "autonomo_golden_recordings.json")


@pytest.mark.parametrize("rec", RECS)
def test_plugin_window_run_matches_legacy(rec):
    """07.12: старый Collector._one удалён. Эталон - его шаги на этих записях (снято перед удалением,
    tests/data/autonomo_golden_recordings.json): прогон по плагину должен давать ровно их."""
    import json
    gold = json.load(open(GOLDEN, encoding="utf-8"))
    assert rec in gold, "новая запись - добавьте эталон"
    for _t in range(3):                                # чтение кадров с диска изредка обрывается - повторяем
        try:
            _rep, w = rehearse(os.path.join(REC, rec), BASE)
            break
        except OSError:
            if _t == 2:
                raise
    assert json.loads(json.dumps(_trace(w), ensure_ascii=False, default=_js)) == gold[rec]
    if w.cur == 0 and rec in KNOWN_DIVERGENT:
        pytest.skip(f"запись не проигрывается ({KNOWN_DIVERGENT[rec]}) - сверять нечего")
    assert w.cur > 0
