"""Search for red notification dots ("there is something to collect") on a window snapshot - without a neural network, by colour and shape.

A red dot in mobile MMOs is a small bright almost round red circle (often with a white digit or "!").
Signs: bright red colour, size within reason, a shape close to a circle (box fill ~ pi/4),
not red around (this rules out health bars, red text and large red buttons).
"""
import numpy as np

from .layout import RED_DOT


def red_mask(a, rmin=150, gmax=75, bmax=80, dom=110):
    r, g, b = a[..., 0].astype(np.int16), a[..., 1].astype(np.int16), a[..., 2].astype(np.int16)
    return (r >= rmin) & (g <= gmax) & (b <= bmax) & (r - np.maximum(g, b) >= dom)


# Notification dot colour in each game (the dots are filled with a flat colour) - taken from your snapshots.
COLORS = RED_DOT


def color_mask(a, color, tol=22):
    d = np.abs(a.astype(np.int16) - np.array(color, np.int16)).max(axis=2)
    return d <= tol


def components(mask, max_px=200000):
    """Connected areas of the mask (4-neighbourhood): [(x0, y0, x1, y1, area)]. Without scipy."""
    ys, xs = np.nonzero(mask)
    if len(ys) == 0 or len(ys) > max_px:
        return []
    H, W = mask.shape
    seen = np.zeros_like(mask, bool)
    out = []
    for y, x in zip(ys.tolist(), xs.tolist()):
        if seen[y, x]:
            continue
        stack = [(y, x)]
        seen[y, x] = True
        x0 = x1 = x
        y0 = y1 = y
        n = 0
        while stack:
            cy, cx = stack.pop()
            n += 1
            x0, x1, y0, y1 = min(x0, cx), max(x1, cx), min(y0, cy), max(y1, cy)
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        out.append((x0, y0, x1, y1, n))
    return out


def find_dots(a, dmin=12, dmax=40, scale=1.0, exclude=(), game=None):
    """a - a picture H x W x 3 (RGB). Returns [(cx, cy, d)] - centres and diameters of the red dots.
        scale - how many times the window is larger/smaller than the 2560-wide reference (dot sizes are scaled).
        exclude - zones where notification dots never occur (minimap, health bar, nicks over heroes):
        [(x0, y0, x1, y1)] in fractions of the picture width/height."""
    dmin, dmax = dmin * scale, dmax * scale
    m = color_mask(a, COLORS[game]) if game in COLORS else red_mask(a)
    dots = []
    for x0, y0, x1, y1, n in components(m):
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if not (dmin <= w <= dmax and dmin <= h <= dmax):
            continue
        if not 0.75 <= w / h <= 1.33:                 # a circle, not a strip
            continue
        fill = n / (w * h)
        if not 0.45 <= fill <= 0.95:                  # a circle ~0.78; with a white digit inside, less
            continue
        # the ring around is almost without red - this is a separate dot, not a piece of a large red area
        pad = max(3, int(w * 0.35))
        X0, Y0 = max(x0 - pad, 0), max(y0 - pad, 0)
        X1, Y1 = min(x1 + pad + 1, m.shape[1]), min(y1 + pad + 1, m.shape[0])
        ring = m[Y0:Y1, X0:X1].sum() - n
        if ring > 0.25 * n:
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        H, W = m.shape
        if any(ex0 * W <= cx <= ex1 * W and ey0 * H <= cy <= ey1 * H for ex0, ey0, ex1, ey1 in exclude):
            continue
        dots.append((cx, cy, max(w, h)))
    # a line of red text gives a chain of similar "dots" at one height - they are not notifications
    out = []
    for d in dots:
        row = [e for e in dots if abs(e[1] - d[1]) <= d[2] * 0.4 and abs(e[0] - d[0]) <= d[2] * 4.5 and e is not d]
        if len(row) >= 2:
            continue
        out.append(d)
    return out
