import os
import time

from core.log import Log


def test_silence_watch_reports_where_run_is_stuck(tmp_path):
    lg = Log(str(tmp_path))
    lg.run_id = "r1"
    lg.SILENCE_STEPS, lg.SILENCE_POLL = (1,), 0.2
    lg("начало шага")
    time.sleep(1.8)                                     # «зависли» без единой строки в журнале
    txt = open(os.path.join(str(tmp_path), "v3_log.txt"), encoding="utf-8").read()
    assert "тишина" in txt and "идёт «паузы»" in txt


def test_silence_watch_quiet_when_no_run(tmp_path):
    lg = Log(str(tmp_path))
    lg.SILENCE_STEPS, lg.SILENCE_POLL = (1,), 0.2
    lg("простой")
    time.sleep(1.5)
    assert "тишина" not in open(os.path.join(str(tmp_path), "v3_log.txt"), encoding="utf-8").read()
