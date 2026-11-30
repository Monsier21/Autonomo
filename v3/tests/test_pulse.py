"""Против халтуры: сомнительные алмазы, растущие проверки Тестировщика, репетиции в Тестировщике."""
import json

from core.cycle import Runner


def test_diamond_suspicious():
    f = Runner.diamond_suspicious
    assert f(0, "") == "0" and f(0, "81") == "0 (было 81)"
    assert f(40, "100") == "упало с 100 до 40"
    assert f(60, "100") == "" and f(5, "12") == "" and f(500, "400") == ""


def _runner(last, sent):
    r = Runner.__new__(Runner)
    r._last_rw = lambda idx, v=None: last if v is None else None
    r._v1_settings = lambda: {"DiamondsDryRun": "0"}
    r._diamond_http = lambda m, p, b: (sent.append((p, b)) or (200, "ok"))
    r._diamond_shot = lambda img, tag: None
    r.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    return r


def test_suspicious_reread_mismatch_not_sent():
    sent = []
    out = _runner("300", sent)._diamond_send(1, "L2m", "X", 0, reread=lambda: 300)
    assert "не отправлено" in out and sent[0][0] == "/api/diamonds/fail"


def test_suspicious_confirmed_sent_with_flag():
    sent = []
    rn = _runner("300", sent)
    out = rn._diamond_send(1, "L2m", "X", 0, reread=lambda: 0)
    assert "не отправлено до подтверждения" in out and not sent          # первое такое чтение держим (LESSONS R4)
    out = rn._diamond_send(1, "L2m", "X", 0, reread=lambda: 0)            # то же число в следующем прогоне - отправляем с флагом
    assert out.startswith("алмазы L2m / X: отправлено: 0 ⚠️ проверьте") and sent[0][0] == "/api/diamonds"


def test_tester_rehearsals_run(tmp_path, monkeypatch):
    import os
    from core.tester import Tester
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    t = Tester.__new__(Tester)
    t.base, t.state_path = base, str(tmp_path / "tester.json")
    t.log = lambda *a, **k: None
    msgs = []
    t.notify = msgs.append
    t.check_rehearsals("тест")
    st = json.load(open(t.state_path, encoding="utf-8"))
    assert st["reh_total"] >= 5 and st["reh_bad"] == 0, msgs
