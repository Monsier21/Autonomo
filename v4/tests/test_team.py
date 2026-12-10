"""Сторож ПК и Секретарь: тревоги без спама, дайджест, сохранение состояния."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.team import PcGuard, Secretary, digest_lines, health_line  # noqa: E402


def snap(**kw):
    s = {"gpu": {"pstate": "P8", "power": 15.0, "temp": 40.0, "util": 0.0, "vram_used": 1000.0, "vram_total": 12288.0},
         "cpu": 3.0, "ram": 50, "disk_free_gb": 120.0, "reboot_pending": False, "game_windows": 6}
    s.update(kw)
    return s


def test_guard_needs_repeats_and_ignores_busy_gpu():
    g = PcGuard()
    p0 = {"pstate": "P0", "power": 36.0, "temp": 45.0, "util": 1.0, "vram_used": 1000.0, "vram_total": 12288.0}
    # игры открыты - P0 это нормально
    for _ in range(5):
        assert not [k for k, *_ in g.issues(snap(gpu=p0, game_windows=6)) if k == "gpu_stuck"]
    # игры закрыты: тревога только с 3-го снимка подряд
    keys = [[k for k, *_ in g.issues(snap(gpu=p0, game_windows=0))] for _ in range(3)]
    assert "gpu_stuck" not in keys[0] and "gpu_stuck" not in keys[1] and "gpu_stuck" in keys[2]


def test_guard_disk_and_reboot():
    g = PcGuard()
    ks = {k: u for k, u, _ in g.issues(snap(disk_free_gb=5.0, reboot_pending=True))}
    assert ks["disk"] is True and ks["reboot"] is False


def test_secretary_no_spam_and_queue(tmp_path):
    sent = []
    s = Secretary(str(tmp_path), lambda t, p=None: sent.append(t))
    assert s.say("disk", "мало места", True) and not s.say("disk", "мало места", True)
    assert len(sent) == 1
    s.say("reboot", "перезагрузка", False)
    assert len(sent) == 1 and s.st["queue"] == ["перезагрузка"]
    # состояние переживает перезапуск агента
    s2 = Secretary(str(tmp_path), lambda t, p=None: sent.append(t))
    assert not s2.say("disk", "мало места", True)
    s2.resolved("disk", "Системный диск: снова в норме")
    assert sent[-1].startswith("✅")
    s2.send_digest(["☀️ Сводка"])
    assert "Заметки:" in sent[-1] and "перезагрузка" in sent[-1] and s2.st["queue"] == []
    assert not s2.digest_due("00:00")


def test_digest_text():
    d = {"games": [{"game": "RF online", "gross": 1381, "net": 1242.9, "delta": 38}],
         "runs": {"total": 9, "failed": ["03:10 проверка: Vampir"]}}
    txt = "\n".join(digest_lines(d, (6, 6, 0), snap()))
    assert "RF online   🟢⬆️ +38" in txt and "1381 → чистыми 1242,9" in txt
    assert "Прогонов за сутки: 9, сбоев 1" in txt and "Окна: 6 из 6" in txt
    assert "видеокарта P8" in health_line(snap())
