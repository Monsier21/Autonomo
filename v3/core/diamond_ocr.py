"""Цифры RF по шаблонам (перенос ocr.ps1 -Mode tpl из первой версии один в один) и подготовка картинки для OCR Windows."""
import os

import numpy as np
from PIL import Image

_TPL = {}


def load_tpl(path):
    if path not in _TPL:
        t = {}
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if len(line) < 3:
                    continue
                t[line[0]] = np.array([int(c) for c in line[2:162]], dtype=int)
        _TPL[path] = t
    return _TPL[path]


def _components(raw):
    """Связные пятна (8-связность) -> маска только тех, что размером с цифру RF (h 22..34, w 3..22)."""
    h, w = raw.shape
    ink = np.zeros_like(raw)
    try:
        from scipy import ndimage
        lab, n = ndimage.label(raw, structure=np.ones((3, 3), dtype=int))
        for i, sl in enumerate(ndimage.find_objects(lab), 1):
            if sl is None:
                continue
            bh, bw = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
            if 22 <= bh <= 34 and 3 <= bw <= 22:
                ink[sl] |= lab[sl] == i
        return ink
    except ImportError:
        pass
    seen = np.zeros_like(raw)
    for y0 in range(h):
        for x0 in range(w):
            if not raw[y0, x0] or seen[y0, x0]:
                continue
            stack, pts = [(y0, x0)], []
            seen[y0, x0] = True
            while stack:
                y, x = stack.pop()
                pts.append((y, x))
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < h and 0 <= nx < w and raw[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
            ys = [p[0] for p in pts]
            xs = [p[1] for p in pts]
            bh, bw = max(ys) - min(ys) + 1, max(xs) - min(xs) + 1
            if 22 <= bh <= 34 and 3 <= bw <= 22:
                for p in pts:
                    ink[p] = True
    return ink


def _decode(ink, tpls):
    h, w = ink.shape
    cols = ink.any(axis=0)
    glyphs, s = [], -1
    for x in range(w + 1):
        has = x < w and cols[x]
        if has and s < 0:
            s = x
        if not has and s >= 0:
            e = x - 1
            rows = np.where(ink[:, s:e + 1].any(axis=1))[0]
            glyphs.append((s, e, rows[0], rows[-1]))
            s = -1
    out, prev_end, count = "", -1000, 0
    for gx0, gx1, gy0, gy1 in glyphs:
        if count > 0 and (gx0 - prev_end - 1) > 25:
            break
        prev_end = gx1
        count += 1
        gw, gh = gx1 - gx0 + 1, gy1 - gy0 + 1
        vec = np.zeros(160, dtype=int)
        for cy in range(16):
            ya = (cy * gh) // 16
            yb = max(-(-((cy + 1) * gh) // 16) - 1, ya)
            for cx in range(10):
                xa = (cx * gw) // 10
                xb = max(-(-((cx + 1) * gw) // 10) - 1, xa)
                blk = ink[gy0 + ya:gy0 + yb + 1, gx0 + xa:gx0 + xb + 1]
                n = blk.size
                vec[cy * 10 + cx] = int(round(9.0 * blk.sum() / n)) if n else 0
        best, bd = "", 10 ** 9
        for k, t in tpls.items():
            d = int(np.abs(t - vec).sum())
            if d < bd:
                bd, best = d, k
        if bd > 150:
            return None
        out += best
    return out or None


def rf_tpl(arr, tpl_path, sat=50):
    """arr: HxWx3 RGB кусок экрана (в родном масштабе). -> строка цифр или None."""
    a = np.asarray(arr).astype(int)
    mn, mx = a.min(axis=2), a.max(axis=2)
    tpls = load_tpl(tpl_path)
    votes = {}
    for thr in (195, 205, 215, 225):
        r = _decode(_components((mn >= thr) & ((mx - mn) <= sat)), tpls)
        if r:
            votes[r] = votes.get(r, 0) + 1
    if not votes:
        return None
    # обрезанное чтение (порог слил соседние цифры, хвост выпал: «1 068» -> «10») - не голос, а потеря хвоста
    longest0 = max(votes, key=len)
    if len(votes) > 1 and all(k == longest0 or longest0.startswith(k) for k in votes):
        return longest0
    top = sorted(votes.items(), key=lambda kv: -kv[1])
    if len(top) == 1 or top[1][1] < top[0][1]:
        return top[0][0]
    longest = max(votes, key=len)
    if all(k in longest for k in votes):
        return longest
    return None


def binarize(arr, thr=190, sat=50, scale=3, pad=12):
    """Как BinMaker в ocr.ps1: белые пиксели -> чёрный текст на белом, увеличить, поля."""
    a = np.asarray(arr).astype(int)
    mn, mx = a.min(axis=2), a.max(axis=2)
    m = (mn >= thr) & ((mx - mn) <= sat)
    img = np.where(m, 0, 255).astype(np.uint8)
    img = np.kron(img, np.ones((scale, scale), dtype=np.uint8))
    img = np.pad(img, pad, constant_values=255)
    return Image.fromarray(img).convert("RGB")


def parse_digits(text):
    """Первая строка, где есть цифры: только цифры (как ParseDigits в v1)."""
    for ln in (text or "").splitlines():
        d = "".join(c for c in ln if c.isdigit())
        if d:
            return d
    return ""


def parse_digits_row(text):
    """Vampir: только строка «Обычный алмаз 372» (нужен только этот алмаз). Строки «Алмаз» (сумма), «Алмаз фарма»
    (757/5 000) и сообщения чата над списком (30.11 13:25: «...[+10 ...]» читалось как число) не берём никогда.
    Строку узнаём по подписи (нечётко - OCR путает буквы); нет такой строки - пустой результат, не догадка."""
    import difflib
    lines = (text or "").splitlines()
    for i, ln in enumerate(lines):
        label = "".join(c for c in ln.lower() if c.isalpha())
        if "фарм" in label or "успешно" in label:
            continue
        if "обычн" in label or difflib.SequenceMatcher(None, label, "обычныйалмаз").ratio() >= 0.7:
            d = "".join(c for c in ln if c.isdigit())
            if d:
                return d
            # подпись и число бывают на соседних строках («Обычный алмаз» / «360») - берём строку из одних цифр
            if i + 1 < len(lines) and lines[i + 1].strip() and not any(c.isalpha() for c in lines[i + 1]):
                d = "".join(c for c in lines[i + 1] if c.isdigit())
                if d:
                    return d
    return ""


def row_has_label(text):
    """В тексте есть подпись строки «Обычный алмаз» (нечётко) - панель открыта, а число могло не прочитаться."""
    import difflib
    for ln in (text or "").splitlines():
        label = "".join(c for c in ln.lower() if c.isalpha())
        if "фарм" in label or "успешно" in label:
            continue
        if "обычн" in label or difflib.SequenceMatcher(None, label, "обычныйалмаз").ratio() >= 0.7:
            return True
    return False


def parse_value_only(text):
    """Vampir, запасной путь: вырезано ТОЛЬКО число справа от подписи. Тысячи с пробелом («1 871») OCR отдаёт как «1 871»
    или как две строки «1» / «871» - склеиваем все цифры (в вырезке других строк нет). Пусто, если цифр нет."""
    d = "".join(c for ln in (text or "").splitlines() for c in ln if c.isdigit())
    return d if valid(d) else ""


def alt_digits_line(text):
    """Строка «Алмазы» списка i (RF на арене): последняя строка, состоящая только из цифр."""
    out = ""
    for ln in (text or "").splitlines():
        s = "".join(c for c in ln.strip() if c not in " ,.\t")
        if s and s.isdigit() and len(s) <= 7:
            out = s
    return out


def valid(d):
    return bool(d) and len(d) <= 7 and not (len(d) > 1 and d[0] == "0")
