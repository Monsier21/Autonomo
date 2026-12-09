"""Тестировщик, Ремонтник якорей, Разбор сбоев, Предсказатель."""
import datetime as dt
import json
import os
import shutil
import sys

import numpy as np
from PIL import Image

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from core.engine import GameDef        # noqa: E402
from core.vision import Screen          # noqa: E402
from core import tester as T, anchor_fixer as AF, analyst as AN   # noqa: E402

RECT = (320, 180, 1920, 1080)


class W:
    @staticmethod
    def rect(h):
        return RECT


def _screen_with(g, name, shift=0, add=0):
    a = g.anchors[name]
    scr = np.full((1440, 2560, 3), 30, dtype=np.int16)
    img = np.array(Image.open(os.path.join(BASE, "plugins", g.id, "anchors", name + ".png")).convert("RGB")).astype(np.int16)
    apos, _ = g.frame(W, 0)
    ex, ey = apos(a)
    x, y = int(ex) + shift, int(ey) + shift
    patch = np.clip(img + add, 0, 255)
    if a.tb:
        m = img.sum(axis=2) > 0
        scr[y:y + a.h, x:x + a.w][m] = patch[m]
    else:
        scr[y:y + a.h, x:x + a.w] = patch
    return Screen(scr)


def test_replay_roundtrip(tmp_path):
    g = GameDef(os.path.join(BASE, "plugins", "l2m", "game.yaml"))
    scr = _screen_with(g, "l2m_done")
    st = T.ReplayStore(str(tmp_path), lambda *a, **k: None)
    st._save("l2m", "l2m_done", scr, RECT)
    res = T.check_samples({"l2m": g}, os.path.join(str(tmp_path), "replay"))
    assert len(res) == 1 and res[0][1] == res[0][2] == "l2m_done"


def test_fixer_proposes_and_applies(tmp_path):
    shutil.copytree(os.path.join(BASE, "plugins", "l2m", "anchors"), tmp_path / "anchors" / "l2m")
    g = GameDef(os.path.join(BASE, "plugins", "l2m", "game.yaml"), str(tmp_path / "anchors"))
    scr = _screen_with(g, "l2m_done", shift=6, add=58)             # игра обновилась: чуть ярче и сдвинулось
    apos, _ = g.frame(W, 0)
    a = g.anchors["l2m_done"]
    assert a.find(scr, *apos(a), 40) is None
    posts, said = [], []

    class Api:
        def _req(self, m, p, body=None, timeout=10):
            if m == "POST":
                posts.append(body)
                return {"id": 7}
            return {"status": "right"}
    fx = AF.AnchorFixer(str(tmp_path), {"l2m": g}, Api(), lambda *a, **k: said.append(a[0]), lambda *a: None, W)
    assert fx.on_unknown(g, 1, 0, scr) == 7
    assert posts[0]["agent"] == "fixer" and posts[0]["answer"]["options"][0]["id"] == "accept"
    fx.poll()
    g2 = GameDef(os.path.join(BASE, "plugins", "l2m", "game.yaml"), str(tmp_path / "anchors"))
    a2 = g2.anchors["l2m_done"]
    assert a2.find(scr, *g2.frame(W, 0)[0](a2), 40)                # новая картинка узнаётся
    assert os.listdir(tmp_path / "anchors" / "_backup" / "l2m")


def test_analyst_groups_and_explains(tmp_path):
    (tmp_path / "logs").mkdir()
    now = dt.datetime.now().replace(microsecond=0)
    lines = [{"ts": now.isoformat(), "level": "warn", "msg": f"проверка: Lineage2M окно {h} - окно экономии не открылось (попытка 1), повторю"}
             for h in (11, 22, 33)]
    lines += [{"ts": now.isoformat(), "level": "error", "msg": "Lineage2M клиент 3: ПРОВАЛ на 'x' - y"}]
    with open(tmp_path / "logs" / (now.strftime("%Y-%m-%d") + ".jsonl"), "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n")
    said = []
    an = AN.Analyst(str(tmp_path), None, lambda *a, **k: None, lambda k, t, u: said.append(t))
    an.after_run("Lineage2M", now - dt.timedelta(seconds=5), False)
    assert said and "ПРОВАЛ" in said[0].splitlines()[2]            # ошибка - первой
    assert "×3" in said[0] and "персонаж ещё бежал" in said[0]


def test_predictor_hot_hours(tmp_path):
    (tmp_path / "logs").mkdir()
    base = dt.datetime.now().replace(hour=7, minute=5, second=0, microsecond=0)
    for d in range(4):
        t = base - dt.timedelta(days=d)
        with open(tmp_path / "logs" / (t.strftime("%Y-%m-%d") + ".jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": t.isoformat(), "level": "error", "msg": "RF Online клиент 1: ПРОВАЛ на 'a' - b"},
                               ensure_ascii=False) + "\n")
    p = AN.Predictor(str(tmp_path), lambda *a, **k: None, lambda *a: None)
    r = p.study()
    assert r["hot_hours"] == [7] and p.extra_checks() == ["07:20"]


def test_fixer_rolls_back_when_tester_fails(tmp_path):
    shutil.copytree(os.path.join(BASE, "plugins", "l2m", "anchors"), tmp_path / "anchors" / "l2m")
    g = GameDef(os.path.join(BASE, "plugins", "l2m", "game.yaml"), str(tmp_path / "anchors"))
    scr = _screen_with(g, "l2m_done", shift=6, add=58)
    old = (tmp_path / "anchors" / "l2m" / "l2m_done.png").read_bytes()

    class Api:
        def _req(self, m, p, body=None, timeout=10):
            return {"id": 9} if m == "POST" else {"status": "right"}
    fx = AF.AnchorFixer(str(tmp_path), {"l2m": g}, Api(), lambda *a, **k: None, lambda *a: None, W,
                        verify=lambda *a: [("l2m/x.png", "l2m_menu", None)])          # Тестировщик нашёл поломку
    assert fx.on_unknown(g, 1, 0, scr) == 9
    fx.poll()
    assert (tmp_path / "anchors" / "l2m" / "l2m_done.png").read_bytes() == old     # картинка вернулась


def test_fixer_classify_and_advice():
    assert AF.classify(0.99, -83, -81) == "elsewhere"                  # 07:37 login_touch: та же картинка далеко
    assert AF.classify(0.92, -83, -83, [(-83, -81)]) == "elsewhere"    # 07:42 server_dialog: тот же сдвиг, что у другого якоря
    assert AF.classify(0.92, -83, -83) == "moved"
    assert AF.classify(0.90, 1, 0) == "place"
    assert AF.advice("moved", -83, -83, None)[0] == "reject"
    assert AF.advice("moved", 6, 6, None)[0] == "accept"
    assert AF.advice("moved", -83, -83, {"broken": [], "fixed": 2, "total": 5})[0] == "accept"


def _fixer_env(tmp_path, verify=None):
    shutil.copytree(os.path.join(BASE, "plugins", "l2m", "anchors"), tmp_path / "anchors" / "l2m")
    g = GameDef(os.path.join(BASE, "plugins", "l2m", "game.yaml"), str(tmp_path / "anchors"))
    posts = []

    class Api:
        status = "right"

        def _req(self, m, p, body=None, timeout=10):
            if m == "POST":
                posts.append(body)
                return {"id": 11}
            return {"status": Api.status}
    fx = AF.AnchorFixer(str(tmp_path), {"l2m": g}, Api(), lambda *a, **k: None, lambda *a: None, W, verify=verify)
    return g, fx, posts


def test_fixer_silent_when_same_picture_elsewhere(tmp_path):
    g, fx, posts = _fixer_env(tmp_path)
    scr = _screen_with(g, "l2m_done", shift=60)                         # та же картинка, но далеко от места
    assert fx.on_unknown(g, 1, 0, scr) is None and not posts


def test_fixer_precheck_blocks_breaking_picture(tmp_path):
    calls = []

    def verify(games=None):
        calls.append(1)
        return [] if len(calls) == 1 else [("l2m/x.png", "l2m_menu", None)]   # с новой картинкой экран сломался
    g, fx, posts = _fixer_env(tmp_path, verify)
    scr = _screen_with(g, "l2m_done", shift=6, add=58)
    assert fx.on_unknown(g, 1, 0, scr) is None and not posts and len(calls) == 2
    assert g.anchors["l2m_done"].path.endswith(os.path.join("l2m", "l2m_done.png"))   # якоря игры не тронуты


def test_fixer_advised_keep_is_not_applied(tmp_path):
    g, fx, posts = _fixer_env(tmp_path)
    old = (tmp_path / "anchors" / "l2m" / "l2m_done.png").read_bytes()
    os.makedirs(tmp_path / "anchors" / "_proposed" / "l2m")
    shutil.copy(tmp_path / "anchors" / "l2m" / "l2m_menu.png", tmp_path / "anchors" / "_proposed" / "l2m" / "l2m_done.png")
    fx._save({"pending": [{"game": "l2m", "name": "l2m_done", "id": 5, "dx": 0, "dy": 0, "suggested": "reject"}]})
    fx.poll()                                                           # вы нажали совет ИИ «Не менять»
    assert (tmp_path / "anchors" / "l2m" / "l2m_done.png").read_bytes() == old
    assert fx._st()["pending"] == []


def test_tester_alch_results_dump(tmp_path):
    import json, os
    from PIL import Image
    from core import tester as T
    os.makedirs(tmp_path / "shots")
    Image.new("RGB", (400, 300), (10, 10, 30)).save(tmp_path / "shots" / "20261207-083334_alch_result.jpg")
    class O:
        available = True
        def read(self, im):
            return [{"text": "Алхимический процесс успешно завершен, получен предмет", "x": 50, "y": 40, "w": 300, "h": 20},
                    {"text": "• Кольцо Гермункуса •", "x": 120, "y": 70, "w": 160, "h": 18}]
    t = T.Tester(str(tmp_path), {}, lambda *a, **k: None, lambda *a: None)
    t.ocr = O()
    t.check_alch_results("тест")
    d = json.load(open(tmp_path / "reports" / "alch_ocr_check.json", encoding="utf-8"))
    b = d["frames"][0]["below"][0]
    assert b["clean"] == "Кольцо Гермункуса" and b["accepted_now"] is False and d["frames"][0]["header"]


def test_tester_quiet_on_same_known_problems(tmp_path, monkeypatch):
    from core import tester as T
    logs, sent = [], []
    t = T.Tester(str(tmp_path), {}, lambda m, level="info", **k: logs.append((level, m)), lambda m: sent.append(m))
    monkeypatch.setattr(T, "check_samples", lambda g, r: [("rf/a.png", "rf_done", None), ("rf/b.png", "rf_world", "rf_world")])
    monkeypatch.setattr(T, "code_hash", lambda b: "h")
    t.check_text = lambda why: None
    t.check_rehearsals = lambda why: None
    t.run("агент обновлён")
    assert len(sent) == 1                          # впервые - сообщаем
    logs.clear()
    t.run("агент обновлён")
    assert len(sent) == 1 and all(l == "info" for l, _ in logs)     # то же самое - без Telegram и предупреждений
