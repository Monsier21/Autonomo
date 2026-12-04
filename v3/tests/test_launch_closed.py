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

    def launch_game(g, want=(1, 2), need=None):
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

