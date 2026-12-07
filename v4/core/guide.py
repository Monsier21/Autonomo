"""Совместимость: модуль переехал в plugins/l2m/guide.py (Autonomo, этап 2). Старое имя - тот же объект модуля."""
import sys

from plugins.l2m import guide as _m

sys.modules[__name__] = _m
