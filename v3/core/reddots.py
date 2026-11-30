"""Поиск красных точек-уведомлений («тут есть что забрать») на снимке окна - без нейросети, по цвету и форме.

Красная точка в мобильных MMO - маленький яркий почти круглый красный кружок (часто с белой цифрой или «!»).
Признаки: ярко-красный цвет, размер в разумных пределах, форма близка к кругу (заполненность рамки ~ pi/4),
вокруг - не красное (это отсекает полоски здоровья, красный текст и большие красные кнопки).
"""
import numpy as np


def red_mask(a, rmin=150, gmax=75, bmax=80, dom=110):
    r, g, b = a[..., 0].astype(np.int16), a[..., 1].astype(np.int16), a[..., 2].astype(np.int16)
    return (r >= rmin) & (g <= gmax) & (b <= bmax) & (r - np.maximum(g, b) >= dom)


# Цвет точки-уведомления в каждой игре (точки залиты ровным цветом) - снят с ваших снимков.
COLORS = {"rf": (210, 76, 76), "vampir": (201, 16, 31), "l2m": (182, 4, 5)}


def color_mask(a, color, tol=22):
    d = np.abs(a.astype(np.int16) - np.array(color, np.int16)).max(axis=2)
    return d <= tol


def components(mask, max_px=200000):
    """Связные области маски (4-соседство): [(x0, y0, x1, y1, площадь)]. Без scipy."""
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
    """a - картинка H x W x 3 (RGB). Возвращает [(cx, cy, d)] - центры и диаметры красных точек.
    scale - во сколько раз окно больше/меньше эталона 2560 по ширине (размеры точек масштабируются).
    exclude - зоны, где точек-уведомлений не бывает (мини-карта, полоска здоровья, ники над героями):
    [(x0, y0, x1, y1)] в долях ширины/высоты картинки."""
    dmin, dmax = dmin * scale, dmax * scale
    m = color_mask(a, COLORS[game]) if game in COLORS else red_mask(a)
    dots = []
    for x0, y0, x1, y1, n in components(m):
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if not (dmin <= w <= dmax and dmin <= h <= dmax):
            continue
        if not 0.75 <= w / h <= 1.33:                 # круг, а не полоска
            continue
        fill = n / (w * h)
        if not 0.45 <= fill <= 0.95:                  # круг ~0.78; с белой цифрой внутри меньше
            continue
        # кольцо вокруг почти без красного - это отдельная точка, а не кусок большой красной области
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
    # строка красного текста даёт цепочку похожих «точек» на одной высоте - это не уведомления
    out = []
    for d in dots:
        row = [e for e in dots if abs(e[1] - d[1]) <= d[2] * 0.4 and abs(e[0] - d[0]) <= d[2] * 4.5 and e is not d]
        if len(row) >= 2:
            continue
        out.append(d)
    return out
