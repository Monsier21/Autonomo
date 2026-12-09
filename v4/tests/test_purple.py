"""Purple: галочки в окне шестерёнки (реальный снимок) и выбор строки с перепроверкой (Purple может «тупить»)."""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.launchers import Launchers   # noqa: E402
from core.vision import Screen          # noqa: E402

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "purple")
YS = [643, 695, 747, 799, 851, 903]


def _launcher(scr, lines_fn, clicks):
    L = Launchers.__new__(Launchers)
    L.ctx = type("C", (), {"grab": staticmethod(lambda: scr),
                           "ocr": type("O", (), {"available": True,
                                                 "read": staticmethod(lambda pil, scale=1: lines_fn())})()})()
    L.win = type("W", (), {"rect": staticmethod(lambda h: (726, 349, 1266, 820)),
                           "activate": staticmethod(lambda h: None)})()
    L.inp = type("I", (), {"click": staticmethod(lambda x, y, **k: clicks.append((round(x), round(y))))})()
    L.log = type("L", (), {"__call__": lambda s, *a, **k: None, "sleep": lambda s, x: None, "shot": lambda s, *a: None})()
    return L


def test_rows_from_real_dialog():
    a = np.zeros((1440, 2560, 3), dtype=np.int16)
    a[480:1040, 1120:1600] = np.array(Image.open(os.path.join(D, "gear_dialog.png")).convert("RGB"))
    emails = [{"text": "xx***@icloud.com", "x": 126, "y": y - 389 - 10, "w": 230, "h": 20} for y in YS]
    L = _launcher(Screen(a), lambda: emails, [])
    rows = L._pu_rows(1)
    assert [r[0] for r in rows] == YS
    assert [r[1] for r in rows] == [False] * 5 + [True]          # на снимке отмечен последний (sh***)


def test_select_row_unchecks_old_checks_new_and_rechecks():
    state = [False] * 5 + [True]
    clicks = []
    L = _launcher(None, lambda: [], clicks)
    L._pu_gear = lambda ph: True
    L._pu_rows = lambda ph: [(y, on) for y, on in zip(YS, state)]

    def click(x, y, **k):
        clicks.append((x, y))
        state[YS.index(y)] = not state[YS.index(y)]
    L.inp = type("I", (), {"click": staticmethod(click)})()
    L._pu_ok = lambda ph: clicks.append("ok") or True
    L._pu_gear_open = lambda ph: "ok" not in clicks
    L.pu_cancel_danger = lambda ph: False
    ok, total = L.pu_select_row(1, 2)
    assert ok and total == 6
    assert state == [False, False, True, False, False, False]
    assert clicks[:2] == [(1176, 903), (1176, 747)]              # сначала сняли старую, потом поставили новую
    assert clicks.count("ok") == 1                               # без переоткрытия меню


def test_select_row_retries_when_purple_lags():
    """Purple «не успел» - первый клик по галочке не сработал: агент видит это и поправляет в том же окне."""
    state = [True, False, False]
    ys = YS[:3]
    lag = {"n": 1}
    oks = []
    L = _launcher(None, lambda: [], [])
    L._pu_gear = lambda ph: True
    L._pu_rows = lambda ph: [(y, on) for y, on in zip(ys, state)]

    def click(x, y, **k):
        j = ys.index(y)
        if j == 1 and lag["n"]:
            lag["n"] -= 1                                        # этот клик Purple проглотил
            return
        state[j] = not state[j]
    L.inp = type("I", (), {"click": staticmethod(click)})()
    L._pu_ok = lambda ph: oks.append(1) or True
    L._pu_gear_open = lambda ph: not oks
    L.pu_cancel_danger = lambda ph: False
    L._pu_escape = lambda: None
    good, total = L.pu_select_row(1, 1)
    assert good and state == [False, True, False] and len(oks) == 1


def test_trash_column_never_clicked():
    clicks = []
    L = _launcher(None, lambda: [], clicks)
    assert not L._pu_gear_click(1, 726 + 800, 650) and clicks == []      # корзинка справа в строке - отказ
    assert L._pu_gear_click(1, 726 + 450, 650) and clicks == [(1176, 650)]


def test_danger_dialog_answered_cancel():
    a = np.zeros((1440, 2560, 3), dtype=np.int16)
    lines = [{"text": "Удалить аккаунт?", "x": 300, "y": 200, "w": 200, "h": 20},
             {"text": "Отмена", "x": 250, "y": 300, "w": 80, "h": 20},
             {"text": "OK", "x": 400, "y": 300, "w": 40, "h": 20}]
    clicks = []
    L = _launcher(Screen(a), lambda: lines, clicks)
    L.log.shot = lambda *a: None
    assert L.pu_cancel_danger(1)
    assert len(clicks) == 1 and clicks[0][0] < 1300                       # нажата «Отмена», не OK


ORDER = ["Муха", "Отто", "06aHa", "1715", "Лушпайка", "Lakemoredi", "Thyone", "Hanniba", "Brinisbar"]


def test_canon_reads_ocr_garbage():
    L = Launchers.__new__(Launchers)
    assert L.canon(". Hanniba", ORDER) == "Hanniba"
    assert L.canon("Lakemc•reci", ORDER) == "Lakemoredi"
    assert L.canon(". erinisbar", ORDER) == "Brinisbar"
    assert L.canon("Лушпайка", ORDER) == "Лушпайка"
    assert L.canon("Эрика 05", ORDER) == ""


def test_login_prompt_is_skipped_and_reported():
    texts = {"v": ["Глобально", "Идентификатор/электронный адрес", "Номер телефона", "QR-код", "Оставаться в системе"]}
    L = _launcher(None, lambda: [], [])
    L._pu_lines = lambda ph, *a, **k: [(t.lower(), 0, 0) for t in texts["v"]]
    assert L.pu_login_prompt(1)
    said = []
    L.say = lambda t, *a, **k: said.append(t)
    L._pu_escape = lambda: texts.update(v=[])            # Esc закрыл окно входа
    L.grab = lambda: None
    L.log.shot = lambda *a: None
    L.pu_dismiss_login(1, "Thyone")
    assert said and said[0].id == "launchers.purple.launcher.l2m_purple_asks_to_sign"


def test_mail_key():
    K = Launchers.mail_key
    assert K("nc sh***************@icloud.com") == "sh"
    assert K("sample_user***7o@example.com") == "sample_user"
    assert K("nc demo.account***6z@example.com") == "demo.account"
    assert K("Mage") == K("маде") == "mage"                      # OCR путает латиницу и кириллицу


def test_finds_accounts_by_mail_even_when_purple_reorders(tmp_path, monkeypatch):
    """Purple пересортировывает строки после каждого выбора: агент всё равно запускает нужных и в нужном порядке."""
    accounts = [("sh", "Brinisbar"), ("ho", "Hanniba"), ("ar", "1715"), ("di", "Lakemoredi"), ("fo", "Лушпайка"),
                ("moraine_ba", "Thyone"), ("corgi.yello", "06aHa"), ("mage", "Отто")]
    st = {"sel": "sh", "windows": [], "launched": []}
    L = _launcher(None, lambda: [], [])
    L.l2m_order = ORDER
    L.find_launcher = lambda *a: 1
    L.win = type("W", (), {"rect": staticmethod(lambda h: (726, 349, 1266, 820)), "activate": staticmethod(lambda h: None),
                           "is_min": staticmethod(lambda h: False), "is_max": staticmethod(lambda h: False),
                           "move": staticmethod(lambda *a: None)})()
    L.pu_is_profile = lambda ph, n: True
    L.pu_main_running = lambda ph, raw: True
    L.pu_login_prompt = lambda ph: False
    L.pu_state = lambda ph: ("multi", True)
    L.pu_panel_open = lambda ph: True
    L.pu_open_panel = lambda ph: True
    L._pu_gear = lambda ph: True
    L._pu_close_gear = lambda ph: True
    L.grab = lambda: None
    L.log.shot = lambda *a: None
    L.log.check_stop = lambda: None
    L.notify = lambda t: None
    monkeypatch.setattr(Launchers, "_pu_emap_path", lambda self: str(tmp_path / "emails.json"))
    import hashlib
    sig = lambda k: hashlib.sha384(k.encode()).hexdigest()
    L._pu_rows = lambda ph: [(600 + 52 * j, k == st["sel"], "", sig(k)) for j, (k, _) in enumerate(accounts)]

    def select(ph, i):
        k = accounts[i][0]
        st["sel"] = k
        accounts.insert(0, accounts.pop(i))                 # Purple поднял выбранную строку наверх
        return True, len(accounts)
    L.pu_select_row = select
    L._pu_panel_name = lambda ph: dict(accounts)[st["sel"]]

    def launch(ph, raw, nick):
        st["launched"].append(nick)
        st["windows"].append(nick)
        return True
    L.launch_selected = launch
    raw = lambda: list(range(len(st["windows"])))
    nick_of = lambda h: st["windows"][h]
    want = ["Thyone", "Отто", "1715"]
    assert L.launch_l2m_profile2(raw, want, nick_of)
    assert st["launched"] == ["Отто", "1715", "Thyone"]               # порядок из списка, а не из шестерёнки
    import json
    learned = json.load(open(tmp_path / "emails.json", encoding="utf-8"))
    assert learned[sig("mage")]["nick"] == "Отто" and learned[sig("moraine_ba")]["nick"] == "Thyone"
    # второй раз - сразу нужные строки, без перебора
    st["windows"].clear(); st["launched"].clear()
    picks = []
    orig = L.pu_select_row
    L.pu_select_row = lambda ph, i: (picks.append(accounts[i][0]), orig(ph, i))[1]
    assert L.launch_l2m_profile2(raw, ["Отто", "Thyone"], nick_of)
    assert picks == ["mage", "moraine_ba"]


def test_mail_map_from_app_logins(tmp_path, monkeypatch):
    monkeypatch.setattr(Launchers, "_pu_emap_path", lambda self: str(tmp_path / "e.json"))
    L = _launcher(None, lambda: [], [])
    L.accounts = lambda: [{"game": "L2m", "nickname": "Thyone", "login_local": "moraine_ba7o"},
                          {"game": "L2m", "nickname": "Hanniba", "login_local": "hornet1"},
                          {"game": "L2m", "nickname": "06aHa", "login_local": "sh1"},
                          {"game": "L2m", "nickname": "1715", "login_local": "sh2"},
                          {"game": "RF online", "nickname": "Brinisbar", "login_local": "ar5"}]
    em = {}
    L._pu_emap_from_app(em, ["moraine_ba", "ho", "sh", "ar"], ORDER)
    assert em == {"moraine_ba": "Thyone", "ho": "Hanniba"}       # «sh» - два аккаунта, не угадываем; RF не считается


def test_row_signature_real_dialog():
    """Отпечаток строки шестерёнки: разные почты сильно различаются, одна и та же - совпадает и на другом месте."""
    a = np.array(Image.open(os.path.join(D, "gear_dialog.png")).convert("RGB")).astype(np.int16)
    scr = np.zeros((1440, 2560, 3), dtype=np.int16)
    scr[480:1040, 1120:1600] = a
    L = _launcher(Screen(scr), lambda: [], [])
    sig = [L._row_sig(Screen(scr), 1, y) for y in YS]
    assert min(L._sig_dist(sig[i], sig[j]) for i in range(6) for j in range(6) if i != j) > 100
    moved = np.zeros_like(scr)
    moved[480 + 52:1040, 1120:1600] = a[:-52]                 # Purple сдвинул строки на одну вниз
    assert L._sig_dist(sig[0], L._row_sig(Screen(moved), 1, YS[1])) <= 8


def test_ok_swallowed_is_pressed_again_until_gear_closes():
    L = _launcher(None, lambda: [], [])
    oks = []
    L._pu_ok = lambda ph: oks.append(1) or True
    L._pu_gear_open = lambda ph: len(oks) < 2          # первый OK Purple «съел»
    assert L._pu_ok_sure(1) and len(oks) == 2


def test_play_not_pressed_while_gear_stays_open():
    L = _launcher(None, lambda: [], [])
    L._pu_ok = lambda ph: None
    L._pu_gear_open = lambda ph: True
    L.pu_play_ready = lambda ph: (_ for _ in ()).throw(AssertionError("кнопку запуска трогать нельзя"))
    assert L.launch_selected(1, lambda: [], "Thyone") is False


def test_launch_ahead_loads_next_while_previous_is_handled(tmp_path, monkeypatch):
    """launch_ahead = 3: Purple запускает следующих, пока первые грузятся; окна доводятся в порядке запуска,
    до N окон в очереди, ни одно не теряется, связь «строка -> ник» проверяется по заголовку после доводки."""
    accounts = [("sh", "Brinisbar"), ("ho", "Hanniba"), ("ar", "1715"), ("di", "Lakemoredi"), ("fo", "Лушпайка"),
                ("moraine_ba", "Thyone"), ("corgi.yello", "06aHa"), ("mage", "Отто")]
    st = {"sel": "sh", "titles": [], "events": []}
    L = _launcher(None, lambda: [], [])
    L.l2m_order = ORDER
    L.launch_ahead = 3
    L.find_launcher = lambda *a: 1
    L.win = type("W", (), {"rect": staticmethod(lambda h: (726, 349, 1266, 820)), "activate": staticmethod(lambda h: None),
                           "is_min": staticmethod(lambda h: False), "is_max": staticmethod(lambda h: False),
                           "move": staticmethod(lambda *a: None), "exists": staticmethod(lambda h: True)})()
    for k in ("pu_is_profile", "pu_main_running", "pu_panel_open", "pu_open_panel", "_pu_gear", "_pu_close_gear"):
        setattr(L, k, lambda *a: True)
    L.pu_login_prompt = lambda ph: False
    L.grab = lambda: None
    L.log.check_stop = lambda: None
    L.notify = lambda t: None
    monkeypatch.setattr(Launchers, "_pu_emap_path", lambda self: str(tmp_path / "emails.json"))
    L._pu_rows = lambda ph: [(600 + 52 * j, k == st["sel"], "", "sig" + k) for j, (k, _) in enumerate(accounts)]

    def select(ph, i):
        st["sel"] = accounts[i][0]
        return True, len(accounts)
    L.pu_select_row = select
    L._pu_panel_name = lambda ph: dict(accounts)[st["sel"]]
    who = {}

    def launch(ph, raw, nick):
        before = set(raw())
        st["titles"].append("")                      # новое окно грузится - ника в заголовке ещё нет
        who[len(st["titles"]) - 1] = nick
        st["events"].append("launch " + nick)
        L._handover(raw, before)
        return True
    L.launch_selected = launch
    raw = lambda: list(range(len(st["titles"])))
    nick_of = lambda h: st["titles"][h]

    def on_new(h):
        st["events"].append("run " + who[h])
        st["titles"][h] = who[h]                     # дошло до мира - ник появился
    want = ["Отто", "06aHa", "1715", "Лушпайка", "Lakemoredi"]
    assert L.launch_l2m_profile2(raw, want, nick_of, on_new=on_new)
    assert st["events"] == ["launch Отто", "launch 06aHa", "launch 1715", "run Отто", "launch Лушпайка", "run 06aHa",
                            "launch Lakemoredi", "run 1715", "run Лушпайка", "run Lakemoredi"]
    import json
    learned = json.load(open(tmp_path / "emails.json", encoding="utf-8"))
    assert learned["sigmage"]["nick"] == "Отто" and learned["sigdi"]["nick"] == "Lakemoredi"
    assert L._pending is None


def test_purple_profiles_only_from_config():
    """07.12 (шаг 4e): имена профилей и начала почт - только в config.ini [purple] profileN, в коде плагина их нет."""
    import configparser
    import os
    from plugins.launchers.purple.launcher import PurpleMixin, profiles_from_cfg
    assert PurpleMixin.PU_PROFILES == {}
    cfg = configparser.ConfigParser()
    cfg.read_string("[purple]\nswitch_profiles = on\nprofile1 = Alpha, ab\nprofile2 = Beta , cd\nprofile3 = broken\n")
    assert profiles_from_cfg(cfg) == {1: ("Alpha", "ab"), 2: ("Beta", "cd")}
    assert profiles_from_cfg(configparser.ConfigParser()) == {}
    src = open(os.path.join(os.path.dirname(__file__), "..", "plugins", "launchers", "purple", "launcher.py"),
               encoding="utf-8").read()
    assert "PU_PROFILES = {1:" not in src


def _rows_harness(tmp_path, monkeypatch, accounts, names_on_button, running):
    """Шестерёнка из accounts [(метка, ник)]; names_on_button - что читается у кнопки (ник или ""); running - открытые окна."""
    import hashlib
    st = {"sel": accounts[0][0], "windows": list(running), "launched": []}
    L = _launcher(None, lambda: [], [])
    L.l2m_order = ORDER
    L.find_launcher = lambda *a: 1
    L.win = type("W", (), {"rect": staticmethod(lambda h: (726, 349, 1266, 820)), "activate": staticmethod(lambda h: None),
                           "is_min": staticmethod(lambda h: False), "is_max": staticmethod(lambda h: False),
                           "move": staticmethod(lambda *a: None)})()
    for k, v in {"pu_is_profile": lambda ph, n: True, "pu_main_running": lambda ph, raw: True,
                 "pu_login_prompt": lambda ph: False, "pu_state": lambda ph: ("multi", True),
                 "pu_panel_open": lambda ph: True, "pu_open_panel": lambda ph: True, "_pu_gear": lambda ph: True,
                 "_pu_close_gear": lambda ph: True, "grab": lambda: None, "notify": lambda t: None}.items():
        setattr(L, k, v)
    L.log.shot = lambda *a: None
    L.log.check_stop = lambda: None
    monkeypatch.setattr(Launchers, "_pu_emap_path", lambda self: str(tmp_path / "emails.json"))
    sig = lambda k: hashlib.sha384(k.encode()).hexdigest()
    L._pu_rows = lambda ph: [(600 + 52 * j, k == st["sel"], "", sig(k)) for j, (k, _) in enumerate(accounts)]

    def select(ph, i):
        st["sel"] = accounts[i][0]
        return True, len(accounts)
    L.pu_select_row = select
    L._pu_panel_name = lambda ph: names_on_button.get(st["sel"], "")

    def launch(ph, raw, nick):
        st["launched"].append(dict(accounts)[st["sel"]])
        st["windows"].append(dict(accounts)[st["sel"]])
        return True
    L.launch_selected = launch
    raw = lambda: list(range(len(st["windows"])))
    nick_of = lambda h: st["windows"][h]
    return L, st, raw, nick_of


def test_unreadable_unknown_row_not_launched_when_it_may_be_open_account(tmp_path, monkeypatch):
    """07.12 (ваше правило): строка незнакомая, ник у кнопки не читается, а где строка открытого 1715 - неизвестно.
    Это может быть сам 1715 - не запускаем (двойной вход выбил бы окно), ищем дальше."""
    accounts = [("aa", "1715"), ("bb", "Brinisbar")]
    L, st, raw, nick_of = _rows_harness(tmp_path, monkeypatch, accounts, {"aa": "", "bb": "Brinisbar"}, ["1715"])
    assert L.launch_l2m_profile2(raw, ["Brinisbar"], nick_of)
    assert st["launched"] == ["Brinisbar"]


def test_unreadable_unknown_row_launched_when_all_open_accounts_are_elsewhere(tmp_path, monkeypatch):
    """Открытый 1715 прочитан в другой строке - значит незнакомая нечитаемая строка не он, её можно запустить."""
    accounts = [("aa", "1715"), ("bb", "Brinisbar")]
    L, st, raw, nick_of = _rows_harness(tmp_path, monkeypatch, accounts, {"aa": "1715", "bb": ""}, ["1715"])
    import hashlib, json
    sig = lambda k: hashlib.sha384(k.encode()).hexdigest()
    json.dump({sig("aa"): {"nick": "1715", "label": ""}}, open(tmp_path / "emails.json", "w", encoding="utf-8"))
    assert L.launch_l2m_profile2(raw, ["Brinisbar"], nick_of)
    assert st["launched"] == ["Brinisbar"]


def test_purple_memory_files_in_agent_root():
    """07.12: после переноса в плагин память Purple считалась от plugins/launchers - строки забылись."""
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    L = _launcher(None, lambda: [], [])
    assert os.path.normcase(L._pu_emap_path()) == os.path.normcase(os.path.join(root, "purple_accounts.json"))
    assert os.path.normcase(L._pu_rowmap_path()) == os.path.normcase(os.path.join(root, "purple_rows.json"))


def test_ok_unread_esc_is_not_a_choice():
    """09.12 09:22: OK не прочитан, окно закрыто Esc - выбор НЕ применён, это не успех."""
    L = _launcher(None, lambda: [], [])
    L._pu_ok = lambda ph: False
    L._pu_gear_open = lambda ph: True
    assert L._pu_ok_sure(1) is False


def test_ok_pressed_at_last_known_place_when_not_read():
    clicks, frames = [], [[{"text": "OK", "x": 300, "y": 600, "w": 40, "h": 20}], []]
    L = _launcher(None, lambda: frames.pop(0) if frames else [], clicks)
    L.pu_danger = lambda ph: ""
    L._pu_gear_open = lambda ph: True
    L._front = lambda h: True
    L.grab = lambda: type("S", (), {"pil": lambda self, *a: None})()
    assert L._pu_ok(1) and L._pu_ok(1)
    assert len(clicks) == 2 and clicks[0] == clicks[1]          # второй раз - по запомненному месту, без Esc


def _gear_case(tmp_path, monkeypatch, swallow_first=False, emap_seed=None):
    accounts = [("mage", "Отто"), ("fo", "Лушпайка"), ("di", "Lakemoredi"), ("ar", "Thyone"), ("ho", "Hanniba"),
                ("sh", "Brinisbar"), ("mo", "06aHa"), ("co", "1715")]
    st = {"sel": "mo", "windows": ["Отто", "06aHa"], "launched": [], "swallow": swallow_first}
    L = _launcher(None, lambda: [], [])
    L.l2m_order = ORDER
    L.find_launcher = lambda *a: 1
    L.win = type("W", (), {"rect": staticmethod(lambda h: (726, 349, 1266, 820)), "activate": staticmethod(lambda h: None),
                           "is_min": staticmethod(lambda h: False), "is_max": staticmethod(lambda h: False),
                           "move": staticmethod(lambda *a: None)})()
    L.pu_is_profile = lambda ph, n: True
    L.pu_main_running = lambda ph, raw: True
    L.pu_login_prompt = lambda ph: False
    L.pu_state = lambda ph: ("multi", True)
    L.pu_panel_open = lambda ph: True
    L.pu_open_panel = lambda ph: True
    L._pu_gear = lambda ph: True
    L._pu_close_gear = lambda ph: True
    L.grab = lambda: None
    L.log.shot = lambda *a: None
    L.log.check_stop = lambda: None
    L.notify = lambda t: None
    L.say = lambda t: None
    monkeypatch.setattr(Launchers, "_pu_emap_path", lambda self: str(tmp_path / "emails.json"))
    import hashlib
    sig = lambda k: hashlib.sha384(k.encode()).hexdigest()
    if emap_seed:
        import json
        json.dump({sig(k): {"nick": n, "label": ""} for k, n in emap_seed.items()},
                  open(tmp_path / "emails.json", "w", encoding="utf-8"))
    L._pu_rows = lambda ph: [(600 + 52 * j, k == st["sel"], "", sig(k)) for j, (k, _) in enumerate(accounts)]

    def select(ph, i):
        L._pu_changed = True
        if st["swallow"]:
            st["swallow"] = False                                # OK не прочитан, Esc - выбор не применился
            return True, len(accounts)
        st["sel"] = accounts[i][0]
        return True, len(accounts)
    L.pu_select_row = select
    L._pu_panel_name = lambda ph: dict(accounts)[st["sel"]]

    def launch(ph, raw, nick):
        st["launched"].append(nick)
        st["windows"].append(nick)
        return True
    L.launch_selected = launch
    raw = lambda: list(range(len(st["windows"])))
    nick_of = lambda h: st["windows"][h]
    return L, st, raw, nick_of, sig


def test_choice_not_applied_does_not_lose_the_account(tmp_path, monkeypatch):
    """09.12: строку 1715 выбрали, OK не прошёл - кнопка показывала 06aHa. Раньше: «строка 8 - это 06aHa», 1715 не найден."""
    L, st, raw, nick_of, sig = _gear_case(tmp_path, monkeypatch, swallow_first=True, emap_seed={"co": "1715", "mo": "06aHa"})
    assert L.launch_l2m_profile2(raw, ["1715"], nick_of)
    assert st["launched"] == ["1715"]
    import json
    learned = json.load(open(tmp_path / "emails.json", encoding="utf-8"))
    assert learned[sig("co")]["nick"] == "1715"                  # неверный урок не записан


def test_same_nick_in_two_rows_is_rechecked(tmp_path, monkeypatch):
    """Память после 09.12: строки mo и co обе «06aHa» - 1715 всё равно находится и память исправляется."""
    L, st, raw, nick_of, sig = _gear_case(tmp_path, monkeypatch, emap_seed={"co": "06aHa", "mo": "06aHa", "mage": "Отто"})
    assert L.launch_l2m_profile2(raw, ["1715"], nick_of)
    assert st["launched"] == ["1715"]
    import json
    learned = json.load(open(tmp_path / "emails.json", encoding="utf-8"))
    assert learned[sig("co")]["nick"] == "1715"


def test_confirmed_nick_leaves_other_rows():
    """09.12: старый неверный урок держал 06aHa в двух строках - каждый запуск перепроверял обе."""
    import hashlib
    from plugins.launchers.purple.launcher import PurpleMixin
    p = PurpleMixin.__new__(PurpleMixin)
    p._pu_emap_save = lambda e: None
    s7, s8 = (hashlib.sha384(x).hexdigest() for x in (b"row7", b"row8"))
    emap = {s7: {"nick": "06aHa", "label": "a"}, s8: {"nick": "06aHa", "label": "b"}}
    p._emap_store(emap, s7, "06aHa", "a")
    assert list(emap) == [s7]
