"""Ответы на вопросы сборщика: причина важна, «нечего забирать» не ломает обучение."""
import json

import pytest
from PIL import Image

from core import collector as C


def make(tmp_path):
    c = C.Collector.__new__(C.Collector)
    c.mem_path = str(tmp_path / "collector_memory.json")
    c.stats = {}
    c.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    c.ctx = type("X", (), {})()
    return c


def test_empty_and_early_do_not_block_learning(tmp_path):
    c = make(tmp_path)
    k = "l2m|x|«получить»"
    for a in ("empty", "skip", "early", "click", "click"):
        c.mem_put(k, a)
    assert c.learned(c.mem()[k])


def test_wrong_blocks_and_saves_mistake(tmp_path):
    c = make(tmp_path)
    k = "rf|RF «событие»|точка@1,1"
    c.mem_put(k, "click")
    c.mem_put(k, "wrong")
    assert c.mem()[k]["yes"] == 0 and not c.learned(c.mem()[k])     # промах: учим заново, но не запрет навсегда
    c.mem_put(k, "click"); c.mem_put(k, "click")
    assert c.learned(c.mem()[k])
    img = Image.new("RGB", (40, 30))
    assert c._answer("rf", None, 0, 0, "красная точка", k, "dot", "wrong", "это реклама", img) is False
    rows = [json.loads(x) for x in open(tmp_path / "training" / "mistakes" / "mistakes.jsonl", encoding="utf-8")]
    assert rows[0]["note"] == "это реклама" and rows[0]["key"] == k
    assert (tmp_path / "training" / "mistakes" / rows[0]["image"]).exists()
    assert any("не та кнопка" in n for n in c.stats["notes"])


def test_stop_and_click(tmp_path):
    c = make(tmp_path)
    assert c._answer("l2m", None, 0, 0, "w", "k", "nav", "click", "", None) is True
    assert c._answer("l2m", None, 0, 0, "w", "k", "nav", "empty", "", None) is False
    with pytest.raises(C.SectionStop):
        c._answer("l2m", None, 0, 0, "w", "k", "nav", "stop", "", None)
    assert c.stats["answers"] == {"click": 1, "empty": 1, "stop": 1}


def test_confirm_button_not_buy_all_behind():
    from core.collector import Collector
    w = lambda t, x, y: {"t": t, "x": x, "y": y, "w": 60, "h": 20}
    lines = [("отмена купить", [w("отмена", 748, 902), w("купить", 1056, 900)]),
             ("купить все", [w("купить", 1760, 1040), w("все", 1830, 1040)])]
    import re
    b = [c for c in Collector.phrase(lines, ("купить",), exact=True) if not re.search(r"купить\s+вс[её]", c[0])]
    assert len(b) == 1 and b[0][1] < 1200
