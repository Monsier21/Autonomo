"""ИИ-агент: белый список, уровни доверия, память одобренных решений - на поддельной модели и сервере."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image  # noqa: E402

from core.ai import AiAgent, dhash, hamming  # noqa: E402


class FakeAI:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def status(self):
        return True, "готов"

    def ask(self, prompt, image=None, timeout=0):
        self.calls += 1
        self.last_prompt = prompt
        return self.answer


class FakeApi:
    def __init__(self, level="watch", memory=None):
        self.lv, self.mem, self.posted = level, memory or [], []

    def _req(self, m, p, body=None, timeout=10):
        if p.endswith("/levels"):
            return {"collector": self.lv}
        if "/memory" in p:
            return self.mem
        if m == "POST":
            self.posted.append(body)
            return {"id": len(self.posted)}
        return None


def make(answer, level="watch", memory=None):
    ai, api = FakeAI(answer), FakeApi(level, memory)
    ag = AiAgent("collector", "Сборщик", {"click_text": "нажать кнопку", "back": "назад"}, ai, api, lambda *a, **k: None)
    return ag, ai, api


def test_levels_control_execution():
    for lvl, do in (("watch", False), ("suggest", False), ("auto", True)):
        ag, _, api = make({"action": "back", "why": "x"}, lvl)
        d = ag.decide("rf:00ff", "что нажать?")
        assert d.action == "back" and d.do is do and api.posted[0]["mode"] == lvl
    ag, ai, _ = make({"action": "back"}, "off")
    assert ag.decide("rf:00ff", "?") is None and ai.calls == 0


def test_whitelist_rejects_unknown_action():
    ag, _, api = make({"action": "buy_item"}, "auto")
    assert ag.decide("rf:00ff", "?") is None
    assert "вне белого списка" in api.posted[0]["note"]


def test_memory_learning_and_similar_screens():
    im = Image.new("RGB", (64, 64))
    for x in range(64):
        im.putpixel((x, x), (255, 255, 255))
    h1 = dhash(im)
    im.putpixel((3, 40), (200, 200, 200))     # мелкое отличие (цифра, анимация)
    h2 = dhash(im)
    assert hamming(h1, h2) <= 6
    mem = [{"key": f"rf:{h1}", "status": "fixed", "answer": {"action": "back"},
            "correction": {"action": "click_text", "args": {"text": "Получить"}}, "question": "почта"}]
    ag, ai, _ = make({"action": "back"}, "auto", mem)
    d = ag.decide(f"rf:{h2}", "почта")
    assert d.source == "memory" and d.action == "click_text" and d.args["text"] == "Получить" and ai.calls == 0


def test_wrong_answers_go_into_prompt():
    mem = [{"key": "rf:1", "status": "wrong", "answer": {"action": "back"}, "question": "экран почты", "note": "надо получить"}]
    ag, ai, _ = make({"action": "click_text"}, "watch", mem)
    ag.decide("rf:ffff", "экран почты")
    assert "Ошибки, которые повторять нельзя" in ai.last_prompt and "надо получить" in ai.last_prompt
