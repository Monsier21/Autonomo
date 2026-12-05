import time
from core.sampler import RunSampler


def _busy(sec):
    t = time.time()
    while time.time() - t < sec:
        sum(range(1000))


def test_sampler_reports_hot_function():
    s = RunSampler(interval=0.02)
    s.start()
    _busy(0.4)
    rep = s.stop()
    assert rep and "_busy" in rep[0] and "_busy" in rep[1]


def test_sampler_stop_without_start():
    assert RunSampler().stop() is None
