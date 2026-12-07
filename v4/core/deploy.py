"""Деплоер: безопасное применение обновлений без ручных команд.

Запрос - файл deploy_request.json ({"backend": true, "frontend": true, "agent": true, "reason": "..."}) или пункт
трея. Берётся только когда агент свободен (нет прогона и очереди). Команды - только фиксированные (docker compose
для двух сервисов, перезапуск самого агента); из файла читаются лишь флажки, никаких команд.
  * сервер (node --watch сам подхватывает правки): проверка здоровья; не отвечает - возврат последней рабочей
    копии backend/src и повторная проверка;
  * приложение: docker compose up -d --build frontend (сломалась сборка - старая версия продолжает работать) и
    проверка страницы;
  * агент: проверка импорта новым питоном -> restart.py перезапускает; новый не поднялся за 2 мин -
    restart.py возвращает последнюю рабочую копию кода и запускает её.
Рабочие копии обновляются только после успешной проверки. База данных и config.ini не трогаются никогда."""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

from . import safedel

NOWIN = 0x08000000                      # CREATE_NO_WINDOW
CODE_GLOBS = (("", (".py",)), ("core", (".py",)), ("games", (".yaml", ".yml")))   # код агента
ANCHOR_EXT = (".png", ".ini")              # якоря игр (anchors/<игра>/...) - тоже часть версии
TOP_FILES = ("config.ini",)                # настройки: откатываются только если новый агент не поднялся


def http_ok(url, timeout=5, below=500):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status < below
    except urllib.error.HTTPError as e:
        return e.code < below
    except Exception:
        return False


def copy_tree(src, dst, skip=("node_modules", "dist", "__pycache__")):
    if os.path.isdir(dst):
        safedel.remove_tree(dst, os.path.dirname(os.path.abspath(dst)), "копия кода перед обновлением")
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*skip, "*.bak*"))


KEEP = 5                                 # сколько прошлых рабочих версий хранить для отката


def changed_files(cur, good, skip=("node_modules", "dist", "__pycache__")):
    """Что изменилось с прошлой рабочей версии: новые и изменённые файлы (для сообщения об обновлении)."""
    out = []
    for root, dirs, files in os.walk(cur):
        dirs[:] = [d for d in dirs if d not in skip]
        for f in files:
            if ".bak" in f or f.startswith("."):
                continue
            p = os.path.join(root, f)
            rel = os.path.relpath(p, cur)
            q = os.path.join(good, rel)
            try:
                if not os.path.exists(q) or open(p, "rb").read() != open(q, "rb").read():
                    out.append(rel.replace(os.sep, "/"))
            except OSError:
                pass
    return sorted(out)


def archive(src, versions_dir, name, keep=KEEP):
    """Копия рабочей версии в versions/<время>/<name>; старше последних keep - удаляются."""
    ts = time.strftime("%Y%m%d-%H%M%S")
    dst = os.path.join(versions_dir, ts, name)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    copy_tree(src, dst)
    olds = sorted(d for d in os.listdir(versions_dir) if os.path.isdir(os.path.join(versions_dir, d, name)))
    for d in olds[:-keep]:
        safedel.remove_tree(os.path.join(versions_dir, d, name), versions_dir, "версия старше последних пяти", ignore_errors=True)
        try:
            safedel.remove_empty_dir(os.path.join(versions_dir, d), versions_dir, "пустая папка версии")
        except OSError:
            pass
    return dst


def restore_tree(src, dst):
    """Вернуть файлы из рабочей копии поверх (лишние новые файлы не удаляем - только возвращаем старые)."""
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        os.makedirs(os.path.join(dst, rel), exist_ok=True)
        for f in files:
            shutil.copy2(os.path.join(root, f), os.path.join(dst, rel, f))


def code_files(base):
    for sub, exts in CODE_GLOBS:
        d = os.path.join(base, sub)
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.endswith(exts) and os.path.isfile(os.path.join(d, f)):
                    yield os.path.join(sub, f) if sub else f
    for top, exts in (("autonomo", (".py",)), ("plugins", (".py", ".json", ".yaml", ".yml"))):   # Autonomo: платформа и плагины
        for root, dirs, files in os.walk(os.path.join(base, top)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in files:
                if f.endswith(exts):
                    yield os.path.relpath(os.path.join(root, f), base)
    for f in TOP_FILES:
        if os.path.isfile(os.path.join(base, f)):
            yield f
    a = os.path.join(base, "anchors")
    for root, _dirs, files in os.walk(a):
        for f in files:
            if f.endswith(ANCHOR_EXT):
                yield os.path.relpath(os.path.join(root, f), base)


def snapshot_code(base, dst):
    tmp = dst + ".tmp"
    if os.path.isdir(tmp):
        safedel.remove_tree(tmp, os.path.dirname(os.path.abspath(tmp)), "недоделанный снимок кода")
    for rel in code_files(base):
        os.makedirs(os.path.dirname(os.path.join(tmp, rel)), exist_ok=True)
        shutil.copy2(os.path.join(base, rel), os.path.join(tmp, rel))
    if os.path.isdir(dst):
        safedel.remove_tree(dst, os.path.dirname(os.path.abspath(dst)), "прежний снимок кода")
    os.replace(tmp, dst)


class Deployer:
    def __init__(self, base, app_dir, log, notify, idle, quit_agent, backend_url="http://localhost:4000",
                 front_url="http://localhost:5173/", token=""):
        self.base, self.app_dir, self.log, self.notify = base, app_dir, log, notify
        self.idle, self.quit_agent = idle, quit_agent
        self.backend_url, self.front_url = backend_url.rstrip("/"), front_url
        self.dir = os.path.join(base, ".deploy")
        os.makedirs(self.dir, exist_ok=True)
        self.req_path = os.path.join(base, "deploy_request.json")
        self.good_back = os.path.join(app_dir, "backups", "deploy_good", "backend_src")
        self.good_front = os.path.join(app_dir, "backups", "deploy_good", "frontend_src")
        self.good_agent = os.path.join(self.dir, "agent_good")
        self.versions = os.path.join(app_dir, "backups", "deploy_good", "versions")
        self.agent_versions = os.path.join(self.dir, "agent_versions")
        self.token = token
        self.changes = []
        self.busy = False

    # ---------- запрос ----------
    def request(self, backend=True, frontend=True, agent=True, reason="из трея"):
        with open(self.req_path, "w", encoding="utf-8") as f:
            json.dump({"backend": backend, "frontend": frontend, "agent": agent, "reason": reason}, f, ensure_ascii=False)

    def pending(self):
        try:
            with open(self.req_path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return None
        return {k: bool(d.get(k)) for k in ("backend", "frontend", "agent")} | {"reason": str(d.get("reason", ""))[:120]}

    def editing(self):
        """Claude сейчас правит файлы (devtools/edit_lock.py on): обновление ждёт, чтобы не взять полуготовое."""
        try:
            with open(os.path.join(self.dir, "editing.json"), encoding="utf-8") as f:
                return float(json.load(f).get("until", 0)) > time.time()
        except (OSError, ValueError):
            return False

    def tick(self):
        if getattr(self, "deferred", False) and not self.busy and self.idle():
            self.deferred = False                    # отложенный перезапуск: задача закончилась
            self.log("деплой: задача закончилась - перезапускаю агента с обновлением")
            self.busy = True
            try:
                self.restart_agent()
                time.sleep(1)
                self.quit_agent()
            except Exception as e:
                self.busy = False
                self.log(f"деплой: отложенный перезапуск не удался {e!r}", level="error")
            return True
        req = self.pending()
        if not req or self.busy or not self.idle():
            return False
        if self.editing():
            if not getattr(self, "_told_lock", False):
                self._told_lock = True
                self.log("деплой: Claude ещё правит файлы - обновление подождёт")
            return False
        self._told_lock = False
        self.busy = True
        try:
            os.replace(self.req_path, os.path.join(self.dir, "last_request.json"))   # не выполнять дважды
            try:
                self.run(req)
            except Exception as e:
                self.log(f"деплой: прерван ошибкой {e!r}", level="error")
                self.notify(f"⚠️ Обновление прервано: {e!r}"[:300] + "\nНичего не перезапущено, работает прежняя версия.")
        finally:
            self.busy = False
        return True

    # ---------- выполнение ----------
    def dc(self, *args, timeout=600, env=None):
        return subprocess.run(["docker", "compose", *args], cwd=self.app_dir, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, creationflags=NOWIN, env=env)

    def clean_docker_env(self):
        """Конфиг docker без хранилища паролей Windows: агент запущен не в той сессии входа, и docker не может
        достать учётные данные («A specified logon session does not exist»). Публичным образам они не нужны."""
        src = os.path.join(os.path.expanduser("~"), ".docker", "config.json")
        try:
            with open(src, encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            cfg = {}
        for k in ("credsStore", "credHelpers", "currentContext"):
            cfg.pop(k, None)
        # Без credsStore docker на Windows сам берёт хранилище Windows (wincred) - а оно в этой сессии недоступно.
        # Свой пустой помощник: на любой вопрос «учётных данных нет» -> публичные образы качаются анонимно.
        cfg["credsStore"] = "agentnone"
        cfg["auths"] = {}
        plug = os.path.join(os.path.expanduser("~"), ".docker", "cli-plugins")
        cfg["cliPluginsExtraDirs"] = [plug, r"C:\Program Files\Docker\cli-plugins", r"C:\Program Files\Docker\Docker\resources\cli-plugins"]
        d = os.path.join(self.dir, "docker")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        with open(os.path.join(d, "docker-credential-agentnone.bat"), "w", encoding="ascii") as f:
            f.write("@echo off\r\n"
                    "if \"%1\"==\"list\" (echo {}& exit /b 0)\r\n"
                    "if \"%1\"==\"get\" (echo credentials not found in native keychain& exit /b 1)\r\n"
                    "exit /b 0\r\n")
        env = dict(os.environ)
        env["DOCKER_CONFIG"] = d
        env["PATH"] = d + os.pathsep + env.get("PATH", "")
        return env

    def build_front(self, env=None):
        """Собрать только приложение и пересоздать только его контейнер (сервер и база не трогаются)."""
        r = self.dc("build", "frontend", timeout=900, env=env)
        if r.returncode != 0:
            return r
        return self.dc("up", "-d", "--no-deps", "frontend", timeout=300, env=env)

    def wait(self, check, sec):
        t0 = time.time()
        while time.time() - t0 < sec:
            if check():
                return True
            time.sleep(3)
        return False

    KEY_API = ["/api/agent/accounts", "/api/agent/scoreboard", "/api/agent/diamond-totals", "/api/agent/digest"]

    def api_ok(self, path):
        """Адрес агента отвечает 200 и настоящим JSON (а не только «сервер жив»)."""
        try:
            req = urllib.request.Request(self.backend_url + path, headers={"X-Diamonds-Token": self.token})
            with urllib.request.urlopen(req, timeout=10) as r:
                json.loads(r.read().decode("utf-8"))
                return r.status == 200
        except Exception:
            return False

    def backend_works(self):
        if not http_ok(self.backend_url + "/api/settings"):
            return False, "не отвечает"
        if not self.token:
            return True, ""
        bad = [p for p in self.KEY_API if not self.api_ok(p)]
        return (not bad), ("сломаны: " + ", ".join(p.rsplit("/", 1)[-1] for p in bad)) if bad else ""

    def front_works(self):
        """Главная страница открывается И её основной скрипт загружается (иначе в браузере белый экран)."""
        try:
            with urllib.request.urlopen(self.front_url, timeout=10) as r:
                html = r.read().decode("utf-8", "replace")
        except Exception:
            return False
        import re as _re
        js = _re.findall(r'src="(/assets/[^"]+\.js)"', html)
        if not js:
            return False
        try:
            with urllib.request.urlopen(self.front_url.rstrip("/") + js[0], timeout=15) as r:
                return r.status == 200 and len(r.read()) > 10000
        except Exception:
            return False

    def db_backup(self):
        """Копия базы перед правками сервера (через контейнер резервных копий). Хранятся последние 5."""
        ts = time.strftime("%Y%m%d_%H%M%S")
        name = f"predeploy_{ts}.sql"
        r = self.dc("exec", "-T", "backup", "sh", "-c",
                    f'pg_dump -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -F p -f /backups/{name}', timeout=300)
        path = os.path.join(self.app_dir, "backups", name)
        if r.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) < 1000:
            return None, ((r.stderr or r.stdout or "").strip().splitlines() or ["?"])[-1][:200]
        olds = sorted(f for f in os.listdir(os.path.join(self.app_dir, "backups")) if f.startswith("predeploy_"))
        for f in olds[:-KEEP]:
            try:
                safedel.remove_file(os.path.join(self.app_dir, "backups", f), os.path.join(self.app_dir, "backups"),
                                    "копия базы перед обновлением старше последних пяти")
            except OSError:
                pass
        return name, ""

    def apply_staged(self, src):
        """Правки сервера, подготовленные Claude (.next.<файл> рядом с файлом, уже проверены): снять копию базы,
        проверить ещё раз в контейнере сервера и только потом подменить файл одним переименованием."""
        staged = sorted(f for f in os.listdir(src) if f.startswith(".next."))
        if not staged:
            return True, ""
        name, err = self.db_backup()
        if not name:
            self.log(f"деплой: копия базы не снялась ({err}) - правки сервера не применяю", level="error")
            return False, "копия базы не снялась, правки не применены"
        for f in staged:
            if f.endswith(".js"):
                r = self.dc("exec", "-T", "backend", "node", "--check", "src/" + f, timeout=60)
                if r.returncode != 0:
                    self.log(f"деплой: {f} не прошёл проверку:\n{(r.stderr or '')[-600:]}", level="error")
                    return False, f"{f[6:]} с ошибкой, не применён"
        for f in staged:
            os.replace(os.path.join(src, f), os.path.join(src, f[6:]))
        self.db_copy = name
        return True, ""

    def backend(self):
        st = {"why": ""}
        src = os.path.join(self.app_dir, "backend", "src")
        self.db_copy = ""
        ok_staged, why = self.apply_staged(src)
        if not ok_staged:
            return f"сервер ✗ - {why} (работает прежняя версия)"
        # node --watch в Docker на Windows изменений файлов НЕ видит - новый код сервера начинает работать только
        # после перезапуска контейнера. Перезапускаем, только если файлы сервера правда изменились.
        changed = (changed_files(src, self.good_back) if os.path.isdir(self.good_back) else ["?"])
        if changed:
            self.log(f"деплой: перезапускаю сервер (изменено: {', '.join(changed[:5])})")
            self.dc("restart", "backend", timeout=180)

        def ok():
            good, st["why"] = self.backend_works()
            return good
        if self.wait(ok, 45):
            ch = changed_files(src, self.good_back) if os.path.isdir(self.good_back) else []
            if ch or not os.path.isdir(self.good_back):
                self.changes += ["сервер: " + f for f in ch]
                copy_tree(src, self.good_back)
                archive(self.good_back, self.versions, "backend_src")
            return "сервер ✓" + (f" (копия базы перед правкой: {self.db_copy})" if self.db_copy else "")
        why = st["why"] or "не работает"
        self.log(f"деплой: сервер после правок - {why}", level="error")
        if os.path.isdir(self.good_back):
            restore_tree(self.good_back, os.path.join(self.app_dir, "backend", "src"))
            self.dc("restart", "backend", timeout=120)
            back = self.wait(ok, 60)
            self.log(f"деплой: возвращена рабочая копия сервера - {'отвечает' if back else 'всё ещё не отвечает'}",
                     level="warn" if back else "error")
            return (f"сервер ✗ ({why}) - вернул прошлую рабочую версию" + ("" if back else ", но он всё ещё не работает")
                    + (f"; база до правки - backups\\{self.db_copy}" if self.db_copy else ""))
        return f"сервер ✗ ({why}), рабочей копии для отката ещё нет"

    def frontend(self):
        self.log("деплой: собираю приложение (docker compose build frontend)")
        env = None
        try:
            r = self.build_front()
            creds = lambda x: "credentials" in ((x.stderr or "") + (x.stdout or "")).lower()
            if r.returncode != 0 and creds(r):
                self.log("деплой: docker не достал учётные данные Windows - собираю без них", level="warn")
                env = self.clean_docker_env()
                r = self.build_front(env)
                if r.returncode != 0 and creds(r):
                    # BuildKit всё равно ходит в Docker Hub за паролем; классическая сборка берёт образы node/nginx,
                    # уже скачанные на ПК, и пароль ей не нужен
                    self.log("деплой: собираю классическим способом (DOCKER_BUILDKIT=0)", level="warn")
                    env = dict(env, DOCKER_BUILDKIT="0", COMPOSE_DOCKER_CLI_BUILD="0")
                    r = self.build_front(env)
        except subprocess.TimeoutExpired:
            return "приложение ✗ - сборка дольше 15 мин, прервал (работает прежняя версия)"
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or "").strip().splitlines()[-6:]
            self.log("деплой: сборка приложения не удалась:\n" + "\n".join(tail), level="error")
            return "приложение ✗ - сборка не удалась, работает прежняя версия (подробности в журнале)"
        if not self.wait(self.front_works, 90):
            return "приложение ⚠️ - собрано, но страница или её скрипт не загружаются"
        src = os.path.join(self.app_dir, "frontend", "src")
        self.changes += ["приложение: " + f for f in (changed_files(src, self.good_front) if os.path.isdir(self.good_front) else [])]
        copy_tree(src, self.good_front)
        archive(self.good_front, self.versions, "frontend_src")
        self.prune(env)
        return "приложение ✓"

    def prune(self, env=None):
        """После сборки - удалить образы и кэш сборки, которые больше ничем не используются (не трогает работающие)."""
        try:
            a = self.dc_raw(["docker", "image", "prune", "-f"], env)
            b = self.dc_raw(["docker", "builder", "prune", "-f", "--filter", "until=168h"], env)
            freed = [l.split(":", 1)[1].strip() for r in (a, b) for l in (r.stdout or "").splitlines()
                     if l.lower().startswith("total reclaimed space")]
            if freed:
                self.log("деплой: очистка Docker - освобождено " + " + ".join(freed))
        except Exception as e:
            self.log(f"деплой: очистка Docker не удалась ({e!r})", level="warn")

    def dc_raw(self, cmd, env=None):
        return subprocess.run(cmd, cwd=self.app_dir, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=300, creationflags=NOWIN, env=env)

    def agent_precheck(self):
        """Новый код агента импортируется без ошибок (в отдельном питоне, игры и окна не трогает)."""
        py = sys.executable
        if py.lower().endswith("pythonw.exe"):
            py = py[:-len("pythonw.exe")] + "python.exe"
        r = subprocess.run([py, "-c", "import sys; sys.path.insert(0, '.'); import agent"], cwd=self.base,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                           creationflags=NOWIN)
        return r.returncode == 0, (r.stderr or "").strip().splitlines()[-3:]

    def restart_agent(self):
        ok, err = self.agent_precheck()
        if not ok:
            self.log("деплой: новый код агента не импортируется - не перезапускаю:\n" + "\n".join(err), level="error")
            return "агент ✗ - новый код с ошибкой, работаю на прежнем (подробности в журнале)"
        if os.path.isdir(self.good_agent):
            cur = [f for f in code_files(self.base)
                   if not os.path.exists(os.path.join(self.good_agent, f))
                   or open(os.path.join(self.base, f), "rb").read() != open(os.path.join(self.good_agent, f), "rb").read()]
            self.changes += ["агент: " + f.replace(os.sep, "/") for f in cur]
        exe = sys.executable
        subprocess.Popen([exe, os.path.join(self.base, "restart.py"), str(os.getpid()), exe],
                         cwd=self.base, creationflags=NOWIN | 0x00000008)     # DETACHED_PROCESS
        return "агент - перезапускаюсь"

    def run(self, req):
        self.log(f"деплой: применяю обновление ({req['reason'] or 'без описания'})")
        res, self.changes = [], []
        if req["backend"]:
            res.append(self.backend())
        if req["frontend"]:
            res.append(self.frontend())
        restart = req["agent"] and not any("✗" in r and "сервер" in r for r in res)
        if restart and not self.idle():
            # пока шло обновление, запустили задачу (30.11: «Обновить алмазы» оборвалось перезапуском) - ждём её конца
            self.deferred = True
            res.append("агент - перезапуск отложен до конца текущей задачи")
            restart = False
        if restart:
            res.append(self.restart_agent())
        text = "🔄 Обновление" + (f" · {req['reason']}" if req["reason"] else "") + "\n" + "\n".join(res)
        if self.changes:
            ch = self.changes[:8] + ([f"… и ещё {len(self.changes) - 8}"] if len(self.changes) > 8 else [])
            text += "\n\nизменено:\n" + "\n".join("• " + c for c in ch)
        self.log("деплой: " + "; ".join(res), level="warn" if any("✗" in r for r in res) else "info")
        self.notify(text)
        try:                                     # для схемы команды в приложении
            with open(os.path.join(self.dir, "last_result.json"), "w", encoding="utf-8") as f:
                json.dump({"at": time.strftime("%Y-%m-%d %H:%M"), "ok": not any("✗" in r for r in res),
                           "line": "; ".join(res)[:120]}, f, ensure_ascii=False)
        except OSError:
            pass
        if restart and res[-1].startswith("агент - перезапуск"):
            time.sleep(1)
            self.quit_agent()

    # ---------- после запуска агента ----------
    def on_started(self):
        """Метка для restart.py «новый агент поднялся» + отчёт об откате; через 2 мин работы - рабочая копия кода."""
        with open(os.path.join(self.dir, "started"), "w") as f:
            f.write(str(time.time()))
        rb = os.path.join(self.dir, "rollback.txt")
        if os.path.exists(rb):
            with open(rb, encoding="utf-8") as f:
                txt = f.read().strip()
            os.replace(rb, rb + ".seen")
            self.log("деплой: " + txt, level="error")
            self.notify("⚠️ Обновление агента откатено\n" + txt)

        def later():
            time.sleep(120)
            try:
                snapshot_code(self.base, self.good_agent)
                archive(self.good_agent, self.agent_versions, "code")
            except Exception as e:
                self.log(f"деплой: рабочую копию кода не сохранил ({e!r})", level="warn")
        import threading
        threading.Thread(target=later, daemon=True).start()
