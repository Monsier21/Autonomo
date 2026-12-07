"""Совместимость: модуль переехал в plugins/rf/skills.py (Autonomo, этап RF). Старое имя - тот же объект модуля."""
import sys

from plugins.rf import skills as _m

sys.modules[__name__] = _m
