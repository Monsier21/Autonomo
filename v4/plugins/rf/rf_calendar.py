"""RF, calendar events ("Day N"): the reward available today is outlined by a light frame, not a red dot.
Found from the 30.11 recording (Return visit, WELCOME, Daily login event): the top edge of the frame of the
available cell is light grey (R≈G≈B, brightness 180-220), for collected and future ones it is dark (up to 100), for golden
future ones (days 7/14/21) - golden (channel spread above 30). One more cell opens each day."""
import numpy as np


def ready_cells(a, words, w, info=None):
    """a - the window frame (H,W,3); words - OCR words [{t,x,y,w,h}] in frame pixels; w - the window width.
        Returns [(x, y)] - where to press (the centre of the available cell's icon). At least 3 "Day" captions are needed to the left of
        the right-hand event list - otherwise it is not a calendar.
        Available: (a) a light frame - today's day of an ordinary cell; (b) a golden frame on a cell (days 7/14/21) with
        a coloured icon, if ALL cells before it are already collected (the icon is dark with a tick); (c) the "Day N" caption of a golden
        cell was not read by OCR (20:37: 6 of 7) - then the cell after the last collected one in the row, if it has a coloured
        icon. A golden "future" cell after not-yet-collected ones does not count."""
    k = w / 2000.0
    H, W = a.shape[:2]
    labels = [wd for wd in words if str(wd["t"]).lower().startswith("ден") and len(str(wd["t"])) <= 5
              and wd["x"] < W * 0.70 and H * 0.25 < wd["y"] < H * 0.92]
    if info is not None:
        info.append(f"подписей «День»: {len(labels)}")
    if len(labels) < 3:
        return []

    def icon_mean(cx, top):
        ic = a[max(0, int(top + 14 * k)):max(1, int(top + 100 * k)), max(0, int(cx - 34 * k)):max(1, int(cx + 34 * k)), :3]
        return float(ic.astype(float).mean()) if ic.size else 255.0

    cells = []
    for wd in labels:
        cx = wd["x"] + 38 * k
        ly = wd["y"] + wd["h"] / 2
        top = ly - 143 * k
        best = None
        for dy in range(int(-8 * k), int(18 * k)):
            y = int(top + dy)
            x0, x1 = int(cx - 40 * k), int(cx + 40 * k)
            if y < 0 or y >= H or x0 < 0 or x1 > W:
                continue
            row = a[y, x0:x1, :3].astype(float).mean(axis=0)
            if best is None or row.mean() > best.mean():
                best = row
        if best is None:
            continue
        spread = best.max() - best.min()
        cells.append(dict(x=int(cx), y=int(ly - 68 * k), ly=ly, row=round(ly / (30 * k)),
                          white=best.mean() > 150 and spread < 30,
                          gold=best.mean() > 100 and spread >= 30,
                          claimed=icon_mean(cx, top) < 65))
    cells.sort(key=lambda c: (c["row"], c["x"]))
    if info is not None:
        info.append("ячейки: " + " ".join(("Б" if c["white"] else "З" if c["gold"] else "-") + ("✓" if c["claimed"] else "·") for c in cells))
    out = [(c["x"], c["y"]) for c in cells if c["white"]]
    if out:
        return out
    for i, c in enumerate(cells):
        if c["gold"] and not c["claimed"] and all(q["claimed"] for q in cells[:i]):
            return [(c["x"], c["y"])]
    # (c) an unread caption at the end of the row: after the collected ones - one more cell on the right
    rows = {}
    for c in cells:
        rows.setdefault(c["row"], []).append(c)
    for r_cells in rows.values():
        if len(r_cells) < 3 or not all(c["claimed"] for c in r_cells):
            continue
        pitch = float(np.median(np.diff([c["x"] for c in r_cells])))
        nx = r_cells[-1]["x"] + 1.13 * pitch          # a golden cell has a gap wider than usual (recording: 1.26 steps)
        top = r_cells[-1]["ly"] - 143 * k
        edge = max((a[int(top + dy), int(nx - 30 * k):int(nx + 30 * k), :3].astype(float).mean()
                    for dy in range(int(-8 * k), int(18 * k)) if 0 <= int(top + dy) < H), default=0)
        if info is not None:
            info.append(f"край следующей {edge:.0f}")
        if 0 < pitch and nx + 40 * k < W * 0.70 and icon_mean(nx, top) > 65 and edge > 148:   # a future golden one - about 137
            if info is not None:
                info.append("следующая ячейка без подписи")
            return [(int(nx), r_cells[-1]["y"])]
    return []


def list_diamonds(a, w):
    """Red diamonds at the items of the events list on the right (column x 0.82-0.875, y 0.17-0.88): [(x, y)] in frame pixels.
        The ready reddots.find_dots skipped some diamonds (recording 19:47: at the unselected "Raffle" and at WELCOME) -
        here a simple red mask and vertical grouping."""
    H, W = a.shape[:2]
    k = w / 2000.0
    x0, x1 = int(W * 0.82), int(W * 0.875)
    y0, y1 = int(H * 0.17), int(H * 0.88)
    sub = a[y0:y1, x0:x1, :3].astype(np.int16)
    r, g, b = sub[..., 0], sub[..., 1], sub[..., 2]
    m = (r > 150) & (r - g > 70) & (r - b > 50)
    ys, xs = np.nonzero(m)
    if len(ys) < 12:
        return []
    order = np.argsort(ys)
    ys, xs = ys[order], xs[order]
    out, start = [], 0
    for i in range(1, len(ys) + 1):
        if i == len(ys) or ys[i] - ys[i - 1] > 22 * k:
            if i - start >= 25 * k * k / 2:
                out.append((x0 + int(xs[start:i].mean()), y0 + int(ys[start:i].mean())))
            start = i
    return out
