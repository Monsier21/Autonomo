"""Click guard: the click must land in the window we work with (07.12: a launcher covered the game's dialog)."""
import ctypes
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if not hasattr(ctypes, "windll"):                       # tests on Linux: fake WinAPI
    ctypes.windll = types.SimpleNamespace(user32=types.SimpleNamespace())
if not hasattr(ctypes, "WINFUNCTYPE"):
    ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
from autonomo.platform import input as inp  # noqa: E402
from autonomo.platform import windows as W  # noqa: E402

GAME, GAME_POPUP, LAUNCHER = 100, 101, 200


class World:
    """Fake desktop: who is under the point, which process a window belongs to."""
    def __init__(self):
        self.under = GAME
        self.pids = {GAME: 11, GAME_POPUP: 11, LAUNCHER: 22}
        self.activated = 0
        self.clicks = []
        self.logs = []


def setup(monkeypatch, w):
    monkeypatch.setattr(inp, "_root_at", lambda x, y: w.under)
    monkeypatch.setattr(inp, "_desc", lambda h: f"win{h}")
    monkeypatch.setattr(W, "exists", lambda h: True)
    monkeypatch.setattr(W, "pid", lambda h: w.pids.get(h, 0))
    monkeypatch.setattr(W, "exe", lambda h: "game.exe" if w.pids.get(h) == 11 else "other.exe")
    monkeypatch.setattr(W, "activate", lambda h: setattr(w, "activated", w.activated + 1) or True)
    monkeypatch.setattr(inp.time, "sleep", lambda s: None)
    monkeypatch.setattr(inp, "LOG", lambda m, level="info": w.logs.append(str(m)))
    inp._told.clear()
    inp.GUARD.update(enabled=True, retries=2, ignore_exes=())


def test_own_popup_is_allowed(monkeypatch):
    w = World()
    setup(monkeypatch, w)
    w.under = GAME_POPUP
    with inp.target(GAME):
        assert inp.allowed(10, 10)
    assert w.activated == 0


def test_covered_window_blocks_click(monkeypatch):
    w = World()
    setup(monkeypatch, w)
    w.under = LAUNCHER
    with inp.target(GAME):
        assert not inp.allowed(10, 10)
    assert w.activated == 2                                   # tried to bring the game forward
    assert w.logs and "win200" in w.logs[0] and "win100" in w.logs[0]    # said who covers it


def test_activation_uncovers_and_click_goes(monkeypatch):
    w = World()
    setup(monkeypatch, w)
    w.under = LAUNCHER
    monkeypatch.setattr(W, "activate", lambda h: setattr(w, "under", GAME) or True)
    with inp.target(GAME):
        assert inp.allowed(10, 10)


def test_no_target_or_guard_off_never_blocks(monkeypatch):
    w = World()
    setup(monkeypatch, w)
    w.under = LAUNCHER
    assert inp.allowed(10, 10)                                # no target - old behaviour
    inp.GUARD["enabled"] = False
    with inp.target(GAME):
        assert inp.allowed(10, 10)


def test_ignored_exe_and_unreadable_pid(monkeypatch):
    w = World()
    setup(monkeypatch, w)
    w.under = LAUNCHER
    inp.GUARD["ignore_exes"] = ("other.exe",)
    with inp.target(GAME):
        assert inp.allowed(10, 10)
    inp.GUARD["ignore_exes"] = ()
    w.pids[LAUNCHER] = 0                                      # protected process - cannot tell, do not block
    with inp.target(GAME):
        assert inp.allowed(10, 10)


def test_click_function_does_not_press_when_blocked(monkeypatch):
    w = World()
    setup(monkeypatch, w)
    pressed = []
    monkeypatch.setattr(inp, "move", lambda x, y: None)
    monkeypatch.setattr(inp, "_glide", lambda x, y: None)
    monkeypatch.setattr(inp, "_wait", lambda s: None)
    monkeypatch.setattr(inp, "user32", types.SimpleNamespace(mouse_event=lambda *a: pressed.append(a)))
    inp.HOOK = None
    w.under = LAUNCHER
    with inp.target(GAME):
        assert inp.click(10, 10) is False
        assert inp.dclick(10, 10) is False
    assert not pressed                                        # nothing was pressed
    w.under = GAME
    with inp.target(GAME):
        assert inp.click(10, 10) is True
    assert pressed                                            # the covered-free window gets its click


def test_target_is_restored_and_nested():
    with inp.target(1):
        with inp.target(2):
            assert inp._tl.h == 2
        assert inp._tl.h == 1
    assert inp._tl.h == 0
