"""Lineage2M diamonds without OCR: the number in the top panel [💎 N (+) 🪙 gold] is read by the game's digit templates.

The panel is aligned so that the "+" button stays in place (x≈953 at a 1920x1080 window) and the number is pressed to it on the right:
the more digits, the further left the diamond icon. So a fixed area (as in v1) lost short numbers (0, 56, 81).
Here: take the strip to the left of "+", cut it into separate white glyphs and compare each with the digit template
(the templates were taken from the game itself - from the gold amount). No Windows OCR, in fractions of a second.
"""
import json
import os

import numpy as np
from PIL import Image

BASE_W, BASE_H = 1920, 1080
STRIP = (760, 0, 1000, 64)        # x0, y0, x1, y1 at 1920x1080: the icon, the number and "+"
PLUS_X = (940, 975)               # where we search for the "+" button (a white cross 14x14)
MAX_DIST = 26.0                   # further on - the glyph looks like no digit
MIN_GAP = 6.5                     # the second most similar variant must be noticeably worse (10.12: fog gave 3 vs 8 gap 7.6, so 8.0 -> 6.5)

_T = None


def _templates():
    global _T
    if _T is None:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "l2m_digits.json")
        with open(p, encoding="utf-8") as f:
            _T = np.array(json.load(f), dtype=float)      # 10 x 14 x 9
    return _T


def _mask(a):
    a = a.astype(int)
    return (a.min(axis=2) > 170) & ((a.max(axis=2) - a.min(axis=2)) < 45)


def _norm(g):
    """Glyph -> 14x9. A narrow "1" is not stretched but placed in the centre."""
    g = g.astype(float)
    im = Image.fromarray((g * 255).astype(np.uint8))
    if g.shape[1] * 14 / g.shape[0] < 6.5:
        c = np.zeros((14, 9))
        c[:, 2:7] = np.array(im.resize((5, 14))) > 127
        return c
    return np.array(im.resize((9, 14), Image.BILINEAR)) / 255.0


def _segments(m):
    cols = m.any(axis=0)
    out, i = [], 0
    while i < len(cols):
        if cols[i]:
            j = i
            while j < len(cols) and cols[j]:
                j += 1
            ys = np.where(m[:, i:j].any(axis=1))[0]
            out.append((i, j, int(ys[0]), int(ys[-1]) + 1))
            i = j
        else:
            i += 1
    return out


def strip_of(img):
    """img - an L2M window snapshot (numpy HxWx3 RGB) of any size -> the panel strip at 1920x1080 scale."""
    h, w = img.shape[:2]
    if (w, h) != (BASE_W, BASE_H):
        sx, sy = w / BASE_W, h / BASE_H
        x0, y0, x1, y1 = STRIP
        crop = img[int(y0 * sy):int(y1 * sy) + 1, int(x0 * sx):int(x1 * sx) + 1]
        pil = Image.fromarray(np.clip(crop, 0, 255).astype(np.uint8)).resize((x1 - x0, y1 - y0), Image.BILINEAR)
        return np.array(pil)
    x0, y0, x1, y1 = STRIP
    return img[y0:y1, x0:x1]


def _is_icon(strip, m, seg):
    """Diamond icon: 25x23, about 40% white in it, ~15% light blue (a white spot from a popup does not fit here)."""
    x0, x1, y0, y1 = seg
    if not (21 <= x1 - x0 <= 29 and 19 <= y1 - y0 <= 27):
        return False
    r = strip[y0:y1, x0:x1].astype(int)
    tot = r.shape[0] * r.shape[1]
    white = m[y0:y1, x0:x1].sum() / tot
    blue = ((r[:, :, 2] > r[:, :, 0] + 40) & (r[:, :, 2] > 120)).sum() / tot
    return 0.28 <= white <= 0.55 and blue >= 0.07


def read_strip(strip):
    """Strip (64x240) -> (number or None, explanation)."""
    m = _mask(strip)
    segs = _segments(m)
    px0, px1 = PLUS_X[0] - STRIP[0], PLUS_X[1] - STRIP[0]
    plus = [s for s in segs if px0 <= s[0] <= px1 and 11 <= s[1] - s[0] <= 18 and 11 <= s[3] - s[2] <= 18]
    if not plus:
        # a light background (fog, sky) makes the ring around "+" white too, and the cross merges with it into a ~30x30 spot
        # (30.11, two windows): we accept such a spot too - the one closest to the button place, almost square
        plus = [s for s in segs if px0 <= s[0] <= px1 and 11 <= s[1] - s[0] <= 34 and 11 <= s[3] - s[2] <= 34
                and abs((s[1] - s[0]) - (s[3] - s[2])) <= 12]
    if not plus:
        # 06.12 (fog): the "+" ring breaks into pieces of different heights (14x30 and fragments nearby), none looks like a cross.
        # We glue everything in the button zone into one spot: if it is almost square, that is the "+"
        zone = [sg for sg in segs if px0 - 6 <= sg[0] <= px1 and sg[3] - sg[2] >= 6]
        if zone:
            bx = (min(sg[0] for sg in zone), max(sg[1] for sg in zone), min(sg[2] for sg in zone), max(sg[3] for sg in zone))
            if 11 <= bx[1] - bx[0] <= 40 and 11 <= bx[3] - bx[2] <= 40 and abs((bx[1] - bx[0]) - (bx[3] - bx[2])) <= 12:
                plus = [bx]
    if not plus:
        return None, "панель не видна (нет кнопки «+»)"
    left = [s for s in segs if s[1] <= plus[0][0] and (s[3] - s[2]) >= 8]       # ring fragments smaller than 8 px are not glyphs
    digits = []
    for s in reversed(left):                     # from "+" to the left, while glyphs the height of a digit go on
        x0, x1, y0, y1 = s
        hh, ww = y1 - y0, x1 - x0
        if 11 <= hh <= 17 and 2 <= ww <= 12:
            digits.insert(0, s)
            continue
        break
    if not digits:
        return None, "число не найдено"
    icon = left[len(left) - len(digits) - 1] if len(left) > len(digits) else None
    if not icon or not _is_icon(strip, m, icon):
        return None, "нет значка алмаза перед числом"
    if digits[0][0] - icon[1] > 16 or plus[0][0] - digits[-1][1] > 30:
        return None, "число стоит не на своём месте"
    T = _templates()
    out = ""
    for x0, x1, y0, y1 in digits:
        g = _norm(m[y0:y1, x0:x1])
        d = np.abs(T - g).reshape(10, -1).sum(axis=1)
        order = np.argsort(d)
        if d[order[0]] > MAX_DIST or d[order[1]] - d[order[0]] < MIN_GAP:
            return None, f"знак не похож на цифру (после «{out}»)"
        out += str(int(order[0]))
    if len(out) > 1 and out[0] == "0":
        return None, f"странное число {out}"
    return int(out), "ок"


def read_image(img):
    return read_strip(strip_of(np.asarray(img)))


def asleep(img):
    """Energy-saving mode - an almost black window (like WindowAsleep in v1: 12 points, >=75% dark)."""
    a = np.asarray(img)
    h, w = a.shape[:2]
    dark = 0
    for j in range(3):
        for i in range(4):
            p = a[int(h * (j + 0.5) / 3), int(w * (i + 0.5) / 4)]
            dark += int(max(p[:3]) < 40)
    if dark < 9:
        return False
    # 12 points are too few: dark grass/rock in the foreground gave "sleep" (29.11). The sleep screen is dark almost
    # entirely (~94%), the world even in shade - up to ~55%: a dense grid, threshold 80%
    return float((a[::6, ::6, :3].max(2) < 40).mean()) >= 0.80
