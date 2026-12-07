"""Compatibility: the module moved to autonomo/platform/safedel.py (Autonomo stage 1). The old name is the same module object."""
import sys

from autonomo.platform import safedel as _m

sys.modules[__name__] = _m
