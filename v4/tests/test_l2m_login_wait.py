"""Титульный экран L2M: «Вход на мировой сервер» - ждать, не кликать; кнопка «Выбор персонажа» там - не экран выбора."""
import os
import re

import yaml

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = yaml.safe_load(open(os.path.join(BASE, "plugins", "l2m", "game.yaml"), encoding="utf-8"))
TS = [(re.compile(t["re"], re.I), t["state"]) for t in D["text_states"]]


def st(txt):
    return next((s for r, s in TS if r.search(txt)), None)


def test_title_loading_waits():
    t = "lineage | вход на мировой сервер... | настройки безопасности | выбор персонажа | авторы | выбор сервера | эрика 05"
    assert st(t) == "l2m_login_wait"
    assert all("click" not in s for s in D["states"]["l2m_login_wait"]["steps"])


def test_title_button_is_not_charsel():
    assert st("lineage | выбор персонажа | авторы | выбор сервера | эрика 05 | настройки") is None
    assert st("lln | настройки | авторы | ыбор сервер | барц 02 | выбор персонажа") is None   # так читает OCR
    assert st("выбор персонажа | мұха | ур. 79 | войти") == "l2m_charsel"
