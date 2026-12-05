"""05.12: у L2M кончилось расписание - экран экономии «Идет автоохота.» (не «Автоматическое расписание в процессе...»)."""
from core.cycle import Runner


def test_idle_eco_detected_when_no_schedule():
    assert Runner.l2m_idle_eco("режим экономии энергии 37 сек. лес зеркал идет автоохота. проведите по центру экрана")
    assert Runner.l2m_idle_eco("режим экономии энергии идет автоохота")


def test_schedule_in_progress_is_ok():
    assert not Runner.l2m_idle_eco("режим экономии энергии кладбище автоматическое расписание в процессе... осталось 8 ч.")


def test_world_screen_with_autohunt_word_is_not_idle_eco():
    assert not Runner.l2m_idle_eco("автоохота настройки меню")


def _runner(txt, asleep_img):
    import types
    from core import l2m_diamonds as L2
    r = Runner.__new__(Runner)
    r.log = type("L", (), {"__call__": lambda s, *a, **k: None})()
    r.win = types.SimpleNamespace(rect=lambda h: (0, 0, 10, 10))
    img = types.SimpleNamespace(pil=lambda *a: None, crop=lambda *a: asleep_img)
    r.ctx = types.SimpleNamespace(grab=lambda: img, ocr=types.SimpleNamespace(available=True, read=lambda p: [{"text": txt}]))
    return r


def test_schedule_lost_awake_world_and_eco():
    assert _runner("Идёт автоохота.", None).l2m_schedule_lost(1, False)
    assert not _runner("Автоматическое расписание в процессе...", None).l2m_schedule_lost(1, False)
    assert _runner("Режим экономии энергии 37 сек. Идет автоохота.", None).l2m_schedule_lost(1, True)
    assert not _runner("Режим экономии энергии Автоматическое расписание в процессе...", None).l2m_schedule_lost(1, True)


def test_sleep_if_awake_restarts_schedule_once():
    import types
    r = _runner("Режим экономии энергии. Идёт автоохота.", None)
    calls = []
    r.run_client = lambda g, h, c: calls.append((g, h)) or (True, None)
    r.l2m_to_sleep = lambda h: True
    import core.l2m_diamonds as L2
    old = L2.asleep
    L2.asleep = lambda a: False
    try:
        assert r.l2m_sleep_if_awake(5) is True
    finally:
        L2.asleep = old
    assert calls == [("l2m", 5)]


def test_sleep_if_awake_checks_eco_screen_after_going_to_sleep():
    """05.12 16:44: в мире надписи нет, она на экране экономии - проверяем после l2m_to_sleep и перезапускаем расписание."""
    import core.l2m_diamonds as L2
    r = _runner("Режим экономии энергии Идет автоохота.", None)
    calls = []
    r.run_client = lambda g, h, c: calls.append(h) or (True, None)
    r.l2m_to_sleep = lambda h: True
    old = L2.asleep
    L2.asleep = lambda a: False
    try:
        # awake-проверка не срабатывает (в тексте есть «экономии»+автоохота, но asleep=False требует «идет автоохот») ->
        # то есть сработает уже после сна
        assert r.l2m_sleep_if_awake(7) is True
    finally:
        L2.asleep = old
    assert calls == [7]


def test_wake_remembers_lost_schedule_and_end_restarts_without_extra_sleep():
    """Пробуждение видит экран экономии с «Идет автоохота» -> в конце запуск расписания сразу, без перехода в сон."""
    import core.l2m_diamonds as L2
    r = _runner("Режим экономии энергии Идет автоохота.", None)
    r._l2m_lost = {7: True}
    calls, slept = [], []
    r.run_client = lambda g, h, c: calls.append(h) or (True, None)
    r.l2m_to_sleep = lambda h: slept.append(h) or True
    old = L2.asleep
    L2.asleep = lambda a: False
    try:
        assert r.l2m_sleep_if_awake(7) is True
    finally:
        L2.asleep = old
    assert calls == [7] and slept == [] and r._l2m_lost == {}
