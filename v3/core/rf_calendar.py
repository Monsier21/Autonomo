"""RF, события-календари («День N»): доступная сегодня награда выделена светлой рамкой, а не красной точкой.
Нашли по записи 30.11 (Посещение для вернувшихся, WELCOME, Ежедневное событие входа): верхняя кромка рамки
доступной ячейки светло-серая (R≈G≈B, яркость 180-220), у забранных и будущих она тёмная (до 100), у золотых
будущих (дни 7/14/21) - золотистая (разброс каналов больше 30). Каждый день открывается ещё одна ячейка."""
import numpy as np


def ready_cells(a, words, w, info=None):
    """a - кадр окна (H,W,3); words - слова OCR [{t,x,y,w,h}] в пикселях кадра; w - ширина окна.
    Возвращает [(x, y)] - куда нажать (центр иконки доступной ячейки). Нужны хотя бы 3 подписи «День» левее
    правого списка событий - иначе это не календарь.
    Доступна: (а) светлая рамка - сегодняшний день обычной ячейки; (б) золотая рамка у ячейки (дни 7/14/21) с
    цветной иконкой, если ВСЕ ячейки до неё уже забраны (иконка тёмная с галочкой) - так выглядит «Особая 7-дневная
    отметка» в день 7 (запись 30.11 20:09). Золотая «будущая» ячейка после ещё не забранных не считается."""
    k = w / 2000.0
    H, W = a.shape[:2]
    labels = [wd for wd in words if str(wd["t"]).lower().startswith("ден") and len(str(wd["t"])) <= 5
              and wd["x"] < W * 0.70 and H * 0.25 < wd["y"] < H * 0.92]
    if info is not None:
        info.append(f"подписей «День»: {len(labels)}")
    if len(labels) < 3:
        return []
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
        ic = a[max(0, int(top + 14 * k)):max(1, int(top + 100 * k)), max(0, int(cx - 34 * k)):max(1, int(cx + 34 * k)), :3]
        if best is None or ic.size == 0:
            continue
        spread = best.max() - best.min()
        cells.append(dict(x=int(cx), y=int(ly - 68 * k), row=round(ly / (30 * k)),
                          white=best.mean() > 150 and spread < 30,
                          gold=best.mean() > 100 and spread >= 30,
                          claimed=float(ic.astype(float).mean()) < 65))
    cells.sort(key=lambda c: (c["row"], c["x"]))
    if info is not None:
        info.append("ячейки: " + " ".join(("Б" if c["white"] else "З" if c["gold"] else "-") + ("✓" if c["claimed"] else "·") for c in cells))
    out = [(c["x"], c["y"]) for c in cells if c["white"]]
    if out:
        return out
    for i, c in enumerate(cells):
        if c["gold"] and not c["claimed"] and all(q["claimed"] for q in cells[:i]):
            return [(c["x"], c["y"])]
    return []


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
