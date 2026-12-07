import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import restart as R  # noqa: E402


def run(monkeypatch, tmp_path, results, good=True):
    calls = {"start": 0, "tg": []}
    monkeypatch.setattr(R, "D", str(tmp_path))
    monkeypatch.setattr(R, "BASE", str(tmp_path / "base"))
    os.makedirs(tmp_path / "base", exist_ok=True)
    if good:
        os.makedirs(tmp_path / "agent_good" / "core")
        (tmp_path / "agent_good" / "core" / "x.py").write_text("good")
    monkeypatch.setattr(R, "alive", lambda pid: False)
    monkeypatch.setattr(R.time, "sleep", lambda s: None)

    def start(exe):
        calls["start"] += 1
        return types.SimpleNamespace(kill=lambda: None), results[calls["start"] - 1]
    monkeypatch.setattr(R, "start", start)
    monkeypatch.setattr(R, "telegram", lambda t: calls["tg"].append(t))
    monkeypatch.setattr(R.sys, "argv", ["restart.py", "1", "pythonw.exe"])
    R.main()
    return calls


def test_new_ok(monkeypatch, tmp_path):
    c = run(monkeypatch, tmp_path, [True])
    assert c["start"] == 1 and not c["tg"]


def test_rollback_ok(monkeypatch, tmp_path):
    c = run(monkeypatch, tmp_path, [False, True])
    assert c["start"] == 2 and not c["tg"]
    assert (tmp_path / "base" / "core" / "x.py").read_text() == "good"


def test_retry_after_5min_then_telegram(monkeypatch, tmp_path):
    c = run(monkeypatch, tmp_path, [False, False, False])
    assert c["start"] == 3 and "не запускается" in c["tg"][0]


def test_retry_after_5min_succeeds(monkeypatch, tmp_path):
    c = run(monkeypatch, tmp_path, [False, False, True])
    assert c["start"] == 3 and "повторной попытки" in c["tg"][0]
