"""Compatibility: the module moved to plugins/rf/rf_calendar.py (Autonomo, RF stage). The old name is the same module object."""
import sys

from plugins.rf import rf_calendar as _m

sys.modules[__name__] = _m
