"""Раскладка экранов и описание игр: читается из plugins/<игра>/layout.yaml (игра = папка плагина).

Здесь только загрузка и приведение к прежней форме (словари «игра -> значение», кортежи вместо списков), чтобы
общий код работал без изменений. Своё каждой игры (сумка L2M, инвентарь RF...) берут модули плагина через game(g).
Ни одного названия игры в этом файле: игры - это папки plugins/*, у которых есть layout.yaml.
"""
import glob
import os

import yaml

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins")


def _tup(v):
    if isinstance(v, (list, tuple)):
        return tuple(_tup(x) for x in v)
    if isinstance(v, dict):
        return {k: _tup(x) for k, x in v.items()}
    return v


def load(root=ROOT):
    """{игра: данные layout.yaml} в порядке order."""
    out = {}
    for p in glob.glob(os.path.join(root, "*", "layout.yaml")):
        with open(p, encoding="utf-8") as f:
            out[os.path.basename(os.path.dirname(p))] = yaml.safe_load(f) or {}
    return dict(sorted(out.items(), key=lambda kv: (kv[1].get("order", 99), kv[0])))


_D = load()
GAMES = tuple(_D)                                   # порядок игр в прогонах
TITLE = {g: d.get("title", g) for g, d in _D.items()}


def game(g):
    """Вся раскладка одной игры (для модулей её плагина)."""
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
WORLD = _per_game("world", list)          # списки, как раньше

# навыки Сборщика: сначала системные (уход в офлайн) всех игр, потом остальные по играм - порядок как в приложении
_sk = [(g, dict(s, game=g)) for g, d in _D.items() for s in (d.get("skills") or [])]
SKILLS = [s for _, s in _sk if s.get("system")] + [s for _, s in _sk if not s.get("system")]
SKILLS = [dict([("game", s["game"])] + [(k, v) for k, v in s.items() if k != "game"]) for s in SKILLS]
EXTRA_LABELS = {(g, lab): sid for g, d in _D.items() for lab, sid in (d.get("extra_labels") or {}).items()}
