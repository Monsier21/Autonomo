"""Compatibility: the module moved to plugins/vampir/vdigits.py (Autonomo, Vampir stage). The old name is the same module object."""
import sys

from plugins.vampir import vdigits as _m

sys.modules[__name__] = _m
