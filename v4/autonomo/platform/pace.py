"""Game pace: "pressed -> made sure". One place for all runs (Collector, game login, sleep, diamonds).

Under PC load the game answers a press not in half a second but in 3-15 s. Fixed pauses then lead to
actions on a stale frame (clicked while the screen is still old) and to repeated presses. So:
  * each window's response is measured (time from the press to the picture change) and averaged;
  * stable() - wait until the picture stops changing (we do not act on a mid-transition frame);
  * after_click() - wait for the reaction to a press (the wait grows with the window's response, 3..20 s);
  * factor() - how many times to stretch the engine's usual pauses and waits.
The game world is animated all the time, so "changed/settled" is judged against the frame's background noise."""
import time

import numpy as np

LO, HI = 1.5, 5.0                # limits of waiting for a reaction, s: wait briefly and decide on a fresh screen
STABLE_MAX = 2.0                 # "screen settled" - no longer than this, whatever the lag


def sig(a):
    """Frame fingerprint: a shrunken grey picture (for quick comparison)."""
    if a is None:
        return None
    a = np.asarray(a)
    step = max(1, min(a.shape[0], a.shape[1]) // 60)
    return a[::step, ::step, :3].astype(np.int16).mean(axis=2)


def diff(a, b):
    if a is None or b is None or a.shape != b.shape:
        return 999.0
    return float(np.abs(a - b).mean())


def local_diff(a, b, n=6):
    """The strongest change among frame regions (n x n grid): a tab switch or a small window changes
        part of the screen - averaged over the whole frame it is lost, but by regions it is visible."""
    if a is None or b is None or a.shape != b.shape:
        return 999.0
    d = np.abs(a - b)
    hs, ws = max(1, d.shape[0] // n), max(1, d.shape[1] // n)
    return float(max(d[i:i + hs, j:j + ws].mean() for i in range(0, d.shape[0] - hs + 1, hs)
                     for j in range(0, d.shape[1] - ws + 1, ws)))


def cell_diffs(a, b, n=6):
    """Mean change for each cell of the n x n grid (an n x n array); None - the frames are not comparable."""
    if a is None or b is None or a.shape != b.shape:
        return None
    d = np.abs(a - b)
    hs, ws = max(1, d.shape[0] // n), max(1, d.shape[1] // n)
    out = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            out[i, j] = d[i * hs:(i + 1) * hs if i < n - 1 else d.shape[0], j * ws:(j + 1) * ws if j < n - 1 else d.shape[1]].mean()
    return out


class Pace:
    def __init__(self, grab, log=None, sleep=time.sleep):
        self.grab, self.log, self.sleep = grab, log, sleep
        self.lag = {}                     # window -> mean response, s
        self.told = {}
        self._noise = {}                  # window -> (when, background flicker)
        self.settled = {}                 # window -> when the screen last settled (after a press)
        self._cells = {}                  # window -> background per cell of the 6 x 6 grid (for checking the reaction near the press)

    # ---------- window response ----------
    def note(self, h, secs):
        old = self.lag.get(h, 0.6)
        self.lag[h] = round(old * 0.6 + secs * 0.4, 2)
        if self.lag[h] > 2.5 and self.log and time.time() - self.told.get(h, 0) > 300:
            self.told[h] = time.time()
            self.log(f"темп: игра тормозит - отклик окна {self.lag[h]:.1f} с, жду дольше и проверяю каждое нажатие")

    def factor(self, h):
        """How many times to stretch the usual pauses: 1 at a normal response, up to 4 at heavy lag."""
        return max(1.0, min(2.5, self.lag.get(h, 0.6) / 0.8))

    def timeout(self, h):
        return max(LO, min(HI, 1.0 + 0.8 * self.lag.get(h, 0.6)))

    # ---------- frames ----------
    def frame(self, rect):
        x, y, w, hh = rect
        try:
            return sig(self.grab().crop(x, y, w, hh))
        except Exception:
            return None

    def noise(self, rect, gap=0.12, n=5):
        """Background flicker of the frame (world animation): difference of neighbouring frames without presses (by regions). We take the lower quartile
                of several pairs (a spike spoils two neighbouring pairs, the rest are clean): one frame caught mid-redraw gave a "background" of 90-120 against the usual 10-40 - the threshold
                1.8 x background shot above the real reaction (a click changes the frame by 20-45) and the game "did not react" (01.12).
                -> (last frame, background)."""
        frames = [self.frame(rect)]
        for _ in range(n - 1):
            self.sleep(gap)
            frames.append(self.frame(rect))
        ds = sorted(local_diff(a, b) for a, b in zip(frames, frames[1:]))
        cds = [c for c in (cell_diffs(a, b) for a, b in zip(frames, frames[1:])) if c is not None]
        self._cells_now = np.quantile(np.stack(cds), 0.25, axis=0) if cds else None      # background per region
        return frames[-1], ds[len(ds) // 4]

    def fresh(self, h, sec=None):
        """The screen has just settled after a press - no need to wait again."""
        if sec is None:
            from .tuning import TUNING
            sec = TUNING["fresh_sec"]
        return time.time() - self.settled.get(h, 0) < sec

    def stable(self, rect, h=None, timeout=None, base=None):
        """Wait for a calm picture. The game world is always animated, so "calm" does not mean "nothing changes",
                but "changes evenly": two neighbouring changes are almost equal (world animation), rather than fading/growing
                (a transition between screens). An almost motionless frame is calm at once."""
        timeout = min(timeout or STABLE_MAX, STABLE_MAX)
        t0, prev = time.time(), self.frame(rect)
        last = None
        while time.time() - t0 < timeout:
            self.sleep(0.15)
            cur = self.frame(rect)
            d = diff(prev, cur)
            if d <= max(4.0, 1.2 * (base or 0)):
                return True
            if last is not None and abs(d - last) <= 0.25 * max(d, last):
                return True
            prev, last = cur, d
        return False

    @staticmethod
    def near_cells(rect, pos, cells, n=6):
        """Grid cells around the press point (3 x 3) and their background -> (row slice, column slice, background) or None."""
        if pos is None or cells is None:
            return None
        x, y, w, hh = rect
        if w <= 0 or hh <= 0:
            return None
        ci = min(n - 1, max(0, int((pos[1] - y) / hh * n)))
        cj = min(n - 1, max(0, int((pos[0] - x) / w * n)))
        rs, cs = slice(max(0, ci - 1), min(n, ci + 2)), slice(max(0, cj - 1), min(n, cj + 2))
        return rs, cs, cells[rs, cs]

    def after_click(self, h, rect, before, base, quick=False, near=None):
        """After a press: wait for the picture to change and settle. Returns the response in seconds or None.
                quick - the caller waits for the needed screen itself (transition into a menu/section): only a short check here."""
        t0 = time.time()
        thr = max(9.0, 1.8 * base)             # button went grey / the window closed - also a reaction
        timeout = 1.0 if quick else self.timeout(h)
        while time.time() - t0 < timeout:
            self.sleep(0.12)
            cur = self.frame(rect)
            hit = local_diff(before, cur) > thr
            if not hit and near is not None:
                # reaction near the press: a button/small window changes a piece of the frame, while the game world is so noisy that the overall threshold
                # is above this change (05.12: 20+ false "did not react" per collection). We compare against the background of THE SAME cells.
                cd = cell_diffs(before, cur)
                if cd is not None:
                    rs, cs, ref = near
                    hit = bool((cd[rs, cs] > np.maximum(7.0, 2.5 * ref + 4.0)).any())
            if hit:
                secs = time.time() - t0
                self.note(h, secs)
                if not quick:
                    self.stable(rect, h, timeout=0.8)
                self.settled[h] = time.time()
                return secs
        if not quick:
            # 06.12 (step journal, an account with an auction): the frame background is taken from the cache (up to 20 s) - it could have been measured on ANOTHER,
            # noisy screen (background 29.7 -> threshold 53.4), while the press was on a calm one: "Receive" worked (diamonds 12 -> 21,
            # the list emptied), a change of 16.3 was taken for "no reaction". Before the verdict we measure THIS screen's background now
            # (3 frames) and compare the change with it. The cost is paid only on a miss.
            cur, fresh = self.noise(rect, n=3)
            d = local_diff(before, cur)
            if d > max(9.0, 1.8 * fresh) and fresh < base:
                self._noise.pop(h, None)          # the background cache was from another screen
                secs = time.time() - t0
                self.note(h, secs)
                self.settled[h] = time.time()
                return secs
        if not quick:
            self.note(h, timeout)             # no reaction - the window is apparently lagging
        # for analysing false "did not react": how much the frame really changed and what the threshold was
        self.last_miss = {"diff": round(local_diff(before, self.frame(rect)), 1), "thr": round(thr, 1),
                          "base": round(base, 1), "wait": round(time.time() - t0, 1)}
        return None

    def click(self, h, rect, do_click, still_there=None, retries=2, why="", quick=False, pos=None):
        """Press and make sure the picture changed. If it did not change and the target is still there (still_there) -
                press again (up to retries). True - there was a reaction; False - there was none (the caller decides)."""
        # frame flicker barely changes: computed once per 20 s per window, otherwise only a fresh "before" frame
        cached = self._noise.get(h)
        if cached and time.time() - cached[0] < 20:
            before, base = self.frame(rect), cached[1]
        else:
            before, base = self.noise(rect)
            self._noise[h] = (time.time(), base)
            self._cells[h] = getattr(self, "_cells_now", None)
        near = self.near_cells(rect, pos, self._cells.get(h))
        for i in range(retries + 1):
            do_click()
            if self.after_click(h, rect, before, base, quick, near) is not None:
                return True
            if i == retries or (still_there is not None and not still_there()):
                break
            if self.log:
                self.log(f"темп: нет реакции на «{why or 'нажатие'}» за {self.timeout(h):.0f} с - нажимаю ещё раз ({i + 2})",
                         level="warn")
        return False
