"""The official L2M item catalogue (dataset/l2m_guide.json): kind (jewellery/armour/symbol/weapon) and rank by name.
The catalogue is INCOMPLETE (no new items) - an unfamiliar name gives None, and the previous logic decides (regexes, the tooltip)."""
import difflib
import json
import os
import re

RANKS = {"w": "white", "g": "green", "b": "blue", "r": "red", "p": "purple"}
_IDX = None


def _norm(s):
    s = re.sub(r"^\+\d+\s+", "", (s or "").strip().lower())
    s = re.sub(r"\s*\((привяз\.?|ивент)\)", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _load():
    global _IDX
    if _IDX is None:
        _IDX = {}
        try:
            p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "l2m_guide.json")
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            for cat in "jasw":
                for r, names in (d.get(cat) or {}).items():
                    for n in names:
                        _IDX.setdefault(_norm(n), (cat, RANKS.get(r)))
        except Exception:
            _IDX = {}
    return _IDX


def lookup(name):
    """(kind, rank) or None. Kind: j jewellery, a armour, s symbol, w weapon. Exact match; otherwise a very close one (>=0.93)."""
    idx = _load()
    n = _norm(name)
    if not n:
        return None
    if n in idx:
        return idx[n]
    m = difflib.get_close_matches(n, list(idx), n=1, cutoff=0.93)
    return idx[m[0]] if m else None
