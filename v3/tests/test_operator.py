"""ИИ-оператор: белый список кнопок, опасные экраны, правило только после 2 успехов, ночью не ждёт."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import ai_operator as AO   # noqa: E402
from core.ai import Decision          # noqa: E402
from core.vision import Screen        # noqa: E402

DEATH = [{"text": "Последний удар от персонажа Moveton", "x": 500, "y": 300, "w": 500, "h": 30},
         {"text": "Никогда не сдавайтесь и не теряйте присутствие духа", "x": 400, "y": 200, "w": 700, "h": 30},
         {"text": "Принять штраф смерти", "x": 560, "y": 600, "w": 300, "h": 40}]
BUY = [{"text": "Использовать 3 предмета?", "x": 500, "y": 300, "w": 400, "h": 30},
       {"text": "Подтвердить", "x": 560, "y": 600, "w": 200, "h": 40},
       {"text": "Отмена", "x": 860, "y": 600, "w": 200, "h": 40}]
G = type("G", (), {"id": "l2m", "title": "Lineage2M"})()
SCR = Screen(np.zeros((1080, 1920, 3), dtype=np.int16))


class Api:
    def __init__(self):
        self.rules, self.posts = {}, []

    def _req(self, m, p, body=None, timeout=10):
        if p == "/api/agent/ai/rules" and m == "POST":
            k = (body["game"], body["trigger"], body["button"])
            self.rules[k] = self.rules.get(k, 0) + 1
            return {"hits": self.rules[k], "active": self.rules[k] >= 2}
        if p == "/api/agent/ai/rules":
            return [{"game": g, "trigger": t, "button": b, "hits": n, "active": n >= 2} for (g, t, b), n in self.rules.items()]
        if p == "/api/agent/ai/decisions" and m == "POST":
            self.posts.append(body)
            return {"id": 5}
        if p.startswith("/api/agent/ai/levels"):
            return {"operator": "auto"}
        return None


def _op(tmp_path, lines, decision=None, api=None, night=False):
    clicks, said = [], []
    ctx = type("C", (), {})()
    ctx.ocr = type("O", (), {"available": True, "read": staticmethod(lambda pil, scale=1: lines)})()
    ctx.win = type("W", (), {"rect": staticmethod(lambda h: (0, 0, 1920, 1080))})()
    ctx.inp = type("I", (), {"click": staticmethod(lambda x, y, **k: clicks.append((x, y)))})()
    log = type("L", (), {"__call__": lambda s, *a, **k: said.append(a[0]), "sleep": lambda s, x: None})()
    op = AO.Operator(str(tmp_path), None, api, log, ctx, lambda *a: said.append(a[0]), quiet=lambda: night)
    op.agent.decide = lambda *a, **k: decision
    return op, clicks, said


def test_whitelist_and_danger():
    assert AO.allowed("Принять штраф смерти", "последний удар")
    assert AO.allowed("OK", "сообщение")
    assert not AO.allowed("Подтвердить", "использовать 3 предмета?")      # трата - только Отмена
    assert AO.allowed("Отмена", "использовать 3 предмета?")
    assert not AO.allowed("Купить восстановление", "")
    assert not AO.allowed("Улучшить", "")                                  # не из белого списка


def test_buy_confirm_never_pressed(tmp_path):
    op, clicks, said = _op(tmp_path, BUY, Decision("click", {"n": 1}, "подтвердить", "ai", True), Api())
    assert not op.handle(G, 2, 1, SCR) and clicks == []


def test_rule_needs_two_successes(tmp_path):
    api = Api()
    op, clicks, said = _op(tmp_path, DEATH, Decision("click", {"n": 2}, "принять", "ai", True), api)
    assert op.handle(G, 2, 1, SCR) and len(clicks) == 1
    op.seen(G, 2, "l2m_world")
    assert list(api.rules.values()) == [1]                                # одна удача - правило ещё не рабочее
    op.last.clear()
    op._rules_t = 0
    op.agent.decide = lambda *a, **k: (_ for _ in ()).throw(AssertionError("правило не рабочее - спрашиваем нейросеть"))
    try:
        op.handle(G, 2, 1, SCR)
        raise RuntimeError("ожидали вопрос к нейросети")
    except AssertionError:
        pass
    op.agent.decide = lambda *a, **k: Decision("click", {"n": 2}, "принять", "ai", True)
    op.last.clear()
    assert op.handle(G, 2, 1, SCR)
    op.seen(G, 2, "l2m_world")
    assert list(api.rules.values()) == [2]
    op.last.clear()
    op._rules_t = 0
    op.agent.decide = lambda *a, **k: (_ for _ in ()).throw(AssertionError("правило рабочее - без нейросети"))
    assert op.handle(G, 2, 1, SCR) and len(clicks) == 3


def test_failed_click_remembered_as_bad(tmp_path):
    op, clicks, said = _op(tmp_path, DEATH, Decision("click", {"n": 2}, "x", "ai", True), Api())
    assert op.handle(G, 2, 1, SCR)
    op.failed(G, 2)
    assert op.bad()[0]["button"] == "Принять штраф смерти"


def test_night_question_does_not_wait(tmp_path):
    api = Api()
    op, clicks, said = _op(tmp_path, DEATH, None, api, night=True)
    op.agent.level = lambda: "suggest"
    op.agent.recall = lambda k: None
    assert op.handle(G, 2, 1, SCR) and len(clicks) == 1 and not api.posts   # одна безопасная кнопка - без вопроса


def test_no_buttons_no_question(tmp_path):
    api = Api()
    lines = [{"text": "Загрузка 45%", "x": 500, "y": 300, "w": 300, "h": 30}]
    op, clicks, said = _op(tmp_path, lines, None, api)
    op.agent.level = lambda: "suggest"
    op.agent.recall = lambda k: None
    assert not op.handle(G, 2, 1, SCR) and not api.posts and clicks == []
