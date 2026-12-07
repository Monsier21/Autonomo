"""Разбор плёнки по скорости: для каждого нажатия - реакция игры, «спокойно», следующее действие и наша потеря.
python3 devtools/film_report.py [папка плёнки] (по умолчанию - последняя)"""
import glob
import json
import os
import sys

import numpy as np
from PIL import Image

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from core.pace import local_diff, sig  # noqa: E402

d = sys.argv[1] if len(sys.argv) > 1 else sorted(glob.glob(os.path.join(BASE, "shots", "film_*")))[-1]
i = json.load(open(os.path.join(d, "index.json"), encoding="utf-8"))
fr = i["frames"]
S = {f["n"]: sig(np.asarray(Image.open(os.path.join(d, f"{f['n']:04d}.jpg")))) for f in fr}
T = {f["n"]: f["t"] for f in fr}
ns = [f["n"] for f in fr]
end = T[ns[-1]]
marks = i["marks"]
print(os.path.basename(d), f"всего {end:.0f} с, нажатий {len(marks)}")
for l in i["log"]:
    if l["level"] != "info" or "темп" in l["msg"]:
        print("   журнал", l["t"], l["msg"][:110])
lost = 0.0
t_first = marks[0]["t"] if marks else end
print(f"{0:6.1f} старт -> первое нажатие через {t_first:.1f} с")
for k, m in enumerate(marks):
    t = m["t"]
    nxt = marks[k + 1]["t"] if k + 1 < len(marks) else end
    base = [n for n in ns if T[n] <= t]
    if not base:
        continue
    b = base[-1]
    ch = st = None
    for n in ns:
        if T[n] > t and local_diff(S[b], S[n]) > 15:
            ch = T[n]
            break
    if ch:
        prev = None
        for n in ns:
            if T[n] >= ch:
                if prev is not None and local_diff(S[prev], S[n]) < 8:
                    st = T[n]
                    break
                prev = n
    loss = (nxt - st) if st and st < nxt else 0.0
    lost += max(0.0, loss - 0.8)                      # ~0,8 с - нормальная цена решения (чтение экрана)
    print(f"{t:6.1f} {m['why'][:42]:42} реакция {('%.1f' % (ch - t)) if ch else '  -':>5}"
          f" готово {('%.1f' % (st - t)) if st else '  -':>5} след {nxt - t:5.1f}  потеря {loss:4.1f}")
print(f"итого потеряно сверх нормы: ~{lost:.0f} с из {end:.0f}")
