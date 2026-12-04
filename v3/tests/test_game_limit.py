"""Лимит времени на игру в полном цикле: просрочка даёт GameTimeout (не Stopped), без лимита - ничего не меняется."""
import time

import pytest

from core.errors import GameTimeout, Stopped
from core.log import Log


def mk():
    lg = Log.__new__(Log)
    import threading
    lg.stop_flag = threading.Event()
    lg.tm, lg.cat = {}, "x"
    return lg


def test_no_deadline_no_error():
    lg = mk()
    lg.deadline = None
    lg.check_stop()


def test_deadline_passed_raises_game_timeout_not_stopped():
    lg = mk()
    lg.deadline = time.time() - 1
    with pytest.raises(GameTimeout):
        lg.check_stop()
    assert not issubclass(GameTimeout, Stopped)


def test_sleep_interrupted_by_deadline():
    lg = mk()
    lg.deadline = time.time() + 0.2
    t = time.time()
    with pytest.raises(GameTimeout):
        lg.sleep(5)
    assert time.time() - t < 2


def test_stop_flag_still_wins():
    lg = mk()
    lg.deadline = time.time() - 1
    lg.stop_flag.set()
    with pytest.raises(Stopped):
        lg.check_stop()


def test_cycle_games_sequence_follows_scenario():
    from core import cycle as CY
    r = CY.Runner.__new__(CY.Runner)
    assert r.games_sequence() == ["rf", "vampir", "l2m"]
    r.order_games = ["l2m", "bad"]
    assert r.games_sequence() == ["l2m", "rf", "vampir"]
