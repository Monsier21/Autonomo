import time

from core.offline import OfflineWatch
from core.registry import Registry


class Api:
    def __init__(self):
        self.calls = []

    def _req(self, m, path, body=None, timeout=None):
        self.calls.append((m, path, body))
        if path == "/api/agent/accounts":
            return [{"id": 1, "game": "L2M", "nickname": "Лушпайка", "slot": 0, "enabled": True},
                    {"id": 2, "game": "L2M", "nickname": "Муха", "slot": 1, "enabled": True},
                    {"id": 3, "game": "Vampir", "nickname": "Vk", "slot": 1, "enabled": True}]
        if path == "/api/agent/accounts/offline":
            return {"ok": True, "offline_until": None if body["hours"] is None else "2099-01-01T00:00:00Z"}
        if path == "/api/agent/ai/decisions":
            return {"id": 7}
        return None


def _reg(tmp_path):
    r = Registry(Api(), str(tmp_path), lambda *a, **k: None)
    r.refresh(0)
    return r


class Runner:
    def __init__(self, titles):
        self.titles = titles

    def raw_clients(self, g):
        return [h for h, (gg, _) in self.titles.items() if gg == g]

    def win_nick(self, g, h):
        return self.titles[h][1]

    def plugin(self, g):
        import autonomo.plugins as P
        return P.get(g)

    def short(self, g):
        return self.plugin(g).short or g


class Log:
    def __call__(self, *a, **k):
        pass


def test_set_offline_hides_account_and_clear_returns_it(tmp_path):
    r = _reg(tmp_path)
    assert not r.is_off("l2m", "Лушпайка")
    r.set_offline("l2m", "Лушпайка", 12, "тест")
    assert r.is_off("l2m", "Лушпайка") and r.offline("l2m")["Лушпайка"] > time.time() + 11 * 3600
    r.set_offline("l2m", "Лушпайка", None)
    assert not r.is_off("l2m", "Лушпайка")


def test_local_offline_survives_server_down(tmp_path):
    r = _reg(tmp_path)
    r.api._req = lambda *a, **k: None                     # сервер недоступен
    r.set_offline("vampir", "Vk", 8)
    r2 = Registry(r.api, str(tmp_path), lambda *a, **k: None)   # агент перезапустили
    r2.rows = r.rows
    assert r2.is_off("vampir", "Vk")


def _watch(tmp_path, titles, idle=5, busy=""):
    r = _reg(tmp_path)
    sent, subs = [], []
    w = OfflineWatch(Runner(titles), r, r.api, Log(), sent.append, lambda k, s: subs.append(k), lambda: busy,
                     {"l2m": 12, "rf": 8, "vampir": 8}, idle=lambda: idle)
    return w, r, sent, subs


def test_user_closes_window_goes_offline_without_question(tmp_path):
    titles = {1: ("l2m", "Лушпайка"), 2: ("l2m", "Мұха"), 3: ("vampir", "Vk")}
    w, r, sent, _ = _watch(tmp_path, titles)
    w.busy_end = time.time() - 600
    w.tick()
    del titles[1]                                           # вы закрыли окно
    w.tick()
    assert r.is_off("l2m", "Лушпайка") and not r.is_off("l2m", "Муха")
    assert any("Лушпайка" in t for t in sent) and not w.pending      # вопрос в приложении не создаётся


def test_window_gone_while_user_away_is_crash_not_offline(tmp_path):
    titles = {1: ("l2m", "Лушпайка")}
    w, r, sent, _ = _watch(tmp_path, titles, idle=3600)
    w.busy_end = time.time() - 600
    w.tick()
    del titles[1]
    w.tick()
    assert not r.is_off("l2m", "Лушпайка")


def test_window_closed_by_agent_run_is_not_offline(tmp_path):
    titles = {1: ("l2m", "Лушпайка")}
    w, r, _, _ = _watch(tmp_path, titles, busy="l2m")
    w.tick()
    del titles[1]
    w.tick()
    assert not r.is_off("l2m", "Лушпайка")


def test_mark_closed_and_expiry_does_not_launch(tmp_path):
    titles = {2: ("l2m", "Мұха")}
    w, r, sent, subs = _watch(tmp_path, titles)
    out = w.mark_closed("тест")
    assert {(g, n) for g, n, _ in out} == {("l2m", "Лушпайка"), ("vampir", "Vk")}
    w.tick()
    r.set_offline("l2m", "Лушпайка", None)                  # «вернуть» / срок вышел
    w.tick()
    assert subs == []                                       # 30.11: по окончании офлайна окна сами не открываем
    assert any("Офлайн закончился" in m for m in sent)      # только сообщение в Telegram


def test_order_from_app_and_seed_from_config(tmp_path):
    r = _reg(tmp_path)
    posted = []
    old = r.api._req
    r.api._req = lambda m, p, b=None, timeout=None: (posted.append(b), {"set": 2})[1] if p.endswith("/order") else old(m, p, b)
    assert r.seed_order("l2m", ["Муха", "Отто", "Лушпайка"]) == 2
    assert {(i["id"], i["ord"]) for i in posted[0]["items"]} == {(1, 3), (2, 1)}
    for row in r.rows:
        row["ord"] = {1: 1, 2: 2}.get(row["id"])
    assert r.order("l2m") == ["Лушпайка", "Муха"]
    assert r.seed_order("l2m", ["Муха"]) == 0                 # номера уже есть - не трогаем


def test_window_closed_while_agent_busy_is_not_lost(tmp_path):
    """29.11: окно закрыли, пока агент был занят - офлайн терялся навсегда, в приложении тишина."""
    titles = {1: ("l2m", "Лушпайка"), 2: ("l2m", "Муха"), 3: ("vampir", "Vk")}
    state = {"busy": ""}
    w, r, sent, _ = _watch(tmp_path, titles)
    w.busy = lambda: state["busy"]
    w.busy_end = time.time() - 600
    w.tick()                                                # все окна на месте
    state["busy"] = "collect"
    del titles[1]                                           # закрыли, пока идёт прогон
    w.tick()
    assert not r.is_off("l2m", "Лушпайка")                  # пока агент занят - не решаем
    state["busy"] = ""
    w.busy_end = time.time() - 600                          # агент затих
    w.tick()
    assert r.is_off("l2m", "Лушпайка")                      # и офлайн всё-таки поставлен


def test_ended_mark_cleared_when_window_started_by_user(tmp_path):
    titles = {2: ("l2m", "Мұха")}
    w, r, sent, subs = _watch(tmp_path, titles)
    r.rows[0]["offline_ended"] = "2026-11-30T20:49:00Z"      # сервер: офлайн кончился, окна нет - отметка остаётся
    n0 = len(r.api.calls)
    w.tick()
    clears = lambda: [c for c in r.api.calls[n0:] if c[1] == "/api/agent/accounts/offline" and c[2] == {"id": 1, "hours": None}]
    assert not clears()                                      # окна нет - ничего не трогаем
    titles[5] = ("l2m", "Лушпайка")                          # вы завели окно Лушпайки
    w.tick()
    assert len(clears()) == 1
    w.tick()
    assert len(clears()) == 1                                # не чаще раза в 10 минут


def test_offline_mark_removed_when_window_open_again(tmp_path, monkeypatch):
    """09.12: RF окна упали в 07:48 при вас -> «закрыто вами», офлайн до 15:48; окна запустили снова, а отметка осталась
    (в приложении «💤1» при открытом окне, сбор алмазов пропустил аккаунт). Окно открыто 2 мин при тихом агенте - снять."""
    clock = [time.time()]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    titles = {1: ("l2m", "Лушпайка")}
    w, r, _, _ = _watch(tmp_path, titles)
    w.busy_end = clock[0] - 600
    r.refresh = lambda *a, **k: None                       # заглушка сервера не хранит отметку - не перечитываем
    r.set_offline("l2m", "Лушпайка", 8, "окно закрыто вами")
    w.tick()
    assert r.is_off("l2m", "Лушпайка")                      # сразу не снимаем
    clock[0] += 130
    w.tick()
    assert not r.is_off("l2m", "Лушпайка")


def test_offline_mark_kept_while_agent_opens_window_itself(tmp_path, monkeypatch):
    """Агент сам открывает окно офлайн-аккаунта (прочитать запас) - пока он занят, отметку не трогаем."""
    clock = [time.time()]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    titles = {1: ("l2m", "Лушпайка")}
    w, r, _, _ = _watch(tmp_path, titles, busy="collect")
    r.refresh = lambda *a, **k: None                       # заглушка сервера не хранит отметку - не перечитываем
    r.set_offline("l2m", "Лушпайка", 8, "отправлено агентом")
    w.tick()
    clock[0] += 300
    w.tick()
    assert r.is_off("l2m", "Лушпайка")
