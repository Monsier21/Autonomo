"""Совместимость: модуль переехал в autonomo/platform/windows.py (этап 1 Autonomo). Старое имя - тот же объект модуля."""
import sys

from autonomo.platform import windows as _m

sys.modules[__name__] = _m
