import os
import re
import yaml

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_bag_full_dialog_is_support_confirm():
    """05.12: «Недостаточно места в сумке… перед включением режима поддержки» - известное окно, кнопка «Начать режим поддержки»."""
    d = yaml.safe_load(open(os.path.join(BASE, "plugins", "vampir", "game.yaml"), encoding="utf-8"))
    txt = ("- hennib3 | недостаточно места в сумке. | поместить предметы на склад | перед включением режима поддержки? | "
           "перенести на | склад | начать режим | по | ки | space")
    state = next(t["state"] for t in d["text_states"] if re.search(t["re"], txt, re.I))
    assert state == "support_confirm"
    assert d["states"]["support_confirm"]["steps"][0]["click"] == [1421, 835]
