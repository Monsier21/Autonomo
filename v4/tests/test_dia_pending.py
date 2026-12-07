from core.cycle import Runner


def _r(responses):
    r = Runner.__new__(Runner)
    r.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    r._v1_settings = lambda: {"DiamondsToken": "t"}
    seq = list(responses)
    import types
    def http(self, m, p, b):
        return seq.pop(0) if seq else (0, "x")
    r._diamond_http = types.MethodType(http, r)
    return r


def test_flush_sends_pending_and_stops_when_app_still_silent():
    r = _r([(200, "ok")])
    r._dia_pending = {"L2m|1715": {"game": "L2m", "nickname": "1715", "amount": 40}}
    assert r.flush_pending_diamonds() == (1, 0)
    r = _r([(0, "timeout")])
    r._dia_pending = {"a": {"game": "L2m", "nickname": "a", "amount": 1}, "b": {"game": "L2m", "nickname": "b", "amount": 2}}
    assert r.flush_pending_diamonds() == (0, 2)


def test_http_short_when_app_already_slow(monkeypatch):
    import time
    import requests
    r = Runner.__new__(Runner)
    r.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    r._v1_settings = lambda: {"DiamondsToken": "t"}
    seen = []
    def req(*a, **k):
        seen.append(k["timeout"])
        raise requests.exceptions.ReadTimeout()
    monkeypatch.setattr(requests, "request", req)
    r._app_slow_until = time.time() + 100
    assert r._diamond_http("PUT", "/x", {})[0] == 0
    assert seen == [6]
