import datetime as dt
from core import metrics
from core.team import score_lines, weak_label


def E(t, msg, level="info"):
    return {"_t": dt.datetime(2026, 11, 28, 7, 0, 0) + dt.timedelta(seconds=t), "msg": msg, "level": level}


def test_compute_counts_and_stages():
    es = [E(0, "=== ПОЛНЫЙ ЦИКЛ v3 начат (вручную) ==="),
          E(10, "--- RF Online: попытка 1 из 3 ---"),
          E(40, "RF Online клиент 1: ГОТОВО за 30 с (попытка 1)"),
          E(50, "--- Lineage2M: попытка 1 из 3 ---"),
          E(60, "Lineage2M клиент 3: экран не узнан после 'l2m_tap2' - клик вслепую"),
          E(70, "Lineage2M клиент 4: экран не узнан после 'l2m_tap2' - клик вслепую"),
          E(80, "Lineage2M клиент 3: экран 'l2m_charsel' (по тексту) (30 с)"),
          E(90, "проверка: Lineage2M окно 5 - окно экономии не открылось (попытка 1), повторю"),
          E(95, "запуск L2M: ник у кнопки не прочитался, но «mage» - это Отто по прошлому опыту - запускаю"),
          E(100, "сборщик: жду вашего ответа в приложении - «почта»"),
          E(110, "Purple не на NickName (зайдите в NickName сами)", "error"),
          E(120, "=== ПОЛНЫЙ ЦИКЛ v3 закончен за 120 с: готово 3 из 3 ===")]
    m = metrics.compute(es)
    assert m["secs"] == 120
    assert m["stages"] == {"RF": 40, "L2M основной": 70}
    assert m["clients"] == {"RF": 30}
    assert m["guess"]["blind"] == 2 and m["guess"]["retry"] == 1 and "by_text" not in m["guess"]
    assert m["text"] == 1                                      # по тексту - отдельно, не угадывание
    assert m["learn"]["reused"] == 1
    assert m["human"] == {"asked": 1, "stop": 0, "manual": 1}       # «(вручную)» в info не считается
    assert m["weak"][0] == ["Lineage2M клиент #: экран не узнан после 'l2m_tap2' - клик вслепую", 2]


def test_digest_score_lines():
    sb = {"last_full": {"secs": 1200, "guesses": 20}, "week_full": {"secs": 1800, "guesses": 41},
          "days": [{"human": {"asked": 1}, "learn": {"new": 2, "reused": 5}}],
          "weak": [{"k": "Lineage2M клиент #: экран не узнан после 'l2m_tap2' - клик вслепую", "n": 35}]}
    t = "\n".join(score_lines(sb))
    assert "цикл 20:00 (−10:00 к неделе)" in t and "угадываний 20 (в среднем 41)" in t
    assert "вмешательств сегодня 1" in t and "L2M l2m_tap2: клик вслепую ×35" in t
    assert weak_label("проверка: Lineage2M окно # - окно экономии не открылось (попытка #), повторю") == "L2M: сон не с первого раза"


def test_digest_splits_servers():
    from core.team import digest_lines
    d = {"games": [{"game": "L2m", "gross": 1668, "net": 1501.2, "delta": 5,
                    "servers": [{"server": "Барц 2", "gross": 862, "net": 775.8, "delta": 10},
                                {"server": "Эрика 5", "gross": 806, "net": 725.4, "delta": -5}]},
                   {"game": "RF online", "gross": 1480, "net": 1332, "delta": 0,
                    "servers": [{"server": "Инанна 1", "gross": 1480, "net": 1332, "delta": 0}]}]}
    t = "\n".join(digest_lines(d, None, None))
    assert "L2m Барц 2   🟢⬆️ +10" in t and "862 → чистыми 775,8" in t and "L2m Эрика 5   🔻 −5" in t
    assert "1668" not in t                  # 10.12: сумму по игре при нескольких серверах не показываем
    assert "Инанна 1" not in t                    # один сервер - отдельной строкой не дублируем
