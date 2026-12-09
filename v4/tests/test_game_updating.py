"""09.12 утро: день патчей. Purple показывал таймер вместо «Играть», RF - «патч другого приложения», Vampir - «загрузка
дополнительных ресурсов». Агент принимал это за сбои и повторял (L2M 3 x 8 мин, RF 2 провала, Vampir 2 x 5 мин), а разведчик
писал «техработ нет», потому что ИИ не запускался (мало видеопамяти). Теперь такая игра откладывается, после - проверка."""
import os
import re
import time
import types

import pytest

from core import cycle as CY
from core.engine import ClientRun, GameDef
from core.errors import GameUpdating
from core.scout import Scout
from autonomo.platform import vision
from plugins.launchers.purple.launcher import PurpleMixin

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, m, *a, **k):
        self.lines.append(str(m))

    def shot(self, *a, **k):
        return "x.png"

    def sleep(self, s):
        pass

    def cleanup(self):
        pass


@pytest.mark.parametrize("game,text", [
    ("vampir", "vampir | невозможно запустить зо время установки патча. | ок"),   # окно Windows без «Загрузить»
    ("rf", "вы сможете запустить игру после завершения загрузки патча другого приложения. повторите попытку чуть позже"),
])
def test_patch_screens_from_09_12_postpone_the_game(game, text):
    gd = GameDef(os.path.join(BASE, "plugins", game, "game.yaml"))
    t = vision.norm_text(text)
    st = next(s for rx, s in gd.text_states if rx.search(t))
    steps = gd.states[st]["steps"]
    assert any("postpone" in s for s in steps) and not any("fail" in s for s in steps)

    r = ClientRun.__new__(ClientRun)
    r.g, r.c, r.log = gd, 1, Log()
    r.scr = lambda: None
    r.once, r.counters, r.timers, r.flags, r.marks = set(), {}, {}, set(), {}
    r.click = lambda x, y: None
    with pytest.raises(GameUpdating) as e:
        for s in steps:
            r.do_step(s, st, None)
    assert e.value.minutes == 30 and "патч" in e.value.why


def test_purple_timer_instead_of_play():
    assert PurpleMixin.countdown_min("03:15:05") == 196          # кадр 09.12 07:04: сервер откроется через 3 ч 15 мин
    assert PurpleMixin.countdown_min("0 3:15:05") == 196
    assert PurpleMixin.countdown_min("lineage2m") is None and PurpleMixin.countdown_min("12:30") is None


def _runner(tmp_path, game_full):
    r = CY.Runner.__new__(CY.Runner)
    r.base = str(tmp_path)
    r.log = Log()
    r.games = {"rf": types.SimpleNamespace(title="RF Online")}
    r.games_sequence = lambda: ["rf"]
    r.slots = lambda g: [1, 2]
    r.watch = lambda g: []
    r.maintenance = lambda g: None
    r.plugin = lambda g: types.SimpleNamespace(cycle_limit_min=0, short="RF")
    r.cfg = types.SimpleNamespace(get=lambda *a, **k: "0")
    r.game_full = game_full
    r.watch_pass = lambda g: (_ for _ in ()).throw(AssertionError("после откладывания окна не трогаем"))
    r.offline_lines = lambda: []
    r.close_launchers = lambda: None
    r.notes = []
    r.ctx = types.SimpleNamespace(notify=lambda text, shot: r.notes.append(text))
    r.postponed = []
    r.on_postpone = lambda g, m, why: r.postponed.append((g, m, why))
    return r


def test_full_cycle_postpones_instead_of_failing(tmp_path):
    def game_full(g):
        raise GameUpdating(30, "лаунчер ставит патч")
    r = _runner(tmp_path, game_full)
    ready, total, text = r.full_cycle(only="rf")
    assert r.postponed == [("rf", 30, "лаунчер ставит патч")]
    assert (ready, total) == (0, 2)
    assert "лаунчер ставит патч" in text and "отложено" in text


def test_scout_postpone_window_skips_game_then_check(tmp_path):
    sc = Scout(str(tmp_path), None, None, Log(), lambda *a: None)
    sc.postpone("l2m", 196, "сервер закрыт")
    sc.postpone("l2m", 30, "сервер закрыт")                       # повтор - одно окно на игру, не копятся
    ws = [w for w in sc.st["windows"] if w["game"] == "l2m"]
    assert len(ws) == 1 and sc.active("l2m") and not sc.active("rf")
    assert 29 * 60 < ws[0]["end"] - time.time() <= 30 * 60


def test_scout_without_ai_does_not_say_no_maintenance(tmp_path):
    said, log = [], Log()
    sc = Scout(str(tmp_path), None, None, log, said.append)
    sc.agent = types.SimpleNamespace(decide=lambda *a, **k: None)   # ИИ не спросили: мало видеопамяти
    sc.latest = lambda g, n=8: [(f"{g}/1", "Технические работы 09.12", 0, "http://x", lambda: "текст")]
    sc.run_once()
    assert not any("техработ нет" in l for l in log.lines), log.lines
    assert any("НЕ проверено" in l for l in log.lines), log.lines
    n = len(said)
    assert n >= 1 and all("похоже на техработы" in s for s in said)
    sc.run_once()
    assert len(said) == n                                          # одно объявление владельцу - один раз


def test_launch_closed_postpones_instead_of_error(tmp_path):
    """Дозапуск закрытого аккаунта по команде во время патча: откладывание, а не «запуск не удался»."""
    r = _runner(tmp_path, None)
    r.raw_clients = r.clients = lambda g: []
    r.launch_game = lambda *a, **k: (_ for _ in ()).throw(GameUpdating(30, "лаунчер ставит патч"))
    assert r.launch_closed("rf", {"Brinisbar": 1}, "тест") == ["Brinisbar"]
    assert r.postponed == [("rf", 30, "лаунчер ставит патч")]


# ---------- 09.12: патч ставится в ПЕРВОМ окне, второе - после (кадры steps_20261209_070341 0218, 0248) ----------
RF_UPDATE = ("обновление патча | требуется обновление. рекомендуется загрузка через wi-fi. количество файлов: 77 (всего: 79,22мв) "
             "| отмена | начать загрузку | проверка игровых данных.")
V_UPDATE = ("vm,pr | требуется загтвка дополнительных ресурсов. | невозможно запустить зо время установки патча. | размер загр "
            "| 126.5мв | загрузить")


@pytest.mark.parametrize("game,text,state", [
    ("rf", RF_UPDATE, "rf_update"),
    ("vampir", V_UPDATE, "v_update"),                              # «Загрузить» раньше, чем «во время установки патча»
    ("vampir", "vampir | невозможно запустить игру во время установки патча. | ок", "v_patch"),
])
def test_update_dialog_presses_download(game, text, state):
    gd = GameDef(os.path.join(BASE, "plugins", game, "game.yaml"))
    t = vision.norm_text(text)
    assert next(s for rx, s in gd.text_states if rx.search(t)) == state
    pg = gd.d["patch_gate"]
    assert re.search(pg["ask"], t, re.I) or state == "v_patch"


def _gate(game, texts, ready_after):
    """Launchers с подставным окном: texts - OCR окна по очереди, ready_after - с какого кадра виден экран входа."""
    from core.launchers import Launchers
    L = Launchers.__new__(Launchers)
    gd = GameDef(os.path.join(BASE, "plugins", game, "game.yaml"))
    gd.normalize = lambda *a, **k: False
    gd.frame = lambda win, h, calib=(0, 0): (None, lambda x, y: (x, y))
    n = {"i": 0}
    gd.detect = lambda scr, win, h, names=None, **k: (("rf_tap" if game == "rf" else "login_touch"), (0, 0)) \
        if n["i"] >= ready_after else (None, None)
    L.games = {game: gd}
    L.log = type("Lg", (), {"__call__": lambda s, *a, **k: s.__dict__.setdefault("lines", []).append(str(a[0])),
                            "sleep": lambda s, t: None, "check_stop": lambda s: None})()
    L.clicks = []
    L.win = types.SimpleNamespace(exists=lambda h: True, activate=lambda h: None)
    L.inp = types.SimpleNamespace(click=lambda x, y, **k: L.clicks.append((x, y)))
    L.grab = lambda: None

    def text(scr, h):
        t = texts[min(n["i"], len(texts) - 1)]
        n["i"] += 1
        return vision.norm_text(t)
    L._win_text = text
    return L


def test_first_window_takes_patch_then_ready():
    L = _gate("rf", [RF_UPDATE, RF_UPDATE, "загрузка 45%", "загрузка 90%", "", "", ""], ready_after=4)
    clock = [1000.0]
    real = time.time
    time.time = lambda: clock.__setitem__(0, clock[0] + 3) or clock[0]
    try:
        assert L.patch_gate("rf", 7, "brinisbar") == "ok"
    finally:
        time.time = real
    assert L.clicks == [(1443, 939)]                                 # «Начать загрузку», один раз, не «отмена»
    assert any("первое окно просит патч" in l for l in L.log.lines)


def test_first_window_conflict_returns_patch():
    L = _gate("rf", ["вы сможете запустить игру после завершения загрузки патча другого приложения"], ready_after=99)
    assert L.patch_gate("rf", 7, "brinisbar") == "patch" and L.clicks == []


def test_purple_update_words_from_l2m_config():
    from plugins.launchers.purple.launcher import PurpleMixin
    m = PurpleMixin.__new__(PurpleMixin)
    m.games = {"l2m": GameDef(os.path.join(BASE, "plugins", "l2m", "game.yaml"))}
    btn, prog = m.pu_update_rx()
    assert btn.search("обновить") and btn.search("update") and not btn.search("играть")
    assert prog.search("обновление 45%") and prog.search("updating") and not prog.search("обновить")


def test_no_patch_asked_never_waits_long():
    """Слово «загрузка» на экране без окна патча: через 3 мин идём дальше как раньше, не 25 мин и не откладывание."""
    L = _gate("rf", ["загрузка ресурсов"], ready_after=10**6)
    clock = [1000.0]
    real = time.time
    time.time = lambda: clock.__setitem__(0, clock[0] + 3) or clock[0]
    try:
        assert L.patch_gate("rf", 7, "brinisbar", t_launch=1000.0) == ""
    finally:
        time.time = real
    assert L.clicks == [] and clock[0] < 1000 + 200


def test_title_stays_during_download_no_second_press():
    """Заголовок «Обновление патча» висит и во время загрузки с процентами - второго нажатия нет, не «кнопка не срабатывает»."""
    L = _gate("rf", [RF_UPDATE] + [RF_UPDATE + " | 37%"] * 40 + [""] * 5, ready_after=41)
    clock = [1000.0]
    real = time.time
    time.time = lambda: clock.__setitem__(0, clock[0] + 3) or clock[0]
    try:
        assert L.patch_gate("rf", 7, "brinisbar") == "ok"
    finally:
        time.time = real
    assert L.clicks == [(1443, 939)]
