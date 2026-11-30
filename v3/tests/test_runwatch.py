import json

from core import runwatch


def test_record_roundtrip_and_old_format(tmp_path):
    p = tmp_path / "run_history.json"
    # старый формат: список записей, записанный прежним кодом
    p.write_text(json.dumps([{"kind": "a", "secs": 10, "accounts": 1, "ts": "x"}], ensure_ascii=False, indent=1))
    notes = runwatch.record(str(p), {"secs": 10, "accounts": 1}, "a")
    assert notes == []
    d = json.loads(p.read_text(encoding="utf-8"))
    assert len(d) == 2 and d[-1]["kind"] == "a"
    assert [x.name for x in tmp_path.iterdir()] == ["run_history.json"]


def test_broken_file_gives_empty_history(tmp_path):
    p = tmp_path / "h.json"
    p.write_text("{oops")
    assert runwatch.load(str(p)) == []
    runwatch.record(str(p), {"secs": 1, "accounts": 1}, "a")
    assert len(json.loads(p.read_text())) == 1


def test_keep_limit(tmp_path):
    p = tmp_path / "h.json"
    for _ in range(runwatch.KEEP + 5):
        runwatch.record(str(p), {"secs": 1, "accounts": 1}, "a")
    assert len(json.loads(p.read_text())) == runwatch.KEEP
