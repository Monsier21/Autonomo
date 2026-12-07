"""Architecture guard: the platform must stay game-agnostic, plugins are isolated, config holds no secrets."""
import ast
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
