from core.cycle import Runner


class L:
    def __call__(self, *a, **k): self.last = a
    def check_stop(self): pass
    def sleep(self, s): pass


def mk():
    r = Runner.__new__(Runner)
    r.log = L()
    r.games = {"rf": 1, "l2m": 1}
    r.is_off = lambda k, n: False
    tg = [(1, "RF Online", "Brinisbar", "x", "#1", "rf"), (2, "L2M", "Муха", "y", "Муха", "l2m")]
    r.diamond_targets = lambda: tg
    r.target_window = lambda kind, match, nick=None: {"rf": 11, "l2m": 22}[kind]
    r.read_rf_diamond = lambda idx, g, n, h, k="rf": f"алмазы {g} / {n}: отправлено: 5 | 200 ok"
    r.read_vampir_diamond = lambda idx, g, n, h, k="vampir": f"алмазы {g} / {n}: отправлено: 5 | 200 ok"
    r.read_l2m_diamond = lambda idx, g, n, h: (_ for _ in ()).throw(AssertionError("L2M уже прочитан"))
    r.settled = []
    r.settle_window = lambda k, h, **kw: r.settled.append(h)
    r.offline_lines = lambda: []
    r.order_key = lambda k, n: 0
    r.sync_diamond_targets = lambda: None
    r._diamond_http = lambda *a: (200, "")
    return r


def test_inline_then_rest():
    r = mk()
    r._dia = {"targets": r.diamond_targets(), "done": {2: "алмазы L2M / Муха: отправлено: 7 | 200 ok"}, "busy": False}
    r.diamond_inline("rf", 11)                       # RF прочитан сразу после запуска и усыплён
    assert 1 in r._dia["done"] and r.settled == [11]
    r.diamond_inline("rf", 11)                       # второй раз то же окно не читается
    assert r.settled == [11]
    sent, total, _ = r.read_diamonds(from_app=False, pre=r._dia["done"])
    assert (sent, total) == (2, 2) and r.settled == [11]   # конец цикла никого не будит повторно
    assert any(l.strip() == "7" for l in r.diamond_lines)   # 10.12: account line only for changed ones


def test_inline_off_outside_cycle():
    r = mk()
    r._dia = None
    r.diamond_inline("rf", 11)
    assert r.settled == []


def test_l2m_inline_quiet_retry_then_defer():
    r = mk()
    calls = []
    r.read_l2m_diamond = lambda idx, g, n, h: calls.append(r._quiet_dia) or f"алмазы {g} / {n}: НЕ РАСПОЗНАНО, ничего не отправлено"
    r.win = type("W", (), {"rect": lambda s, h: (0, 0, 10, 10)})()
    r.ctx = type("C", (), {})()
    r._dia = {"targets": r.diamond_targets(), "done": {}, "busy": False}
    r.diamond_inline("l2m", 22)
    assert calls == [True, True] and 2 not in r._dia["done"]   # два тихих чтения, дочитает конец цикла
    assert r._quiet_dia is False
