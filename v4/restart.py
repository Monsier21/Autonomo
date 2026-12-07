"""Перезапуск агента деплоером: дождаться выхода старого, запустить новый; новый не поднялся за 2 мин -
вернуть последнюю рабочую копию кода (.deploy/agent_good) и запустить её; не поднялась и она - через 5 мин
ещё одна попытка, потом сообщение в Telegram. Не импортирует код агента (работает, даже если он сломан)."""
import os
import shutil
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(BASE, ".deploy")


def alive(pid):
    try:
        import psutil
        return psutil.pid_exists(pid)
    except ImportError:
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259


def start(exe):
    t = time.time()
    p = subprocess.Popen([exe, os.path.join(BASE, "agent.py")], cwd=BASE, creationflags=0x00000008)
    marker = os.path.join(D, "started")
    while time.time() - t < 120:
        time.sleep(2)
        if os.path.exists(marker) and os.path.getmtime(marker) >= t - 1:
            return p, True
        if p.poll() is not None:
            break
    return p, False


def telegram(text):
    """Сообщение напрямую через Telegram (агента нет - секретаря тоже нет). Токен из config.ini не выводится."""
    try:
        import configparser
        import urllib.parse
        import urllib.request
        cp = configparser.ConfigParser()
        cp.read(os.path.join(BASE, "config.ini"), encoding="utf-8")
        tok, chat = cp.get("telegram", "token", fallback=""), cp.get("telegram", "chat", fallback="")
        if not tok or not chat:
            return
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data=data, timeout=20).read()
    except Exception:
        pass


def last_try(exe, why):
    """Не поднялся и после отката: через 5 минут ещё раз (могла мешать занятость ПК), потом - сообщение."""
    time.sleep(300)
    p, ok = start(exe)
    if ok:
        telegram(f"⚠️ Агент поднялся только с повторной попытки через 5 мин ({why}). Проверь журнал.")
        return
    try:
        p.kill()
    except Exception:
        pass
    telegram(f"🛑 Агент не запускается ({why}), в том числе после отката и повтора через 5 мин. "
             "Игры фармят как были, но проверок и алмазов нет. Ошибка - в v4\\agent_crash.txt; "
             "запусти агента ярлыком «Agent v4» или напиши Claude.")


def main():
    old, exe = int(sys.argv[1]), sys.argv[2]
    t0 = time.time()
    while alive(old) and time.time() - t0 < 60:
        time.sleep(1)
    p, ok = start(exe)
    if ok:
        return
    try:
        p.kill()                       # завис на окне ошибки - держит «уже запущен»
    except Exception:
        pass
    good = os.path.join(D, "agent_good")
    if not os.path.isdir(good):
        with open(os.path.join(D, "rollback.txt"), "w", encoding="utf-8") as f:
            f.write("новый агент не запустился, а рабочей копии для отката нет - см. agent_crash.txt")
        p, ok = start(exe)
        if not ok:
            try:
                p.kill()
            except Exception:
                pass
            last_try(exe, "рабочей копии для отката нет")
        return
    for root, _d, files in os.walk(good):
        rel = os.path.relpath(root, good)
        for fn in files:
            dst = os.path.join(BASE, rel, fn)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(root, fn), dst)
    with open(os.path.join(D, "rollback.txt"), "w", encoding="utf-8") as f:
        f.write(time.strftime("%H:%M") + ": новый код агента не запустился за 2 мин - вернул прошлую рабочую версию "
                "(ошибка запуска - в agent_crash.txt)")
    p, ok = start(exe)
    if not ok:
        try:
            p.kill()
        except Exception:
            pass
        last_try(exe, "откат на прошлую версию не помог")


if __name__ == "__main__":
    main()
