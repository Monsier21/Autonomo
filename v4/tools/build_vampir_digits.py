"""Сборка plugins/vampir/data/vampir_digits.json из кадров shots/*diamond_fail_vampir.png с известными значениями."""
import json, os, sys
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import vdigits as V
# (кадр, прямоугольник строки в координатах 2576x1408, цифры в порядке слева направо без пробелов и «/»)
SRC = [("20261201-150105", (1380, 288, 200, 60), "1871"),
       ("20261201-135716", (1380, 288, 200, 60), "1871"),
       ("20261201-135716", (1380, 225, 200, 50), "3345"),
       ("20261201-150105", (1380, 225, 200, 50), "3352"),
       ("20261201-135716", (1380, 345, 200, 50), "14745000")]
T = {}
base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shots")
for st, r, truth in SRC:
    a = np.asarray(Image.open(os.path.join(base, st + "_diamond_fail_vampir.png")).convert("RGB"))
    s = a.shape[1] / 2576
    x, y, w, h = [round(v * s) for v in r]
    gs = [g for g in V.glyphs(V.mask(a[y:y + h, x:x + w])) if g.shape[0] >= 9 and g.shape[1] >= 3]
    # в строке «1 474/5 000» косая черта не цифра - убираем знак с индексом 4
    if len(truth) == 8:
        gs = gs[:4] + gs[5:]
    if len(gs) != len(truth):
        print("пропуск", st, r, len(gs), truth); continue
    for g, d in zip(gs, truth):
        T.setdefault(d, []).append(V.feat(g)[0].round(3).tolist())
# 05.12: цифры 6 и 9 - из строки золота «62 710 379» (кадр 20261203-070836, вырезка в tests/data)
g_ = np.asarray(Image.open(os.path.join(os.path.dirname(base), "tests", "data", "vampir_gold_62710379.png")).convert("RGB"))
gs_ = [g for g in V.glyphs(V.mask(g_)) if g.shape[0] >= 9 and g.shape[1] >= 3]
for g, d in zip(gs_, "62710379"):
    T.setdefault(d, []).append(V.feat(g)[0].round(3).tolist())
json.dump(T, open(V.PATH, "w"))
print({k: len(v) for k, v in sorted(T.items())})
