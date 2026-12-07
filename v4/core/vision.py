"""Совместимость: модуль переехал в autonomo/platform/vision.py (этап 1 Autonomo). Старое имя - тот же объект модуля."""
import sys

from autonomo.platform import vision as _m

sys.modules[__name__] = _m
