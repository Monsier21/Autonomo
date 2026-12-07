"""Цифры «электронного» шрифта RF (остаток офлайна «⧗06:09:16»): белые квадратные цифры без засечек.
OCR их не читает (07.12: пусто на всех попытках) - разбираем сами: делим по столбцам на знаки, у каждого знака
смотрим 7 сегментов (верх, середина, низ, четыре боковых) - как на электронных часах. Боковые сегменты меряем
ближе к середине высоты: у этого шрифта скруглённые углы и «хвостики» (у 2, 3, 5 короткие засечки слева, у 6 справа сверху),
07.12 кадры Brinisbar 06:09:16 и Hanniba 06:25:35."""
import numpy as np

SEG = {"abcdef": "0", "bc": "1", "abdeg": "2", "abcdg": "3", "bcfg": "4", "acdfg": "5", "acdefg": "6",
       "abc": "7", "abcf": "7", "abcdefg": "8", "abcdfg": "9", "abcfg": "9"}


def white_mask(arr, thr=215, sat=50):
    a = np.asarray(arr).astype(int)
    mn, mx = a.min(axis=2), a.max(axis=2)
    return (mn >= thr) & ((mx - mn) <= sat)


def _glyphs(m):
    """[(x0, x1, y0, y1)] знаков слева направо (разрыв - пустой столбец)."""
    cols = m.any(axis=0)
    out, x = [], 0
    n = len(cols)
    while x < n:
        if not cols[x]:
            x += 1
            continue
        x0 = x
        while x < n and cols[x]:
            x += 1
        sub = m[:, x0:x]
        rows = np.where(sub.any(axis=1))[0]
        out.append((x0, x, int(rows[0]), int(rows[-1]) + 1))
    return out


def _seg(g):
    H, W = g.shape

    def hor(r0, r1):
        c0, c1 = int(W * 0.3), max(int(W * 0.7), int(W * 0.3) + 1)
        return max((g[r, c0:c1].mean() for r in range(int(H * r0), max(int(H * r1), int(H * r0) + 1))), default=0) > 0.6

    def ver(c0, c1, r0, r1):
        a0, a1 = int(H * r0), max(int(H * r1), int(H * r0) + 1)
        return max((g[a0:a1, c].mean() for c in range(int(W * c0), max(int(W * c1), int(W * c0) + 1))), default=0) > 0.6
    s = ""
    s += "a" if hor(0.0, 0.18) else ""
    s += "b" if ver(0.75, 1.0, 0.28, 0.42) else ""
    s += "c" if ver(0.75, 1.0, 0.56, 0.72) else ""
    s += "d" if hor(0.82, 1.0) else ""
    s += "e" if ver(0.0, 0.25, 0.56, 0.72) else ""
    s += "f" if ver(0.0, 0.25, 0.28, 0.42) else ""
    s += "g" if hor(0.40, 0.60) else ""
    return s


def read(arr, thr=215):
    """Кусок экрана (HxWx3) -> «06:09:16» или None. Двоеточия - маленькие знаки (ниже половины высоты цифр)."""
    m = white_mask(arr, thr)
    gl = _glyphs(m)
    if not gl:
        return None
    H = max(y1 - y0 for _, _, y0, y1 in gl)
    if H < 8:
        return None
    out = ""
    for x0, x1, y0, y1 in gl:
        g = m[y0:y1, x0:x1]
        rows = g.any(axis=1)
        if (x1 - x0) < H * 0.45 and (not rows.all() or (y1 - y0) < H * 0.6):
            out += ":"                                   # две точки одна над другой (между ними пусто)
            continue
        if (x1 - x0) < H * 0.45:
            out += "1"                                   # узкий сплошной знак
            continue
        d = SEG.get(_seg(g))
        if d is None:
            return None
        out += d
    return out
