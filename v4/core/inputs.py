"""Совместимость: модуль переехал в autonomo/platform/input.py (этап 1 Autonomo). Старое имя - тот же объект модуля."""
import sys

from autonomo.platform import input as _m

sys.modules[__name__] = _m
