"""01.12: дозапуск закрытых RF/Vampir по команде: открытые окна не трогаем, нужен need > len(want)."""
from core import cycle as CY


class _G:
    title = "RF"


def mk(open_ws, names):
    r = CY.Runner.__new__(CY.Runner)
    r.games = {"rf": _G()}
    r._ws = list(open_ws)
    r.log = type("L", (), {"__call__": lambda s, *a, **k: None})()
    r.raw_clients = lambda g: list(r._ws)
    r.clients = lambda g: list(r._ws)
    r.acc_name = lambda g, h: names[h]
    r.calls = []

    def launch_game(g, want=(1, 2), need=None, names=None):
        r.calls.append((g, tuple(want), need))
        r._ws.append(77)                                    # лаунчер открыл новое окно
        return True
    r.launch_game = launch_game
    r.run_client = lambda g, h, c: (r.calls.append(("run", h, c)) or (True, None))
    return r


def test_launch_only_closed_account_with_other_open():
    r = mk([11], {11: "Hanniba", 77: "Brinisbar"})
    failed = r.launch_closed("rf", {"Brinisbar": 1}, "тест")
    assert failed == []
    assert r.calls[0] == ("rf", (1,), 2)                    # need = открыто 1 + запускаем 1: «уже открыты» не сработает
    assert ("run", 77, 1) in r.calls and not any(c[:2] == ("run", 11) for c in r.calls)


def test_reports_account_whose_window_did_not_appear():
    r = mk([11], {11: "Hanniba", 77: "Hanniba"})            # новое окно опознано как ДРУГОЙ аккаунт - не наше
    assert r.launch_closed("rf", {"Brinisbar": 1, "Vampirx": 2}, "тест") == ["Brinisbar", "Vampirx"]



def _launcher(seq, clients_after):
    """Launchers с подставным лаунчером: seq - что читается как текущий профиль по очереди кадров."""
    from core.launchers import Launchers
    L = Launchers.__new__(Launchers)
    L.events, L.reads, L.ws = [], list(seq), [11]
    L.log = type("Lg", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, t: None})()
    L.win = type("W", (), {"activate": lambda s, h: None})()
    L.dismiss_dialog = lambda *a, **k: None
    L.vram_ok = lambda *a: True
    L.cur_acc_vampir = lambda: (L.reads.pop(0) if len(L.reads) > 1 else L.reads[0])
    def lclick(lh, x, y):
        L.events.append((x, y))
        if (x, y) == (265, 891) and clients_after:
            L.ws.append(99)
    L.lclick = lclick
    return L


def test_vampir_launches_only_the_named_profile():
    """05.12: профиль выбираем по нику: '' -> brinisbar -> hanniba, «Запустить» один раз и только для Hanniba."""
    L = _launcher(["", "brinisbar", "brinisbar", "hanniba", "hanniba"], True)
    saved = []
    ok = L._launch_vampir_named(1, lambda: list(L.ws), lambda g, k, w: saved.append(k), [2], 2, {2: "Hanniba"})
    assert ok and L.events.count((265, 891)) == 1
    assert L.events.index((265, 891)) > L.events.index((383, 799))      # сначала переключение, потом запуск
    assert saved == ["hanniba"]


def test_vampir_does_not_launch_wrong_profile():
    L = _launcher(["brinisbar"], True)                                   # нужный профиль не выбирается
    L._launch_vampir_named(1, lambda: list(L.ws), lambda *a: None, [2], 1, {2: "Hanniba"})
    assert (265, 891) not in L.events                         # чужой аккаунт не запускаем


def test_vampir_profile1_click_is_on_left_icon():
    """Профиль 1 в лаунчере - значок слева; клик по (383,799) выбирал бы только профиль 2."""
    L = _launcher(["hanniba", "hanniba", "brinisbar", "brinisbar"], True)
    L._launch_vampir_named(1, lambda: list(L.ws), lambda *a: None, [1], 2, {1: "Brinisbar"})
    assert L.events[0] == (58, 799) and (383, 799) not in L.events
