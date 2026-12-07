"""Vampir: число алмазов БЕЗ OCR - сопоставление цифр с эталонами шрифта (01.12: Windows OCR на узкой вырезке
«1 871» стабильно возвращает пустоту, а на кадре число отлично видно). Эталоны - core/data/vampir_digits.json
(собраны с кадров, где значение известно; цифры без эталона -> None, не угадываем)."""
import json
import os

import numpy as np
from PIL import Image

W, H = 10, 16
_T = None
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "vampir_digits.json")   # эталоны цифр - рядом с плагином


def mask(a):
    a = np.asarray(a).astype(int)
    mn, mx = a.min(axis=2), a.max(axis=2)
    return (mn >= 190) & ((mx - mn) <= 50)


def glyphs(m):
    """Список масок отдельных знаков слева направо (разбивка по пустым столбцам), обрезанных по рамке."""
    cols = m.any(axis=0)
    out, st = [], None
    for i, v in enumerate(list(cols) + [False]):
        if v and st is None:
            st = i
        if not v and st is not None:
            g = m[:, st:i]
            rows = np.where(g.any(axis=1))[0]
            out.append(g[rows[0]:rows[-1] + 1])
            st = None
    return out


def feat(g):
    img = Image.fromarray((g * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR)
    f = np.asarray(img, dtype=np.float32) / 255.0
    return f.flatten(), g.shape[1] / max(1, g.shape[0])


def load():
    global _T
    if _T is None:
        try:
            with open(PATH, encoding="utf-8") as f:
                _T = {k: [np.array(v, dtype=np.float32) for v in vs] for k, vs in json.load(f).items()}
        except Exception:
            _T = {}
    return _T


def read(rgb, max_dist=3.2, max_len=7):
    """Число из вырезки с одним значением (цифры, пробелы-тысячи). '' если знак не узнан / вырезка не та."""
    t = load()
    gs = [g for g in glyphs(mask(rgb)) if g.shape[0] >= 9 and g.shape[1] >= 3]
    if not t or not 1 <= len(gs) <= max_len:
        return ""
    out = ""
    for g in gs:
        f, _ = feat(g)
        best, bd = None, 1e9
        for d, vs in t.items():
            for v in vs:
                dist = float(np.linalg.norm(f - v))
                if dist < bd:
                    best, bd = d, dist
        if best is None or bd > (max_dist if len(gs) > 1 else min(max_dist, 1.5)):
            return ""                    # одиночный знак (например «0») - только почти точное совпадение: шум не должен читаться как цифра
        out += best
    return out
