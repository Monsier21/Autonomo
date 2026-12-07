"""Compatibility: the module moved to autonomo/platform/log.py (Autonomo stage 1). The old name is the same module object."""
import sys

from autonomo.platform import log as _m

sys.modules[__name__] = _m
