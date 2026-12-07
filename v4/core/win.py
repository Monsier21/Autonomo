"""Compatibility: the module moved to autonomo/platform/windows.py (Autonomo stage 1). The old name is the same module object."""
import sys

from autonomo.platform import windows as _m

sys.modules[__name__] = _m
