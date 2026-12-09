"""Game windows: background ones give way, the front one and a loading one get everything (core/resources.Priorities)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.resources import FULL, LOW, NORMAL, Priorities, parse_cores   # noqa: E402


def make(procs, fg=0, now=10_000, lasso=False, refuse=()):
    logs, calls = [], []
    p = Priorities(["lineage2m.exe"], lambda m, **k: logs.append(m), cores=[2, 3], fresh_sec=300)
    p.procs = lambda: dict(procs)
    p.lasso_running = lambda: lasso
    p.fg_pid = lambda: fg
    p._is_game = lambda pid: pid in procs
    p.now = lambda: now

    def fake_set(pid, state):
        calls.append((pid, state))
        return pid not in refuse
    p._set = fake_set
    return p, calls, logs


def test_parse_cores():
    assert parse_cores("2-", 16) == list(range(2, 16))
    assert parse_cores("2-15", 16) == list(range(2, 16))
    assert parse_cores("2,3,8-9", 16) == [2, 3, 8, 9]
    for bad in ("", "all", "x-y", "0-15", "40-50", "3"):
        assert parse_cores(bad, 16) is None, bad


def test_background_low_front_full_young_full():
    p, calls, _ = make({1: 0, 2: 0, 3: 9_900}, fg=2)          # 3 was born 100 s ago - still loading
    p.tick()
    assert dict(calls) == {1: LOW, 2: FULL, 3: FULL}


def test_only_changes_are_applied():
    p, calls, _ = make({1: 0, 2: 0}, fg=1)
    p.tick()
    calls.clear()
    p.tick()
    assert calls == []
    p.fg_pid = lambda: 2                                      # the agent moved to window 2
    p.tick()
    assert dict(calls) == {1: LOW, 2: FULL}


def test_young_window_slows_down_after_fresh_sec():
    p, calls, _ = make({1: 9_900})
    p.tick()
    assert calls == [(1, FULL)]
    p.now = lambda: 10_300
    p.tick()
    assert calls[-1] == (1, LOW)


def test_lasso_hands_off_and_back():
    p, calls, logs = make({1: 0}, lasso=True)
    assert p.tick() == 0 and calls == []
    p.lasso_running = lambda: False
    p.now = lambda: 10_000 + p.LASSO_EVERY
    p.tick()
    assert calls == [(1, LOW)]
    assert len(logs) >= 2


def test_refused_window_is_said_and_not_retried_every_tick():
    p, calls, logs = make({1: 0, 2: 0}, refuse={1})
    p.tick()
    assert any("1" in m for m in logs)                        # the warning about refused windows
    n = len(calls)
    p.now = lambda: 10_002
    p.tick()
    assert len(calls) == n                                   # no retry for RETRY_FAILED
    p.now = lambda: 10_000 + p.RETRY_FAILED
    p.tick()
    assert calls[-1] == (1, LOW)


def test_closed_window_is_forgotten():
    procs = {1: 0, 2: 0}
    p, _, _ = make(procs)
    p.tick()
    p.procs = lambda: {2: 0}
    p.now = lambda: 10_000 + p.SCAN_EVERY
    p.tick()
    assert set(p.state) == {2}


def test_new_game_window_in_front_is_seen_at_once():
    p, calls, _ = make({1: 0})
    p.tick()
    p.procs = lambda: {1: 0, 5: 0}
    p._is_game = lambda pid: pid in (1, 5)
    p.fg_pid = lambda: 5
    p.now = lambda: 10_002                                     # before SCAN_EVERY
    p.tick()
    assert (5, FULL) in calls


def test_restore_sets_everything_normal():
    p, calls, _ = make({1: 0, 2: 0})
    p.tick()
    calls.clear()
    assert p.restore() == 2
    assert dict(calls) == {1: NORMAL, 2: NORMAL}


def test_after_restore_tick_does_nothing():
    p, calls, _ = make({1: 0})
    p.restore()
    calls.clear()
    assert p.tick() == 0 and calls == []


def test_window_count_changes_do_not_flood_the_log():
    p, _, logs = make({1: 0})
    p.tick()
    n = len(logs)
    for i in range(2, 14):                                   # the morning: 12 more windows, one by one
        p.procs = (lambda k: (lambda: {j: 0 for j in range(1, k + 1)}))(i)
        p.now = (lambda t: (lambda: t))(10_000 + i * p.SCAN_EVERY)
        p.tick()
    assert len(logs) == n
