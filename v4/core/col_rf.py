"""Compatibility: the module moved to plugins/rf/skills.py (Autonomo, RF stage). The old name is the same module object."""
import sys

from plugins.rf import skills as _m

sys.modules[__name__] = _m
