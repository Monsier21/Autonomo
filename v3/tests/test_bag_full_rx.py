from core.collector import Collector

RX = Collector.BAG_FULL_RX


def test_chat_text_about_cpu_overload_is_not_bag_full():
    assert not RX.search("и, отправка итога | это та же перегрузка процессора. приоритет агента")


def test_real_bag_full_messages_still_match():
    for t in ("нельзя использовать: сумка переполнена", "инвентарь заполнен", "освободите место в сумке",
              "сумка перегружена", "вес перегружен", "нехватка места"):
        assert RX.search(t), t
