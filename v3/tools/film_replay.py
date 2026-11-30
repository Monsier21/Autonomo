"""Прогон «плёнки» (кадры прогона из shots/film_*) через чистые функции чтения без игры.
Показывает по кадрам: какой раздел аукциона RF открыт и где красные точки в шапке/на вкладках.
Использование:  python tools/film_replay.py shots/film_20261130_131346_Hanniba
Новая функция чтения - добавьте строку в CHECKS; ошибка на кадре -> положите кадр в tests/fixtures/shots и напишите тест."""
import glob
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.collector import rf_auc_active, rf_auc_dots   # noqa: E402

CHECKS = {
    "аукцион": lambda a: rf_auc_active(a),
    "точки шапки": lambda a: [round(x, 2) for x, _ in rf_auc_dots(a, 0, 0.075)],
    "точки вкладок": lambda a: [round(x, 2) for x, _ in rf_auc_dots(a, 0.075, 0.19)],
}


def main(folder):
    for p in sorted(glob.glob(os.path.join(folder, "*.jpg"))):
        a = np.asarray(Image.open(p).convert("RGB"))[int(Image.open(p).size[1] * 0.0222):]
        res = {k: f(a) for k, f in CHECKS.items()}
        if res["точки шапки"]:                      # только кадры аукциона (в игровом мире точек шапки нет)
            print(os.path.basename(p), res)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
