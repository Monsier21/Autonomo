"""Compatibility: the module moved to plugins/l2m/skills.py (Autonomo, stage 2). The old name is the same module object."""
import sys

from plugins.l2m import skills as _m

sys.modules[__name__] = _m
