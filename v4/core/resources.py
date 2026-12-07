"""Ресурсы ПК для фермы: приоритеты игровых процессов и «запуск с оглядкой на видеопамять».

* Приоритеты: игры в фоне спят и почти ничего не считают, но в пиках (вход, загрузка) 13 окон отбирают процессор и
  диск у системы, приложения (Docker) и самого агента. Ставим им процессор «ниже обычного» и ввод-вывод «низкий» -
  то же, что правило в Process Lasso, без отдельной программы. В режиме «я играю» - возвращаем обычный приоритет.
* Видеопамять: новое окно игры при запуске берёт 0,5-1,5 ГБ видеопамяти. Если её почти нет, вылетают УЖЕ работающие
  окна. Поэтому следующий аккаунт запускаем только когда свободно не меньше min_free МБ (ждём, пока прошлые окна
  уснут и отдадут память); не дождались - не запускаем и сообщаем.
"""
import subprocess
import threading
import time

try:
    import psutil
except ImportError:          # тесты на Linux без psutil
    psutil = None


def vram_free_mb():
    """Свободная видеопамять (МБ) или None, если nvidia-smi недоступна."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=5, creationflags=0x08000000)
        return int(r.stdout.strip().splitlines()[0])
    except Exception:
        return None


class Priorities:
    def __init__(self, exes, log):
        self.exes = {e.lower() for e in exes if e}
        self.log = log
        self.mode = None           # "low" | "normal"

    def lasso_running(self):
        """Process Lasso уже управляет приоритетами - не спорим с его правилами (иначе они перетягивали бы друг друга)."""
        if psutil is None:
            return False
        for p in psutil.process_iter(["name"]):
            n = (p.info["name"] or "").lower()
            if n.startswith("processlasso") or n in ("processgovernor.exe", "bitsumsessionagent.exe"):
                return True
        return False

    def apply(self, low=True):
        """low=True - игры «ниже обычного»/I/O низкий; low=False - всё обратно в обычный. Возвращает число изменённых."""
        if psutil is None:
            return 0
        if self.lasso_running():
            if self.mode != "lasso":
                self.mode = "lasso"
                self.log("ресурсы: приоритетами игр управляет Process Lasso - агент их не трогает")
            return 0
        want_cpu = psutil.BELOW_NORMAL_PRIORITY_CLASS if low else psutil.NORMAL_PRIORITY_CLASS
        want_io = getattr(psutil, "IOPRIO_LOW", None) if low else getattr(psutil, "IOPRIO_NORMAL", None)
        n = 0
        for p in psutil.process_iter(["name"]):
            try:
                if (p.info["name"] or "").lower() not in self.exes:
                    continue
                if p.nice() != want_cpu:
                    p.nice(want_cpu)
                    n += 1
                if want_io is not None and p.ionice() != want_io:
                    p.ionice(want_io)
            except (psutil.Error, OSError, ValueError):
                continue
        mode = "low" if low else "normal"
        if n and mode != self.mode:
            self.log(f"ресурсы: игры - приоритет {'ниже обычного, диск низкий' if low else 'обычный (вы играете)'} ({n} проц.)")
        self.mode = mode
        return n


class VramGate:
    def __init__(self, log, say, min_free=1500, wait_sec=180, probe=vram_free_mb, park=None):
        self.log, self.say = log, say
        self.min_free, self.wait_sec, self.probe = min_free, wait_sec, probe
        self.park = park                 # свернуть отработавшие окна (освободить видеопамять), прежде чем ждать
        # 07.12: сколько реально берёт новое окно - замер до запуска и через after_sec после (для подбора min_free)
        self.after_sec = 120
        self.launches = []               # [{what, before, t}] - запуски за время работы агента

    def _track(self, what, free):
        """Запуск разрешён: записать «до» и через after_sec замерить «после» (в отдельном потоке, прогон не ждёт)."""
        if free is None:
            return
        rec = {"what": what, "before": free, "t": time.time()}
        self.launches.append(rec)
        self.log(f"ресурсы: перед запуском {what} свободно видеопамяти {free} МБ")
        if self.after_sec:
            th = threading.Timer(self.after_sec, self._after, args=(rec,))
            th.daemon = True
            th.start()

    def _after(self, rec):
        try:
            now = self.probe()
            if now is None:
                return
            others = [r["what"] for r in self.launches if r is not rec and rec["t"] < r["t"] <= time.time()]
            took = rec["before"] - now
            self.log(f"ресурсы: {rec['what']} - видеопамяти до запуска {rec['before']} МБ, через "
                     f"{self.after_sec // 60} мин {now} МБ: окно заняло примерно {took} МБ"
                     + (f" (за это время запускались ещё: {', '.join(others)} - число общее)" if others else ""))
            rec["after"], rec["took"] = now, took
        except Exception:
            pass

    def ok(self, what):
        """Можно ли запускать следующее окно игры. Ждёт до wait_sec, пока освободится видеопамять."""
        if not self.min_free:
            return True
        t0 = time.time()
        said = False
        while True:
            free = self.probe()
            if free is None or free >= self.min_free:
                if said:
                    self.log(f"ресурсы: видеопамяти стало {free} МБ - запускаю {what}")
                self._track(what, free)
                return True
            if not said:
                said = True
                self.log(f"ресурсы: свободно видеопамяти {free} МБ (нужно {self.min_free}) - жду, пока окна уснут, "
                         f"перед запуском {what}", level="warn")
                if self.park and self.park():            # сначала сворачиваем отработавшие окна - память может освободиться сразу
                    continue
            if time.time() - t0 >= self.wait_sec:
                self.log(f"ресурсы: видеопамять не освободилась за {self.wait_sec // 60} мин - {what} НЕ запускаю, "
                         "чтобы не уронить работающие окна", level="warn")
                if self.say:
                    self.say(f"⚠️ {what}: не запустил - видеопамяти свободно {free} МБ, а нужно {self.min_free}. "
                             "Работающие окна не тронуты. Снизьте графику в играх или закройте лишнее.")
                return False
            self.log.sleep(5)
