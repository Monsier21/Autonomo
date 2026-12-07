"""Item catalogue by icons: the agent learns an item's name once (a click tooltip), remembers the icon -
afterwards it recognises the item by picture, without clicks (your idea 29.11: trying cell after cell is inhuman behaviour).

Files: training/items/<game>/index.json + 64x64 icons (png). Shared by all accounts of the game.
A match is both the icon itself (correlation ≥ 0.93) and the corner with the "+N" enhancement mark (mean difference < 18): otherwise "+0" and "+1"
of one item would be indistinguishable, while for alchemy they are different items."""
import json
import re
import os
import time

import numpy as np
from PIL import Image

SIZE = 64
NCC_MIN = 0.93
CORNER_MAX = 18.0
PAD = 6                      # icon shift tolerance (px at the 64 scale)


def _gray(a):
    a = a.astype(np.float32)
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def _ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else 0.0


def _corner(a):
    return a[int(SIZE * 0.66):, int(SIZE * 0.55):]           # bottom right corner - the "+N" mark


def norm_name(name):
    """Item key: without "+N", "(bound)", "(event)" - these are properties of an instance, not of the item kind."""
    n = re.sub(r"^\+\d+\s+", "", (name or "").strip().lower())
    n = re.sub(r"\s*\((привяз\.?|ивент)\)", "", n)
    return re.sub(r"\s+", " ", n).strip()


class ItemCatalog:
    def __init__(self, base, game):
        self.dir = os.path.join(base, "training", "items", game)
        self.path = os.path.join(self.dir, "index.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.items = json.load(f)
        except (OSError, ValueError):
            self.items = []
        self._img = {}
        dirty = False
        for it in self.items:                                # migration: a single key without "(bound)", "+N"
            k = norm_name(it.get("name"))
            if k and k != it.get("name"):
                it["name"] = k
                dirty = True
        if dirty:
            self._save()

    @staticmethod
    def icon(scr, cx, cy, half):
        """Cell icon (screen frame array, centre, half-size in frame pixels) -> 64x64 RGB."""
        a = np.asarray(scr)
        H, W = a.shape[:2]
        x0, y0 = max(0, int(cx - half)), max(0, int(cy - half))
        crop = a[y0:min(H, int(cy + half)), x0:min(W, int(cx + half)), :3]
        if crop.size == 0:
            return None
        return np.asarray(Image.fromarray(crop.astype(np.uint8)).resize((SIZE, SIZE)))

    def _load(self, it):
        if it["file"] not in self._img:
            try:
                self._img[it["file"]] = np.asarray(Image.open(os.path.join(self.dir, it["file"])).convert("RGB"))
            except OSError:
                self._img[it["file"]] = None
        return self._img[it["file"]]

    @staticmethod
    def area(scr, cx, cy, half):
        """A set of icons with the centre shifted by -PAD..+PAD frame px (step 2) - each exactly like icon(): on 29.11 recomputing the
                size "with a margin" gave different interpolation - a necklace was not recognised (similarity 0.90 instead of ~1)."""
        out = []
        for dy in range(-PAD, PAD + 1, 2):
            for dx in range(-PAD, PAD + 1, 2):
                ic = ItemCatalog.icon(scr, cx + dx, cy + dy, half)
                if ic is not None:
                    out.append(ic)
        return np.stack(out) if out else None

    @staticmethod
    def _nocorner(a):
        """An icon without the bottom right corner: there is the "+N" mark (enhancement), and an item's icon does not depend on the enhancement."""
        b = a.copy()
        b[int(SIZE * 0.55):, int(SIZE * 0.50):] = 0
        return b

    def match(self, ic):
        """Item name by icon or None (unknown / doubtful / two different items look alike).
                ic - icon() or area() (a set of shifts). The comparison is WITHOUT the corner with the "+N" mark: the agent reads the enhancement separately
                (mark and colour), the catalogue answers only "what item this is". 29.11: the silver "Cerberus Belt" and
                "Turquoise Ring" look alike - if the second name is almost as likely, we do not guess (None -> tooltip)."""
        if ic is None:
            return None
        wins = list(ic) if ic.ndim == 4 else [ic]
        gw = [_gray(self._nocorner(w)) for w in wins]
        scores = {}
        for it in self.items:
            ref = self._load(it)
            if ref is None:
                continue
            gr = _gray(self._nocorner(ref))
            r = max(_ncc(g, gr) for g in gw)
            if r > scores.get(it["name"], 0.0):
                scores[it["name"]] = r
        if not scores:
            return None
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        best_name, best = ranked[0]
        if best < NCC_MIN:
            return None
        if len(ranked) > 1 and ranked[1][1] >= best - 0.015:
            return None                                  # two DIFFERENT items are almost indistinguishable - the tooltip recognises
        return best_name

    def rank(self, name):
        """Rank (name colour: blue/red/purple/green/grey) or None - not known yet."""
        return next((it.get("rank") for it in self.items if it.get("name") == name and it.get("rank")
                     and it.get("rank") != "other"), None)       # "other" - a colour measurement failure: counted as unknown, re-measure

    def add(self, ic, name, rank=None):
        """Remember an icon with a name and a rank (if one already exists - the counter and rank)."""
        if ic is None or not name:
            return
        name = norm_name(name)
        known = self.match(ic) if ic.ndim == 3 else None
        if known == name:
            for it in self.items:
                if it["name"] == name:
                    it["seen"] = it.get("seen", 0) + 1
                    # 30.11: a known rank is not overwritten by a single reading (a colour measurement error painted blue ones red);
                    # the rank may be changed only for a record without a rank or with "other"
                    if rank and it.get("rank") in (None, "other"):
                        it["rank"] = rank
            self._save()
            return
        os.makedirs(self.dir, exist_ok=True)
        fn = f"{int(time.time() * 1000)}_{len(self.items)}.png"
        Image.fromarray(ic.astype(np.uint8)).save(os.path.join(self.dir, fn))
        it = {"name": name, "file": fn, "seen": 1, "added": time.strftime("%Y-%m-%d %H:%M")}
        if rank:
            it["rank"] = rank
        self.items.append(it)
        self._img[fn] = ic
        self._save()

    def forget(self, name):
        """You rejected an item (the answer "not that") - the name is removed from the catalogue: next time the agent reads
                the tooltip again instead of believing a wrong record. The picture stays on disk."""
        n = len(self.items)
        self.items = [it for it in self.items if it.get("name") != name]
        if len(self.items) != n:
            self._save()
        return n - len(self.items)

    def _save(self):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)


MARK_W, MARK_H = 24, 16


class MarkDigits:
    """The "+N" enhancement mark of a bag cell - by REFERENCES, not OCR (29.11: OCR did not read the "+1" digit in the corner at all).
        The mark is orange: cut it out by colour, bring it to 24x16 and compare with the references training/items/marks/N_k.png
        (the references were taken from a full-size bag screenshot: 1, 3, 4, 5, 6; the agent learns the other digits itself when
        OCR read them confidently). Not recognised - None, and the cell is not taken."""
    NCC_MIN = 0.80

    def __init__(self, base):
        self.dir = os.path.join(base, "training", "items", "marks")
        self.t = []                                           # (digit, array)
        try:
            for fn in sorted(os.listdir(self.dir)):
                m = re.match(r"^(\d)_\d+\.png$", fn)
                if m:
                    a = np.asarray(Image.open(os.path.join(self.dir, fn)).convert("L")).astype(np.float32)
                    self.t.append((int(m.group(1)), a))
        except OSError:
            pass

    @staticmethod
    def mask(scr, cx, cy):
        """The normalised mask of a cell's mark (centre at 1920x1080 scale) or None - no mark."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        c = a[int((cy + 16) * k):int((cy + 48) * k), int((cx + 15) * k):int((cx + 48) * k)].astype(np.int16)
        if c.size == 0:
            return None
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        m = (R > 200) & (G > 150) & (G < 235) & (B < 170) & (R - B > 70)
        ys, xs = np.where(m)
        if len(ys) < 12:
            return None
        m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        if m.shape[1] > 27 * k:                               # "+11" and wider: two digits - not confused with "+1", there will be no reference
            return np.zeros((MARK_H, MARK_W), dtype=np.float32)
        return np.asarray(Image.fromarray((m * 255).astype(np.uint8)).resize((MARK_W, MARK_H))).astype(np.float32)

    def read(self, mk):
        """A digit by mask or None."""
        if mk is None or not self.t:
            return None
        best, dig = 0.0, None
        scores = {}
        for d, ref in self.t:
            r = _ncc(mk, ref)
            if r > scores.get(d, -1):
                scores[d] = r
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        d0, r0 = ranked[0]
        if r0 < self.NCC_MIN:
            return None
        if len(ranked) > 1 and ranked[1][1] >= r0 - 0.03 and (ranked[1][0] <= 4) != (d0 <= 4):
            return None                                       # 4 and 5 are too similar - we do not guess the "up to +4" boundary
        return d0

    def learn(self, digit, mk):
        """A new reference (when OCR confidently read the digit and there is no template/low similarity)."""
        if mk is None or not (0 <= digit <= 9):
            return
        n = sum(1 for d, _ in self.t if d == digit)
        if n >= 6:
            return
        os.makedirs(self.dir, exist_ok=True)
        Image.fromarray(mk.astype(np.uint8)).save(os.path.join(self.dir, f"{digit}_{n + 1}.png"))
        self.t.append((digit, mk))
