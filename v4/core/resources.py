"""PC resources for the farm: game process priorities and "launch with an eye on video memory".

* Priorities: background games sleep and compute almost nothing, but at peaks (login, loading) 13 windows take CPU and
  disk from the system, the app (Docker) and the agent itself. We set them CPU "below normal" and I/O "low" -
  the same as a Process Lasso rule, without a separate program. In "I'm playing" mode - back to normal priority.
* Video memory: a new game window takes 0.5-1.5 GB of video memory at launch. If there is almost none, ALREADY running
  windows crash. So the next account is launched only when at least min_free MB is free (we wait for earlier windows to
  fall asleep and give the memory back); if we did not wait - we do not launch and report.
"""
import subprocess
import threading
import time

try:
    import psutil
except ImportError:          # tests on Linux without psutil
    psutil = None


def vram_free_mb():
    """Free video memory (MB) or None if nvidia-smi is unavailable."""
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
        """Process Lasso already manages priorities - we do not argue with its rules (otherwise they would pull against each other)."""
        if psutil is None:
            return False
        for p in psutil.process_iter(["name"]):
            n = (p.info["name"] or "").lower()
            if n.startswith("processlasso") or n in ("processgovernor.exe", "bitsumsessionagent.exe"):
                return True
        return False

    def apply(self, low=True):
        """low=True - games "below normal"/I/O low; low=False - everything back to normal. Returns the number changed."""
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
        self.park = park                 # minimise the finished windows (free video memory) before waiting
        # 07.12: how much a new window really takes - measured before launch and after_sec after (for choosing min_free)
        self.after_sec = 120
        self.launches = []               # [{what, before, t}] - launches during the agent's work

    def _track(self, what, free):
        """Launch allowed: record "before" and measure "after" after after_sec (in a separate thread, the run does not wait)."""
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
        now = self.probe()                    # probe itself never raises (None - nvidia-smi unavailable)
        if now is None:
            return
        others = [r["what"] for r in self.launches if r is not rec and rec["t"] < r["t"] <= time.time()]
        took = rec["before"] - now
        rec["after"], rec["took"] = now, took
        self.log(f"ресурсы: {rec['what']} - видеопамяти до запуска {rec['before']} МБ, через "
                 f"{self.after_sec // 60} мин {now} МБ: окно заняло примерно {took} МБ"
                 + (f" (за это время запускались ещё: {', '.join(others)} - число общее)" if others else ""))

    def ok(self, what):
        """Whether the next game window may be launched. Waits up to wait_sec for video memory to free up."""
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
                if self.park and self.park():            # first minimise the finished windows - memory may free up at once
                    continue
            if time.time() - t0 >= self.wait_sec:
                self.log(f"ресурсы: видеопамять не освободилась за {self.wait_sec // 60} мин - {what} НЕ запускаю, "
                         "чтобы не уронить работающие окна", level="warn")
                if self.say:
                    self.say(f"⚠️ {what}: не запустил - видеопамяти свободно {free} МБ, а нужно {self.min_free}. "
                             "Работающие окна не тронуты. Снизьте графику в играх или закройте лишнее.")
                return False
            self.log.sleep(5)
