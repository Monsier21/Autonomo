"""09.12: окно RF, запущенное вручную, не попадает в карту запуска - агент считал его закрытым."""
import types

from core.cycle import Runner


def _r(tmp_path, text, pids):
    r = Runner.__new__(Runner)
    r.map_file = str(tmp_path / "clients_map.ini")
    (tmp_path / "clients_map.ini").write_text(text, encoding="utf-8")
    r.games = {"rf": types.SimpleNamespace(exe="ProjectRF-Win64-Shipping.exe")}
    r.win = types.SimpleNamespace(pid=lambda h: pids.get(h))
    r.log = lambda *a, **k: None
    return r


MAP = "[projectrf-win64-shipping.exe]\nbrinisbar=199434,12212\nhanniba=789388,3580\n"


def test_only_free_window_belongs_to_only_orphan_account(tmp_path):
    r = _r(tmp_path, MAP, {789388: 3580, 527142: 22228})
    ws = [789388, 527142]
    assert r.map_window("rf", "Hanniba", ws) == 789388
    assert r.map_window("rf", "Brinisbar", ws) == 527142
    assert "brinisbar=527142,22228" in (tmp_path / "clients_map.ini").read_text(encoding="utf-8")


def test_no_guess_when_two_accounts_lost_windows(tmp_path):
    r = _r(tmp_path, MAP, {111: 1, 222: 2})
    assert r.map_window("rf", "Brinisbar", [111, 222]) == 0


def test_no_guess_when_the_other_window_is_missing(tmp_path):
    """Окно Hanniba закрыто, одно чужое окно - чьё оно, неизвестно (сирот двое)."""
    r = _r(tmp_path, MAP, {527142: 22228})
    assert r.map_window("rf", "Brinisbar", [527142]) == 0
