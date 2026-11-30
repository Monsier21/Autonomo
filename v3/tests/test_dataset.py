"""Авторазметка: кадр окна + рамки в формате YOLO, ограничение частоты."""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.dataset import Dataset  # noqa: E402
from core.vision import Screen  # noqa: E402


def test_save_yolo(tmp_path):
    ds = Dataset(str(tmp_path), lambda *a, **k: None)
    scr = Screen(np.zeros((1440, 2560, 3), np.int16), left=0, top=0)
    rect = (0, 0, 2560, 1408)
    assert ds.wants("rf", "rf_sleep")
    assert ds.offer("rf", "rf_sleep", scr, rect, [("rf_sleep", 1280, 704, 256, 140), ("rf_menu", 3000, 10, 50, 50)])
    assert not ds.wants("rf", "rf_sleep")                 # следующий кадр этого экрана - через 30 минут
    for _ in range(50):
        if os.listdir(ds.lbl_dir):
            break
        time.sleep(0.1)
    lbl = os.listdir(ds.lbl_dir)
    assert len(lbl) == 1 and len(os.listdir(ds.img_dir)) == 1
    line = open(os.path.join(ds.lbl_dir, lbl[0])).read().split()
    assert line[0] == "0" and abs(float(line[1]) - (1280 + 128) / 2560) < 1e-4    # рамка за краем окна отброшена
    assert open(ds.cls_path).read().split() == ["rf_sleep"]
