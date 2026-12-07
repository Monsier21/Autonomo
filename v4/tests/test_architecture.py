"""Architecture guard: the platform must stay game-agnostic, plugins are isolated, config holds no secrets."""
import ast
import glob
import os
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLATFORM = os.path.join(ROOT, "autonomo")


def _imports(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                yield a.name
        elif isinstance(n, ast.ImportFrom):
            yield ("." * n.level) + (n.module or "")


def test_platform_does_not_import_game_logic():
    bad = []
    for root, _d, files in os.walk(PLATFORM):
        for f in files:
            if f.endswith(".py"):
                p = os.path.join(root, f)
                for m in _imports(p):
                    if m == "core" or m.startswith(("core.", "plugins", "games")):
                        bad.append(f"{os.path.relpath(p, ROOT)} -> {m}")
    assert not bad, "platform imports game logic:\n" + "\n".join(bad)


def test_old_module_names_are_the_same_objects():
    import autonomo.platform.tuning as T
    import core.shared as S
    import core.store as st
    import autonomo.platform.store as st2
    assert S.TUNING is T.TUNING and st is st2


def test_plugin_discovery_isolates_broken_plugin(tmp_path):
    from autonomo.plugins import discover
    good = tmp_path / "good"
    good.mkdir()
    (good / "plugin.py").write_text(textwrap.dedent('''
        from autonomo.contracts import GamePlugin
        class G(GamePlugin):
            id = "good"
            def detect(self, s, w): return None
            def wake(self, c): return True
            def sleep(self, c): return True
            def skills(self): return []
        PLUGIN = G()
    '''), encoding="utf-8")
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "plugin.py").write_text("raise RuntimeError('boom')", encoding="utf-8")
    logs = []
    found = discover([str(tmp_path)], log=lambda m, **k: logs.append(m))
    assert list(found) == ["good"] and any("bad" in m for m in logs)


def test_accounts_config_expands_secrets_from_env(tmp_path, monkeypatch):
    from autonomo.config import load_accounts
    p = tmp_path / "a.yaml"
    p.write_text("games:\n  demo:\n    - nick: P\n      login_email: ${X_MAIL}\n", encoding="utf-8")
    monkeypatch.setenv("X_MAIL", "a@b.c")
    acc = load_accounts(str(p))
    assert acc[0].nick == "P" and acc[0].extra["login_email"] == "a@b.c"


def test_example_config_has_no_real_secrets():
    txt = open(os.path.join(ROOT, "config", "accounts.example.yaml"), encoding="utf-8").read()
    assert "@" not in txt.replace("${", "")  # e-mails only as ${ENV} references


def test_launchers_are_plugins():
    """Лаунчеры - плагины (Netmarble: RF и Vampir, Purple: L2M); core/launchers.py - только общие приёмы."""
    import core.launchers as L
    from plugins.launchers.netmarble.launcher import NETMARBLE_EXE, NetmarbleMixin
    from plugins.launchers.purple.launcher import PurpleMixin
    assert L.NETMARBLE_EXE is NETMARBLE_EXE
    for m in ("launch_rf", "rf_launch_checked", "launch_vampir", "_launch_vampir_named"):
        assert getattr(L.Launchers, m) is getattr(NetmarbleMixin, m)
    for m in ("launch_l2m", "launch_l2m_profile2"):
        assert getattr(L.Launchers, m) is getattr(PurpleMixin, m)
    src = open(L.__file__, encoding="utf-8").read()
    assert "def launch_" not in src


def test_sleep_wake_facade_values_match_old_tables():
    """07.12 фасад 2/6: значения переехали из таблиц Runner.WAKE_SWIPE и Collector.SLEEP в плагины - те же самые."""
    from autonomo.plugins import get
    old_swipe = {"l2m": 0.29, "rf": 0.22, "vampir": 0.22}
    old_sleep = {"rf": ["rf_sleep", "rf_done"], "vampir": ["v_sleep", "economy"], "l2m": []}
    for g in ("l2m", "rf", "vampir"):
        p = get(g)
        assert p.wake_swipe == old_swipe[g]
        assert list(p.sleep_anchors) == old_sleep[g]
    assert get("l2m").sleep_is_dark and not get("rf").sleep_is_dark and not get("vampir").sleep_is_dark
    assert get("vampir").sleep_beats_world and not get("rf").sleep_beats_world
    assert not get("l2m").unknown_state_runs_client and get("rf").unknown_state_runs_client
    import core.cycle as CY
    import core.collector as CO
    src = open(CY.__file__, encoding="utf-8").read() + open(CO.__file__, encoding="utf-8").read()
    assert "WAKE_SWIPE" not in src and "SLEEP = {" not in src


def test_window_state_facade_matches_old_tables():
    """07.12 фасад 5/6: таблицы экранов (GOOD/BAD, тексты, объяснения WHY) переехали из Runner в плагины - те же."""
    import json
    from autonomo.plugins import get
    old = json.load(open(os.path.join(os.path.dirname(__file__), "data", "autonomo_old_state_tables.json"), encoding="utf-8"))
    why = {}
    for g in ("l2m", "rf", "vampir"):
        p = get(g)
        assert list(p.good_screens) == old["GOOD"][g] and list(p.bad_screens) == old["BAD"][g]
        assert list(p.good_text) == old["GOOD_TEXT"][g] and list(p.bad_text) == old["BAD_TEXT"][g]
        why.update(p.why)
    assert why == old["WHY"]
    assert {g: get(g).short for g in ("l2m", "rf", "vampir")} == {"rf": "RF", "vampir": "Vampir", "l2m": "L2M"}
    assert get("vampir").nick_from_title("VAMPIR - Hanniba") == "Hanniba"
    assert get("l2m").nick_from_title("Lineage2M l Thyone") == "Thyone"
    assert get("rf").nick_from_title("RF ONLINE NEXT") is None


def test_no_game_branches_in_common_code():
    """07.12: в общем коде (collector.py, cycle.py, routine.py) нет развилок «если игра такая-то» - всё через плагины."""
    import re
    for rel in ("core/collector.py", "core/cycle.py", "core/routine.py"):
        src = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        bad = re.findall(r'(?:g|kind|game)\s*(?:==|!=)\s*"(?:l2m|rf|vampir)"|(?:g|kind)\s+in\s+\("(?:l2m|rf|vampir)"', src)
        assert not bad, f"{rel}: {bad}"


def test_games_are_plugin_folders():
    """07.12: игра = папка plugins/<игра> (layout.yaml + game.yaml + plugin.py); в core нет таблиц по играм."""
    import re
    from core import layout
    assert layout.GAMES == ("rf", "vampir", "l2m")
    for g in layout.GAMES:
        for f in ("layout.yaml", "game.yaml", "plugin.py"):
            assert os.path.isfile(os.path.join(ROOT, "plugins", g, f)), (g, f)
    for rel in ("core/layout.py", "core/collector_common.py"):
        src = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        assert not re.search(r'"(?:l2m|rf|vampir)"', src), rel
    assert not os.path.isdir(os.path.join(ROOT, "games"))


# 07.12: общий код не знает названий игр. Исключения - явно: тонкие прокладки-шимы (старые имена модулей, их тела
# в plugins/<игра>), сборка классов Collector/Runner из миксинов плагинов и ключ секции config.ini [l2m] order.
_NAME_EXEMPT = {
    "core/col_l2m.py", "core/col_rf.py", "core/col_vampir.py", "core/guide.py", "core/itemcat.py",
    "core/l2m_diamonds.py", "core/rf_calendar.py", "core/vdigits.py", "core/crew.py",
}
_MIXIN_FILES = {"core/collector.py", "core/cycle.py"}      # только импорт миксинов plugins.<игра>.*
_CONFIG_KEY_FILES = {"core/cycle.py"}                      # [l2m] order, [purple] - имена в config.ini и тексте предупреждения


def test_no_game_names_in_common_code():
    """07.12: в core/, autonomo/ и agent.py нет названий игр в коде (строки, импорты) - только через плагины."""
    import ast
    import re
    rx = re.compile(r"\b(rf|vampir|l2m|RF|Vampir|L2M|Lineage2M|RF Online)\b")
    files = glob.glob(os.path.join(ROOT, "core", "*.py")) + glob.glob(os.path.join(ROOT, "autonomo", "**", "*.py"), recursive=True)
    files.append(os.path.join(ROOT, "agent.py"))
    bad = []
    for f in files:
        rel = os.path.relpath(f, ROOT).replace("\\", "/")
        if rel in _NAME_EXEMPT:
            continue
        tree = ast.parse(open(f, encoding="utf-8").read())
        docs = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body \
                    and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant):
                docs.add(id(n.body[0].value))
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and rx.search(n.value):
                if rel in _CONFIG_KEY_FILES:
                    continue
                bad.append((rel, n.lineno, n.value[:40]))
            if isinstance(n, ast.ImportFrom) and n.module and re.match(r"plugins\.(rf|vampir|l2m)", n.module) \
                    and rel not in _MIXIN_FILES:
                bad.append((rel, n.lineno, n.module))
    assert not bad, bad


def test_app_copy_has_no_secrets_or_personal_data():
    """07.12: v4/app - публичная копия исходников приложения: ни .env, ни дампов базы, ни .bak, ни ников."""
    app = os.path.join(ROOT, "app")
    if not os.path.isdir(app):
        return
    bad = []
    # the app now runs from here, so git-ignored runtime files (.env, dumps) exist; only what git tracks is published
    import subprocess
    tracked = subprocess.check_output(["git", "ls-files", "app"], cwd=ROOT, text=True).split("\n")
    for rel in filter(None, tracked):
        root, f = os.path.split(os.path.join(ROOT, rel))
        for _ in (0,):
            p = os.path.join(root, f)
            if f == ".env" or ".bak" in f or (f.endswith(".sql") and f != "init.sql"):
                bad.append(p)
            elif f.endswith((".js", ".jsx", ".json", ".md", ".yml", ".sql", ".sh", ".html", ".css")):
                try:
                    txt = open(p, encoding="utf-8").read()
                except (OSError, UnicodeDecodeError):
                    continue
                if any(w in txt for w in ("Мұха", "Муха", "vladi", "Skopenko", "@gmail", "monsier")):
                    bad.append(p)
    assert not bad, bad


def test_no_cyrillic_in_comments_and_docstrings():
    """Comments and docstrings are English; Russian is allowed only inside quotes (game text the code recognises)."""
    import ast, io, re, tokenize
    quoted = re.compile(r'"[^"\n]*"|«[^»\n]*»|\'[^\'\n]*\'')
    cyr = re.compile("[а-яёА-ЯЁ]")
    bad = []
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    files = ["agent.py"] + [f for d in ("core", "autonomo", "plugins")
                            for f in glob.glob(os.path.join(root, d, "**", "*.py"), recursive=True)]
    for f in files:
        p = f if os.path.isabs(f) else os.path.join(root, f)
        src = open(p, encoding="utf-8").read()
        texts = []
        for t in tokenize.generate_tokens(io.StringIO(src).readline):
            if t.type == tokenize.COMMENT:
                texts.append((t.start[0], t.string))
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                ds = ast.get_docstring(n, clean=False)
                if ds:
                    texts.append((getattr(n, "lineno", 1), ds))
        for ln, tx in texts:
            if cyr.search(quoted.sub("", tx)):
                bad.append(f"{os.path.relpath(p, root)}:{ln}")
    assert not bad, "Cyrillic in comments/docstrings: " + ", ".join(bad[:15])
