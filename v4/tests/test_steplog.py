import json
import os
import time

from core.steplog import StepLog


def _wait(path, n, t=3.0):
    t0 = time.time()
    while time.time() - t0 < t:
        if os.path.exists(path) and len(open(path, encoding="utf-8").read().splitlines()) >= n:
            return
        time.sleep(0.05)


def test_step_writes_record_and_frames(tmp_path):
    os.makedirs(tmp_path / "shots")
    sl = StepLog(str(tmp_path))
    sl.step({"game": "l2m", "why": "x"}, b"BEFORE", b"AFTER")
    sl.step({"game": "l2m", "why": "y"})
    p = os.path.join(sl.dir, "steps.jsonl")
    _wait(p, 2)
    rows = [json.loads(l) for l in open(p, encoding="utf-8")]
    assert [r["n"] for r in rows] == [1, 2]
    assert open(os.path.join(sl.dir, rows[0]["before"]), "rb").read() == b"BEFORE"
    assert "after" not in rows[1]


def test_off_switch_and_reset(tmp_path):
    os.makedirs(tmp_path / "shots")
    (tmp_path / "steplog.off").write_text("")
    sl = StepLog(str(tmp_path))
    sl.step({"a": 1})
    assert sl.dir is None
    (tmp_path / "steplog.off").unlink()
    sl = StepLog(str(tmp_path))
    sl.step({"a": 1})
    d1 = sl.dir
    sl.reset()
    time.sleep(1.1)
    sl.step({"a": 2})
    assert sl.dir != d1 and sl.n == 1


def test_never_raises_on_bad_input(tmp_path):
    os.makedirs(tmp_path / "shots")
    sl = StepLog(str(tmp_path))
    sl.step({"x": object()}, 5, 6)          # не сериализуется / не байты - молча
    assert sl.grab_small(object(), (0, 0, 10, 10)) is None


def test_raw_hook_wraps_input_and_collector_quiet(tmp_path):
    import core.steplog as S
    os.makedirs(tmp_path / "shots")
    sl = StepLog(str(tmp_path))
    calls = []
    S.quiet(False)
    sl.raw_hook("type", {"text": "abc"}, lambda: calls.append(1))
    S.quiet(True)                                    # шаг пишет сборщик сам - дубль не нужен
    sl.raw_hook("type", {"text": "zzz"}, lambda: calls.append(2))
    S.quiet(False)
    assert calls == [1, 2]                           # ввод выполняется всегда
    p = os.path.join(sl.dir, "steps.jsonl")
    _wait(p, 1)
    rows = [json.loads(l) for l in open(p, encoding="utf-8")]
    assert len(rows) == 1 and rows[0]["src"] == "raw" and rows[0]["text"] == "abc" and "caller" in rows[0]


def test_log_event_and_keyframe(tmp_path, monkeypatch):
    import core.steplog as S
    os.makedirs(tmp_path / "shots")
    sl = StepLog(str(tmp_path))
    sl.event("до начала - не пишем")
    assert sl.dir is None
    sl.step({"why": "первый"})
    sl.event("строка журнала", "warn")
    monkeypatch.setattr(S, "_screen_small", lambda: b"KF")
    sl.last_any = 0
    sl._keyframe()
    p = os.path.join(sl.dir, "steps.jsonl")
    _wait(p, 3)
    rows = [json.loads(l) for l in open(p, encoding="utf-8")]
    assert {r.get("src") for r in rows} >= {"log", "keyframe"}


def test_summarize_groups_and_orders(tmp_path):
    import core.steplog as S
    os.makedirs(tmp_path / "shots")
    sl = StepLog(str(tmp_path))
    sl.step({"why": "закрываю сумку", "nick": "Муха", "react": False}, b"a", b"b")
    sl.step({"why": "закрываю сумку", "nick": "Муха", "react": False}, b"a", b"b")
    sl.step({"why": "ок", "nick": "Муха", "react": True})
    sl.step({"src": "verify", "nick": "1715", "what": "«почта»", "ok": False, "detail": "точка осталась"}, None, b"f")
    sl.event("сборщик: RF - меню не открылось", "warn")
    sl.event("тишина 30 с, идёт «паузы»", "warn")        # шум - не попадает
    sl.event("проверка итога: дубль", "warn")            # уже есть как verify
    tg, path = S.summarize(sl)
    assert tg[0].startswith("1715: «почта» - НЕ подтверждено")
    assert any("меню не открылось" in x for x in tg)
    # 07.12: «нет реакции на кадре» - не «требует внимания» (ложное в каждом отчёте), только справка числом
    assert not any("закрываю сумку" in x for x in tg)
    assert len(tg) == 2
    txt = open(path, encoding="utf-8").read()
    assert "Требует внимания: 2" in txt and "без видимой реакции на кадре - 2" in txt


def test_summarize_empty_without_run(tmp_path):
    import core.steplog as S
    assert S.summarize(None) == ([], None)
    os.makedirs(tmp_path / "shots")
    assert S.summarize(StepLog(str(tmp_path))) == ([], None)


def test_summarize_fixed_later_not_attention(tmp_path):
    import core.steplog as S
    os.makedirs(tmp_path / "shots")
    sl = StepLog(str(tmp_path))
    sl.step({"src": "verify", "nick": "Lakemoredi", "what": "«почта»", "ok": False, "detail": "точка появилась"}, None, b"f")
    sl.step({"src": "verify", "nick": "1715", "what": "«почта»", "ok": False, "detail": "точка осталась"}, None, b"f")
    sl.step({"src": "verify", "nick": "Lakemoredi", "what": "«почта»", "ok": True, "detail": "точка погасла"})
    tg, path = S.summarize(sl)
    assert len(tg) == 1 and tg[0].startswith("1715: «почта»")
    txt = open(path, encoding="utf-8").read()
    assert "Требует внимания: 1" in txt and "Исправлено само: 1" in txt and "Lakemoredi" in txt
