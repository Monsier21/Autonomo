from core.cycle import Runner

TITLES = {10: "Lineage2M l Өтто", 20: "Lineage2M", 30: "Lineage2M l 06aHa"}


def _r(titles):
    r = object.__new__(Runner)
    r.win = type("W", (), {"title": staticmethod(lambda h: titles[h])})()
    r.raw_clients = lambda g: list(titles)
    r.ordered = lambda g: list(titles)
    r.slot_name = lambda g, c: {1: "Муха", 2: "Отто"}[c]
    r.games = {"l2m": type("G", (), {"d": {}})()}
    return r


def test_new_main_without_nick_is_client1_and_otto_stays_client2():
    r = _r(TITLES)
    assert r.get_win("l2m", 1) == 20          # окно без ника, а не Отто
    assert r.get_win("l2m", 2) == 10


def test_never_takes_other_character_window():
    r = _r({10: "Lineage2M l Өтто", 30: "Lineage2M l 06aHa"})
    assert r.get_win("l2m", 1) == 0           # Муха нет - не трогаем чужие окна (и не убиваем их при перезапуске)
