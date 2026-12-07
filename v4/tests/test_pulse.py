"""Против халтуры: сомнительные алмазы, растущие проверки Тестировщика, репетиции в Тестировщике."""
import json

import pytest

from core.cycle import Runner


def test_diamond_suspicious():
    f = Runner.diamond_suspicious
    assert f(0, "") == "0" and f(0, "81") == "0 (было 81)"
    assert f(40, "100") == "упало с 100 до 40"
    assert f(60, "100") == "" and f(5, "12") == "" and f(500, "400") == ""


def _runner(last, sent, app=None, asked=None, sale=None):
    """app - сколько записано в приложении (None - приложение не отвечает)."""
    r = Runner.__new__(Runner)
    r._last_rw = lambda idx, v=None: last if v is None else None
    r._v1_settings = lambda: {"DiamondsDryRun": "0"}

    def http(method, path, body):
        if method == "GET":
            return (0, "нет связи") if app is None else (200, json.dumps({"amount": app, "last_sale": sale}))
        sent.append((path, body))
        return 200, "ok"

    r._diamond_http = http
    r._diamond_shot = lambda img, tag: None
    r.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    r.ctx = type("C", (), {"notify": lambda s, text, photo=None: (asked if asked is not None else []).append(text)})()
    return r


def test_suspicious_drop_reread_mismatch_not_sent():
    sent = []
    out = _runner("300", sent)._diamond_send(1, "L2m", "X", 40, reread=lambda: 300)
    assert "не отправлено" in out and sent[0][0] == "/api/diamonds/fail"


def test_suspicious_drop_confirmed_in_next_run():
    sent = []
    rn = _runner("300", sent)
    out = rn._diamond_send(1, "L2m", "X", 40, reread=lambda: 40)
    assert "не отправлено до подтверждения" in out and not sent          # первое такое чтение держим (LESSONS R4)
    out = rn._diamond_send(1, "L2m", "X", 40, reread=lambda: 40)
    assert out.startswith("алмазы L2m / X: отправлено: 40 ⚠️ проверьте") and sent[0][0] == "/api/diamonds"


@pytest.mark.parametrize("sale", ["2026-12-04T10:00:00Z", None], ids=["после продажи", "ручная правка или уже принят"])
def test_zero_accepted_at_once_when_app_has_zero(sale):
    sent, asked, rereads = [], [], []
    rn = _runner("500", sent, app=0, asked=asked, sale=sale)
    out = rn._diamond_send(1, "L2m", "X", 0, reread=lambda: rereads.append(1) or 0)
    assert out.startswith("алмазы L2m / X: отправлено: 0") and "проверьте" not in out
    assert sent == [("/api/diamonds", {"game": "L2m", "nickname": "X", "amount": 0})]
    assert not rereads and not asked


def test_zero_unexplained_not_sent_and_asked_once():
    """Продажи нет или она частичная / отменена: в приложении больше 0."""
    sent, asked, rereads = [], [], []
    rn = _runner("0", sent, app=500, asked=asked)
    for _ in range(2):
        out = rn._diamond_send(1, "L2m", "X", 0, reread=lambda: rereads.append(1) or 0)
        assert "подозрительный 0" in out and "не отправлен" in out
    assert len(rereads) == 2 * Runner.ZERO_REREADS
    assert {p for p, _ in sent} == {"/api/diamonds/fail"}
    assert len(asked) == 1 and "500" in asked[0]


def test_zero_misread_not_sent_not_asked():
    sent, asked = [], []
    out = _runner("500", sent, app=500, asked=asked)._diamond_send(1, "L2m", "X", 0, reread=lambda: 500)
    assert "не отправлен" in out and not asked and sent[0][0] == "/api/diamonds/fail"


def test_zero_not_sent_when_app_silent():
    sent, asked = [], []
    out = _runner("0", sent, app=None, asked=asked)._diamond_send(1, "L2m", "X", 0, reread=lambda: 0)
    assert "приложение не ответило" in out and not asked
    assert {p for p, _ in sent} == {"/api/diamonds/fail"}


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


def test_check_launches_only_profiles_without_window():
    """05.12: у Vampir открыт Brinisbar, нет Hanniba - из лаунчера запускаем только профиль 2 (раньше жали «Запустить» первому)."""
    r = Runner.__new__(Runner)
    titles = {7: "VAMPIR - Brinisbar"}
    r.win = type("W", (), {"title": staticmethod(lambda h: titles[h])})()
    r.slot_name = lambda g, sl: {1: "Brinisbar", 2: "Hanniba"}.get(sl)
    assert r.closed_profile_slots("vampir", [1, 2], [7], 1)[0] == [2]
    r.slot_name = lambda g, sl: {1: "Brinisbar", 2: None}.get(sl)                    # ник второго профиля неизвестен
    assert r.closed_profile_slots("vampir", [1, 2], [7], 1)[0] == []                 # - по-старому, по числу окон
    r.slot_name = lambda g, sl: {1: "Brinisbar", 2: "Hanniba"}.get(sl)
    assert r.closed_profile_slots("vampir", [1, 2], [7], 2)[0] == []                 # число не сошлось - по-старому
