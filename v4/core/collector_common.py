"""Common constants, patterns and functions of the Collector (used by collector.py and col_*.py)."""
import ctypes
import json
import os
import re
import time

import numpy as np

from . import reddots
from .shared import nick_key, NickMap, is_sleep_text, TUNING
from .errors import SectionStop, Stopped
from .layout import (MENU_BTN, MENU_WORDS, VISIT, OCR_SCALE, MENU_REGION, PAID, ICON_DY, DOT_BOX, EXIT_BTN, WORLD, GAMES, TITLE, SKILLS, EXTRA_LABELS)  # noqa: F401  layout and skills of the games: plugins/<game>/layout.yaml

GAMES_ORDER = GAMES                  # game order - from plugins/<game>/layout.yaml (order)

# menu button (≡) - fraction of the window width/height (from a video; verified by menu captions, a miss - a snapshot into the journal)
# captions that show the menu is open
# sections we always enter (free rewards)
# where the menu is on the screen (window fractions): read text only there - 2-3 times faster (L2M: the right column of icons)

# ---------- Collector SKILLS: each is switched on/off in the app by a checkbox ----------
# status: ready - works; learn - built, learns from your answers; record - needs a recording by demonstration for this skill
# label - the section caption in the game menu (the agent enters by it when the icon has a red dot)
# Collector skills (SKILLS) and other section captions (EXTRA_LABELS) - in plugins/<game>/layout.yaml, assembled by core/layout.py
# section icon - above the caption: how much higher (fraction of the window height). The caption itself is not pressed - in Vampir it is not a button
# Vampir bag (recording 30.11, window 2560x1408, fractions of window width/height)

# RF inventory (recording 30.11, window 2560x1408): "INVENTORY 184/160+", at the bottom the recycling icon -> the "Manual disassembly" window
# where the icon's red dot is relative to the centre of its caption (fractions of window width/height), taken from video frames
# screens "in the world" (pictures from plugins/<game>/game.yaml): once here - we no longer press Esc (otherwise "exit the game?" opens)
# "exit" button of a full-screen section (Esc does not close such windows in Vampir/RF): window fractions; L2M - game coordinates
# RF, from your recording by demonstration: the "Event" icon in the top bar, its red dot, the cross of the event window
# the "Gratitude Raffle" 5x5 board (cell centres from your snapshot, window fractions)
EXIT_Q = ("выход из игры", "завершить игру", "выйти из игры", "закрыть игру")

CLAIM = ("получить все", "получить всё", "забрать все", "забрать всё", "получить награды", "получить награду",
         "получить бонус", "получить портрет", "получить", "забрать")
TAP_CLOSE = ("нажмите, чтобы закрыть", "коснитесь, чтобы закрыть", "нажмите чтобы закрыть", "коснитесь чтобы закрыть",
             "коснитесь экрана")
# buttons that are never pressed (even if a red dot is next to them)
BLOCK = ("удалить", "выход", "выйти", "смена героя", "выбор персонажа", "офлайн-режим", "вне сети", "премиум",
         "активировать", "uah", "грн", "₴", "$", "€", "пополн", "оплат", "разбор", "улучш", "усилен", "продать",
         "написать", "черный список", "настройки", "сменить", "отвяз")
# safe questions answered with "Confirm/OK" (as you did in the video)
SAFE_QUESTIONS = ("повторно выставить", "основным персонажем", "это письмо персонажем", "получить это письмо", "восстановить выбранный опыт",
                  "получить награды?")
CONFIRM = ("подтвердить", "ок", "ok", "да", "проверка")
CANCEL = ("отмена", "нет", "закрыть")


def merge_rows(lines):
    """Recognition sometimes splits one caption across lines ("Получить" | "все"). Lines at the same height,
        standing right next to each other, are glued into one (as one button)."""
    rows = []
    for t, ws in sorted(lines, key=lambda l: (min(w["y"] for w in l[1]) if l[1] else 0)):
        if not ws:
            rows.append((t, ws))
            continue
        cy = sum(w["y"] + w["h"] / 2 for w in ws) / len(ws)
        hh = max(w["h"] for w in ws)
        x0 = min(w["x"] for w in ws)
        x1 = max(w["x"] + w["w"] for w in ws)
        for i, (t2, ws2) in enumerate(rows):
            if not ws2:
                continue
            cy2 = sum(w["y"] + w["h"] / 2 for w in ws2) / len(ws2)
            h2 = max(w["h"] for w in ws2)
            a0, a1 = min(w["x"] for w in ws2), max(w["x"] + w["w"] for w in ws2)
            near = 0 <= x0 - a1 <= 1.2 * max(hh, h2) or 0 <= a0 - x1 <= 1.2 * max(hh, h2)
            if abs(cy - cy2) <= 0.5 * max(hh, h2) and near:
                m = sorted(ws2 + ws, key=lambda w: w["x"])
                rows[i] = (" ".join(w["t"] for w in m), m)
                break
        else:
            rows.append((t, ws))
    return rows


def _n(s):
    return (s or "").lower().replace("ё", "е").strip()


def _num(s):
    d = re.sub(r"[^\d]", "", s or "")
    return int(d) if d else 0
