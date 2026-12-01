"""Официальный справочник предметов L2M (dataset/l2m_guide.json): вид (бижутерия/броня/символ/оружие) и ранг по названию.
Справочник НЕПОЛНЫЙ (нет новых вещей) - незнакомое название даёт None, и решает прежняя логика (регулярки, подсказка)."""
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
            p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core", "data", "l2m_guide.json")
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
    """(вид, ранг) или None. Вид: j бижутерия, a броня, s символ, w оружие. Точное совпадение; иначе очень близкое (>=0.93)."""
    idx = _load()
    n = _norm(name)
    if not n:
        return None
    if n in idx:
        return idx[n]
    m = difflib.get_close_matches(n, list(idx), n=1, cutoff=0.93)
    return idx[m[0]] if m else None
