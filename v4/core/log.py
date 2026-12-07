"""Совместимость: модуль переехал в autonomo/platform/log.py (этап 1 Autonomo). Старое имя - тот же объект модуля."""
import sys

from autonomo.platform import log as _m

sys.modules[__name__] = _m
