"""Тесты v3 (pytest). Работают и без Windows: проверяют конфиги игр и распознавание по сохранённым снимкам.

Эталон: ../v2/selftest_golden.json - какой якорь на каком снимке найден (проверено вручную и в боевых прогонах).
Запуск из папки v3:  python -m pytest -q tests            (быстро, выборка снимков)
                     python -m pytest -q tests --all      (все ~850 снимков, несколько минут)
"""
import json
import os
import sys

import numpy as np
import pytest
import yaml

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(BASE)
sys.path.insert(0, BASE)
from core import vision  # noqa: E402

STEP_KEYS = {"click", "click_rel", "sleep", "set", "mark", "wait_gone", "wait_appear", "fail", "counter", "once",
             "if", "ifnot", "if_same", "recent", "every_sec", "timer", "reset_same"}
GOLD = os.path.join(ROOT, "v2", "selftest_golden.json")
ORGS = [(0, 0), (8, 20), (0, 20), (-8, -20), (8, 8), (0, -20), (292, 176), (320, 180), (726, 349)]


@pytest.mark.parametrize("gid", ["rf", "vampir", "l2m"])
def test_game_config(gid):
    d = yaml.safe_load(open(os.path.join(BASE, "plugins", gid, "game.yaml"), encoding="utf-8"))
    anchors = vision.load_anchors(os.path.join(BASE, "plugins", gid, "anchors"))
    for n in d["order"]:
        assert n in anchors, f"нет картинки якоря {n}"
        st = d["states"].get(d.get("alias", {}).get(n, n))
        assert st is not None, f"нет описания экрана {n}"
        assert st.get("done") or st.get("steps"), f"{n}: ни цели, ни действий"
        for s in st.get("steps", []):
            assert set(s) <= STEP_KEYS, f"{n}: неизвестные ключи {set(s) - STEP_KEYS}"
    assert any(d["states"][n].get("done") for n in d["states"]), "нет ни одного целевого экрана"


def test_launch_anchors():
    a = vision.load_anchors(os.path.join(BASE, "plugins", "launchers", "anchors"))
    for n in ["pu_home", "pu_play", "pu_running", "pu_multi", "rfl_brin", "rfl_hann", "nl_list",
              "acc_brinisbar", "acc_hanniba", "launcher_dialog"]:
        assert n in a, n


def _all_anchors():
    out = {}
    for d in ["rf", "vampir", "l2m", "launch"]:
        for n, a in vision.load_anchors((os.path.join(BASE, "plugins", "launchers", "anchors") if d == "launch" else os.path.join(BASE, "plugins", d, "anchors"))).items():
            out[n] = a
    return out


def _find(scr, a):
    for ox, oy in ORGS:
        p = a.find(scr, a.x + ox, a.y + oy, 24)
        if p:
            return p
    return None


def test_recognition_matches_golden(request):
    """Распознавание v3 даёт ровно то же, что эталон, на сохранённых снимках."""
    if not os.path.exists(GOLD):
        pytest.skip("нет эталона selftest_golden.json")
    gold = json.load(open(GOLD, encoding="utf-8"))
    anchors = _all_anchors()
    files = sorted(gold)
    if not request.config.getoption("--all"):
        files = files[::12]
    bad = []
    for f in files:
        p = os.path.join(ROOT, f)
        if not os.path.exists(p):
            continue
        scr = vision.from_file(p)
        exp = {k.split("/")[1] for k in gold[f]}
        for n, a in anchors.items():
            got = _find(scr, a) is not None
            if n in exp and not got:
                bad.append(f"потерян {n}: {f}")
            # rf_sched_on/rf_sched_on2 появились в v3 позже эталона v2: на снимках мира с панелью «Расписание в процессе»
            # они находятся правильно (проверено на run_shots/20261122-214503-231.png), эталон о них просто не знает
            if got and n not in exp and n not in ("acc_brinisbar", "acc_hanniba", "launcher_dialog", "char_title",
                                                  "rf_sched_on", "rf_sched_on2"):
                bad.append(f"лишний {n}: {f}")
    assert not bad, "\n".join(bad[:30])
