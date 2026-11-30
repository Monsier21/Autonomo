"""Навыки Сборщика по записям показом: настоящий код против кадров записи. Сломалось - видно до живого прогона."""
import glob
import os

import pytest

from core.rehearsal import rehearse

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from core.collector import SKILLS  # noqa: E402

# все записи навыков (<игра>_<навык>_<время>), у которых навык уже собран (не «нужна запись»)
READY = {(s["game"], s["id"]) for s in SKILLS if s["status"] != "record" and s.get("rehearse", True)}
READY |= {(g, "offline") for g in ("rf", "vampir", "l2m")}       # уход в офлайн-кач (не из сбора)
RECS = [d for d in sorted(glob.glob(os.path.join(BASE, "training", "recordings", "*_*_*")))
        if os.path.exists(os.path.join(d, "steps.json"))
        and tuple(os.path.basename(d).split("_")[:2]) in READY]


# Известные расхождения с записями (разобраны 30.11, см. LESSONS.md): это НЕ поломки навыков - живые прогоны проходят.
# Причина одна из двух: (старт) запись начата внутри раздела/с открытым меню, а навык начинает с чистого мира -
# первые нажатия «лишние»; (хвост) последний шаг записи - закрытие окна своим способом, навык закрывает иначе.
# xfail не строгий: когда запись пересняли или навык совпал - тест пройдёт и покажет XPASS (убрать из списка).
from core.rehearsal import KNOWN_DIVERGENT as KNOWN  # noqa: E402


@pytest.mark.parametrize("rec", RECS, ids=[os.path.basename(d) for d in RECS])
def test_skill_follows_recording(rec, request):
    why = KNOWN.get(os.path.basename(rec))
    if why:
        request.node.add_marker(pytest.mark.xfail(reason=why, strict=False))
    rep, w = rehearse(rec, BASE)
    assert w.cur >= len(w.steps), "\n".join(rep)               # все ваши шаги повторены, итоговый экран
    assert not w.extra, "\n".join(rep)                          # и ничего лишнего


def test_film_writes_frames_and_marks(tmp_path):
    import numpy as np
    from core import vision
    from core.film import Film

    class Ctx:
        def grab(self):
            return vision.Screen(np.full((100, 200, 3), 50, np.int16), 0, 0)
    log = type("L", (), {"logdir": str(tmp_path), "__call__": lambda s, *a, **k: None})()
    f = Film(Ctx(), log, str(tmp_path), lambda: (0, 0, 200, 100), "test", every=0.05).start()
    f.mark(100, 50, "кнопка")
    import time
    time.sleep(0.3)
    d = f.stop()
    import json
    idx = json.load(open(os.path.join(d, "index.json"), encoding="utf-8"))
    assert idx["frames"] and idx["marks"][0]["fx"] == 0.5 and os.path.exists(os.path.join(d, "0001.jpg"))
