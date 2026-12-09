"""PC resources for the farm: game process priorities and "launch with an eye on video memory".

* Priorities: 13 game windows take ~60% CPU together (09.12: L2M ~3% each, Vampir ~5.5%, RF 2-4%) and at peaks
  (login, loading) also the disk - from the system, the app (Docker), the AI and the agent itself. Background windows get
  CPU "below normal", I/O and memory priority low, EcoQoS; the foreground one (the agent's or yours) - normal; all of
  them stay off cores 0-1 (game_cores). Replaces the Process Lasso rules (with Lasso running the agent keeps off).
* Video memory: a new game window takes 0.5-1.5 GB of video memory at launch. If there is almost none, ALREADY running
  windows crash. So the next account is launched only when at least min_free MB is free (we wait for earlier windows to
  fall asleep and give the memory back); if we did not wait - we do not launch and report.
"""
from autonomo.i18n import T  # noqa: E402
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


def parse_cores(spec, n_cpu):
    """'2-15' / '2,3,8-11' -> sorted list of logical CPUs inside 0..n_cpu-1. Empty, 'all', a mistake or fewer than 2
    cores left -> None (all cores: a wrong setting must not squeeze 13 windows onto one core)."""
    spec = (spec or "").strip().lower()
    if not spec or spec in ("all", "off", "0-"):
        return None
    out = set()
    try:
        for part in spec.split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                a, b = part.split("-", 1)
                a = int(a)
                b = int(b) if b.strip() else n_cpu - 1
                out.update(range(a, b + 1))
            else:
                out.add(int(part))
    except ValueError:
        return None
    cores = sorted(c for c in out if 0 <= c < n_cpu)
    if len(cores) < 2 or len(cores) == n_cpu:
        return None
    return cores


# ---- Windows: memory priority, EcoQoS, foreground window (ctypes; on Linux everything is a no-op) ----
_PROCESS_SET_INFORMATION, _PROCESS_QUERY_LIMITED = 0x0200, 0x1000
_ProcessMemoryPriority, _ProcessPowerThrottling = 0, 4
_THROTTLE_SPEED, _THROTTLE_TIMER = 0x1, 0x4          # EcoQoS; ignore the 1 ms timer games ask for (Windows 11)
MEM_LOW, MEM_NORMAL = 2, 5                           # MEMORY_PRIORITY_LOW / MEMORY_PRIORITY_NORMAL

try:
    import ctypes
    from ctypes import wintypes as _wt
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _k32.OpenProcess.restype = _wt.HANDLE
    _k32.OpenProcess.argtypes = [_wt.DWORD, _wt.BOOL, _wt.DWORD]
    _k32.SetProcessInformation.restype = _wt.BOOL
    _k32.SetProcessInformation.argtypes = [_wt.HANDLE, ctypes.c_int, ctypes.c_void_p, _wt.DWORD]
    _k32.CloseHandle.argtypes = [_wt.HANDLE]
    _u32.GetForegroundWindow.restype = _wt.HWND
    _u32.GetWindowThreadProcessId.argtypes = [_wt.HWND, ctypes.POINTER(_wt.DWORD)]

    class _Throttle(ctypes.Structure):
        _fields_ = [("Version", _wt.ULONG), ("ControlMask", _wt.ULONG), ("StateMask", _wt.ULONG)]
except (ImportError, AttributeError, OSError):         # not Windows
    _k32 = _u32 = None


def _set_info(pid, cls, struct):
    """SetProcessInformation for another process. True - applied."""
    if _k32 is None:
        return False
    h = _k32.OpenProcess(_PROCESS_SET_INFORMATION | _PROCESS_QUERY_LIMITED, False, pid)
    if not h:
        return False
    try:
        return bool(_k32.SetProcessInformation(h, cls, ctypes.byref(struct), ctypes.sizeof(struct)))
    finally:
        _k32.CloseHandle(h)


def set_memory_priority(pid, level):
    """Low memory priority: under memory pressure Windows pushes out these pages first (nothing is trimmed in advance)."""
    return _k32 is not None and _set_info(pid, _ProcessMemoryPriority, _wt.ULONG(level))


def set_eco(pid, on):
    """on=True - EcoQoS (slower clocks for this process) + ignore its 1 ms timer request; on=False - back to the
    system's own decision (ControlMask 0), not a forced "off"."""
    if _k32 is None:
        return False
    if not on:
        return _set_info(pid, _ProcessPowerThrottling, _Throttle(1, 0, 0))
    both = _THROTTLE_SPEED | _THROTTLE_TIMER
    return (_set_info(pid, _ProcessPowerThrottling, _Throttle(1, both, both))        # Windows 11
            or _set_info(pid, _ProcessPowerThrottling, _Throttle(1, _THROTTLE_SPEED, _THROTTLE_SPEED)))


def foreground_pid():
    if _u32 is None:
        return 0
    p = _wt.DWORD()
    _u32.GetWindowThreadProcessId(_u32.GetForegroundWindow(), ctypes.byref(p))
    return p.value


LOW, FULL, NORMAL = "low", "full", "normal"


class Priorities:
    """Game windows the agent is NOT working with right now (and nobody plays) give CPU, disk and memory to the rest.

    * background window -> CPU "below normal", disk low, memory priority low, EcoQoS + no 1 ms timer;
    * foreground window (the agent works in it or you play it) and a window younger than fresh_sec (loading, login) ->
      everything normal;
    * all game windows -> cores from game_cores (e.g. 2-15: cores 0-1 stay for Windows, Docker, the agent and the AI);
    * agent exit -> restore(): everything as Windows had it.
    Checked every 0.5 s (tick: one foreground query, processes rescanned every 10 s), a change is made only when a window's
    state changes - a window the agent brings to the front is at full speed within half a second. Process Lasso running -> hands off.
    Memory is never trimmed: it does not lower committed memory, it only makes the games read it back from disk.
    """
    LASSO_EVERY, SCAN_EVERY, RETRY_FAILED = 30, 10, 120

    def __init__(self, exes, log, cores=None, eco=True, fresh_sec=300):
        self.exes = {e.lower() for e in exes if e}
        self.log = log
        self.cores = cores                 # None - all cores
        self.eco = eco
        self.fresh_sec = fresh_sec
        self.state = {}                    # pid -> LOW | FULL (what was applied)
        self.known = {}                    # pid -> create_time of the game processes
        self.failed = {}                   # pid -> time of the failure (retry after RETRY_FAILED)
        self.partial = set()               # parts Windows refused (memory / eco) - said once
        self.mode = None                   # None | "agent" | "lasso"
        self._lasso_t = self._scan_t = 0
        self._said = None
        self._said_t, self._said_n = 0, 0
        self._fg_seen = None
        self.stopped = False               # restore() was called (agent exit) - tick does nothing any more
        self._lock = threading.Lock()      # tick (prio_loop) and restore (tray thread) never interleave
        self.fg_pid = foreground_pid       # tests replace
        self.now = time.time

    def _is_game(self, pid):
        if not pid or psutil is None:
            return False
        try:
            return psutil.Process(pid).name().lower() in self.exes
        except (psutil.Error, OSError):
            return False

    # ---- what runs ----
    def lasso_running(self):
        """Process Lasso already manages priorities - we do not argue with its rules (otherwise they would pull against each other)."""
        if psutil is None:
            return False
        for p in psutil.process_iter(["name"]):
            n = (p.info["name"] or "").lower()
            if n.startswith("processlasso") or n in ("processgovernor.exe", "bitsumsessionagent.exe"):
                return True
        return False

    def procs(self):
        """{pid: create_time} of the game processes."""
        out = {}
        if psutil is None:
            return out
        for p in psutil.process_iter(["name", "create_time"]):
            if (p.info["name"] or "").lower() in self.exes:
                out[p.pid] = p.info["create_time"] or 0
        return out

    # ---- one process ----
    def _set(self, pid, state):
        """Apply LOW / FULL / NORMAL to one process. False - Windows refused the main part (priority)."""
        try:
            p = psutil.Process(pid)
            low = state == LOW
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if low else psutil.NORMAL_PRIORITY_CLASS)
            io = getattr(psutil, "IOPRIO_LOW" if low else "IOPRIO_NORMAL", None)
            if io is not None:
                p.ionice(io)
            want = list(range(psutil.cpu_count() or 1)) if (state == NORMAL or not self.cores) else self.cores
            if sorted(p.cpu_affinity()) != want:
                p.cpu_affinity(want)
        except (psutil.Error, OSError, ValueError):
            return False
        if not set_memory_priority(pid, MEM_LOW if low else MEM_NORMAL):
            self.partial.add("memory")
        if (self.eco or not low) and not set_eco(pid, low and self.eco):
            self.partial.add("eco")
        return True

    # ---- every 2 s ----
    def tick(self):
        """Bring every game window to its state. Returns the number of changes."""
        if psutil is None or self.stopped:
            return 0
        with self._lock:
            return 0 if self.stopped else self._tick()

    def _tick(self):
        now = self.now()
        if now - self._lasso_t >= self.LASSO_EVERY:
            self._lasso_t = now
            lasso = self.lasso_running()
            if lasso and self.mode != "lasso":
                self.log(T("resources.resources_game_priorities_are_managed"))
                self.state.clear()          # Lasso has its own rules now; when it goes away - apply ours anew
            elif not lasso and self.mode == "lasso":
                self.log(T("resources.lasso_gone"))
            self.mode = "lasso" if lasso else "agent"
        if self.mode == "lasso":
            return 0
        fg = self.fg_pid()
        fresh_fg = fg != self._fg_seen and fg not in self.known and self._is_game(fg)
        self._fg_seen = fg
        if now - self._scan_t >= self.SCAN_EVERY or fresh_fg:      # a new game window came to the front - at once
            self._scan_t = now
            self.known = self.procs()
        n = 0
        for pid, born in self.known.items():
            want = FULL if pid == fg or now - born < self.fresh_sec else LOW
            if self.state.get(pid) == want:
                continue
            if pid in self.failed and now - self.failed[pid] < self.RETRY_FAILED:
                continue
            if self._set(pid, want):
                self.state[pid] = want
                self.failed.pop(pid, None)
                n += 1
            else:
                self.failed[pid] = now
        for d in (self.state, self.failed):
            for pid in [p for p in d if p not in self.known]:
                d.pop(pid)
        self._report()
        return n

    def _report(self):
        """A log line only when the picture changes (number of windows, refusals) - not on every window switch."""
        low = sum(1 for s in self.state.values() if s == LOW)
        key = (len(self.failed), tuple(sorted(self.partial)))
        now = self.now()
        # refusals - at once; a new window count alone - at most every 10 min (13 launches in the morning = one line)
        if not self.known or (key == self._said and now - self._said_t < 600):
            return
        if key == self._said and len(self.known) == self._said_n:
            return
        self._said, self._said_t, self._said_n = key, now, len(self.known)
        cores = f"{self.cores[0]}-{self.cores[-1]}" if self.cores else T("resources.all_cores")
        self.log(T("resources.games_managed", total=len(self.known), low=low, cores=cores,
                   eco=T("common.present") if self.eco and "eco" not in self.partial else T("common.no")))
        if self.failed:
            self.log(T("resources.games_refused", n=len(self.failed)), level="warn")
        if self.partial:
            self.log(T("resources.games_partial", what=", ".join(sorted(self.partial))), level="warn")

    def restore(self):
        """Agent exit: every game window back to what Windows had (all cores, normal priority, no forced EcoQoS)."""
        if psutil is None:
            return 0
        with self._lock:
            self.stopped = True
            if self.mode == "lasso":
                return 0
            n = sum(1 for pid in list(self.procs()) if self._set(pid, NORMAL))
            self.state.clear()
        if n:
            self.log(T("resources.games_restored", n=n))
        return n


class VramGate:
    def __init__(self, log, say, min_free=1500, wait_sec=180, probe=vram_free_mb, park=None):
        self.log, self.say = log, say
        self.min_free, self.wait_sec, self.probe = min_free, wait_sec, probe
        self.park = park                 # minimise the finished windows (free video memory) before waiting
        # 07.12: how much a new window really takes - measured before launch and after_sec after (for choosing min_free)
        self.after_sec = 120
        self.launches = []               # [{what, before, t}] - launches during the agent's work
        # 09.12 13:16: L2M 1715 waited for 1500 MB with 1255 free (12 windows, all minimised - nothing to free), while an L2M
        # window really takes ~450-500 MB (8 measurements this morning). The need is per game, from real measurements:
        # 1.6 x the typical window + 300 MB, never above min_free. No measurements - min_free as before
        self.took_file = None            # set by the Runner: <base>/vram_took.json {game: [MB, ...]}
        self._took = None

    @staticmethod
    def _game(what):
        return str(what).split(" ", 1)[0].lower()

    def took(self):
        if self._took is None:
            self._took = {}
            if self.took_file:
                try:
                    import json
                    with open(self.took_file, encoding="utf-8") as f:
                        self._took = {k: [int(x) for x in v][-12:] for k, v in json.load(f).items()}
                except Exception:
                    self._took = {}
        return self._took

    def need(self, what):
        xs = sorted(x for x in self.took().get(self._game(what), []) if x > 0)
        if len(xs) < 3:
            return self.min_free
        typical = xs[len(xs) // 2]
        return max(700, min(self.min_free, int(typical * 1.6 + 300)))

    def _remember(self, what, took):
        d = self.took()
        d.setdefault(self._game(what), []).append(int(took))
        d[self._game(what)] = d[self._game(what)][-12:]
        if self.took_file:
            try:
                import json
                with open(self.took_file, "w", encoding="utf-8") as f:
                    json.dump(d, f)
            except Exception:
                pass

    def _track(self, what, free):
        """Launch allowed: record "before" and measure "after" after after_sec (in a separate thread, the run does not wait)."""
        if free is None:
            return
        rec = {"what": what, "before": free, "t": time.time()}
        self.launches.append(rec)
        self.log(T("resources.resources_before_launching_the_free", what=what, free=free))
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
        if not others and took > 0:              # another launch in the same 2 min - the number is shared, not learned
            self._remember(rec["what"], took)
        self.log(T("resources.vram_after", what=rec['what'], before=rec['before'], mins=self.after_sec // 60, now=now, took=took, others=T("resources.others", others=', '.join(others)) if others else ''))

    def ok(self, what):
        """Whether the next game window may be launched. Waits up to wait_sec for video memory to free up."""
        if not self.min_free:
            return True
        t0 = time.time()
        said = False
        while True:
            free = self.probe()
            need = self.need(what)
            if free is None or free >= need:
                if said:
                    self.log(T("resources.resources_video_memory_became_mb", free=free, what=what))
                self._track(what, free)
                return True
            if not said:
                said = True
                self.log(T("resources.resources_free_video_memory_mb", free=free, min_free=need, what=what), level="warn")
                if self.park and self.park():            # first minimise the finished windows - memory may free up at once
                    continue
            if time.time() - t0 >= self.wait_sec:
                self.log(T("resources.resources_video_memory_was_not", v=self.wait_sec // 60, what=what), level="warn")
                if self.say:
                    self.say(T("resources.not_launched_free_video_memory", what=what, free=free, min_free=need))
                return False
            self.log.sleep(5)
