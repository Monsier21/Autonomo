"""Совместимость: модуль переехал в plugins/vampir/skills.py (Autonomo, этап Vampir). Старое имя - тот же объект модуля."""
import sys

from plugins.vampir import skills as _m

sys.modules[__name__] = _m
