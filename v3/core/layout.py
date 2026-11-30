"""Раскладка экранов по играм: читается из games/layout.yaml.

Здесь только загрузка и приведение к прежней форме (словари «игра -> значение»,
кортежи вместо списков), чтобы остальной код работал без изменений.
"""
import os

import yaml

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "games", "layout.yaml")
GAMES = ("rf", "vampir", "l2m")


def _tup(v):
    if isinstance(v, (list, tuple)):
        return tuple(_tup(x) for x in v)
    if isinstance(v, dict):
        return {k: _tup(x) for k, x in v.items()}
    return v


def load(path=PATH):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


_D = load()


def _per_game(key, conv=_tup):
    return {g: conv(_D[g][key]) for g in GAMES if key in _D[g]}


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
L2M_BAG = _tup(_D["l2m"]["bag"])
L2M_SHOP_ICON = _tup(_D["l2m"]["shop_icon"])
L2M_EXIT = _tup(_D["l2m"]["exit"])
VB = _tup(_D["vampir"]["bag"])
RB = _tup(_D["rf"]["inventory"])
RF_EVENT_ICON = _tup(_D["rf"]["event_icon"])
RF_EVENT_DOT = _tup(_D["rf"]["event_dot"])
RF_EVENT_CLOSE = _tup(_D["rf"]["event_close"])
RF_BOARD = _tup(_D["rf"]["board"])
