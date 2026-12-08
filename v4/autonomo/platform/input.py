"""Mouse: click like AutoHotkey SendEvent (hover, press, release)."""
import contextlib
import ctypes
import os
import random
import threading
import time

from autonomo.i18n import T

user32 = ctypes.windll.user32
LEFTDOWN, LEFTUP = 0x0002, 0x0004

# "Human rhythm" (configured by the agent from config.ini, section [human]):
# jitter - click point spread in pixels (inside the button, normal distribution, no further than 2*jitter);
# delay  - pauses after actions are randomly LONGER by 0..delay (only longer - reliability does not suffer);
# glide  - the cursor is brought to the target in several steps, not in a jump.
HUMAN = {"enabled": True, "jitter": 3, "delay": 0.2, "glide": True}


def _jit(x, y):
    if not HUMAN["enabled"] or HUMAN["jitter"] <= 0:
        return x, y
    j = HUMAN["jitter"]
    dx = max(-2 * j, min(2 * j, random.gauss(0, j / 1.5)))
    dy = max(-2 * j, min(2 * j, random.gauss(0, j / 1.5)))
    return x + dx, y + dy


def _wait(sec):
    if HUMAN["enabled"] and HUMAN["delay"] > 0:
        sec *= 1 + random.uniform(0, HUMAN["delay"])
    time.sleep(sec)


def _glide(x, y):
    """Smooth cursor approach (3-6 steps, ~60-120 ms)."""
    if not (HUMAN["enabled"] and HUMAN["glide"]):
        return
    try:
        import ctypes.wintypes as wt
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        sx, sy = pt.x, pt.y
    except Exception:
        return
    n = random.randint(3, 6)
    for i in range(1, n):
        t = i / n
        user32.SetCursorPos(int(sx + (x - sx) * t + random.uniform(-2, 2)), int(sy + (y - sy) * t + random.uniform(-2, 2)))
        time.sleep(random.uniform(0.012, 0.022))


def move(x, y):
    user32.SetCursorPos(int(round(x)), int(round(y)))


# ---- click guard: the click must land in the window we work with --------------------------------------------
# 07.12 (offline run): the Netmarble launcher opened over the game and covered its confirmation dialog; clicks went "blind" by screen
# coordinates into the wrong window, and nobody knew which window was active at the press. So before a click we check which top-level
# window is UNDER the point: it must be the target window (or a window of the same process - its own popups). Otherwise we bring the target
# forward and check again; if it is still covered we do NOT click, say who covers it and return False ("no reaction" - the step retries).
# The target is set by target(h) around the work with a window (run_client, Collector.click); without a target nothing is checked.
GUARD = {"enabled": True, "retries": 2, "ignore_exes": ()}
LOG = None                                   # log function (set by the agent); None - silent
_tl = threading.local()
_told = {}


@contextlib.contextmanager
def target(h):
    """The window the clicks inside the block are meant for."""
    prev = getattr(_tl, "h", 0)
    _tl.h = h
    try:
        yield
    finally:
        _tl.h = prev


def _root_at(x, y):
    import ctypes.wintypes as wt
    h = user32.WindowFromPoint(wt.POINT(int(x), int(y)))
    return user32.GetAncestor(h, 2) if h else 0          # GA_ROOT


def _desc(h):
    """Short description of a window for the journal: 'exe: title'."""
    if not h:
        return ""
    try:
        from . import windows as W
        return f"{W.exe(h) or '?'}: {W.title(h)[:40]}"
    except Exception:
        return "?"


def snapshot(x, y):
    """What is active and what is under the point - goes to the step journal with every click."""
    try:
        return {"fg": _desc(user32.GetForegroundWindow()), "under": _desc(_root_at(x, y))}
    except Exception:
        return {}


def _belongs(root, h):
    """The window under the point is the target itself or belongs to the same process (its own popup/dialog)."""
    if root == h:
        return True
    from . import windows as W
    p = W.pid(root)
    if not p:                                # cannot tell (protected process) - do not block
        return True
    if p == os.getpid() or W.exe(root) in GUARD["ignore_exes"]:
        return True                          # the agent's own overlay or an exe the user told us to ignore
    return p == W.pid(h)


def _tell(msg):
    now = time.time()
    if LOG and now - _told.get(msg, 0) > 20:
        _told[msg] = now
        try:
            LOG(msg, level="warn")
        except Exception:
            pass


def allowed(x, y):
    """May we click at (x, y)? True also when there is no target / the guard is off / the window is gone."""
    h = getattr(_tl, "h", 0)
    if not (h and GUARD["enabled"]):
        return True
    try:
        from . import windows as W
        if not W.exists(h):
            return True
        for i in range(GUARD["retries"] + 1):
            root = _root_at(x, y)
            if root and _belongs(root, h):
                return True
            if i < GUARD["retries"]:
                W.activate(h)
                time.sleep(0.25)
        _tell(T("input.click_blocked", who=_desc(root), win=_desc(h)))
        return False
    except Exception:
        return True                          # the guard must never break the work itself


def _hv():
    try:
        from .tuning import TUNING
        return TUNING["hover_pre"], TUNING["hover_post"]
    except Exception:
        return 0.1, 0.15


def click(x, y, hover=False, after=0.45, quick_hover=False):
    """hover=True - for launchers: they react to a click only after hovering.
        quick_hover - the game windows themselves (Collector): a short hover - 0.1 + 0.15 s instead of 0.25 + 0.45 s."""
    if not allowed(x, y):
        return False
    x, y = _jit(x, y)
    if hover:
        _glide(x - 6, y - 4)
        move(x - 6, y - 4)
        _wait(_hv()[0] if quick_hover else 0.25)
        move(x, y)
        _wait(_hv()[1] if quick_hover else 0.45)
    else:
        _glide(x, y)
        move(x, y)
        _wait(0.08)
    user32.mouse_event(LEFTDOWN, 0, 0, 0, 0)
    time.sleep(random.uniform(0.06, 0.11) if HUMAN["enabled"] else 0.07)
    user32.mouse_event(LEFTUP, 0, 0, 0, 0)
    if after:
        _wait(after)
    return True


def swipe(x1, y1, x2, y2, steps=12, dur=0.4):
    """Mouse drag (wake from sleep mode)."""
    move(x1, y1)
    time.sleep(0.05)
    user32.mouse_event(LEFTDOWN, 0, 0, 0, 0)
    for i in range(1, steps + 1):
        move(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
        time.sleep(dur / steps)
    user32.mouse_event(LEFTUP, 0, 0, 0, 0)


def dclick(x, y):
    """Double click (use an item in the bag) - two presses in a row at one point, with no jitter between them."""
    if not allowed(x, y):
        return False
    x, y = _jit(x, y)
    _glide(x, y)
    move(x, y)
    _wait(0.08)
    for _ in range(2):
        user32.mouse_event(LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.05)
        user32.mouse_event(LEFTUP, 0, 0, 0, 0)
        time.sleep(0.09)
    _wait(0.3)
    return True


class _KI(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_void_p)]


class _MI(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_void_p)]


class _IU(ctypes.Union):
    _fields_ = [("ki", _KI), ("mi", _MI)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _IU)]


def _key_unicode(ch, up):
    inp = _INPUT(type=1)
    inp.u.ki = _KI(0, ord(ch), 0x0004 | (0x0002 if up else 0), 0, None)       # KEYEVENTF_UNICODE (+KEYUP)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def type_text(text):
    """Type text into the active field (with Unicode characters - independent of the keyboard layout)."""
    for ch in text:
        _key_unicode(ch, False)
        time.sleep(0.03)
        _key_unicode(ch, True)
        time.sleep(random.uniform(0.06, 0.12))


def key_vk(vk, times=1):
    """Key by code (Backspace 0x08, Enter 0x0D)."""
    for _ in range(times):
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.03)
        user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.05)


# ---- step journal: interception of all input (core/steplog.install sets HOOK); without HOOK nothing changes
HOOK = None


def _wrap(kind, fn, describe):
    def w(*a, **k):
        hk = HOOK
        if hk is None:
            return fn(*a, **k)
        try:
            info = describe(*a, **k)
        except Exception:
            info = {}
        return hk(kind, info, lambda: fn(*a, **k))
    w.__name__ = fn.__name__
    w.__doc__ = fn.__doc__
    return w


click = _wrap("click", click, lambda x, y, *a, **k: dict(snapshot(x, y), x=int(x), y=int(y)))
dclick = _wrap("dclick", dclick, lambda x, y: dict(snapshot(x, y), x=int(x), y=int(y)))
swipe = _wrap("swipe", swipe, lambda x1, y1, x2, y2, *a, **k: {"x": int(x1), "y": int(y1), "x2": int(x2), "y2": int(y2)})
type_text = _wrap("type", type_text, lambda text: {"text": text if len(text) <= 12 else f"<{len(text)} симв.>"})
key_vk = _wrap("key", key_vk, lambda vk, times=1: {"vk": vk, "times": times})
