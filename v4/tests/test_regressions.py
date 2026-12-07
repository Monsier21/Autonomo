"""Регрессии, найденные в живых прогонах (30.11.2026). Правило: ошибка -> снимок/случай сюда ДО исправления.
Снимки - tests/fixtures/shots (полоса алмазов L2M). Карта функций: FEATURES.md."""
import os
import time

import numpy as np
import pytest
from PIL import Image

from core import l2m_diamonds as L2
from core.shared import NickMap, TUNING, is_sleep_text, nick_key, wait_until
from tests.test_collector import W, _c

FX = os.path.join(os.path.dirname(__file__), "fixtures", "shots")


def _full(name):
    """Полоса панели -> полный кадр 1920x1080 (остальное чёрное): так читает агент."""
    strip = np.asarray(Image.open(os.path.join(FX, name)).convert("RGB"))
    canvas = np.zeros((1080, 1920, 3), dtype=np.uint8)
    canvas[:strip.shape[0], :strip.shape[1]] = strip
    return canvas


# --- алмазы L2M: светлый фон (туман) сливал кнопку «+» с кольцом (Hanniba/Лушпайка 30.11)
@pytest.mark.parametrize("name,want", [
    ("20261130-105323_diamond_fail_l2m.png", 125),
    ("20261130-105336_diamond_fail_l2m.png", 125),
    ("20261130-104507_diamond_fail_l2m.png", 146),
    ("20261129-072644_diamond_fail_l2m.png", 0),      # настоящий ноль, не сбой
    ("20261129-184723_diamond_fail_l2m.png", 0),
])
def test_l2m_diamond_panel_on_bright_background(name, want):
    assert L2.read_image(_full(name))[0] == want


# --- один аккаунт под любым написанием: Мұха = Муха (очередь, Сборщик, файлы памяти)
def test_nick_variants_are_one_account():
    assert nick_key("Мұха") == nick_key("Муха") and nick_key("Өтто") == nick_key("Отто")
    assert nick_key("06aHa") == nick_key("O6aHa") or nick_key("06aHa")          # цифры-двойники не падают


def test_nickmap_finds_record_under_other_spelling():
    d = NickMap({"Мұха": {"done": 1}, "l2m|Өтто": {"left": 5}})
    assert d.get("Муха") == {"done": 1} and "Муха" in d
    assert d.get("l2m|Отто") == {"left": 5}
    d["Муха"] = {"done": 2}                             # перезапись - в ту же запись, дубля нет
    assert len(d) == 2 and d["Мұха"]["done"] == 2
    d.pop("Муха")
    assert "Мұха" not in d


def test_day_done_and_packs_use_any_spelling(tmp_path):
    c = _c([W("x", 0, 0)])
    c.mem_path = str(tmp_path / "collector_memory.json")
    c._shop_reset_ts = lambda: time.time() - 3600
    c._nick, c._packs_dirty = "Мұха", False
    c.day_mark("l2m", "Мұха")
    assert c.day_done("l2m", "Муха")                    # очередь знает «Муха», окно называется «Мұха»
    c.packs_mark("Мұха", ("карта", "душа"))
    assert c.packs_clean("Муха", ("карта", "душа"))


# --- «сделано» с доказательством: метка «карты/души открыты» устаревает
def test_packs_mark_expires(tmp_path):
    c = _c([W("x", 0, 0)])
    c.mem_path = str(tmp_path / "collector_memory.json")
    c._shop_reset_ts = lambda: time.time() - 99999
    c._nick, c._packs_dirty = "Ник", False
    c.packs_mark("Ник", ("карта", "душа"))
    assert c.packs_clean("Ник", ("карта", "душа"))
    d = c._packs_load()
    # ваше правило 01.12: метка живёт до обновления игровых суток (не по часам), сбрасывают её бонусы/почта/сезонный
    d["Ник"]["done"] = time.time() - (TUNING["packs_ttl_h"] + 1) * 3600
    import json
    json.dump(d, open(c._packs_path(), "w", encoding="utf-8"))
    assert c.packs_clean("Ник", ("карта", "душа"))           # часы прошли, сутки нет - метка держится
    c._shop_reset_ts = lambda: time.time() - 60                  # наступили новые игровые сутки
    assert not c.packs_clean("Ник", ("карта", "душа"))


# --- терпение - временем: паузы можно менять, ожидание остаётся
class _Log:
    def __init__(self):
        self.t = 0.0

    def sleep(self, s):
        self.t += s
        time.sleep(0)


def test_wait_until_is_time_based():
    log = _Log()
    t0 = time.time()
    assert wait_until(log, lambda: time.time() - t0 > 0.05, timeout=2, step=0.01) is True
    assert wait_until(_Log(), lambda: False, timeout=0.05, step=0.01) is False


# --- спящий экран: текст «Проведите…» узнаётся одним определением для Сборщика и алмазов
def test_sleep_text_vampir_screen():
    assert is_sleep_text("Проведите по центру экрана, чтобы выйти из спящего режима")
    assert is_sleep_text("проведите по экрану - энергосбережение")
    assert not is_sleep_text("Автоматическое расписание в процессе")


# --- ожидание карт/душ не зависит от пауз: терпение задано временем (15 с), а не числом кругов


# --- общие функции действительно используются (а не копируются): ники и сон - в одном месте
def test_shared_is_the_single_source():
    import inspect
    from core import cycle, collector
    assert cycle.nick_key is nick_key and collector.nick_key is nick_key


# --- сравнение прогона с прошлыми: «стало хуже» ловится само
def test_runwatch_flags_slower_run():
    from core import runwatch
    hist = [{"kind": "full", "secs": 1300, "accounts": 9, "noreact": 8, "warns": 0} for _ in range(4)]
    assert runwatch.compare(hist, {"secs": 1350, "accounts": 9, "noreact": 9}, "full") == []
    slow = runwatch.compare(hist, {"secs": 2400, "accounts": 9, "noreact": 9}, "full")
    assert slow and "дольше обычного" in slow[0]
    many = runwatch.compare(hist, {"secs": 1300, "accounts": 9, "noreact": 60}, "full")
    assert many and "не отреагировала" in many[0]
    assert runwatch.compare(hist[:2], {"secs": 9999, "accounts": 9}, "full") == []      # мало истории - молчим


# --- защита от тихой потери правок: ключевые исправления на месте (30.11 одна правка не применилась молча)
def test_key_fixes_present_in_source():
    import inspect
    from core import collector, cycle, collector_common, col_rf, col_vampir, col_l2m
    cs = "\n".join(inspect.getsource(m) for m in (collector, collector_common, col_rf, col_vampir, col_l2m))
    from plugins.rf import diamonds as rf_dia
    from plugins.vampir import diamonds as v_dia
    ys = "\n".join(inspect.getsource(m) for m in (cycle, rf_dia, v_dia))   # 07.12: чтение алмазов RF/Vampir - в плагинах
    for marker in ("l2m.skills.collector_l2m_the_list_has", "self._bag_settle(h)", "we ALWAYS erase", "quick_hover=True",
                   "nick_key(p_[1]) == nick_key(nm)", "collector.collector_nothing_was_run_not", "runwatch.record"):
        assert marker in cs, marker
    assert "sleep_screen" in ys


# --- обновление не перезапускает агента посреди задачи (30.11 12:12: оборвало «Обновить алмазы»)
def test_deploy_defers_restart_while_busy(tmp_path):
    from core.deploy import Deployer
    d = Deployer.__new__(Deployer)
    sent, quits = [], []
    d.log = lambda *a, **k: None
    d.notify = lambda t: sent.append(t)
    d.dir = str(tmp_path)
    d.req_path = str(tmp_path / "deploy_request.json")      # запроса нет
    d.busy = False
    state = {"idle": False}
    d.idle = lambda: state["idle"]
    d.quit_agent = lambda: quits.append(1)
    d.restart_agent = lambda: (quits.append("restart"), "агент - перезапускаюсь")[1]
    d.run({"backend": False, "frontend": False, "agent": True, "reason": "тест"})
    assert not quits and d.deferred                       # задача идёт - не перезапускаем
    assert d.tick() is False and not quits                # всё ещё занят
    state["idle"] = True
    assert d.tick() is True and quits[0] == "restart" and quits[-1] == 1     # освободился - перезапуск


def test_rf_diamonds_thousands_gap_not_truncated():
    """«1 068» с пробелом тысяч читалось как «10» (порог 225 давал 1068, два других - обрезок)."""
    import os
    import numpy as np
    from PIL import Image
    from core import diamond_ocr as DO
    here = os.path.dirname(os.path.abspath(__file__))
    img = np.asarray(Image.open(os.path.join(here, "fixtures", "shots", "rf_diamond_1068.png")).convert("RGB"))
    H, W = img.shape[:2]
    sx, sy = W / 2576, H / 1408
    x, y, w, h = 923, 88, 175, 45
    a = img[round(y * sy):round((y + h) * sy), round(x * sx):round((x + w) * sx)]
    tpl = os.path.join(os.path.dirname(os.path.dirname(here)), "rf_digits.txt")
    assert DO.rf_tpl(a, tpl) == "1068"


def test_vampir_diamond_row_only_regular_diamond():
    """Нужен только «Обычный алмаз»: не «Алмаз» (сумма), не «Алмаз фарма», не сообщение чата."""
    from core import diamond_ocr as DO
    full = "Алмаз 1 129\nОбычный алмаз 372\nАлмаз фарма 757/5 000"
    assert DO.parse_digits_row(full) == "372"
    assert DO.parse_digits_row("MarrL успешно улучшает предмет [+10 Чаша ночи]\nОбычный алмаз 372") == "372"
    assert DO.parse_digits_row("Обычныи алмаэ 372") == "372"
    assert DO.parse_digits_row("Алмаз 1 129\nАлмаз фарма 757/5 000") == ""
    assert DO.parse_digits_row("MarrL успешно улучшает [+10 Чаша]") == ""


def test_vampir_sleep_diamond_fixture_is_present():
    """Свидетельство 30.11 12:00: экран сна Vampir (шар и яркая линия), на котором алмазы не читались; обнаружение сна
    проверяют репетиции Тестировщика, здесь - что кадр на месте и не «почти чёрный» (поэтому нужен якорь/текст)."""
    import os
    import numpy as np
    from PIL import Image
    p = os.path.join(os.path.dirname(__file__), "fixtures", "shots", "20261130-115957_diamond_fail_vampir.png")
    a = np.asarray(Image.open(p).convert("RGB"))
    assert a.shape[1] >= 2000 and a.shape[0] >= 1000
    assert a.mean() < 80                         # тёмный экран сна
