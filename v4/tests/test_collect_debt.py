"""Умная очередь сбора: долг окна на игровые сутки, повторы и уведомление после 3 неудач."""
import os
import sys
import time
import types
from collections import deque
from autonomo.i18n import T

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_tick():
    """agent.py тянет модули Windows - на тесте берём только функцию collect_tick из исходника."""
    import ast
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent.py")
    src = open(path, encoding="utf-8").read()
    fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "collect_tick")
    ns = {"T": T, "time": time, "win": types.SimpleNamespace(uptime_seconds=lambda: 99999)}
    exec(compile(ast.Module([fn], []), path, "exec"), ns)
    return types.SimpleNamespace(Agent=types.SimpleNamespace(collect_tick=ns["collect_tick"]))


def _agent(done=(), open_=None, auto=("l2m",)):
    A = _load_tick()
    t = types.SimpleNamespace()
    t.cfg = types.SimpleNamespace(get=lambda *a, **k: "08:05")
    t.busy, t.q = "", types.SimpleNamespace(empty=lambda: True)
    t.paused = lambda: False
    t.quiet_now = lambda: False
    t.pick_jobs, t.submitted, t.notes, t.logs = deque(), [], [], []
    t.submit = lambda kind, src, cid=None: t.submitted.append(kind)
    t.notify = lambda m: t.notes.append(m)
    t.log = lambda m, **k: t.logs.append(m)
    t._open_accounts = lambda: open_ if open_ is not None else {"l2m": [("Муха", 1), ("Отто", 2)], "rf": [("Brin", 3)]}
    t.collector = types.SimpleNamespace(
        auto_games=lambda: set(auto), day_start_ts=lambda: 1000.0,
        day_done=lambda g, n: "08:10" if (g, n) in done else None)
    return A, t


def test_debt_picks_open_windows_of_auto_games_only():
    A, t = _agent(done={("l2m", "Отто")})
    A.Agent.collect_tick(t)
    assert t.submitted == ["collect_pick"]
    job = t.pick_jobs[0]
    assert job["picks"] == [("l2m", "Муха")] and job["unattended"] is True       # rf не в «Сам», Отто уже собран


def test_debt_retry_pause_and_notify_after_three_fails():
    A, t = _agent()
    for attempt in range(1, 4):
        t._debt_at = 0
        A.Agent.collect_tick(t)
        assert len(t.submitted) == attempt
        t._debt_at = 0
        A.Agent.collect_tick(t)                       # пауза 2 мин: сразу же второй раз не берём
        assert len(t.submitted) == attempt
        for st in t.collect_debt.values():
            st["next"] = 0                            # «прошло 2 минуты»
    t._debt_at = 0
    A.Agent.collect_tick(t)
    assert len(t.submitted) == 3 and any("3 попыт" in m for m in t.notes)
    n = len(t.notes)
    t._debt_at = 0
    A.Agent.collect_tick(t)
    assert len(t.notes) == n                          # уведомление только один раз за сутки


def test_debt_waits_when_busy_or_off():
    A, t = _agent()
    t.busy = "full"
    A.Agent.collect_tick(t)
    assert not t.submitted
    A, t = _agent(auto=())
    A.Agent.collect_tick(t)
    assert not t.submitted


def test_day_done_matches_lookalike_nick(tmp_path):
    from core.cycle import nick_key
    assert nick_key("Мұха") == nick_key("Муха") and nick_key("Өтто") == nick_key("Отто")
