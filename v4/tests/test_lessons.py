"""Проверки правил из LESSONS.md: возвращение старых ошибок ловится здесь, а не в живом прогоне."""
import glob
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _col_src():
    """Сборщик разбит на collector.py + col_rf/col_vampir/col_l2m + collector_common: правила проверяем по всем."""
    names = ["collector", "collector_common"]
    # Autonomo: навыки L2M и RF переехали в плагины (core/col_l2m.py, core/col_rf.py - только ссылки на них)
    # 07.12: прогон окна (бывший Collector._one) - core/routine.py
    return "\n".join([_src(f"core/{n}.py") for n in names] + [_src("core/routine.py"), _src("plugins/l2m/skills.py"), _src("plugins/l2m/sections.py"),
                                                                 _src("plugins/rf/skills.py"), _src("plugins/vampir/skills.py")])


def test_r1_no_skip_on_unread_number_or_threshold():
    """R1: пропуск действия «заполнение не прочиталось» / «ниже порога» - запрещён (разбор делаем всегда)."""
    src = _col_src()
    assert "_DISMANTLE_AT" not in src
    bad = []
    for n, line in enumerate(src.splitlines(), 1):
        if "self.log(" in line and re.search(r"не\s+(про)?чита\w*.*пропуска", line) and "lesson-ok" not in line:
            bad.append(n)
    assert not bad, f"R1: лог «не прочиталось ... пропускаю» в строках {bad}: решение не должно зависеть от прочтения числа"


def test_r2_vampir_diamond_uses_row_parser():
    """R2: алмазы Vampir - только строка «Обычный алмаз», общий поиск первой строки с цифрами не используем."""
    cyc = _src("core/cycle.py") + _src("plugins/vampir/diamonds.py")   # 07.12: чтение алмазов Vampir - в плагине
    assert "DO.parse_digits(" not in cyc
    assert "DO.parse_digits_row(" in _src("plugins/vampir/diamonds.py")


def test_r3_rf_reader_prefers_longest_prefix():
    """R3: усечённое чтение - не голос (см. test_regressions: фикстура «1 068»); защита на месте в исходнике."""
    assert "startswith(k)" in _src("core/diamond_ocr.py")


def test_r4_suspicious_values_are_held():
    """R4/R12: подозрительное значение алмазов держится до подтверждения в следующем прогоне."""
    assert "_sus_held" in _src("core/cycle.py")


def test_r5_usual_auction_not_clicked_when_active():
    """R5: переход в «Обычный аукцион» проверяет состояние до клика и после, не по пропаже точки."""
    src = _col_src()
    i = src.index("def _rf_auc_open_usual")
    body = src[i:i + 2500]
    assert "rf_auc_active" in body and body.count("rf_auc_active") >= 2


def test_r8_paid_scenarios_receive_menu_snapshot():
    """R8: платные сценарии получают снимок меню, а не открывают его заново."""
    src = _col_src()
    for name in ("paid_rf", "paid_vampir", "paid_l2m"):
        assert f"def {name}(self, h, nick, only=None, lines=None)" in src
    assert "only=label, lines=lines" in src


def test_every_fixture_is_used():
    """R11: фикстура без теста - мёртвый груз: каждый файл из fixtures/shots упомянут в каком-то тесте."""
    tests_text = ""
    for p in glob.glob(os.path.join(HERE, "test_*.py")):
        with open(p, encoding="utf-8") as f:
            tests_text += f.read()
    unused = []
    for p in glob.glob(os.path.join(HERE, "fixtures", "shots", "*")):
        name = os.path.basename(p)
        stem = os.path.splitext(name)[0]
        if name not in tests_text and stem not in tests_text:
            unused.append(name)
    assert not unused, f"фикстуры без теста: {unused}"


def _py_files():
    out = [os.path.join(ROOT, "agent.py")]
    out += glob.glob(os.path.join(ROOT, "core", "*.py"))
    out += glob.glob(os.path.join(ROOT, "autonomo", "**", "*.py"), recursive=True)   # переехавшее в платформу - тоже считаем
    out += glob.glob(os.path.join(ROOT, "plugins", "**", "*.py"), recursive=True)    # и в плагины
    return out


def test_r13_stop_is_checked_by_type_not_by_name():
    """R13: остановку пропускаем `isinstance(e, Stopped)`, а не сравнением имени класса (хрупко, не ловится линтером)."""
    for p in _py_files():
        with open(p, encoding="utf-8") as f:
            assert "__class__.__name__ ==" not in f.read(), p


def test_r13_broad_except_does_not_grow():
    """R13 (храповик): широких `except Exception` и «молчаливых» `except Exception: pass` не становится больше.
    Сужаете/логируете - уменьшите число здесь (оно только вниз)."""
    broad = silent = 0
    for p in _py_files():
        with open(p, encoding="utf-8") as f:
            lines = f.read().splitlines()
        for i, ln in enumerate(lines):
            if re.match(r"\s*except Exception\b", ln):
                broad += 1
                if ln.rstrip().endswith(":") and i + 1 < len(lines) and lines[i + 1].strip() == "pass":
                    silent += 1
    # 07.12 (эталон v3-stable + платформа autonomo/ в подсчёте): новая точка отсчёта храповика; при выносе игр
    # в плагины число только уменьшаем (журнал/проверки должны молчать, но не все места - должны)
    # +8 на переходе Autonomo: копия _one в core/routine.py (3, уйдут вместе со старым _one после RF/Vampir),
    # крючок укладки L2M, загрузка плагина, синхронизация памяти с v3 (уйдёт после перехода)
    # 07.12: старый Collector._one удалён (его копии в плагинах остались единственными) - 251 -> 245
    assert broad <= 245, f"широких except стало {broad} (было 245)"
    assert silent <= 61, f"молчаливых except-pass стало {silent} (было 61)"


def test_r14_deletions_only_through_safedel():
    """R14: удаление файлов - только через core/safedel.py (папка within, журнал, защита путей)."""
    pat = re.compile(r"os\.(remove|unlink|rmdir|removedirs)\(|shutil\.rmtree\(|\.unlink\(|rmtree\(")
    bad = []
    files = glob.glob(os.path.join(ROOT, "core", "*.py")) + [os.path.join(ROOT, "agent.py")]
    for p in files:
        if os.path.basename(p) == "safedel.py":
            continue
        for n, line in enumerate(open(p, encoding="utf-8"), 1):
            if pat.search(line) and "lesson-ok" not in line:
                bad.append(f"{os.path.basename(p)}:{n}")
    assert not bad, f"R14: прямое удаление вне safedel: {bad}"
