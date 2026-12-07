"""Check-run film: while a skill is being checked on one window, the agent saves a shrunken window
frame once a second and marks every press (where and why). Claude sees the whole run as a video - what popped up, where the
press went, when the game reacted - and not only the "before" snapshot of each step.
Folder: shots/film_<time>_<nick>/ (frames 0001.jpg..., index.json with marks and the journal). Kept 7 days, like snapshots."""
from autonomo.i18n import T  # noqa: E402
import datetime as dt
import json
import os
import threading
import time


def analyze(d):
    """Film analysis by speed: [(loss s, time, press, reaction, ready, trace)] and total time.
        Loss = from "screen ready" to the next action beyond ~0.8 s (the normal price of a decision)."""
    import numpy as np
    from PIL import Image
    from .pace import local_diff, sig
    i = json.load(open(os.path.join(d, "index.json"), encoding="utf-8"))
    fr = i["frames"]
    if not fr:
        return [], 0
    S = {f["n"]: sig(np.asarray(Image.open(os.path.join(d, f"{f['n']:04d}.jpg")))) for f in fr}
    T = {f["n"]: f["t"] for f in fr}
    ns = [f["n"] for f in fr]
    end = T[ns[-1]]
    marks, out = i["marks"], []
    for k, m in enumerate(marks):
        t = m["t"]
        nxt = marks[k + 1]["t"] if k + 1 < len(marks) else end
        base = [n for n in ns if T[n] <= t]
        if not base:
            continue
        b = base[-1]
        ch = st = None
        for n in ns:
            if T[n] > t and local_diff(S[b], S[n]) > 15:
                ch = T[n]
                break
        if ch:
            prev = None
            for n in ns:
                if T[n] >= ch:
                    if prev is not None and local_diff(S[prev], S[n]) < 8:
                        st = T[n]
                        break
                    prev = n
        loss = max(0.0, (nxt - st - 0.8) if st and st < nxt else 0.0)
        out.append((round(loss, 1), t, m["why"], ch and round(ch - t, 1), st and round(st - t, 1), round(nxt - t, 1)))
    return out, end


class Film:
    def __init__(self, ctx, log, base, rect, tag, every=1.0, max_min=15, width=640):
        self.ctx, self.log, self.rect, self.every, self.width = ctx, log, rect, every, width
        self.max_sec = max_min * 60
        self.dir = os.path.join(base, "shots", f"film_{time.strftime('%Y%m%d_%H%M%S')}_{tag}")
        self.frames, self.marks = [], []
        self.active = False

    def start(self):
        os.makedirs(self.dir, exist_ok=True)
        self.t0 = time.time()
        self.active = True
        threading.Thread(target=self._loop, daemon=True).start()
        return self

    def _loop(self):
        n = 0
        while self.active and time.time() - self.t0 < self.max_sec:
            t = time.time()
            try:
                x, y, w, h = self.rect()
                img = self.ctx.grab().pil(x, y, w, h).convert("RGB")
                img = img.resize((self.width, max(1, int(h * self.width / w))))
                n += 1
                img.save(os.path.join(self.dir, f"{n:04d}.jpg"), quality=60)
                self.frames.append({"n": n, "t": round(t - self.t0, 1)})
            except Exception:
                pass
            time.sleep(max(0.05, self.every - (time.time() - t)))

    def mark(self, x, y, why):
        """A press: window fractions (on a film frame - the same corner) and the reason."""
        if not self.active:
            return
        try:
            wx, wy, w, h = self.rect()
            self.marks.append({"t": round(time.time() - self.t0, 1), "fx": round((x - wx) / w, 4),
                               "fy": round((y - wy) / h, 4), "why": why})
        except Exception:
            pass

    def stop(self):
        if not self.active:
            return None
        self.active = False
        time.sleep(self.every + 0.2)
        logs = []
        try:                                   # the journal for the film's duration - next to the frames
            t0, t1 = dt.datetime.fromtimestamp(self.t0), dt.datetime.now()
            p = os.path.join(self.log.logdir, t0.strftime("%Y-%m-%d") + ".jsonl")
            for line in open(p, encoding="utf-8"):
                e = json.loads(line)
                ts = dt.datetime.fromisoformat(e["ts"][:19])
                if t0 - dt.timedelta(seconds=1) <= ts <= t1:
                    logs.append({"t": round((ts - t0).total_seconds(), 1), "level": e.get("level"), "msg": e.get("msg")})
        except Exception:
            pass
        with open(os.path.join(self.dir, "index.json"), "w", encoding="utf-8") as f:
            json.dump({"started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.t0)),
                       "frames": self.frames, "marks": self.marks, "log": logs}, f, ensure_ascii=False, indent=1)
        self.log(T("film.run_film_frames_presses", v=len(self.frames), v2=len(self.marks), dir=self.dir))
        try:                                    # the analysis itself: where we waited in vain (for improving the skill)
            rows, end = analyze(self.dir)
            lost = sum(r[0] for r in rows)
            worst = sorted(rows, reverse=True)[:3]
            self.log(f"плёнка: прогон {end:.0f} с, ожидали зря ~{lost:.0f} с"
                     + ("; дольше всего после: " + "; ".join(f"«{r[2][:40]}» +{r[0]:.0f} с" for r in worst if r[0] >= 1)
                        if any(r[0] >= 1 for r in worst) else ""))
        except Exception as e:
            self.log(T("film.film_the_analysis_failed", e=e), level="warn")
        return self.dir
