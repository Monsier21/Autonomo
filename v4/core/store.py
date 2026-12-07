"""Совместимость: модуль переехал в autonomo/platform/store.py (этап 1 Autonomo). Старое имя - тот же объект модуля."""
import sys

from autonomo.platform import store as _m

sys.modules[__name__] = _m
