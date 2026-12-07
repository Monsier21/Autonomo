"""Mouse: click like AutoHotkey SendEvent (hover, press, release)."""
import ctypes
import random
import time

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


def _hv():
    try:
        from .tuning import TUNING
        return TUNING["hover_pre"], TUNING["hover_post"]
    except Exception:
        return 0.1, 0.15


def click(x, y, hover=False, after=0.45, quick_hover=False):
    """hover=True - for launchers: they react to a click only after hovering.
        quick_hover - the game windows themselves (Collector): a short hover - 0.1 + 0.15 s instead of 0.25 + 0.45 s."""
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


click = _wrap("click", click, lambda x, y, *a, **k: {"x": int(x), "y": int(y)})
dclick = _wrap("dclick", dclick, lambda x, y: {"x": int(x), "y": int(y)})
swipe = _wrap("swipe", swipe, lambda x1, y1, x2, y2, *a, **k: {"x": int(x1), "y": int(y1), "x2": int(x2), "y2": int(y2)})
type_text = _wrap("type", type_text, lambda text: {"text": text if len(text) <= 12 else f"<{len(text)} симв.>"})
key_vk = _wrap("key", key_vk, lambda vk, times=1: {"vk": vk, "times": times})
