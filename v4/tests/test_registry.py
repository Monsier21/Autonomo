"""Реестр аккаунтов: разметка из diamonds.txt, включённые профили, поведение без приложения."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.registry import Registry, game_id  # noqa: E402


class FakeApi:
    def __init__(self, rows):
        self.rows, self.seeded = rows, None

    def _req(self, m, p, body=None, timeout=10):
        if p.endswith("/seed"):
            self.seeded = body["items"]
            return {"set": len(body["items"])}
        return self.rows


def test_game_ids():
    assert game_id("RF online") == "rf" and game_id("Vampir") == "vampir" and game_id("L2m") == "l2m" and game_id("Aion 2") is None


def test_seed_once_from_diamonds(tmp_path):
    d = tmp_path / "diamonds.txt"
    d.write_text("# комментарий\nRF online|Brinisbar|x.exe|#1|rf\nRF online|Hanniba|x.exe|#2|rf\nL2m|Муха|l.exe|ха;#1|l2m\n",
                 encoding="utf-8")
    api = FakeApi([])
    reg = Registry(api, str(tmp_path), lambda *a, **k: None)
    reg.seed_from_diamonds(str(d))
    assert api.seeded == [{"game": "RF online", "nickname": "Brinisbar", "slot": 1},
                          {"game": "RF online", "nickname": "Hanniba", "slot": 2},
                          {"game": "L2m", "nickname": "Муха", "slot": 1}]
    api.seeded = None
    reg.seed_from_diamonds(str(d))          # второй раз не размечает (вы могли что-то поменять в приложении)
    assert api.seeded is None


def test_slots(tmp_path):
    rows = [{"game": "RF online", "nickname": "Brinisbar", "slot": 1, "enabled": True},
            {"game": "RF online", "nickname": "Hanniba", "slot": 2, "enabled": False},
            {"game": "Vampir", "nickname": "Brinisbar", "slot": 2, "enabled": True}]
    reg = Registry(FakeApi(rows), str(tmp_path), lambda *a, **k: None)
    assert reg.slots("rf") == [1] and reg.slots("vampir") == [2] and reg.name("rf", 2) == "Hanniba"
    assert reg.slots("l2m") == [1, 2]       # игра ещё не размечена - как раньше
    (tmp_path / "registry_seeded.txt").write_text("x")
    reg.t = 0
    assert reg.slots("l2m") == []           # после разметки: нет аккаунтов на ПК - игру не трогаем
    off = Registry(FakeApi(None), str(tmp_path), lambda *a, **k: None)
    assert off.slots("rf") == [1, 2]        # приложение недоступно - как раньше


def test_watch_accounts(tmp_path):
    rows = [{"game": "L2m", "nickname": "Муха", "slot": 1, "enabled": True},
            {"game": "L2m", "nickname": "Обана", "slot": 0, "enabled": True},
            {"game": "L2m", "nickname": "Thyone", "slot": 0, "enabled": False}]
    reg = Registry(FakeApi(rows), str(tmp_path), lambda *a, **k: None)
    assert reg.slots("l2m") == [1] and reg.watch("l2m") == ["Обана"]


def test_nick_key_lookalikes():
    from core.cycle import nick_key
    assert nick_key("Мұха") == nick_key("Муха") and nick_key("Өтто") == nick_key("Отто")
    assert nick_key("06aHa") == nick_key("Обана") and nick_key("Lakemoredi") == nick_key("lakemoredi")
    assert nick_key("Муха") != nick_key("Отто")


def test_runner_splits_own_and_watch_windows():
    from core.cycle import Runner
    titles = {1: "Lineage2M l Мұха", 2: "Lineage2M l Өтто", 3: "Lineage2M l 06aHa", 4: "Lineage2M l Чужой", 5: "Lineage2M"}
    r = Runner.__new__(Runner)
    r.win = type("W", (), {"title": staticmethod(lambda h: titles[h])})()
    r.raw_clients = lambda g: [1, 2, 3, 4, 5]
    r.watch = lambda g: ["Обана", "Thyone"]
    assert r.watch_windows("l2m") == [("Обана", 3), ("Thyone", 0)]
    assert r.clients("l2m") == [1, 2, 4, 5]          # окна «открываю сам» не мешают счёту своих профилей


def test_sync_diamond_targets(tmp_path):
    from core.cycle import Runner
    base = tmp_path / "v3"
    base.mkdir()
    own = "# комментарий\nL2m|Муха|lineage2m.exe|ха;#1|l2m\nL2m|Отто|lineage2m.exe|тто;#2|l2m\n"
    (tmp_path / "diamonds.txt").write_text(own, encoding="utf-8")
    titles = {1: "Lineage2M l Мұха", 3: "Lineage2M l 06aHa"}
    r = Runner.__new__(Runner)
    r.base = str(base)
    r.log = lambda *a, **k: None
    r.games = {"vampir": type("G", (), {"exe": "projectred-win64-shipping.exe"})(),
               "l2m": type("G", (), {"exe": "lineage2m.exe"})()}
    r.win = type("W", (), {"title": staticmethod(lambda h: titles[h])})()
    r.raw_clients = lambda g: [1, 3] if g == "l2m" else []
    r.watch = lambda g: ["Обана", "Thyone"] if g == "l2m" else []
    r.registry_rows = lambda: [{"game": "L2m", "nickname": "Обана", "slot": 0, "enabled": True},
                               {"game": "L2m", "nickname": "Thyone", "slot": 0, "enabled": True}]
    r.sync_diamond_targets()
    text = (tmp_path / "diamonds.txt").read_text(encoding="utf-8")
    assert text.startswith(own.rstrip("\n"))                       # свои строки не тронуты
    assert "L2m|Обана|lineage2m.exe|06aHa|l2m" in text              # окно найдено по нику из заголовка
    assert "Thyone" not in text                                     # окно ни разу не видели - строки нет
    r.raw_clients = lambda g: []                                    # окно закрыли - строка остаётся (номера не сдвигаются)
    r.sync_diamond_targets()
    assert "L2m|Обана|lineage2m.exe|06aHa|l2m" in (tmp_path / "diamonds.txt").read_text(encoding="utf-8")


def test_diamonds_one_window_at_a_time(tmp_path, monkeypatch):
    """Чтение алмазов: цели по одной, после каждой - окно сразу в сон, до перехода к следующей."""
    from core import cycle
    from core.cycle import Runner
    (tmp_path / "v3").mkdir()
    (tmp_path / "diamonds.txt").write_text("# x\nRF online|Рф|rf.exe|#1|rf\nL2m|Муха|lineage2m.exe|ха;#1|l2m\n"
                                           "L2m|Отто|lineage2m.exe|тто;#2|l2m\n", encoding="utf-8")
    (tmp_path / "game-launcher.ahk").write_text("")
    ahk = tmp_path / "ahk.exe"
    ahk.write_text("")
    log = tmp_path / "log.txt"
    log.write_text("")
    order = []

    import configparser
    cp = configparser.ConfigParser()
    cp.read_dict({"paths": {"v1_script": str(tmp_path / "game-launcher.ahk"), "autohotkey": str(ahk)}})
    titles = {1: "Lineage2M l Мұха", 2: "Lineage2M l Өтто"}
    r = Runner.__new__(Runner)
    r.base, r.cfg = str(tmp_path / "v3"), cp
    r.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, x: None, "check_stop": lambda s: None})()
    r.games = {"l2m": object(), "rf": object()}
    titles[7] = "RF ONLINE NEXT"
    r.win = type("W", (), {"title": staticmethod(lambda h: titles[h])})()
    r.read_rf_diamond = lambda idx, g, n, h, k="rf": (order.append(("rv", idx, h)) or f"алмазы {g} / {n}: отправлено: 5 | 200")
    r.read_vampir_diamond = lambda idx, g, n, h, k="vampir": (order.append(("rv", idx, h)) or f"алмазы {g} / {n}: отправлено: 5 | 200")
    r._diamond_http = lambda *a: (200, "")
    r.read_l2m_diamond = lambda idx, g, n, h: (order.append(("l2m", idx, h)) or f"алмазы {g} / {n}: отправлено: {idx} | 200")
    r.raw_clients = lambda g: [7] if g == "rf" else [1, 2]
    r.ordered = lambda g: [7] if g == "rf" else [1, 2]
    r.watch = lambda g: []
    r.diamonds_app = lambda *a: order.append(("app", a[0]))
    r.settle_window = lambda g, h: order.append(("sleep", h))
    sent, total, _ = r.read_diamonds(from_app=True)
    assert (sent, total) == (3, 3)
    assert order == [("app", "pending"), ("rv", 1, 7), ("sleep", 7), ("l2m", 2, 1), ("sleep", 1), ("l2m", 3, 2), ("sleep", 2),
                     ("app", "done")]


def test_target_window_uses_launch_map_not_order(tmp_path):
    """RF: заголовки одинаковые. После перезапуска клиента порядок окон меняется - окно ищем по карте ник -> окно."""
    from core.cycle import Runner
    m = tmp_path / "clients_map.ini"
    m.write_text("[projectrf-win64-shipping.exe]\nbrinisbar=133834,11\nhanniba=461378,22\n", encoding="utf-16")
    r = Runner.__new__(Runner)
    r.map_file = str(m)
    r.games = {"rf": type("G", (), {"exe": "projectrf-win64-shipping.exe"})()}
    r.win = type("W", (), {"title": staticmethod(lambda h: "RF ONLINE NEXT"),
                           "pid": staticmethod(lambda h: {133834: 11, 461378: 22}[h])})()
    r.raw_clients = lambda g: [461378, 133834]
    r.ordered = lambda g: [461378, 133834]          # Brinisbar перезапущен - теперь он второй по порядку
    assert r.target_window("rf", "#1", "Brinisbar") == 133834
    assert r.target_window("rf", "#2", "Hanniba") == 461378
    assert r.target_window("rf", "#1") == 461378    # без ника - по-старому
