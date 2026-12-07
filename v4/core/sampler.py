"""Sampling profiler of a run: every 0.1 s looks at where the Collector thread is now and at the end prints
which lines and functions the time went to (including sleep/waits). At the same time it temporarily raises the agent's priority."""
import os
import sys
import threading
import time
from collections import Counter

try:
    import psutil
except Exception:                                            # noqa: BLE001
    psutil = None

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class RunSampler:
    def __init__(self, interval=0.1):
        self.interval = interval
        self.tid = None
        self.stop_ev = None
        self.th = None
        self.self_c, self.incl_c, self.n = Counter(), Counter(), 0
        self._old_nice = None

    def _short(self, fr):
        f = fr.f_code.co_filename
        f = os.path.relpath(f, _HERE) if f.startswith(_HERE) else os.path.basename(f)
        return f"{f}:{fr.f_code.co_name}"

    def start(self, tid=None):
        self.stop(quiet=True)
        self.tid = tid or threading.get_ident()
        self.self_c, self.incl_c, self.n = Counter(), Counter(), 0
        self.stop_ev = threading.Event()
        self._raise_priority()
        self.th = threading.Thread(target=self._loop, args=(self.stop_ev,), name="run-sampler", daemon=True)
        self.th.start()

    def _raise_priority(self):
        try:
            if psutil is not None and os.name == "nt":
                p = psutil.Process()
                self._old_nice = p.nice()
                p.nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
        except Exception:                                    # noqa: BLE001
            self._old_nice = None

    def _restore_priority(self):
        try:
            if psutil is not None and self._old_nice is not None:
                psutil.Process().nice(self._old_nice)
        except Exception:                                    # noqa: BLE001
            pass
        self._old_nice = None

    def _loop(self, ev):
        while not ev.wait(self.interval):
            fr = sys._current_frames().get(self.tid)
            if fr is None:
                continue
            self.n += 1
            leaf = f"{self._short(fr)}:{fr.f_lineno}"
            if fr.f_code.co_name == "sleep" and fr.f_back is not None:      # who exactly sleeps: the line that calls sleep
                up = fr.f_back
                leaf += " <- " + f"{self._short(up)}:{up.f_lineno}"
                if up.f_back is not None:
                    leaf += " <- " + f"{self._short(up.f_back)}:{up.f_back.f_lineno}"
            self.self_c[leaf] += 1
            seen = set()
            while fr is not None:
                k = self._short(fr)
                if k not in seen:
                    seen.add(k)
                    self.incl_c[k] += 1
                fr = fr.f_back

    def stop(self, quiet=False):
        if self.stop_ev is None:
            return None
        self.stop_ev.set()
        self.stop_ev = None
        self._restore_priority()
        if quiet or not self.n:
            return None
        n = self.n
        top_self = "; ".join(f"{k} {c * self.interval:.0f} с ({100 * c // n}%)" for k, c in self.self_c.most_common(22))
        skip = ("threading.py", "agent.py:", "collector.py:run", "collector.py:collect")
        top_incl = "; ".join(f"{k} {100 * c // n}%" for k, c in self.incl_c.most_common(40)
                             if not any(s in k for s in skip))[:1800]
        return top_self, top_incl
