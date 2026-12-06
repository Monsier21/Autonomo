import os

from core.collector import Collector


class _Log:
    def __init__(self, base):
        self.base = base
        self.lines = []

    def __call__(self, msg, level="info", **k):
        self.lines.append((level, msg))


def _c(tmp_path):
    c = Collector.__new__(Collector)
    c.log = _Log(str(tmp_path))
    c.stats = {}
    c.ctx = None
    c._steps = lambda: None
    c.rect = lambda h: (0, 0, 10, 10)
    return c


def test_verify_records_and_off_switch(tmp_path):
    c = _c(tmp_path)
    c._verify("l2m", 1, "Муха", "карт: открыть все", False, "x")
    assert c.stats["verify"][0]["ok"] is False and c.log.lines[0][0] == "warn"
    (tmp_path / "verify.off").write_text("")
    c._verify("l2m", 1, "Муха", "y", True)
    assert len(c.stats["verify"]) == 1


def test_verify_menu_verdicts_and_returns_to_world(tmp_path):
    c = _c(tmp_path)
    calls = []
    c.back = lambda g, h, n=3, to_menu=False: calls.append("back")
    c.close_menu = lambda g, h: calls.append("close")
    c.menu_open = lambda g, h: [("menu", [])]
    c.dotted = lambda g, h, lines: ["почта", "сезонный"]
    c._verify_menu("l2m", 1, "1715", ["почта", "бонусы"], {"почта", "бонусы"}, [])
    v = {d["what"]: d for d in c.stats["verify"]}
    assert v["«почта»"]["ok"] is False                     # точка осталась
    assert v["«бонусы»"]["ok"] is True
    assert v["«сезонный»"]["ok"] is False                  # появилась/не видели
    assert calls[-2:] == ["close", "back"] and c._menu_up is False


def test_verify_menu_skips_when_no_sections(tmp_path):
    c = _c(tmp_path)
    c.menu_open = lambda g, h: (_ for _ in ()).throw(AssertionError("меню открывать не нужно"))
    c._verify_menu("l2m", 1, "x", [], set(), [])
    assert "verify" not in c.stats


def test_verify_sleep_minimized_trusts_settle(tmp_path):
    c = _c(tmp_path)
    class W:
        def is_min(self, h): return True
    c.win = W()
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: None})()})()
    c._settle_ok = True
    c._verify_sleep("rf", 5, "Brinisbar")
    assert c.stats["verify"][0]["ok"] is True and "свёрнуто" in c.stats["verify"][0]["detail"]


def test_verify_sleep_window_already_offscreen_not_yet_min(tmp_path):
    c = _c(tmp_path)
    class W:
        def is_min(self, h): return False          # асинхронное сворачивание ещё не отметилось
    c.win = W()
    c.rect = lambda h: (-32000, -32000, 160, 28)
    c.ctx = type("X", (), {"grab": lambda s: type("S", (), {"crop": lambda s, *a: None})()})()
    c._settle_ok = True
    c._verify_sleep("rf", 5, "Hanniba")
    assert c.stats["verify"][0]["ok"] is True
