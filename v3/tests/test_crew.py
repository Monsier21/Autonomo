"""Помощники команды: Сверщик времени, Кладовщик, Разборщик логов (core/crew.py)."""
import json
import os
import time

from core import crew as CR

H = 3600


def test_timekeeper_default_without_data(tmp_path):
    tk = CR.TimeKeeper(str(tmp_path))
    assert tk.reset_utc() == (6, 0) and "по умолчанию" in tk.describe()


def test_timekeeper_finds_reset_from_observations(tmp_path):
    """Настоящее обновление в 05:00 UTC: наблюдения «продано» до него и «куплено» после сужают окно."""
    tk = CR.TimeKeeper(str(tmp_path))
    d0 = 20000 * 86400
    for day, (t_sold, t_bought) in enumerate([(3, 5.5), (4, 5.2), (4.5, 5.1), (2, 5.9)]):
        tk.add("A", "sold", d0 + day * 86400 + t_sold * H)
        tk.add("A", "bought", d0 + day * 86400 + t_bought * H)
    h, m, how, width = tk.estimate()
    assert how == "по наблюдениям" and (h, m) >= (4, 30) and (h, m) <= (5, 0)
    assert width <= 90


def test_timekeeper_contradiction_falls_back(tmp_path):
    tk = CR.TimeKeeper(str(tmp_path), default=(6, 0))
    d0 = 20000 * 86400
    for i in range(6):                                        # «продано» и «куплено» в одних и тех же часах - противоречие
        tk.add("A", "sold", d0 + i * 7200)
        tk.add("A", "bought", d0 + i * 7200 + 600)
    assert tk.estimate()[2] == "по умолчанию"


def test_storekeeper_warns_once_when_low(tmp_path):
    msgs = []
    sk = CR.Storekeeper(str(tmp_path), lambda m, **k: msgs.append(m), lambda *a: msgs.append(a))
    sk.note("Thyone", 6, 9, 0, True)
    assert not msgs and sk.summary()[0].startswith("Thyone: циклов 3")
    sk.note("Thyone", 1, 3, 0, False)                         # бижутерии на 0 циклов - предупреждение
    assert len(msgs) == 2 and "бижутерии +1" in msgs[0]
    sk.note("Thyone", 1, 3, 0, False)                         # то же самое - не повторяем
    assert len(msgs) == 2


def _log(base, rows):
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    day = time.strftime("%Y-%m-%d")
    with open(os.path.join(base, "logs", day + ".jsonl"), "a", encoding="utf-8") as f:
        for lvl, m in rows:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "level": lvl, "msg": m}, ensure_ascii=False) + "\n")


def test_logreader_marks_repeats_and_new(tmp_path):
    base = str(tmp_path)
    said = []
    lr = CR.LogReader(base, lambda *a, **k: None, lambda key, text, urgent: said.append(text))
    for i in range(3):
        t0 = time.time() - 5
        _log(base, [("info", "=== СБОРЩИК НАГРАД начат ==="),
                    ("warn", f"сборщик: L2M Thyone - «закрываю меню» - игра не отреагировала {i}"),
                    ("info", "сборщик: L2M Thyone - алхимий: 2"),
                    ("info", "=== СБОРЩИК НАГРАД закончен за 5 с ===")])
        text = lr.after_run(t0)
        time.sleep(1.1)
    assert "ПОВТОРЯЕТСЯ" in text and "Алхимия: циклов 2" in text
    assert os.listdir(os.path.join(base, "reports"))
    assert any("повторяется 1" in s for s in said)


def test_logreader_ignores_other_agents_and_collects_candidates(tmp_path):
    base = str(tmp_path)
    lr = CR.LogReader(base, lambda *a, **k: None, lambda *a: None)
    os.makedirs(os.path.join(base, "shots"))
    t0 = time.time() - 2
    for ext in (".png", ".json"):
        open(os.path.join(base, "shots", "alch_plan_120000" + ext), "w").write("x")
    _log(base, [("info", "=== СБОРЩИК НАГРАД начат ==="), ("warn", "Тестировщик (x): что-то"),
                ("warn", "сборщик: L2M A - для алхимии не хватает предметов (бижутерия +1: 0/2)"),
                ("info", "=== СБОРЩИК НАГРАД закончен за 2 с ===")])
    text = lr.after_run(t0)
    assert "Тестировщик" not in text
    assert os.path.exists(os.path.join(base, "training", "golden_candidates", "alch_plan_120000.png"))


def test_timekeeper_estimate_does_not_run_away_from_default(tmp_path):
    """30.11: «продано» от запусков умной очереди двигало оценку к 22:49 местн. и очередь шла по кругу. Дальше MAX_SHIFT
    от значения по умолчанию оценка уехать не может."""
    tk = CR.TimeKeeper(str(tmp_path), default=(6, 0))
    d0 = 20000 * 86400
    for k in range(6):                                        # «продано» вечером, «куплено» ночью - окно уедет к вечеру
        tk.add("A", "bought", d0 + k * 86400 + 22.4 * H)
        tk.add("A", "sold", d0 + k * 86400 + 22.9 * H)
        tk.add("A", "sold", d0 + k * 86400 + 23.3 * H)
    h, m, how, _ = tk.estimate()
    assert (h, m) == (6, 0) or abs((h * 60 + m) - 360) <= CR.TimeKeeper.MAX_SHIFT


def test_logreader_ledger_marks_chronic_and_clears_it(tmp_path):
    """Предупреждение в 3 из 10 прогонов - хроническое: отдельный раздел отчёта и reports/OPEN_ISSUES.md; пропало на 10 подряд - уходит."""
    base = str(tmp_path)
    lr = CR.LogReader(base, lambda *a, **k: None, lambda *a: None)

    def run(with_warn):
        rows = [("info", "=== СБОРЩИК НАГРАД начат ===")]
        if with_warn:
            rows.append(("warn", "сборщик: «закрываю сумку» - игра не отреагировала"))
        rows.append(("info", "=== СБОРЩИК НАГРАД закончен за 5 с ==="))
        _log(base, rows)
        t = lr.after_run(time.time() - 3)
        time.sleep(1.1)
        return t

    for w in (1, 0, 1, 0, 1):
        text = run(w)
    assert "ХРОНИЧЕСКОЕ" in text
    md = open(os.path.join(base, "reports", "OPEN_ISSUES.md"), encoding="utf-8").read()
    assert "закрываю сумку" in md and "[3/5]" in md
    for _ in range(10):
        run(0)
    md = open(os.path.join(base, "reports", "OPEN_ISSUES.md"), encoding="utf-8").read()
    assert "Хронического нет" in md
