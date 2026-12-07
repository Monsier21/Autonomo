"""Journal: human-readable text + JSONL events + sending events to the app. Screenshots are JPEG."""
import datetime as dt
import json
import os
import threading
import time

from autonomo.i18n import Msg

from . import events, safedel
from .errors import Stopped  # noqa: F401  (re-export: agent.py imports from here)


class Log:
    def __init__(self, base, api=None):
        self.base = base
        self.logdir = os.path.join(base, "logs")
        self.shotdir = os.path.join(base, "shots")
        os.makedirs(self.logdir, exist_ok=True)
        os.makedirs(self.shotdir, exist_ok=True)
        self.api = api
        self.run_id = None
        self.lock = threading.Lock()
        self.last_msg = ""
        self.last_tick = time.time()
        self.stop_flag = threading.Event()
        self.ctx = {}            # game / client for events
        self.cat = "паузы"       # what we are waiting for now (for measuring run time)
        self.tm = {}             # category -> [seconds waited, how many times]
        self.last_thread = None  # the thread that wrote to the journal last (the silence watchdog looks at it)
        self._silence_started = False

    # --- stop
    deadline = None          # unix time: a game in the full cycle must finish before it (core/cycle.py), otherwise GameTimeout

    def check_stop(self):
        if self.stop_flag.is_set():
            raise Stopped()
        if self.deadline and time.time() > self.deadline:
            from .errors import GameTimeout
            raise GameTimeout()

    def sleep(self, sec):
        t0 = time.time()
        t_end = t0 + sec
        while time.time() < t_end:
            self.check_stop()
            time.sleep(min(0.1, max(0.0, t_end - time.time())))
        rec = self.tm.setdefault(self.cat, [0.0, 0])
        rec[0] += time.time() - t0
        rec[1] += 1

    def phase(self, cat):
        """with log.phase('ocr'): ... - all waiting inside is counted into this category (to measure where the time goes)."""
        import contextlib

        @contextlib.contextmanager
        def cm():
            old, self.cat = self.cat, cat
            try:
                yield
            finally:
                self.cat = old
        return cm()

    # --- records
    def __call__(self, msg, level="info", shot=None, **extra):
        now = dt.datetime.now()
        line = now.strftime("%Y-%m-%d %H:%M:%S") + "  " + msg
        ev = {"ts": now.isoformat(timespec="seconds"), "level": level, "msg": msg, **self.ctx, **extra}
        if isinstance(msg, Msg):                   # a catalog message: its id and declared codes, not the (translated) wording
            ev["msg"] = str(msg)
            ev["codes"] = list(dict.fromkeys([msg.id, *msg.codes]))
            ev.setdefault("code", msg.id)
            for k, v in msg.params.items():
                ev.setdefault(k, v)
        elif "codes" not in ev:                    # event codes: analysts read these, not the wording of the message
            codes, params = events.classify(msg)
            ev["codes"] = codes
            if codes:
                ev.setdefault("code", codes[0])
            for k, v in params.items():
                ev.setdefault(k, v)
        if shot:
            ev["shot"] = os.path.basename(shot)
        with self.lock:
            with open(os.path.join(self.base, "agent_log.txt"), "a", encoding="utf-8") as f:
                f.write(line + "\n")
            with open(os.path.join(self.logdir, now.strftime("%Y-%m-%d") + ".jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            self.last_msg, self.last_tick = msg, time.time()
            self.last_thread = threading.get_ident()
        try:                                       # single run timeline: journal lines go into steps.jsonl next to the steps
            from . import journal as steplog
            if steplog.INSTANCE is not None:
                steplog.INSTANCE.event(msg, level)
        except Exception:
            pass
        self.start_silence_watch()
        if self.api and self.run_id:
            self.api.event(self.run_id, {**ev, "ts": now.astimezone().isoformat(timespec="seconds")}, shot)

    # --- silence watchdog: the run is going but the journal has been empty for long - write where exactly it is stuck (05.12: "huge delays"
    # with not one line in the journal, the cause had to be guessed)
    SILENCE_STEPS = (30, 60, 120, 240, 480, 900)
    SILENCE_POLL = 5
    STOP_GRACE = 90               # "Stop" pressed, the run is silent for longer - restart the agent

    def start_silence_watch(self):
        if self._silence_started:
            return
        self._silence_started = True
        threading.Thread(target=self._silence_loop, daemon=True, name="silence-watch").start()

    def _where(self, tid):
        import sys
        import traceback
        fr = sys._current_frames().get(tid)
        if fr is None:
            return "?"
        st = traceback.extract_stack(fr)
        keep = [f for f in st if os.sep + "core" + os.sep in f.filename or f.filename.endswith("agent.py")] or st[-2:]
        return " <- ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in reversed(keep[-3:])) or "?"

    def _all_threads(self):
        """What ALL agent threads are doing (except the watchdog): the helpers (Scout, Tester, Analyst) take text recognition
                from the Collector in the background - this line shows who was working during the silence."""
        import sys
        import traceback
        names = {t.ident: t.name for t in threading.enumerate()}
        out = []
        for tid, fr in sys._current_frames().items():
            if tid == threading.get_ident() or names.get(tid) == "silence-watch":
                continue
            st = [f for f in traceback.extract_stack(fr) if os.sep + "core" + os.sep in f.filename or f.filename.endswith("agent.py")]
            if not st and tid == self.last_thread:
                out.append(f"{names.get(tid, tid)}: (поток прогона вне Python - в системном вызове)")
            if st:
                out.append(f"{names.get(tid, tid)}: " + " <- ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}"
                                                               for f in reversed(st[-3:])))
        # 06.12: the run thread first, and not 6 threads but all: in the morning's 2 h hang the list was cut off at the helpers,
        # and where the run itself stood could not be seen
        lt = self.last_thread
        out.sort(key=lambda x: 0 if lt and x.startswith(f"{names.get(lt, lt)}:") else 1)
        return " | ".join(out[:12])

    def _silence_loop(self):
        told, tick = 0, None
        while True:
            time.sleep(self.SILENCE_POLL)
            try:
                if not self.run_id or not self.last_thread:
                    told, tick = 0, None
                    continue
                if tick != self.last_tick:
                    told, tick = 0, self.last_tick
                gap = time.time() - self.last_tick
                if self.stop_flag.is_set() and gap >= self.STOP_GRACE and getattr(self, "hang_cb", None) \
                        and getattr(self, "_stop_escalated", None) != self.run_id:
                    # 06.12 (you: "after Stop the process still goes on"): "Stop" pressed, the run is silent for 90 s and has not ended -
                    # the thread is stuck where the "Stop" flag is not checked (a system call). We do not wait 15 min - restart
                    self._stop_escalated = self.run_id
                    self.hang_cb(gap)
                    continue
                if told < len(self.SILENCE_STEPS) and gap >= self.SILENCE_STEPS[told]:
                    told += 1
                    where = self._all_threads() or self._where(self.last_thread)
                    if gap >= 120 and not getattr(self, "_hang_dumped", None) == tick:
                        # 06.12: the full stack of ALL threads (including those stuck in a system call) to a file: it shows where it stopped
                        self._hang_dumped = tick
                        try:
                            import faulthandler
                            hp = os.path.join(self.logdir, "hang_" + dt.datetime.now().strftime("%Y%m%d_%H%M%S") + ".txt")
                            with open(hp, "w", encoding="utf-8") as hf:
                                faulthandler.dump_traceback(file=hf, all_threads=True)
                            where += f" [полный стек: {os.path.basename(hp)}]"
                        except Exception:
                            pass
                    now = dt.datetime.now()
                    ev = {"ts": now.astimezone().isoformat(timespec="seconds"), "level": "warn",
                          "msg": f"тишина {int(gap)} с, идёт «{self.cat}»: {where}", **self.ctx}
                    with self.lock:
                        with open(os.path.join(self.base, "agent_log.txt"), "a", encoding="utf-8") as f:
                            f.write(now.strftime("%Y-%m-%d %H:%M:%S") + "  " + ev["msg"] + "\n")
                        with open(os.path.join(self.logdir, now.strftime("%Y-%m-%d") + ".jsonl"), "a", encoding="utf-8") as f:
                            f.write(json.dumps({**ev, "ts": now.isoformat(timespec="seconds")}, ensure_ascii=False) + "\n")
                    if self.api and self.run_id:
                        self.api.event(self.run_id, ev, None)
                    if gap >= self.SILENCE_STEPS[-1] and getattr(self, "hang_cb", None):
                        self.hang_cb(gap)         # 15 min of complete silence in the run = the thread hung in a system call, "Stop" cannot reach it
            except Exception:
                pass

    def shot(self, scr, tag, quality=70, crop=None):
        """Saves a snapshot (whole screen or crop=(x,y,w,h)) as JPEG and returns the path."""
        lossless = "unknown" in tag or "fail" in tag
        name = dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "_" + tag + (".png" if lossless else ".jpg")
        path = os.path.join(self.shotdir, name)
        try:
            img = scr.pil(*crop) if crop else scr.pil()
            if lossless:
                img.save(path, "PNG", compress_level=3)
            else:
                img.save(path, "JPEG", quality=quality)
            return path
        except Exception:
            return None

    def cleanup(self, days=7):
        lim = time.time() - days * 86400
        n = 0
        for d in (self.shotdir, self.logdir):
            for f in os.listdir(d):
                p = os.path.join(d, f)
                try:
                    if os.path.getmtime(p) < lim:
                        if os.path.isdir(p):              # run films - as folders
                            safedel.remove_tree(p, d, "плёнка прогона старше срока", ignore_errors=True)
                        else:
                            safedel.remove_file(p, d, "снимок/журнал старше срока", audit=False)
                        n += 1
                except OSError:
                    pass
        txt = os.path.join(self.base, "agent_log.txt")
        try:
            if os.path.getsize(txt) > 3 * 1024 * 1024:
                os.replace(txt, os.path.join(self.base, "agent_log_old.txt"))
        except OSError:
            pass
        return n
