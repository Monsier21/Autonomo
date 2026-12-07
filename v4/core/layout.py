"""Screen layout and game description: read from plugins/<game>/layout.yaml (a game = a plugin folder).

Here only loading and conversion to the former form (dicts "game -> value", tuples instead of lists), so that
the common code works unchanged. Each game's own things (L2M bag, RF inventory...) are taken by the plugin's modules via game(g).
There is not a single game name in this file: games are the plugins/* folders that have layout.yaml.
"""
import glob
import os
import re

import yaml

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins")


def _tup(v):
    if isinstance(v, (list, tuple)):
        return tuple(_tup(x) for x in v)
    if isinstance(v, dict):
        return {k: _tup(x) for k, x in v.items()}
    return v


def load(root=ROOT):
    """{game: layout.yaml data} in order of order."""
    out = {}
    for p in glob.glob(os.path.join(root, "*", "layout.yaml")):
        with open(p, encoding="utf-8") as f:
            out[os.path.basename(os.path.dirname(p))] = yaml.safe_load(f) or {}
    return dict(sorted(out.items(), key=lambda kv: (kv[1].get("order", 99), kv[0])))


_D = load()
GAMES = tuple(_D)                                   # game order in runs
TITLE = {g: d.get("title", g) for g, d in _D.items()}


def game(g):
    """The whole layout of one game (for its plugin's modules)."""
    return _D[g]


def _per_game(key, conv=_tup):
    return {g: conv(d[key]) for g, d in _D.items() if key in d}


MENU_BTN = _per_game("menu_btn")
MENU_WORDS = _per_game("menu_words")
VISIT = _per_game("visit")
OCR_SCALE = _per_game("ocr_scale")
MENU_REGION = _per_game("menu_region")
PAID = _per_game("paid")
ICON_DY = _per_game("icon_dy")
DOT_BOX = _per_game("dot_box")
EXIT_BTN = _per_game("exit_btn")
WORLD = _per_game("world", list)          # lists, as before
RED_DOT = _per_game("red_dot")            # notification dot colour
NEWS = _per_game("news", dict)            # where the game publishes announcements (Scout)


def _log_titles():
    """Full game name as in the journal lines ("RF Online", "Lineage2M"): title from plugins/<game>/game.yaml."""
    out = {}
    for g in _D:
        try:
            with open(os.path.join(ROOT, g, "game.yaml"), encoding="utf-8") as f:
                out[g] = (yaml.safe_load(f) or {}).get("title") or TITLE[g]
        except OSError:
            out[g] = TITLE[g]
    return out


LOG_TITLE = _log_titles()
SHORT_BY_LOG = {LOG_TITLE[g]: TITLE[g] for g in _D}      # "Lineage2M" -> "L2M" and so on
_alt = "|".join(re.escape(x) for x in sorted({*LOG_TITLE.values(), *TITLE.values()}, key=len, reverse=True))
NAME_RX = "(?:" + _alt + ")"                            # any game name in journal text

# Collector skills: first the system ones (going offline) of all games, then the rest by game - the order as in the app
_sk = [(g, dict(s, game=g)) for g, d in _D.items() for s in (d.get("skills") or [])]
SKILLS = [s for _, s in _sk if s.get("system")] + [s for _, s in _sk if not s.get("system")]
SKILLS = [dict([("game", s["game"])] + [(k, v) for k, v in s.items() if k != "game"]) for s in SKILLS]
EXTRA_LABELS = {(g, lab): sid for g, d in _D.items() for lab, sid in (d.get("extra_labels") or {}).items()}
