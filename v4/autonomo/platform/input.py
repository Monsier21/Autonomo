"""Мышь: клик как у AutoHotkey SendEvent (наведение, нажатие, отпускание)."""
import ctypes
import random
import time

user32 = ctypes.windll.user32
LEFTDOWN, LEFTUP = 0x0002, 0x0004

# «Человечный ритм» (настраивается агентом из config.ini, раздел [human]):
#   jitter - разброс точки клика в пикселях (в пределах кнопки, по нормальному закону, не дальше 2*jitter);
#   delay  - паузы после действий случайно ДЛИННЕЕ на 0..delay (только длиннее - надёжность не страдает);
#   glide  - курсор подводится к цели за несколько шагов, а не прыжком.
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
    """Плавный подвод курсора (3-6 шагов, ~60-120 мс)."""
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
    """hover=True - для лаунчеров: они реагируют на клик только после наведения.
    quick_hover - окна самих игр (сборщик): наведение коротким - 0.1 + 0.15 с вместо 0.25 + 0.45 с."""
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
    """Протяжка мышью (выход из спящего режима)."""
    move(x1, y1)
    time.sleep(0.05)
    user32.mouse_event(LEFTDOWN, 0, 0, 0, 0)
    for i in range(1, steps + 1):
        move(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
        time.sleep(dur / steps)
    user32.mouse_event(LEFTUP, 0, 0, 0, 0)


def dclick(x, y):
    """Двойной щелчок (использовать предмет в сумке) - два нажатия подряд в одной точке, без дрожания между ними."""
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
    """Набрать текст в активное поле (буквами Юникода - не зависит от раскладки клавиатуры)."""
    for ch in text:
        _key_unicode(ch, False)
        time.sleep(0.03)
        _key_unicode(ch, True)
        time.sleep(random.uniform(0.06, 0.12))


def key_vk(vk, times=1):
    """Клавиша по коду (Backspace 0x08, Enter 0x0D)."""
    for _ in range(times):
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.03)
        user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.05)


# ---- журнал шагов: перехват всего ввода (core/steplog.install ставит HOOK); без HOOK - ничего не меняется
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
