import json
import os
import types

from core import deploy as D


def mk(tmp_path, monkeypatch, healthy=True, build_ok=True, precheck=True, idle=True):
    base, app = tmp_path / "v3", tmp_path / "gt"
    for p in (base, app / "backend" / "src", app / "frontend" / "src"):
        p.mkdir(parents=True)
    (app / "backend" / "src" / "index.js").write_text("new")
    (app / "frontend" / "src" / "App.jsx").write_text("ui")
    st = {"notes": [], "quit": 0, "dc": [], "popen": [], "health": healthy}
    dep = D.Deployer(str(base), str(app), lambda *a, **k: None, st["notes"].append, lambda: idle,
                     lambda: st.__setitem__("quit", st["quit"] + 1))
    dep.wait = lambda check, sec: check()
    dep.front_works = lambda: True
    dep.dc_raw = lambda cmd, env=None: st.setdefault("raw", []).append(cmd) or types.SimpleNamespace(stdout="Total reclaimed space: 1.2GB")
    monkeypatch.setattr(D, "http_ok", lambda url, **k: st["health"] if "4000" in url else True)

    def dc(*args, timeout=0, env=None):
        st["dc"].append(args)
        if args[:1] == ("restart",):
            heal = st.get("heal_on")
            st["health"] = True if heal is None else (app / "backend" / "src" / "index.js").read_text() == heal
        if args[:3] == ("exec", "-T", "backup") and not st.get("db_fail"):
            name = args[-1].split("/backups/")[1]
            os.makedirs(app / "backups", exist_ok=True)
            (app / "backups" / name).write_text("x" * 2000)
        if args[0] == "build" and st.get("creds_fail") and not env:
            return types.SimpleNamespace(returncode=1, stdout="", stderr="error getting credentials - err: exit status 1")
        st.setdefault("envs", []).append(bool(env))
        return types.SimpleNamespace(returncode=0 if build_ok or args[0] != "build" else 1, stdout="", stderr="ERROR x")
    dep.dc = dc
    dep.agent_precheck = lambda: (precheck, ["SyntaxError"])
    monkeypatch.setattr(D.subprocess, "Popen", lambda *a, **k: st["popen"].append(a))
    monkeypatch.setattr(D.time, "sleep", lambda s: None)
    return dep, st, app


def test_waits_until_idle(tmp_path, monkeypatch):
    dep, st, _ = mk(tmp_path, monkeypatch, idle=False)
    dep.request(reason="t")
    assert not dep.tick() and dep.pending()


def test_all_ok_snapshots_and_restarts(tmp_path, monkeypatch):
    dep, st, app = mk(tmp_path, monkeypatch)
    dep.request(reason="табло")
    assert dep.tick()
    assert not dep.pending()                                   # запрос не выполнится второй раз
    assert ("build", "frontend") in st["dc"] and ("up", "-d", "--no-deps", "frontend") in st["dc"]
    assert open(os.path.join(dep.good_back, "index.js")).read() == "new"
    assert os.path.exists(os.path.join(dep.good_front, "App.jsx"))
    assert st["popen"] and st["quit"] == 1
    assert "сервер ✓" in st["notes"][0] and "приложение ✓" in st["notes"][0]


def test_broken_backend_rolls_back_and_keeps_agent(tmp_path, monkeypatch):
    dep, st, app = mk(tmp_path, monkeypatch)
    os.makedirs(dep.good_back)
    open(os.path.join(dep.good_back, "index.js"), "w").write("old good")
    st["health"] = False
    st["heal_on"] = "old good"                                 # новый код сломан даже после перезапуска
    dep.request(backend=True, frontend=False, agent=True)
    dep.tick()
    assert (app / "backend" / "src" / "index.js").read_text() == "old good"
    assert ("restart", "backend") in st["dc"]
    assert st["quit"] == 0 and not st["popen"]                  # при упавшем сервере агента не трогаем
    assert "вернул прошлую рабочую версию" in st["notes"][0]


def test_failed_build_keeps_old_app(tmp_path, monkeypatch):
    dep, st, _ = mk(tmp_path, monkeypatch, build_ok=False)
    dep.request(backend=False, frontend=True, agent=False)
    dep.tick()
    assert "сборка не удалась, работает прежняя версия" in st["notes"][0]
    assert not os.path.exists(dep.good_front)


def test_broken_agent_code_not_restarted(tmp_path, monkeypatch):
    dep, st, _ = mk(tmp_path, monkeypatch, precheck=False)
    dep.request(backend=False, frontend=False, agent=True)
    dep.tick()
    assert st["quit"] == 0 and "агент ✗" in st["notes"][0]


def test_request_file_only_flags(tmp_path, monkeypatch):
    dep, st, _ = mk(tmp_path, monkeypatch)
    with open(dep.req_path, "w") as f:
        json.dump({"backend": True, "cmd": "rm -rf /", "reason": "x"}, f)
    assert set(dep.pending()) == {"backend", "frontend", "agent", "reason"}


def test_snapshot_code_only(tmp_path):  # config.ini теперь входит в версию (откат только если агент не поднялся)
    base = tmp_path / "v3"
    (base / "core").mkdir(parents=True)
    (base / "plugins" / "l2m").mkdir(parents=True)      # 07.12: описание игры - plugins/<игра>/game.yaml
    (base / "agent.py").write_text("a")
    (base / "config.ini").write_text("secret")
    (base / "core" / "x.py").write_text("x")
    (base / "plugins" / "l2m" / "game.yaml").write_text("y")
    D.snapshot_code(str(base), str(tmp_path / "good"))
    got = sorted(os.path.relpath(os.path.join(r, f), tmp_path / "good") for r, _, fs in os.walk(tmp_path / "good") for f in fs)
    assert got == ["agent.py", "config.ini", os.path.join("core", "x.py"), os.path.join("plugins", "l2m", "game.yaml")]


def test_credentials_error_retries_without_windows_store(tmp_path, monkeypatch):
    dep, st, _ = mk(tmp_path, monkeypatch)
    st["creds_fail"] = True
    monkeypatch.setattr(D.os.path, "expanduser", lambda p: str(tmp_path / "home"))
    dep.request(backend=False, frontend=True, agent=False)
    dep.tick()
    assert "приложение ✓" in st["notes"][0]
    cfg = json.load(open(os.path.join(dep.dir, "docker", "config.json")))
    assert cfg["credsStore"] == "agentnone" and cfg["auths"] == {} and cfg["cliPluginsExtraDirs"]
    bat = open(os.path.join(dep.dir, "docker", "docker-credential-agentnone.bat")).read()
    assert 'if "%1"=="get"' in bat and "credentials not found" in bat


def test_versions_keep_5_and_change_list(tmp_path, monkeypatch):
    dep, st, app = mk(tmp_path, monkeypatch)
    for i in range(7):
        (app / "backend" / "src" / "index.js").write_text(f"v{i}")
        monkeypatch.setattr(D.time, "strftime", lambda f, i=i: f"20261128-1000{i:02d}")
        dep.request(backend=True, frontend=False, agent=False)
        dep.tick()
    vers = sorted(os.listdir(dep.versions))
    assert len(vers) == 5 and vers[-1].endswith("06")
    assert "• сервер: index.js" in st["notes"][-1]


def test_key_endpoint_broken_rolls_back(tmp_path, monkeypatch):
    dep, st, app = mk(tmp_path, monkeypatch)
    os.makedirs(dep.good_back)
    open(os.path.join(dep.good_back, "index.js"), "w").write("old good")
    dep.token = "t"
    calls = {"n": 0}

    def api_ok(path):
        calls["n"] += 1
        return path != "/api/agent/scoreboard" or (app / "backend" / "src" / "index.js").read_text() == "old good"
    dep.api_ok = api_ok
    dep.request(backend=True, frontend=False, agent=False)
    dep.tick()
    assert (app / "backend" / "src" / "index.js").read_text() == "old good"
    assert "сломаны: scoreboard" in st["notes"][0]


def test_prune_after_build(tmp_path, monkeypatch):
    dep, st, _ = mk(tmp_path, monkeypatch)
    dep.request(backend=False, frontend=True, agent=False)
    dep.tick()
    assert ["docker", "image", "prune", "-f"] in st["raw"]


def test_staged_backend_backup_then_replace(tmp_path, monkeypatch):
    dep, st, app = mk(tmp_path, monkeypatch)
    src = app / "backend" / "src"
    (src / ".next.index.js").write_text("staged")
    dep.request(backend=True, frontend=False, agent=False)
    dep.tick()
    assert (src / "index.js").read_text() == "staged" and not (src / ".next.index.js").exists()
    assert any(f.startswith("predeploy_") for f in os.listdir(app / "backups"))
    assert "копия базы перед правкой: predeploy_" in st["notes"][0]


def test_staged_not_applied_without_db_copy(tmp_path, monkeypatch):
    dep, st, app = mk(tmp_path, monkeypatch)
    st["db_fail"] = True
    src = app / "backend" / "src"
    (src / ".next.index.js").write_text("staged")
    dep.request(backend=True, frontend=False, agent=True)
    dep.tick()
    assert (src / "index.js").read_text() == "new" and (src / ".next.index.js").exists()
    assert "копия базы не снялась" in st["notes"][0] and st["quit"] == 0


def test_edit_lock_holds_deploy(tmp_path, monkeypatch):
    dep, st, _ = mk(tmp_path, monkeypatch)
    with open(os.path.join(dep.dir, "editing.json"), "w") as f:
        json.dump({"until": D.time.time() + 600}, f)
    dep.request(reason="t")
    assert not dep.tick() and dep.pending()
    with open(os.path.join(dep.dir, "editing.json"), "w") as f:
        json.dump({"until": 0}, f)
    assert dep.tick()


def test_version_has_anchors_and_config(tmp_path):
    base = tmp_path / "v3"
    (base / "plugins" / "l2m" / "anchors").mkdir(parents=True)
    (base / "plugins" / "l2m" / "anchors" / "l2m_done.png").write_bytes(b"png")
    (base / "plugins" / "l2m" / "anchors" / "anchors.ini").write_text("i")
    (base / "config.ini").write_text("c")
    got = sorted(f.replace(os.sep, "/") for f in D.code_files(str(base)))
    assert got == ["config.ini", "plugins/l2m/anchors/anchors.ini", "plugins/l2m/anchors/l2m_done.png"]


def test_changed_backend_is_restarted(tmp_path, monkeypatch):
    dep, st, app = mk(tmp_path, monkeypatch)
    os.makedirs(dep.good_back)
    open(os.path.join(dep.good_back, "index.js"), "w").write("old")
    dep.request(backend=True, frontend=False, agent=False)
    dep.tick()
    assert ("restart", "backend") in st["dc"] and "сервер ✓" in st["notes"][0]
    st["dc"].clear()
    dep.request(backend=True, frontend=False, agent=False)      # ничего не менялось - сервер не трогаем
    dep.tick()
    assert ("restart", "backend") not in st["dc"]
