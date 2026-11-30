"""RF, события-календари («День N»): доступная сегодня награда выделена светлой рамкой, а не красной точкой.
Нашли по записи 30.11 (Посещение для вернувшихся, WELCOME, Ежедневное событие входа): верхняя кромка рамки
доступной ячейки светло-серая (R≈G≈B, яркость 180-220), у забранных и будущих она тёмная (до 100), у золотых
будущих (дни 7/14/21) - золотистая (разброс каналов больше 30). Каждый день открывается ещё одна ячейка."""
import numpy as np


def ready_cells(a, words, w):
    """a - кадр окна (H,W,3); words - слова OCR [{t,x,y,w,h}] в пикселях кадра; w - ширина окна.
    Возвращает [(x, y)] - куда нажать (центр иконки доступной ячейки). Нужны хотя бы 3 подписи «День» левее
    правого списка событий - иначе это не календарь."""
    k = w / 2000.0
    H, W = a.shape[:2]
    labels = [wd for wd in words if str(wd["t"]).lower().startswith("ден") and len(str(wd["t"])) <= 5
              and wd["x"] < W * 0.70 and H * 0.25 < wd["y"] < H * 0.92]
    if len(labels) < 3:
        return []
    out = []
    for wd in labels:
        cx = wd["x"] + 38 * k
        ly = wd["y"] + wd["h"] / 2
        top = ly - 143 * k
        best = None
        for dy in range(int(-6 * k), int(14 * k)):
            y = int(top + dy)
            x0, x1 = int(cx - 40 * k), int(cx + 40 * k)
            if y < 0 or y >= H or x0 < 0 or x1 > W:
                continue
            row = a[y, x0:x1, :3].astype(float).mean(axis=0)
            if best is None or row.mean() > best.mean():
                best = row
        if best is not None and best.mean() > 150 and best.max() - best.min() < 30:
            out.append((int(cx), int(ly - 68 * k)))
    return out


def list_diamonds(a, w):
    """Красные ромбы у пунктов списка событий справа (столбец x 0.82-0.875, y 0.17-0.88): [(x, y)] в пикселях кадра.
    Готовый reddots.find_dots пропускал часть ромбов (запись 19:47: у невыбранного «Розыгрыша» и у WELCOME) -
    здесь простая красная маска и группировка по вертикали."""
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
