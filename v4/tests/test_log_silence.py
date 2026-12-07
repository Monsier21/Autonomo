import os
import time

from core.log import Log


def test_silence_watch_reports_where_run_is_stuck(tmp_path):
    lg = Log(str(tmp_path))
    lg.run_id = "r1"
    lg.SILENCE_STEPS, lg.SILENCE_POLL = (1,), 0.2
    lg("начало шага")
    time.sleep(1.8)                                     # «зависли» без единой строки в журнале
    txt = open(os.path.join(str(tmp_path), "agent_log.txt"), encoding="utf-8").read()
    assert "тишина" in txt and "идёт «паузы»" in txt


def test_silence_watch_quiet_when_no_run(tmp_path):
    lg = Log(str(tmp_path))
    lg.SILENCE_STEPS, lg.SILENCE_POLL = (1,), 0.2
    lg("простой")
    time.sleep(1.5)
    assert "тишина" not in open(os.path.join(str(tmp_path), "agent_log.txt"), encoding="utf-8").read()


def test_stop_pressed_but_run_silent_restarts_once(tmp_path):
    lg = Log(str(tmp_path))
    lg.run_id = "r1"
    lg.SILENCE_STEPS, lg.SILENCE_POLL, lg.STOP_GRACE = (100,), 0.2, 1
    calls = []
    lg.hang_cb = lambda gap: calls.append(gap)
    lg("приложение: «Стоп»")
    lg.stop_flag.set()
    time.sleep(2.0)
    assert len(calls) == 1                              # один раз на прогон


def test_stop_not_escalated_when_no_run(tmp_path):
    lg = Log(str(tmp_path))
    lg.SILENCE_STEPS, lg.SILENCE_POLL, lg.STOP_GRACE = (100,), 0.2, 1
    calls = []
    lg.hang_cb = lambda gap: calls.append(gap)
    lg("простой")
    lg.stop_flag.set()
    time.sleep(1.6)
    assert calls == []
