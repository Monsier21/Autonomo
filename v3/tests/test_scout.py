"""Разведчик: разбор времени, отбор объявлений, окна техработ и пропуск игры."""
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.ai import Decision  # noqa: E402
from core.scout import Scout, strip_html, to_local  # noqa: E402


def test_to_local_timezones():
    u = datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc).timestamp()
    assert to_local("2026-11-27 06:00", "UTC") == u
    assert to_local("2026-11-27 09:00", "МСК") == u
    assert to_local("2026-11-27 07:00", "UTC+1") == u
    assert to_local("2026-11-27 15:00", "KST") == u
    assert to_local("27.11 06:00", "UTC") is None and to_local("2026-11-27 06:00", "???") is None


def test_strip_html():
    assert strip_html("<p>Техработы&nbsp;<b>06:00</b></p><br>конец") == "Техработы 06:00\nконец"


class FakeAgent:
    def __init__(self, args):
        self.args, self.calls = args, 0

    def decide(self, key, question, image=None, context=""):
        self.calls += 1
        return Decision("maintenance", self.args, "", "ai", True)


def test_run_once_creates_window_and_skips_noise(tmp_path):
    said = []
    sc = Scout(str(tmp_path), None, None, lambda *a, **k: None, said.append)
    future = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 86400))
    sc.agent = FakeAgent({"start": f"{future} 06:00", "end": f"{future} 10:00", "tz": "UTC", "note": "все серверы"})
    sc.latest = lambda g, n=8: [(f"{g}/1", "Routine Maintenance Notice", 0, "http://x", lambda: "text"),
                                (f"{g}/2", "New Product Info", 0, "http://y", lambda: "товары")]
    w = sc.run_once()
    assert len(w) == 3 and sc.agent.calls == 3          # по одному объявлению о техработах на игру, товары не читаются
    assert sc.st["seen"]["rf/2"] == "skip" and said and "Техработы RF" in said[0]
    assert sc.active("rf", w[0]["start"] + 60) and not sc.active("rf", w[0]["end"] + 3600)
    sc.run_once()                                        # уже виденные объявления повторно не разбираются
    assert sc.agent.calls == 3
