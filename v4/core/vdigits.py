"""Совместимость: модуль переехал в plugins/vampir/vdigits.py (Autonomo, этап Vampir). Старое имя - тот же объект модуля."""
import sys

from plugins.vampir import vdigits as _m

sys.modules[__name__] = _m
