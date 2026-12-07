"""Симуляция умной очереди на РЕАЛЬНЫХ данных, а не на заглушках (30.11: оценка обновления магазина убегала вслед за
«продано» от самих прогонов, отметки «сутки пройдены» обесценивались, очередь запускала прогон за прогоном).
Настоящий Collector (day_done/day_mark/день), настоящий Сверщик времени со снимком вашего shop_times.json, настоящий
collect_tick. Часы виртуальные: сутки пролетают за доли секунды."""
import ast
import os
import shutil
import sys
import time
import types
from collections import deque

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import crew as CR
from core.collector import Collector

HERE = os.path.dirname(os.path.abspath(__file__))
ACCS = {"l2m": [("Муха", 1), ("Отто", 2)], "rf": [("Brin", 3)]}


def _tick_fn(clock):
    path = os.path.join(os.path.dirname(HERE), "agent.py")
    fn = next(n for n in ast.walk(ast.parse(open(path, encoding="utf-8").read()))
              if isinstance(n, ast.FunctionDef) and n.name == "collect_tick")
    from autonomo.i18n import T
    ns = {"T": T, "time": clock, "win": types.SimpleNamespace(uptime_seconds=lambda: 99999)}
    exec(compile(ast.Module([fn], []), path, "exec"), ns)
    return ns["collect_tick"]


class Clock:
    def __init__(self, t):
        self.t = t

    def time(self):
        return self.t

    def __getattr__(self, n):
        return getattr(time, n)


def _world(tmp_path, monkeypatch, start, obs_file=None):
    clock = Clock(start)
    monkeypatch.setattr(time, "time", clock.time)
    if obs_file:
        shutil.copy(os.path.join(HERE, "data", obs_file), tmp_path / "shop_times.json")
    c = Collector.__new__(Collector)
    c.mem_path = str(tmp_path / "collector_memory.json")
    c.cfg = types.SimpleNamespace(get=lambda *a, **k: "")
    c.crew = CR.Crew(str(tmp_path), lambda *a, **k: None, lambda *a, **k: None)
    c.auto_games = lambda: {"l2m", "rf"}
    a = types.SimpleNamespace(collector=c, busy="", paused=lambda: False, quiet_now=lambda: False,
                              q=types.SimpleNamespace(empty=lambda: True), pick_jobs=deque(), runs=[], notes=[])
    a.cfg = types.SimpleNamespace(get=lambda *x, **k: "08:05")
    a._open_accounts = lambda: ACCS
    a.log = lambda *x, **k: None
    a.notify = a.notes.append
    a.submit = lambda kind, src, cid=None: a.runs.append((clock.t, list(a.pick_jobs[-1]["picks"])))
    return clock, a, c


def _run_day(clock, a, c, hours, sold_each_run=True):
    """Каждый тик агента раз в 30 с; «прогон» занимает 4 минуты, отмечает окна и (как реальный) дописывает «продано»."""
    tick = _tick_fn(clock)
    end = clock.t + hours * 3600
    while clock.t < end:
        n = len(a.runs)
        tick(a)
        if len(a.runs) > n:
            for g, nick in a.runs[-1][1]:
                c.day_mark(g, nick)
                if sold_each_run:
                    c.crew.time.add(nick, "sold", clock.t)
            clock.t += 240
        clock.t += 30
        a._debt_at = 0 if False else getattr(a, "_debt_at", 0)


@pytest.mark.parametrize("start_utc_hour", [8, 14, 21])
def test_queue_does_not_loop_on_real_observations(tmp_path, monkeypatch, start_utc_hour):
    base = (int(time.time()) // 86400) * 86400 + 86400 * 3                       # любой ровный день
    clock, a, c = _world(tmp_path, monkeypatch, base + start_utc_hour * 3600, "shop_times_real_20261130.json")
    _run_day(clock, a, c, hours=10)
    per = {}
    for _t, picks in a.runs:
        for p in picks:
            per[p] = per.get(p, 0) + 1
    assert per and max(per.values()) <= 2, f"очередь крутится: {per}"          # первый сбор + один после смены суток


def test_new_game_day_reopens_debt_exactly_once(tmp_path, monkeypatch):
    base = (int(time.time()) // 86400) * 86400 + 86400 * 3
    clock, a, c = _world(tmp_path, monkeypatch, base + 4 * 3600, "shop_times_real_20261130.json")
    _run_day(clock, a, c, hours=26, sold_each_run=False)                        # через 06:00 UTC начинаются новые сутки
    per = {}
    for _t, picks in a.runs:
        for p in picks:
            per[p] = per.get(p, 0) + 1
    assert set(per.values()) == {2}, per                                       # по разу за каждые из двух суток
