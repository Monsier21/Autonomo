"""Compatibility: the module moved to plugins/l2m/diamonds.py (Autonomo, stage 2). The old name is the same module object."""
import sys

from plugins.l2m import diamonds as _m

sys.modules[__name__] = _m
