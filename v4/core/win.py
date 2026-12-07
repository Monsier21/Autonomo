"""Окна Windows: поиск, положение, активация, перемещение, закрытие (через ctypes, без лишних зависимостей)."""
import ctypes
import ctypes.wintypes as wt
import time

import psutil

user32 = ctypes.windll.user32

SW_RESTORE = 9
WM_CLOSE = 0x0010


def set_dpi_aware():
    """Координаты в физических пикселях (как у AutoHotkey). Вызывать один раз при старте."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


_EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def list_windows(visible_only=True):
    res = []

    def cb(h, _l):
        if not visible_only or user32.IsWindowVisible(h):
            res.append(h)
        return True

    user32.EnumWindows(_EnumProc(cb), 0)
    return res


def title(h):
    n = user32.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(h, buf, n + 1)
    return buf.value


def rect(h):
    r = wt.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def pid(h):
    p = wt.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def exe(h):
    try:
        return psutil.Process(pid(h)).name().lower()
    except Exception:
        return ""


def proc_start(h):
    try:
        return psutil.Process(pid(h)).create_time()
    except Exception:
        return 0.0


def exists(h):
    return bool(h) and bool(user32.IsWindow(h))


def is_min(h):
    return bool(user32.IsIconic(h))


def is_max(h):
    return bool(user32.IsZoomed(h))


def restore(h):
    user32.ShowWindowAsync(h, SW_RESTORE)      # 06.12: синхронный ShowWindow виснет навсегда на окне, которое грузится/не отвечает


def minimize(h):
    """Свернуть, не делая окно активным (SW_SHOWMINNOACTIVE) - фокус пользователя не прыгает."""
    user32.ShowWindowAsync(h, 7)


def move(h, x, y, w, hh):
    # 06.12: MoveWindow ждёт ответа окна - у грузящегося Vampir висел часами (прогон встал на 2 ч). SWP_ASYNCWINDOWPOS
    # (0x4000) возвращается сразу; NOZORDER|NOACTIVATE - фокус и порядок окон не трогаем
    user32.SetWindowPos(h, 0, int(x), int(y), int(w), int(hh), 0x4000 | 0x0004 | 0x0010)


def foreground():
    return user32.GetForegroundWindow()


def activate(h):
    """Вывести окно на передний план (с обходом запрета Windows, как делает AutoHotkey)."""
    if not exists(h):
        return False
    if is_min(h):
        restore(h)
        time.sleep(1.2)          # свёрнутая игра после разворачивания пару кадров рисует старое/чёрное
    if foreground() == h:
        return True
    for _ in range(3):
        user32.keybd_event(0x12, 0, 0, 0)        # Alt вниз-вверх снимает блокировку смены активного окна
        user32.keybd_event(0x12, 0, 2, 0)
        user32.ShowWindowAsync(h, 5)
        user32.BringWindowToTop(h)
        user32.SetForegroundWindow(h)
        time.sleep(0.08)
        if foreground() == h:
            return True
    return foreground() == h


def close(h):
    user32.PostMessageW(h, WM_CLOSE, 0, 0)


def kill_process_of(h, wait=8.0):
    """Закрыть окно, а если не закрылось - завершить процесс."""
    p = pid(h)
    close(h)
    t0 = time.time()
    while time.time() - t0 < wait:
        if not exists(h):
            return True
        time.sleep(0.3)
    try:
        psutil.Process(p).kill()
    except Exception:
        pass
    return not exists(h)


def windows_of(exe_name=None, title_prefix=None, min_w=800, min_h=500, skip_exes=(), only_exe=None):
    """Окна клиентов: по exe или по началу заголовка; свёрнутые тоже считаются."""
    out = []
    for h in list_windows():
        try:
            t = title(h)
            if title_prefix is not None:
                if not t.startswith(title_prefix):
                    continue
                ex = exe(h)
                if ex in skip_exes:
                    continue
                # окно чужой программы с похожим заголовком (эмулятор, браузер): exe прочитан и это не игра.
                # Пустой exe - процесс игры защищён античитом и не читается: такое окно считаем игрой
                if only_exe and ex and ex != only_exe.lower():
                    continue
            elif exe_name is not None and exe(h) != exe_name.lower():
                continue
            if is_min(h):
                if t:
                    out.append(h)
                continue
            _x, _y, w, hh = rect(h)
            if w >= min_w and hh >= min_h:
                out.append(h)
        except Exception:
            continue
    return out


def idle_seconds():
    """Сколько секунд не было ввода с клавиатуры/мыши (чтобы не мешать человеку за ПК)."""
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(li)
    user32.GetLastInputInfo(ctypes.byref(li))
    return (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0


def uptime_seconds():
    return ctypes.windll.kernel32.GetTickCount64() / 1000.0
