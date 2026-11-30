"""Перезапуск агента v3 без окон и подтверждений. Запускается задачей планировщика «GameLauncher v3 RESTART»
(она с повышенными правами, поэтому может закрыть работающего агента). Утренний цикл НЕ запускает."""
import os
import subprocess
import sys
import time

import psutil

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
me = os.getpid()
for p in psutil.process_iter(["pid", "name", "cmdline"]):
    try:
        args = [os.path.basename(a).lower() for a in (p.info["cmdline"] or [])]
        if p.info["pid"] != me and "agent.py" in args and "python" in (p.info["name"] or "").lower():
            p.kill()
            p.wait(10)
    except (psutil.Error, OSError):
        pass
time.sleep(1.5)
pyw = os.path.join(BASE, ".venv", "Scripts", "pythonw.exe")
if not os.path.exists(pyw):
    pyw = sys.executable
subprocess.Popen([pyw, os.path.join(BASE, "agent.py")], cwd=BASE, close_fds=True,
                 creationflags=0x00000008 | 0x00000200)   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
