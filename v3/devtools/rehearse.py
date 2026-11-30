"""Репетиция навыка по записи (в VM Claude, без игры): python3 devtools/rehearse.py <папка записи> [навык]"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from core.rehearsal import rehearse  # noqa: E402

rep, w = rehearse(sys.argv[1], BASE, sys.argv[2] if len(sys.argv) > 2 else None)
print("\n".join(rep))
