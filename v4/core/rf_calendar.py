"""Совместимость: модуль переехал в plugins/rf/rf_calendar.py (Autonomo, этап RF). Старое имя - тот же объект модуля."""
import sys

from plugins.rf import rf_calendar as _m

sys.modules[__name__] = _m
