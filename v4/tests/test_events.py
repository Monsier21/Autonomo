"""Event codes: classification of known messages, and analysts give the same answer from codes and from legacy text."""
import datetime as dt
import json
import os

from autonomo.platform import events
from core import metrics


def test_classify_known_messages():
    cases = {
        "RF клиент 2: ГОТОВО за 95 с (попытка 1)": ("client.ready", {"title": "RF", "client_no": 2, "secs": 95}),
        "--- Lineage2M: попытка 1 из 3": ("client.attempt", {"title": "Lineage2M", "att": 1}),
        "сборщик: L2M x - алхимия: золотая цель выпала за 41 с": ("alch.spin", {"secs": 41}),
        "=== ПОЛНЫЙ ЦИКЛ v3 закончен за 100 с: готово 3 из 3 ===": ("run.cycle_end", {}),
        "алмазы: отправлено 5 из 5 за 2 мин 3 с": ("diamonds.done", {}),
        "прогон остановлен (F12 / меню)": ("run.stopped", {}),
        "Vampir клиент 1: ПРОВАЛ на 'x' - y": ("client.failed", {"title": "Vampir", "client_no": 1}),
    }
    for msg, (code, params) in cases.items():
        codes, got = events.classify(msg)
        assert code in codes, (msg, codes)
        for k, v in params.items():
            assert got.get(k) == v, (msg, k, got)


def test_old_records_without_codes_are_classified():
    assert events.has({"msg": "тап вслепую"}, "guess.blind")
    assert events.param({"msg": "золотая цель выпала за 7 с"}, "secs") == 7
    assert events.codes_of({"msg": "x", "codes": ["a.b"]}) == ["a.b"]


def test_metrics_same_from_codes_and_from_text():
    t0 = dt.datetime(2026, 12, 7, 8, 0, 0)
    msgs = ["=== ПОЛНЫЙ ЦИКЛ v3 начат (x) ===", "тап вслепую", "повторю ещё раз", "экран не узнан",
            "ИИ Оператор: жду (a)", "жду вашего ответа", "выучил кнопку", "из памяти"]
    with_codes, legacy = [], []
    for i, m in enumerate(msgs):
        base = {"_t": t0 + dt.timedelta(seconds=i * 5), "level": "info", "msg": m}
        codes, params = events.classify(m)
        with_codes.append(dict(base, codes=codes, **params))
        legacy.append(base)
    a, b = metrics.compute(with_codes), metrics.compute(legacy)
    assert a == b
    assert a["guess"]["blind"] == 1 and a["guess"]["retry"] == 1 and a["learn"]["new"] == 1 and a["human"]["asked"] == 1


def test_journal_writes_codes(tmp_path):
    from autonomo.platform.log import Log
    log = Log(str(tmp_path))
    log("RF клиент 1: ГОТОВО за 12 с (попытка 1)")
    day = [f for f in os.listdir(tmp_path / "logs") if f.endswith(".jsonl")][0]
    rec = json.loads((tmp_path / "logs" / day).read_text(encoding="utf-8").splitlines()[-1])
    assert rec["code"] == "client.ready" and rec["secs"] == 12 and rec["client_no"] == 1
