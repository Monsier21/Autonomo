"""05.12: у L2M кончилось расписание - экран экономии «Идет автоохота.» (не «Автоматическое расписание в процессе...»)."""
from core.cycle import Runner


def test_idle_eco_detected_when_no_schedule():
    assert Runner.l2m_idle_eco("режим экономии энергии 37 сек. лес зеркал идет автоохота. проведите по центру экрана")
    assert Runner.l2m_idle_eco("режим экономии энергии идет автоохота")


def test_schedule_in_progress_is_ok():
    assert not Runner.l2m_idle_eco("режим экономии энергии кладбище автоматическое расписание в процессе... осталось 8 ч.")


def test_world_screen_with_autohunt_word_is_not_idle_eco():
    assert not Runner.l2m_idle_eco("автоохота настройки меню")
