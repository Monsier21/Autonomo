"""Человечный ритм: клик остаётся в пределах кнопки, паузы только длиннее, выключение возвращает точность."""
import os
import random
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ctypes  # noqa: E402

if not hasattr(ctypes, "windll"):                       # тесты на Linux: подменяем WinAPI
    ctypes.windll = types.SimpleNamespace(user32=types.SimpleNamespace())
from core import inputs  # noqa: E402


def test_jitter_bounded_and_off():
    random.seed(1)
    inputs.HUMAN.update(enabled=True, jitter=3)
    pts = [inputs._jit(100, 200) for _ in range(2000)]
    assert all(abs(x - 100) <= 6 and abs(y - 200) <= 6 for x, y in pts)
    assert len({(round(x), round(y)) for x, y in pts}) > 20          # действительно разные точки
    inputs.HUMAN.update(enabled=False)
    assert inputs._jit(100, 200) == (100, 200)
    inputs.HUMAN.update(enabled=True)


def test_wait_only_longer(monkeypatch):
    slept = []
    monkeypatch.setattr(inputs.time, "sleep", slept.append)
    inputs.HUMAN.update(enabled=True, delay=0.2)
    for _ in range(200):
        inputs._wait(1.0)
    assert min(slept) >= 1.0 and max(slept) <= 1.2
