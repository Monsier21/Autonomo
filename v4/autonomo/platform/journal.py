"""Run step journal: what was pressed, where, whether the game reacted + window frames BEFORE and AFTER (960x540).
Only records and decides nothing. Any error here is swallowed (except "Stop" - it cannot occur here: the thread is a background one).
Turn off: create a steplog.off file next to agent.py. Run folder: shots/steps_YYYYMMDD_HHMMSS/ (steps.jsonl + jpg)."""
import io
import json
import os
import queue
import re
import threading
import time

from . import events

KEEP_DAYS = 3
SIZE = (960, 540)


def _small(img):
    """PIL window frame -> 960x540 JPEG bytes (the queue memory is limited: only small bytes go into the queue)"""
    im = img.convert("RGB").resize(SIZE)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=62)
    return b.getvalue()


class StepLog:
    def __init__(self, base, log=None):
        self.base = base
        self.log = log
        self.enabled = not os.path.exists(os.path.join(base, "steplog.off"))
        self.dir = None
        self.n = 0
        self.q = queue.Queue(maxsize=48)
        self.lost = 0
        self.last_any = time.time()
        self.stopped = False
        self.notable = []          # for the run summary: no reaction / "NOT confirmed" / warnings
        self.ok_after = {}         # (nick, what) -> step number of the last "confirmed": it fixed itself later
        self.noreact = 0           # presses with no visible reaction on the frame (not "needs attention")
        self.t = None
        self._lock = threading.Lock()

    def _start(self):
        if self.dir:
            return
        root = os.path.join(self.base, "shots")
        self._prune(root)
        self.dir = os.path.join(root, "steps_" + time.strftime("%Y%m%d_%H%M%S"))
        os.makedirs(self.dir, exist_ok=True)
        if self.t is None or not self.t.is_alive():     # one writer thread for the whole life of the agent (not one per run)
            self.t = threading.Thread(target=self._loop, daemon=True, name="steplog")
            self.t.start()

    def _prune(self, root):
        try:
            from . import safedel
            lim = time.time() - KEEP_DAYS * 86400
            for f in os.listdir(root):
                p = os.path.join(root, f)
                if f.startswith("steps_") and os.path.isdir(p) and os.path.getmtime(p) < lim:
                    safedel.remove_tree(p, root, "журнал шагов старше срока", ignore_errors=True)
        except Exception:
            pass

    def grab_small(self, ctx, rect):
        """Window frame for the journal (bytes) or None. rect = (x, y, w, h)."""
        if not self.enabled:
            return None
        try:
            x, y, w, h = rect
            return _small(ctx.grab().pil(x, y, w, h))
        except Exception:
            return None

    def step(self, rec, before=None, after=None):
        """rec - step dict; before/after - bytes from grab_small. Does not block: queue full - the step is written without frames."""
        if not self.enabled:
            return
        try:
            with self._lock:
                self._start()
                self.n += 1
                n = self.n
            self.last_any = time.time()
            rec = dict(rec, n=n, t=time.strftime("%H:%M:%S"))
            if rec.get("react") is False:
                self.noreact += 1                  # reference: a press with no visible reaction (the following steps verify the result)
            elif rec.get("src") == "verify" and not rec.get("ok"):
                self.notable.append(dict(rec, frames=[f"{n:04d}_a.jpg" if before else None, f"{n:04d}_b.jpg" if after else None]))
            elif rec.get("src") == "verify" and rec.get("ok"):
                self.ok_after[(rec.get("nick"), rec.get("what"))] = n
            try:
                self.q.put_nowait((rec, before, after))
            except queue.Full:
                self.lost += 1
                rec["frames"] = "потеряны (очередь полна)"
                self.q.put_nowait((rec, None, None)) if not self.q.full() else None
        except Exception:
            pass

    def event(self, msg, level="info"):
        """Agent log line into the run timeline (without frames). Written only once the run has started (the folder exists)."""
        if not (self.enabled and self.dir):
            return
        # 07.12: "no reaction on the frame" is no longer a warn (reference); "section did not open (game did not react)" - a real
        # miss of the next step, we do not hide it
        if level in ("warn", "error") and not {"verify.outcome", "src.tester"} & set(events.classify(msg)[0]):
            self.notable.append({"src": "log", "level": level, "msg": msg[:300], "t": time.strftime("%H:%M:%S"),
                                 "near": self.n})       # frames - at the nearest step (near)
        try:
            self.q.put_nowait(({"src": "log", "level": level, "msg": msg[:300], "n": 0, "t": time.strftime("%H:%M:%S")}, None, None))
        except Exception:
            pass

    KEYFRAME_EVERY = 15

    def _keyframe(self):
        """Silence with no presses longer than KEYFRAME_EVERY s - a screen frame (waiting, freeze, animation): shows what was on the screen.
                Only while a run is going (nothing is written after stop() - otherwise frames pile up round the clock)."""
        if not self.dir or self.stopped or time.time() - self.last_any < self.KEYFRAME_EVERY:
            return
        self.last_any = time.time()
        b = _screen_small()
        if b:
            self.n += 1
            self.step({"src": "keyframe", "why": "кадр ожидания"}, None, b)

    def _loop(self):
        while True:
            try:
                rec, b, a = self.q.get(timeout=self.KEYFRAME_EVERY)
            except queue.Empty:
                self._keyframe()
                continue
            if rec.get("src") != "log":
                self.last_any = time.time()
            try:
                if b:
                    rec["before"] = f"{rec['n']:04d}_a.jpg"
                    with open(os.path.join(self.dir, rec["before"]), "wb") as f:
                        f.write(b)
                if a:
                    rec["after"] = f"{rec['n']:04d}_b.jpg"
                    with open(os.path.join(self.dir, rec["after"]), "wb") as f:
                        f.write(a)
                with open(os.path.join(self.dir, "steps.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            except Exception:
                pass

    def stop(self):
        """The run is over: no more waiting frames are written (presses outside a run are written if there were any)."""
        self.stopped = True

    def reset(self):
        """A new run - a new folder."""
        with self._lock:
            self.stopped = False
            self.notable = []
            self.ok_after = {}
            self.noreact = 0
            self.dir = None
            self.n = 0
            self.lost = 0


INSTANCE = None
_tl = threading.local()


def get():
    return INSTANCE


def install(base, log=None):
    """One journal per agent + interception of ALL presses at the input module level (client launches, putting to sleep, engine, Collector)."""
    global INSTANCE
    try:
        from . import input as inputs
        INSTANCE = StepLog(base, log)
        inputs.HOOK = INSTANCE.raw_hook
        return INSTANCE
    except Exception:
        return None


def quiet(on):
    """The Collector writes its own step itself (with a reaction check) - the low-level recording in this thread is muted meanwhile.
        Expires on its own after 30 s if "release" was forgotten."""
    _tl.until = time.time() + 30 if on else 0


def _screen_small():
    try:
        from . import vision
        scr = vision.grab()
        return _small(scr.pil())
    except Exception:
        return None


def _caller():
    """Who pressed: module.function:line of the first stack frame outside inputs/steplog."""
    import sys
    try:
        f = sys._getframe(3)
        while f and f.f_globals.get("__name__", "").endswith(("inputs", "steplog")):
            f = f.f_back
        return f"{f.f_globals.get('__name__', '?').split('.')[-1]}.{f.f_code.co_name}:{f.f_lineno}" if f else "?"
    except Exception:
        return "?"


def _raw_hook(self, kind, info, run):
    """Wrapper around low-level input: screen frame before/after (mouse only), the record; the input itself is always performed."""
    if not self.enabled or time.time() < getattr(_tl, "until", 0):
        return run()
    mouse = kind in ("click", "dclick", "swipe")
    before = _screen_small() if mouse else None
    caller = _caller()
    try:
        return run()
    finally:
        try:
            after = _screen_small() if mouse else None
            self.step(dict(info, src="raw", kind=kind, caller=caller), before, after)
        except Exception:
            pass


StepLog.raw_hook = _raw_hook


# ---------- layer 3: run summary - a list of suspicious things with frames ----------
NOISE = ("тишина ", "сравнение с прошлыми прогонами", "профиль прогона", "эйнхасад", "не прочитаны подписи",
         "материалов алхимии не хватает", "разбор меню - ищу")   # noise: affects nothing in the run (captions are for the Tester)


def summarize(sl, max_tg=6):
    """(lines for Telegram, path of summary.md) from the step journal's notable items. Decides nothing - only collects."""
    if not (sl and sl.enabled and sl.dir):
        return [], None
    items, seen, fixed = [], {}, []
    ok_after = getattr(sl, "ok_after", {}) or {}
    for r in sl.notable:
        if r.get("src") == "verify" and ok_after.get((r.get("nick"), r.get("what")), 0) > (r.get("n") or 0):
            # 07.12: "mail" NOT confirmed, the agent went in once more and then confirmed - this is not "needs attention"
            fixed.append(f"{r.get('t')} {r.get('nick')}: {r.get('what')} - сначала НЕ подтверждено "
                         f"({r.get('detail')}), потом исправлено повторным заходом")
            continue
        if r.get("src") == "verify":
            key = ("v", r.get("nick"), r.get("what"))
            text = f"{r.get('nick')}: {r.get('what')} - НЕ подтверждено ({r.get('detail')})"
        elif r.get("react") is False:
            key = ("r", r.get("nick"), r.get("why"))
            text = f"{r.get('nick') or '?'}: «{r.get('why')}» - игра не отреагировала"
        else:
            if any(k in r.get("msg", "").lower() for k in NOISE):
                continue
            key = ("l", r.get("msg", "")[:80])
            text = re.sub(r"^(сборщик|укладка|алмазы|кладовщик): ", "", r.get("msg", ""))
        if key in seen:
            seen[key]["count"] += 1
            continue
        it = {"t": r.get("t"), "text": text, "count": 1, "n": r.get("n") or r.get("near"),
              "frames": [f for f in (r.get("frames") or []) if f], "kind": key[0]}
        seen[key] = it
        items.append(it)
    path = os.path.join(sl.dir, "summary.md")
    order = {"v": 0, "l": 1, "r": 2}                   # unfinished things first, then failures, then "no reaction"
    items.sort(key=lambda i: (order[i["kind"]], i["t"] or ""))
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"# Требует внимания: {len(items)}\n\nПапка: {sl.dir}\n\n")
            for i in items:
                fr = ", ".join(i["frames"]) or (f"кадры у шага {i['n']:04d}" if i["n"] else "")
                f.write(f"- {i['t']} {i['text']}" + (f" (x{i['count']})" if i["count"] > 1 else "") + (f" - {fr}" if fr else "") + "\n")
            if fixed:
                f.write(f"\n## Исправлено само: {len(fixed)}\n\n" + "".join(f"- {x}\n" for x in fixed))
            nr = getattr(sl, "noreact", 0)
            if nr:
                f.write(f"\nСправочно: нажатий без видимой реакции на кадре - {nr} (итог проверяют следующие шаги)\n")
    except Exception:
        path = None
    tg = [i["text"][:140] + (f" (x{i['count']})" if i["count"] > 1 else "") for i in items[:max_tg]]
    if len(items) > max_tg:
        tg.append(f"…и ещё {len(items) - max_tg}")
    return tg, path
