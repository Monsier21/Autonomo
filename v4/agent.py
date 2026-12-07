"""Агент v3: значок в трее, команды из приложения (мгновенно), утренний цикл, сторож, Telegram.

Запуск: pythonw agent.py [--morning]
  --morning  - сразу после входа в Windows: дождаться сети и прогнать полный цикл.
Остановка текущего прогона: F12 или пункт меню «Остановить».
"""
import queue as _queue
import configparser
import json
import ctypes
import ctypes.wintypes as wt
import os
import queue
import random
import subprocess
import sys
import threading
import time
import traceback

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from core import inputs, vision, win  # noqa: E402
from core.api import AppApi, Telegram  # noqa: E402
from core.cycle import GAMES, Context, Runner  # noqa: E402
from core.layout import TITLE  # noqa: E402
from autonomo.plugins import get as plug  # noqa: E402  (плагин игры: то, что у каждой игры своё)
from core.log import Log, Stopped  # noqa: E402
from core.ai import LocalAI  # noqa: E402
from core.backup import Backup  # noqa: E402
from core.dataset import Dataset  # noqa: E402
from core.registry import Registry  # noqa: E402
from core.offline import OfflineWatch  # noqa: E402
from core.collector import SKILLS, Collector  # noqa: E402
from core.recorder import Recorder  # noqa: E402
from core.scout import Scout  # noqa: E402
from core.deploy import Deployer  # noqa: E402
from core.team import PcGuard, Secretary, digest_lines, pc_snapshot  # noqa: E402

CFG_PATH = os.path.join(BASE, "config.ini")
GAME_KINDS = {"full", "check", "diamonds", "collect", "collect_pick", "offline_send"} | set(GAMES)     # задачи, которые трогают окна игр
PAUSE_KINDS = {"pause1": 1, "pause2": 2, "pause4": 4, "resume": 0}   # «я играю» из приложения
TITLES_G = TITLE                       # короткие имена игр - из plugins/<игра>/layout.yaml
KIND_TITLES = {"offline_send": "окна в офлайн", "collect": "сбор наград", "collect_pick": "прогон выбранных окон", "diamonds": "алмазы", "full": "полный цикл", "check": "проверка", **{g: "только " + plug(g).title for g in GAMES}}


def load_cfg():
    cp = configparser.ConfigParser()
    cp.optionxform = str
    cp.read(CFG_PATH, encoding="utf-8")
    for s in ("app", "telegram", "watchdog", "paths", "team", "ai", "backup", "human"):
        if not cp.has_section(s):
            cp.add_section(s)
    return cp


def save_cfg_value(section, key, value):
    cp = load_cfg()
    cp.set(section, key, value)
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        cp.write(f)


def single_instance(name="GameLauncherV3Agent"):
    ctypes.windll.kernel32.CreateMutexW(None, False, name)
    return ctypes.windll.kernel32.GetLastError() != 183   # ERROR_ALREADY_EXISTS


class Agent:
    def __init__(self):
        win.set_dpi_aware()
        # переходный период Autonomo: одна память с v3 (берём свежее при старте, отдаём обратно каждые 30 с и при выходе)
        self.statesync = None
        try:
            from autonomo.platform.statesync import StateSync
            self.statesync = StateSync(BASE, os.path.join(os.path.dirname(BASE), "v3"))
            self.statesync.start()
        except Exception:
            self.statesync = None
        self.cfg = load_cfg()
        try:
            from core import shared as _shared
            _shared.configure(self.cfg)            # [speed] в config.ini - темп без правок кода
        except Exception:
            pass
        try:
            # единственное место удаления файлов - core/safedel.py: только внутри своих папок, с журналом deleted_log.txt
            from core import safedel as _sd
            _sd.configure(audit_path=os.path.join(BASE, "deleted_log.txt"),
                          protected=[BASE, os.path.expanduser("~"),
                                     self.cfg.get("deploy", "app_dir", fallback=os.path.join(os.path.expanduser("~"), "Desktop", "game-tracker"))],
                          enabled=self.cfg.get("safety", "delete", fallback="on") != "off")
        except (ImportError, OSError, ValueError, configparser.Error):
            pass
        self.api = AppApi(self.cfg.get("app", "url", fallback="http://localhost:4000"), self.cfg.get("app", "token", fallback=""))
        self.log = Log(BASE, self.api)
        try:
            from core import steplog
            steplog.install(BASE, self.log)       # журнал шагов: весь ввод агента (кадры до/после)
        except Exception:
            pass
        self.log.hang_cb = self._hang_restart
        self.tg = Telegram(self.cfg.get("telegram", "token", fallback=""), self.cfg.get("telegram", "chat", fallback=""),
                           lambda chat: save_cfg_value("telegram", "chat", chat))
        # человечный ритм: разброс клика и пауз, плавный курсор (выключить: [human] enabled = off)
        hc = self.cfg["human"]
        inputs.HUMAN.update(enabled=hc.get("enabled", "on") != "off", jitter=hc.getint("jitter_px", 3),
                            delay=hc.getint("delay_pct", 20) / 100, glide=hc.get("glide", "on") != "off")
        self.ocr = vision.Ocr("ru")
        self.ocr.on_error = lambda m: self.log(m, level="warn")
        self.ctx = Context(win, inputs, self.log, self.ocr, self.notify)
        # авторазметка кадров для будущего своего детектора (выключить: [ai] dataset = off)
        self.ctx.dataset = Dataset(BASE, self.log) if self.cfg.get("ai", "dataset", fallback="on") != "off" else None
        self.runner = Runner(BASE, self.ctx, self.cfg)
        self.q = queue.Queue()
        self.busy = ""
        self._hold_until = self._queue_hold = self._load_hold()      # Pause/F12 переживает перезапуск агента (деплой, трей)
        self.last_check = time.time()
        self.last_full = 0.0
        self.dseen = ""
        self.wd_rand = random.random()
        self.icon = None
        # команда агентов без доступа к играм: Сторож ПК и Секретарь
        self.secretary = Secretary(BASE, self.notify)
        self.deployer = Deployer(BASE, self.cfg.get("deploy", "app_dir",
                                                    fallback=os.path.join(os.path.expanduser("~"), "Desktop", "game-tracker")),
                                 self.log, self.notify, idle=lambda: not self.busy and self.q.empty(), quit_agent=self._quit,
                                 backend_url=self.cfg.get("app", "url", fallback="http://localhost:4000"),
                                 token=self.cfg.get("app", "token", fallback=""))
        self.guard = PcGuard()
        self.health = None
        self.last_state = None           # (готово, всего, время) последней проверки или полного цикла
        try:                             # переживает перезапуск агента (обновление): иначе сводка «проверок не было»
            with open(os.path.join(BASE, "last_state.json"), encoding="utf-8") as f:
                ls = json.load(f)
            if time.time() - ls[2] < 86400:
                self.last_state = tuple(ls)
        except (OSError, ValueError, IndexError, TypeError):
            pass
        self.started = time.time()
        # режим «я играю»: до этого времени агенты не трогают игры, их задачи откладываются
        self.pause_path = os.path.join(BASE, "pause.json")
        self.pause_until, self.deferred = 0.0, []
        try:
            with open(self.pause_path, encoding="utf-8") as f:
                d = json.load(f)
            self.pause_until, self.deferred = float(d.get("until", 0)), list(d.get("deferred", []))
        except (OSError, ValueError):
            pass
        # локальная нейросеть для ИИ-агентов (Ollama на этом ПК); модель грузится только на время вопроса
        self.ai = LocalAI(self.cfg.get("ai", "url", fallback="http://localhost:11434"),
                          self.cfg.get("ai", "model", fallback="qwen3-vl:8b-instruct"))
        # ИИ-агент «Разведчик»: техработы по официальным объявлениям; пока они идут - окна этой игры не чиним
        # ИИ-агент «Оператор»: что нажать на незнакомом экране игры (выученные правила, потом нейросеть)
        from core.ai_operator import Operator
        self.operator = Operator(BASE, self.ai, self.api, self.log, self.ctx, self.notify, quiet=self.quiet_now)
        self.ctx.ai_unknown = self.operator.handle
        self.ctx.ai_seen = self.operator.seen
        self.ctx.ai_failed = self.operator.failed
        # Тестировщик (настоящие экраны -> проверка после изменений), Ремонтник якорей, Разбор сбоев, Предсказатель
        from core.tester import ReplayStore, Tester
        from core.anchor_fixer import AnchorFixer
        from core.analyst import Analyst, Predictor
        self.ctx.replay = ReplayStore(BASE, self.log)
        self.tester = Tester(BASE, self.runner.games, self.log, self.notify)
        self.tester.ocr = self.ocr                    # проверка снимков распознавания текста
        from core.tester import check_samples
        self.fixer = AnchorFixer(BASE, self.runner.games, self.api, self.log, self.notify, win,
                                 verify=lambda: check_samples(self.runner.games, os.path.join(BASE, "replay")))
        self.ctx.anchor_fix = self.fixer.on_unknown
        say = lambda key, text, urgent: self.secretary.say(key, text, urgent)
        from core.resources import Priorities
        self.prio = Priorities([g.exe for g in self.runner.games.values()], self.log)
        self.analyst = Analyst(BASE, self.ai, self.log, say)
        self.predictor = Predictor(BASE, self.log, say)
        self.scout = Scout(BASE, self.ai, self.api, self.log,
                           lambda text: self.secretary.say("scout:" + text[:80], text, True))
        self.runner.maintenance = self.scout.active
        # реестр аккаунтов (страница «ПК» в приложении): какие профили лаунчера запускать и проверять
        self.registry = Registry(self.api, BASE, self.log)
        reg = self.registry
        # офлайн-кач: закрытые намеренно аккаунты агент не открывает, не читает и не считает сбоем
        self.runner.slots = lambda g: [c for c in reg.slots(g) if not reg.is_off(g, reg.name(g, c))]
        self.runner.slot_name = reg.name
        self.runner.watch = lambda g: [n for n in reg.watch(g) if not reg.is_off(g, n)]
        self.runner.watch_all = reg.watch
        self.runner.is_off = reg.is_off
        for g in GAMES:
            plug(g).on_registry(self.runner, reg)        # L2M: основной аккаунт Purple в офлайне - лаунчер его не открывает
        hours = {g: self.cfg.getfloat("offline", g, fallback=plug(g).offline_hours_default) for g in GAMES}
        self.offline = OfflineWatch(self.runner, reg, self.api, self.log, self.notify, self.submit,
                                    lambda: self.busy, hours)
        self.runner.offline_lines = self.offline.lines
        self.runner.on_offline_left = lambda g, nick, mins: reg.set_offline_left(g, nick, mins)
        # Сборщик наград: что из платного/необратимого вы разрешили ([collector] allow в config.ini)
        allow = {a.strip() for a in self.cfg.get("collector", "allow", fallback="").split(",") if a.strip()}
        self.collector = Collector(self.runner, self.log, self.notify, allow, self.api, BASE)
        from core.crew import Crew                  # Разборщик логов, Кладовщик, Сверщик времени (только файлы, без нагрузки)
        self.crew = Crew(BASE, self.log, say)
        self.collector.crew = self.crew
        self.offline_jobs = __import__('collections').deque()   # задания «в офлайн» по порядку очереди
        self.pick_jobs = __import__('collections').deque()      # задания «прогнать выбранные окна» (из приложения)
        self.recorder = Recorder(self.runner, self.ctx, self.log, self.notify, BASE)
        # очередь окон (игра, где окна идут по порядку) - из приложения (номера 1..9 у аккаунтов); пока номеров нет - из
        # config.ini [l2m] order. Пока такая игра одна - один список (runner.l2m_order, его же видит лаунчер)
        cfg_order = list(self.runner.l2m_order)
        ordered = [g for g in GAMES if plug(g).ordered_by_nick]

        def _order(rows):
            for g in ordered:
                names = reg.order(g)
                if not any(r.get("ord") for r in rows if r.get("slot") in (0, 1, 2)):
                    reg.seed_order(g, cfg_order)
                    continue
                if names and names != self.runner.l2m_order:
                    self.runner.l2m_order[:] = names            # тот же список у запуска (launch.l2m_order)
                    self.log(f"очередь {TITLE[g]} из приложения: " + ", ".join(names))
        reg.on_rows = _order
        self.runner.registry_rows = lambda: self.registry.rows
        self.runner.diamonds_app = self.diamonds_app
        # бэкап базы приложения: раз в сутки зашифрованный архив в Telegram
        self.backup = Backup(self.cfg, BASE, self.tg, self.log, lambda key, text, urgent: self.secretary.say(key, text, urgent))
        if not self.ocr.available:
            self.log(f"OCR Windows недоступен ({self.ocr.error}) - работаю только по картинкам", level="warn")

    # ---------- уведомления ----------
    def quiet_now(self):
        """Тихие часы ([team] quiet = 00:30-07:00): вы спите - вопросы и некритичные сообщения ждут утра."""
        q = self.cfg.get("team", "quiet", fallback="00:30-07:00").strip()
        if not q or q == "off" or "-" not in q:
            return False
        a, b = [x.strip() for x in q.split("-", 1)]
        now = time.strftime("%H:%M")
        return a <= now < b if a <= b else (now >= a or now < b)

    URGENT_MARKS = ("⚠️", "❌", "🛑")

    def notify(self, text, photo=None):
        # тихие часы: некритичное (не ⚠️/❌) - в утреннюю сводку, а не будить телефоном
        if self.quiet_now() and not text.lstrip().startswith(self.URGENT_MARKS) and getattr(self, "secretary", None):
            q = self.secretary.st["queue"]
            short = text if len(text) < 600 else text[:600] + "…"
            if short not in q:
                q.append(short)
                self.secretary._save()
            return
        if not self.tg.send(text, photo):
            if self.tg.token:
                self.log(f"Telegram: не отправлено - {self.tg.last_error}", level="warn")

    # ---------- выполнение задач по одной ----------
    # проверки, которые вы запускаете сами, - сразу; автоматические (сторож, конец паузы/офлайна/техработ...) ждут,
    # пока вы отойдёте от ПК: проверка по очереди выводит все окна игр на передний план и мешает работать
    USER_CHECKS = ("вручную", "вы ответили: это вылет")
    AWAY_SEC = 180

    AUTO_SRC = ("сторож", "после техработ", "предсказатель", "после закрытия лаунчера", "(вы отошли)", "после паузы",
                "умная очередь", "утренний автозапуск", "вылет окна")        # запуски без вас: после Pause/F12 30 минут не стартуют

    HOLD_FILE = os.path.join(BASE, "stop_hold.json")

    def _load_hold(self):
        try:
            with open(self.HOLD_FILE, encoding="utf-8") as f:
                return float(json.load(f).get("until", 0))
        except (OSError, ValueError, TypeError):
            return 0.0

    def _set_hold(self, sec=1800):
        self._hold_until = self._queue_hold = time.time() + sec
        try:
            with open(self.HOLD_FILE, "w", encoding="utf-8") as f:
                json.dump({"until": self._hold_until}, f)
        except OSError:
            pass

    def stop_all(self):
        """Pause/Break и F12: останавливает текущий прогон, чистит очередь и не пускает автозапуски 30 минут."""
        self._set_hold()
        n = 0
        try:
            while True:
                self.q.get_nowait()
                n += 1
        except _queue.Empty:
            pass
        for lst in (getattr(self, "pick_jobs", None), getattr(self, "offline_jobs", None)):
            if lst is not None:
                lst.clear()
        if self.busy:
            self.log.stop_flag.set()
        self.log(f"СТОП (Pause/F12): текущий прогон остановлен, очередь очищена ({n}), автозапуски выключены на 30 мин"
                 " (вручную из меню можно запускать сразу)", level="warn")

    def submit(self, kind, source, cid=None):
        if cid is None and time.time() < getattr(self, "_hold_until", 0) and any(a in source for a in self.AUTO_SRC):
            if getattr(self, "_hold_logged", 0) < time.time() - 60:
                self._hold_logged = time.time()
                self.log(f"«{source}» не запускаю: вы остановили агента (Pause/F12) - автозапуски выключены на 30 мин")
            return
        if (kind == "check" and cid is None and source not in self.USER_CHECKS
                and not source.endswith("(вы отошли)") and win.idle_seconds() < self.AWAY_SEC):
            if not getattr(self, "waiting_check", None):
                self.waiting_check = source
                self.log(f"проверка ({source}) отложена: вы за ПК - проверю, когда отойдёте на 3 мин")
            return
        self.q.put((kind, source, cid))

    def offline_submit(self, job, source, cid=None):
        """Отправка в офлайн: job = {pick: [(игра, ник)] | None - все, only: (игра, ник) - проверка с плёнкой,
        unattended: True - по расписанию (никто не ответит: невыученное окно пропускаем)}."""
        self.offline_jobs.append(job)
        self.submit("offline_send", source, cid)

    def offline_schedule_loop(self):
        """Офлайн по расписанию из приложения: правило = время + дни недели + все окна или выбранные аккаунты.
        Срабатывает один раз в день в течение 30 мин после времени (ПК мог быть занят); в паузе «я играю» - пропуск."""
        from core.offsched import due
        state_path = os.path.join(BASE, "offline_schedule_state.json")
        rules, t_rules = [], 0.0
        while True:
            time.sleep(30)
            try:
                if not self.api.enabled:
                    continue
                if time.time() - t_rules > 120:
                    r = self.api._req("GET", "/api/agent/offline-schedule")
                    if isinstance(r, list):
                        rules = r
                    t_rules = time.time()
                try:
                    with open(state_path, encoding="utf-8") as f:
                        fired = json.load(f)
                except Exception:
                    fired = {}
                for rule in due(rules, time.localtime(), fired):
                    fired[str(rule["id"])] = time.strftime("%Y-%m-%d")
                    with open(state_path, "w", encoding="utf-8") as f:
                        json.dump(fired, f)
                    pick = [(a.get("game"), a.get("nick")) for a in (rule.get("accounts") or [])]
                    who = ", ".join(f"{g} {n}" for g, n in pick) if pick else "все окна"
                    if self.paused():
                        self.log(f"офлайн по расписанию {rule['time']} ({who}) - пропуск: пауза «я играю»")
                        self.notify(f"💤 Офлайн по расписанию {rule['time']} пропущен: включена пауза «я играю»")
                        continue
                    self.log(f"офлайн по расписанию {rule['time']}: {who}")
                    self.offline_submit({"pick": pick or None, "unattended": True}, f"по расписанию {rule['time']}")
            except Exception as e:
                self.log(f"офлайн по расписанию: ошибка {e!r}", level="warn")

    def check_wait_loop(self):
        """Отложенная автоматическая проверка: вы 3 мин не трогаете ПК - запускаем (сколько бы ни ждали)."""
        while True:
            time.sleep(15)
            src = getattr(self, "waiting_check", None)
            if not src or self.busy or not self.q.empty() or self.paused():
                continue
            if win.idle_seconds() >= self.AWAY_SEC:
                self.waiting_check = None
                self.submit("check", f"{src} (вы отошли)")

    def _finish(self, rid, t_run, ok, summary, ready=None, total=None):
        """Итог прогона в приложение + метрики табло качества (считаются по журналу этого прогона)."""
        try:                                           # журнал шагов: прогон кончился - кадры ожидания больше не пишем
            from core import steplog
            if steplog.INSTANCE is not None:
                steplog.INSTANCE.stop()
        except Exception:
            pass
        try:                                           # списки окон в меню трея кэшируются - после прогона обновляем
            if self.icon:
                self.icon.update_menu()
        except Exception:
            pass
        m = None
        try:
            from core import metrics
            m = metrics.for_run(self.log.logdir, t_run)
            if m and self.busy == "full":            # для схемы команды: последний полный цикл
                self.last_score = {"at": time.strftime("%H:%M"), "secs": m.get("secs", 0),
                                   "guesses": sum((m.get("guess") or {}).values())}
        except Exception as e:
            self.log(f"табло: метрики не посчитал ({e!r})", level="warn")
        self.api.run_finish(rid, ok, summary, ready, total, metrics=m)

    def _notify_diamonds(self, ready, total):
        dl = getattr(self.runner, "diamond_lines", [])
        head = [f"{'💎' if ready == total else '⚠️'} Алмазы · {ready}/{total}", ""] + dl
        tot = self.api.diamond_totals()
        if tot:
            fmt = lambda v: f"{v:,.2f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",")
            head += ["", "💰 итого → чистыми"]
            for t in tot:
                head.append(f"{t['game']}: {fmt(t['gross'])} → {fmt(t['net'])}")
                sv = t.get("servers") or []
                if len(sv) > 1:                       # у игры несколько серверов - итог каждого отдельно
                    head += [f"   {x['server']}: {fmt(x['gross'])} → {fmt(x['net'])}" for x in sv]
        self.notify("\n".join(head))

    def diamonds_app(self, what, sent=0, total=0):
        """Кнопка «Обновить алмазы» в приложении: «выполняется» в начале и итог в конце (раньше это делала v1)."""
        if what == "pending":
            self.api._req("GET", "/api/diamonds/pending")
        else:
            self.api._req("POST", "/api/diamonds/done", {"ok": sent > 0, "sent": sent, "total": total})

    # ---------- режим «я играю» ----------
    def paused(self):
        return time.time() < self.pause_until

    def _save_pause(self):
        try:
            with open(self.pause_path, "w", encoding="utf-8") as f:
                json.dump({"until": self.pause_until, "deferred": self.deferred}, f, ensure_ascii=False)
        except OSError:
            pass

    def set_pause(self, hours, source="трей"):
        """hours > 0 - пауза на столько часов (от текущего момента); 0 - снять паузу."""
        if hours <= 0:
            if self.pause_until:
                self.pause_until = time.time() - 1     # конец паузы обработает team_loop
                self._save_pause()
                self.log(f"«я играю»: пауза снята ({source})")
            return
        self.pause_until = time.time() + hours * 3600
        self._save_pause()
        until = time.strftime("%H:%M", time.localtime(self.pause_until))
        self.log(f"«я играю»: пауза до {until} ({source})")
        if self.busy in GAME_KINDS:
            self.log.stop_flag.set()                 # вы сели за игры - текущий прогон останавливаем, повторим после паузы
        self.notify(f"⏸ Режим «я играю» до {until}: агент не трогает игры. Сторож ПК, Разведчик и сводка работают.")
        self.update_icon()

    def pause_tick(self):
        """Пауза кончилась: выполнить отложенное (полный цикл важнее проверки) или просто проверить окна."""
        if not self.pause_until or self.paused():
            return
        self.pause_until = 0.0
        kinds = [k for k, _ in self.deferred]
        self.deferred = []
        self._save_pause()
        if "full" in kinds:
            todo = ["full"]
        else:
            todo = [k for i, k in enumerate(kinds) if k not in kinds[:i] and k != "check"] + ["check"]
        self.log("«я играю»: пауза закончилась - " + ", ".join(KIND_TITLES.get(k, k) for k in todo))
        self.notify("▶️ Пауза «я играю» закончилась - " + ("запускаю отложенный полный цикл" if todo == ["full"]
                                                         else "проверю окна, когда отойдёте от ПК"
                                                         if win.idle_seconds() < self.AWAY_SEC else "проверяю окна"))
        for k in todo:
            self.submit(k, "после паузы «я играю»")
        self.update_icon()

    def worker(self):
        while True:
            kind, source, cid = self.q.get()
            if kind in GAME_KINDS and self.paused():
                self.deferred.append([kind, source])
                self._save_pause()
                until = time.strftime("%H:%M", time.localtime(self.pause_until))
                self.log(f"«я играю»: «{KIND_TITLES.get(kind, kind)}» отложено до {until}")
                if cid and cid != "app":
                    self.api.command_done(cid, False, f"отложено: режим «я играю» до {until}")
                continue
            self.busy = kind
            self.update_icon()
            threading.Thread(target=self._push_team, daemon=True).start()
            self.log.stop_flag.clear()
            ok, summary = False, ""
            rid = self.api.run_start(kind, source)
            self.log.run_id = rid
            try:                                       # журнал шагов: своя папка на каждый прогон (и на полный цикл)
                from core import steplog
                if steplog.INSTANCE is not None:
                    steplog.INSTANCE.reset()
            except Exception:
                pass
            import datetime as _dt
            t_run = _dt.datetime.now().replace(microsecond=0)
            try:
                if kind == "diamonds":
                    ready, total, summary = self.runner.read_diamonds(from_app=(cid == "app"))
                    cid = None
                    # окна уже усыплены по одному сразу после чтения - второй проход проверки не нужен
                    self._notify_diamonds(ready, total)
                elif kind == "offline_send":
                    job = self.offline_jobs.popleft() if self.offline_jobs else {}
                    ready, total, summary = self.collector.send_offline_all(
                        self._offline_set, self._open_accounts(), only=job.get("only"), pick=job.get("pick"),
                        unattended=job.get("unattended", False))
                elif kind == "collect_pick":
                    job = self.pick_jobs.popleft() if self.pick_jobs else {}
                    self._launch_closed_picks(job.get("picks") or [], bool(job.get("force")))
                    self.collector.unattended = bool(job.get("unattended"))      # умная очередь - без вас, только «Сам»
                    try:
                        ready, total, summary = self.collector.run(picks=job.get("picks") or [], force=bool(job.get("force")))
                    finally:
                        self.collector.unattended = False
                        self._after_drops()
                    self._read_left_missing(games={g for g, _ in (job.get("picks") or [])})
                elif kind == "collect":
                    only, self.collect_only = getattr(self, "collect_only", None), None
                    self.collector.unattended = bool(getattr(self, "collect_scheduled", False)) and not only
                    simulated, self.collect_simulated = getattr(self, "collect_simulated", False), False
                    self.collect_scheduled = False
                    try:
                        ready, total, summary = self.collector.run(only=only)
                    finally:
                        self.collector.unattended = False
                        self._after_drops()
                    if not only and not simulated:        # имитация не отмечает день как собранный
                        self._collect_mark()
                    if not only and not simulated:
                        self._read_left_missing()          # 06.12: «сбор наград» из приложения тоже читает остаток офлайна
                elif kind == "check":
                    ready, total, summary = self.runner.check_all(source)
                    self.last_check = time.time()
                    self._set_state(ready, total)
                else:
                    # алмазы после полного цикла - тем же путём, что кнопка «Обновить алмазы»: числа и итоги в Telegram,
                    # а разбуженные чтением окна возвращаются в энергосбережение (раньше первая версия запускалась «вслепую»)
                    self.runner.skip_games = set()
                    self.runner.order_games = []
                    if kind == "full" and source.startswith("утренний"):
                        try:                                # конструктор сценариев: игры, выключенные для утра
                            self.collector.load_scenarios()
                            self.runner.skip_games = set(((getattr(self.collector, "scen", {}) or {}).get("morning") or {})
                                                         .get("games_off") or [])
                            self.runner.order_games = list(((getattr(self.collector, "scen", {}) or {}).get("morning") or {})
                                                           .get("game_order") or [])
                        except Exception as e:
                            self.log(f"сценарии: не прочитал ({e!r}) - иду по умолчанию", level="warn")
                    ready, total, summary = self.runner.full_cycle(only=None if kind == "full" else kind, source=source,
                                                                   diamonds=False)
                    self.last_full = time.time()
                    self.last_check = time.time()
                    if kind == "full":
                        self.restore_unopened_offline()
                        self._set_state(ready, total)
                        # алмазы уже прочитаны во время цикла (окно бодрствовало) - здесь только недочитанные
                        dr, dt, _ = self.runner.read_diamonds(from_app=False, pre=getattr(self.runner, "_dia_done", {}))
                        self._notify_diamonds(dr, dt)
                        # раз в сутки: настоящий остаток офлайна RF/Vampir. 06.12: читали ТОЛЬКО в утреннем цикле - утро
                        # зависло и было остановлено, а дозапуски из приложения не читали, и весь день висело «≈8 ч».
                        # Теперь - утром и в любом полном цикле, если сегодня ещё не прочитано.
                        self._read_left_missing(force=source.startswith("утренний"))
                ok = ready == total
                summary = f"в порядке {ready} из {total}. " + summary.replace("\n", "; ")
                self._finish(rid, t_run, ok, summary, ready, total)
            except Stopped:
                if self.paused():
                    self.deferred.append([kind, source])
                    self._save_pause()
                summary = "остановлено вручную" + (" (режим «я играю»)" if self.paused() else "")
                self._set_hold()
                self.log("=== прогон остановлен (F12 / меню) ===", level="warn")
                self._finish(rid, t_run, False, summary)
            except Exception as e:
                summary = f"ошибка: {e!r}"
                self.log("ОШИБКА агента: " + traceback.format_exc(), level="error")
                self._finish(rid, t_run, False, summary)
            finally:
                if getattr(self.runner, "launch_lost", False):     # закрытие лаунчера уронило окна - поднимаем
                    self.runner.launch_lost = False
                    self.submit("check", "после закрытия лаунчера")
                if kind == "full":
                    self.morning_pending = False
                self.log.run_id = None
                if cid:
                    self.api.command_done(cid, ok, summary)
                self.busy = ""
                self.update_icon()
                if not self.paused() and self.q.empty():         # между прогонами окна игр свёрнуты ([windows])
                    try:
                        self.runner.park_all()
                    except Exception as e:
                        self.log(f"окна: не свернул ({e!r})", level="warn")
                threading.Thread(target=self._push_team, daemon=True).start()
                # Разбор сбоев - в фоне, не задерживая следующие команды
                threading.Thread(target=self.analyst.after_run, args=(KIND_TITLES.get(kind, kind), t_run, ok),
                                 daemon=True).start()

    # ---------- команды из приложения (long-poll) ----------
    def poll_loop(self):
        while True:
            if not self.api.enabled:
                time.sleep(60)
                continue
            t0 = time.time()
            state = ("busy:" + self.busy if self.busy else
                     "pause:" + time.strftime("%H:%M", time.localtime(self.pause_until)) if self.paused() else "idle")
            r = self.api.next_command(state, self.dseen)
            # защита от «пулемёта»: если сервер ответил мгновенно и без команды - не долбим его снова сразу
            if r is not None and not r.get("command") and not r.get("diamonds") and time.time() - t0 < 2:
                time.sleep(3)
            if r and r.get("diamonds"):
                # «Обновить алмазы» в приложении: запрос заберёт и выполнит первая версия, которую запускаем
                self.dseen = r["diamonds"]
                self.log("приложение: «Обновить алмазы»")
                self.submit("diamonds", "по кнопке из приложения", "app")
            elif r and r.get("command"):
                c = r["command"]
                kind = c.get("kind")
                if kind == "stop":
                    # «Стоп» в приложении: останавливает текущий прогон сразу (опрос идёт в своём потоке)
                    if self.busy:
                        self.log("приложение: «Стоп» - останавливаю прогон")
                        self.log.stop_flag.set()
                    self.api.command_done(c.get("id"), True, "остановлено" if self.busy else "агент ничего не делал")
                elif kind == "offline_closed":
                    # «Закрытые окна → в офлайн» в приложении: окна не трогаем, только помечаем
                    self.log("приложение: «Закрытые окна → в офлайн»")
                    out = self.offline.mark_closed("приложение")
                    self.api.command_done(c.get("id"), True, f"в офлайн: {len(out)}")
                elif kind in PAUSE_KINDS:
                    self.set_pause(PAUSE_KINDS[kind], "приложение")
                    self.api.command_done(c.get("id"), True, "пауза снята" if not PAUSE_KINDS[kind] else
                                          "пауза до " + time.strftime("%H:%M", time.localtime(self.pause_until)))
                elif kind == "offline_send":
                    pick = [(a.get("game"), a.get("nick")) for a in ((c.get("args") or {}).get("accounts") or [])]
                    self.log("приложение: «в офлайн» - " + (", ".join(f"{g} {n}" for g, n in pick) if pick else "все окна"))
                    self.offline_submit({"pick": pick or None}, "по кнопке из приложения", c.get("id"))
                elif kind == "collect" and ((c.get("args") or {}).get("accounts")):
                    # «Прогнать» выбранные окна из приложения: по порядку «Очереди», уже прогнанные в эти игровые сутки
                    # пропускаем (если не «Всё равно»)
                    a = c.get("args") or {}
                    picks = [(x.get("game"), x.get("nick")) for x in a["accounts"] if x.get("game") and x.get("nick")]
                    self.log("приложение: прогон окон - " + ", ".join(f"{g} {n}" for g, n in picks)
                             + (" (всё равно)" if a.get("force") else ""))
                    self.pick_jobs.append({"picks": picks, "force": bool(a.get("force"))})
                    self.submit("collect_pick", "по кнопке из приложения", c.get("id"))
                elif kind in KIND_TITLES:
                    self.log(f"приложение: команда «{KIND_TITLES[kind]}»")
                    self.submit(kind, "по кнопке из приложения", c.get("id"))
            elif r is None:
                time.sleep(10)          # сервер недоступен - повторим позже

    # ---------- сторож ----------
    def watchdog_loop(self):
        while True:
            time.sleep(60)
            every = self.cfg.getint("watchdog", "every_min", fallback=120)
            if inputs.HUMAN["enabled"]:          # сторож приходит не строго по часам: ±15% к интервалу
                every = every * (0.85 + 0.3 * self.wd_rand)
            if every <= 0 or self.busy or not self.q.empty() or self.paused():
                continue
            if time.time() - self.last_check < every * 60 or time.time() - self.last_full < 20 * 60:
                continue
            if win.idle_seconds() < 300:     # за ПК работают - проверим позже
                continue
            self.last_check = time.time()
            self.wd_rand = random.random()
            self.submit("check", "сторож")

    # ---------- Сторож ПК и Секретарь (не трогают игры) ----------
    HEALTH_KEYS = {"gpu_hot": "Температура видеокарты", "gpu_stuck": "Видеокарта", "vram": "Видеопамять",
                   "ram": "Оперативная память", "disk": "Системный диск"}

    def _after_drops(self):
        """Сборщик нашёл вылетевшие клиенты (окно «не удалось переместиться», выбор персонажа) - проверка поднимет окна.
        Офлайн-кач, который вы поставили сами, проверка не открывает."""
        d = list(getattr(self.collector, "dropped", None) or [])
        if not d:
            return
        names = ", ".join(f"{g} {n}" for g, n in d)
        self.log(f"сборщик: вылетели клиенты ({names}) - после прогона запускаю проверку, она поднимет окна", level="warn")
        self.notify(f"⚠️ Вылет клиента: {names}\nпосле прогона поднимаю окна")
        self.submit("check", "вылет окна")

    def _push_team(self):
        try:
            if getattr(self, "health", None):
                self.health["team"] = self.team_status()
                self.api.health(self.health)
        except Exception:
            pass

    def open_last_report(self):
        import glob
        rs = sorted(glob.glob(os.path.join(BASE, "reports", "run_*.txt")))
        if rs:
            os.startfile(rs[-1])
        else:
            self.notify("🔎 Отчётов по прогонам пока нет - появится после ближайшего сбора наград")

    def crew_summary(self):
        lines = self.crew.store.summary() or ["запас материалов: данных пока нет (появятся после разбора сумки в алхимии)"]
        self.notify("📦 Кладовщик:\n" + "\n".join(lines) + "\n🕐 Сверщик: " + self.crew.time.describe())

    def team_status(self):
        from core import safedel as _safedel
        """Короткое состояние каждого агента команды - для живой схемы в приложении (только чтение файлов)."""
        def jl(name):
            try:
                with open(os.path.join(BASE, name), encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                return {}
        t = {"busy": self.busy or "", "paused": self.paused()}
        try:
            t["windows"] = {g: len(self.runner.raw_clients(g)) for g in GAMES}
            t["watch_missing"] = {g: [n for n, h in self.runner.watch_windows(g) if not h] for g in GAMES}
        except Exception:
            pass
        ts = jl("tester.json")
        t["tester"] = {"at": ts.get("at"), "total": ts.get("total"), "bad": ts.get("bad"),
                       "text_total": ts.get("text_total"), "text_bad": ts.get("text_bad"),
                       "reh_total": ts.get("reh_total"), "reh_bad": ts.get("reh_bad")}
        an = jl("analyst_last.json")
        t["analyst"] = {"at": an.get("at"), "run": an.get("run"), "warnings": an.get("warnings"),
                        "top": (an.get("items") or [{}])[0].get("problem", "")[:90] if an.get("items") else ""}
        pr = jl("predictor.json")
        t["predictor"] = {"at": pr.get("at"), "warnings": len(pr.get("warnings") or []),
                          "first": (pr.get("warnings") or [""])[0][:90]}
        t["fixer"] = {"pending": len(jl("anchor_fixer.json").get("pending", []))}
        try:
            act = [w for w in self.scout.st.get("windows", []) if w.get("act") and w.get("end", 0) > time.time()]
            t["scout"] = {"maintenance": [w.get("game") for w in act], "last": self.scout.st.get("last")}
        except Exception:
            t["scout"] = {}
        try:
            with open(os.path.join(BASE, "backup_last.txt"), encoding="utf-8") as f:
                t["backup"] = f.readline().strip()[:40]
        except OSError:
            t["backup"] = ""
        t["collector"] = {"last": jl("collector_state.json").get("last"), "running": self.busy in ("collect", "collect_pick")}
        try:
            t["collector"]["days"] = self.collector.days_today()      # {'игра|ник': 'ЧЧ:ММ'} - прогнано в эти игровые сутки
        except Exception:
            pass
        try:
            runs = jl("crew_state.json").get("runs") or [{}]
            stock = jl("stock.json")
            t["crew"] = {"stock": len(stock), "stock_at": max((v.get("at") or "" for v in stock.values()), default=""),
                         "time": self.crew.time.describe()[:60],
                         "reader_at": runs[-1].get("at"), "reader_keys": len(runs[-1].get("keys") or [])}
        except Exception:
            t["crew"] = {}
        try:
            lines = open(os.path.join(BASE, "deleted_log.txt"), encoding="utf-8").read().splitlines()
            t["safedel"] = {"n": len(lines), "last": (lines[-1].split("\t")[0] if lines else ""), "on": _safedel.is_enabled()}
        except OSError:
            t["safedel"] = {"n": 0, "last": "", "on": _safedel.is_enabled()}
        t["offline_last"] = getattr(self.collector, "offline_last", None)
        try:
            t["offline"] = {"n": sum(len(self.registry.offline(g) or ()) for g in GAMES)}
        except Exception:
            t["offline"] = {}
        t["deploy"] = jl(os.path.join(".deploy", "last_result.json"))
        t["score"] = getattr(self, "last_score", {})
        t["queue"] = len(self.secretary.st.get("queue", []))
        t["quiet"] = self.quiet_now()
        return t

    def _junk_lines(self):
        """Мусорные папки «_мусор_*» в корне: агент их не удаляет, только раз в неделю (после 14 дней) напоминает."""
        root, out = os.path.dirname(BASE), []
        try:
            for n in sorted(os.listdir(root)):
                p = os.path.join(root, n)
                if not (n.startswith("_мусор_") and os.path.isdir(p)):
                    continue
                age = (time.time() - os.path.getctime(p)) / 86400
                if age < 14 or int(age) % 7:
                    continue
                size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(p) for f in fs)
                out.append(f"🗑 {n}: {size / 1024 ** 3:.1f} ГБ, лежит {int(age)} дн. - если ничего не понадобилось, удалите вручную")
        except OSError:
            pass
        return ([""] + out) if out else []

    def _pulse_lines(self):
        """Пульс команды: кто что проверил - видно, что агенты работают, даже когда нового нет."""
        try:
            t = self.team_status()
            out = ["", "🫀 команда"]
            sc = (t.get("scout") or {}).get("last")
            if sc:
                out.append(f"Разведчик {sc['at']}: {sc['games']}/{sc['of']} игр, "
                           + (f"новых объявлений {sc['new']}" if sc.get("new") else "нового нет"))
            ts = t.get("tester") or {}
            if ts.get("total") is not None:
                part = [f"экраны {ts['total'] - (ts.get('bad') or 0)}/{ts['total']}"]
                if ts.get("text_total"):
                    part.append(f"текст {ts['text_total'] - (ts.get('text_bad') or 0)}/{ts['text_total']}")
                if ts.get("reh_total"):
                    part.append(f"репетиции {ts['reh_total'] - (ts.get('reh_bad') or 0)}/{ts['reh_total']}")
                out.append("Тестировщик: " + " · ".join(part))
            an = t.get("analyst") or {}
            if an.get("at"):
                out.append(f"Разбор сбоев: последний прогон «{an.get('run')}» - "
                           + (f"{an['warnings']} предупр." if an.get("warnings") else "чисто"))
            ol = t.get("offline_last")
            if ol:
                out.append(f"Офлайн {ol['at']}: {ol['text']}")
            return out if len(out) > 2 else []
        except Exception as e:
            self.log(f"пульс команды: {e!r}", level="warn")
            return []

    def _set_state(self, ready, total):
        self.last_state = (ready, total, time.time())
        try:
            with open(os.path.join(BASE, "last_state.json"), "w", encoding="utf-8") as f:
                json.dump(list(self.last_state), f)
        except OSError:
            pass

    def send_digest(self):
        self.predictor.daily()
        d = self.api.digest()
        try:
            sb = self.api.scoreboard()
        except Exception:
            sb = None
        lines = digest_lines(d, self.last_state, self.health, sb)
        lines += self._junk_lines()
        lines += self._pulse_lines()
        self.secretary.send_digest(lines)
        try:                                     # копия сводки на ПК - чтобы её можно было разобрать без Telegram
            with open(os.path.join(BASE, "digest_last.txt"), "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M") + "\n" + "\n".join(str(x) for x in lines))
        except OSError:
            pass
        self.log("секретарь: дайджест отправлен")

    # ---------- Сборщик наград: раз в день ----------
    def _collect_path(self):
        return os.path.join(BASE, "collector_state.json")

    def _launch_closed_picks(self, picks, force):
        """Выбранные в приложении L2M-окна, которые закрыты: запускаем из Purple по очереди (если им ещё нужен прогон
        и они не в офлайне). Остальные игры не запускаем - только уже открытые."""
        try:
            from core.cycle import nick_key
            r = self.runner
            for pg in [g for g in GAMES if plug(g).launch_picks_by_nick]:      # L2M: из шестерёнки Purple по нику
                have = {nick_key(r.win_nick(pg, h)) for h in r.raw_clients(pg)}
                miss = []
                for g, n in picks:
                    if g != pg or nick_key(n) in have:
                        continue
                    if not force and self.collector.day_done(g, n):
                        continue
                    miss.append(n)
                if miss:
                    for n in miss:                              # вы выбрали окно сами - оно в игре снова онлайн, офлайн-метка снимается
                        if self.registry.is_off(pg, n):
                            self.log(f"запуск окон: {n} был в офлайне - запускаю по вашей кнопке, офлайн снимаю")
                            self.registry.set_offline(pg, n, None)
                    plug(pg).launch_picked(r, miss)
            # RF / Vampir: закрытое окно выбранного аккаунта - запускаем из лаунчера (даже если прогон за сутки был: окно
            # закрыто, значит запускать нужно; сам сбор наград потом пропустит «уже прогнанных», если нет «Всё равно»)
            for g in [g for g in GAMES if plug(g).launch_by_profile_slots]:
                open_names = {nick_key(r.acc_name(g, h)) for h in r.raw_clients(g)}
                want = {}
                for gg, n in picks:
                    if gg != g or nick_key(n) in open_names:
                        continue
                    sl = dict(self.registry.all_accounts(g)).get(n)
                    if sl in (1, 2):
                        want[n] = sl
                    else:
                        self.log(f"запуск окон: {TITLES_G.get(g, g)} {n} - профиль не 1/2 (открываю сам) - из лаунчера не запускаю")
                if want:
                    for n in want:
                        if self.registry.is_off(g, n):
                            self.log(f"запуск окон: {n} был в офлайне - запускаю по вашей кнопке, офлайн снимаю")
                            self.registry.set_offline(g, n, None)
                    failed = r.launch_closed(g, want, "запуск из приложения")
                    if failed:
                        self.notify(f"⚠️ {TITLES_G.get(g, g)}: окно не запустилось - {', '.join(failed)}")
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"запуск закрытых окон не удался: {e!r}", level="error")

    def _collect_mark(self):
        with open(self._collect_path(), "w", encoding="utf-8") as f:
            json.dump({"last": time.strftime("%Y-%m-%d")}, f)

    def collect_tick(self):
        """Умная очередь сбора: у каждого открытого окна - «долг» на игровые сутки. Как только агент свободен, цикл
        завершён и окно открыто, оно собирается (только навыки в «Сам»). Неудача - повтор через 2 мин, всего 3 попытки,
        потом уведомление в Telegram. Времени «после ЧЧ:ММ» нет: закрывает долг не по часам, а по готовности."""
        if not self.cfg.get("collector", "time", fallback="").strip():      # пусто в config.ini - автосбор выключен
            return
        if self.busy or not self.q.empty() or self.paused() or self.quiet_now():
            return
        if time.time() < getattr(self, "_queue_hold", 0):
            return                              # вы остановили прогон (Pause/F12) - автосбор не лезет снова 30 минут
        if getattr(self, "morning_pending", False) and win.uptime_seconds() < 3600:
            return                              # ПК только включили: сначала утренний цикл заведёт окна, потом сбор
        now = time.time()
        if now - getattr(self, "_debt_at", 0) < 30:
            return
        self._debt_at = now
        games = self.collector.auto_games()
        if not games:
            return
        debt = self.__dict__.setdefault("collect_debt", {})
        day = self.collector.day_start_ts()
        owed = []
        for g, lst in self._open_accounts().items():
            if g not in games:
                continue
            for nick, _h in lst:
                if self.collector.day_done(g, nick):
                    debt.pop((g, nick), None)
                    continue
                st = debt.get((g, nick))
                if not st or st["day"] != day:
                    st = debt[(g, nick)] = {"day": day, "n": 0, "next": 0, "told": False}
                if st["n"] >= 3:
                    if not st["told"]:
                        st["told"] = True
                        self.notify(f"⚠️ Сбор наград: {g} {nick} - не удалось за 3 попытки, до следующих суток не повторяю")
                    continue
                if now >= st["next"]:
                    owed.append((g, nick))
        if not owed:
            return
        for k in owed:
            debt[k]["n"] += 1
            debt[k]["next"] = now + 120
        self.log("Сборщик наград (умная очередь): долг на сутки - " + ", ".join(
            f"{g} {n} (попытка {debt[(g, n)]['n']} из 3)" for g, n in owed))
        self.pick_jobs.append({"picks": owed, "force": False, "unattended": True})
        self.submit("collect_pick", "умная очередь: долг сбора")

    def team_loop(self):
        last_snap = 0.0
        last_scout = time.time() - 6900       # первый просмотр объявлений через ~5 минут после запуска
        while True:
            try:
                self.pause_tick()
                if time.time() - last_snap >= 60:          # раз в минуту - живая схема в приложении
                    last_snap = time.time()
                    gw = sum(len(self.runner.clients(g)) for g in GAMES)
                    self.health = pc_snapshot(gw)
                    self.health["ai"] = self.ai.ensure_running(self.log, wait=20)[1]
                    self.health["team"] = self.team_status()
                    self.health["windows"] = self.windows_state()
                    self.api.health(self.health)
                    found = self.guard.issues(self.health)
                    for key, urgent, text in found:
                        if self.secretary.say(key, text, urgent):
                            self.log(f"сторож ПК: {text}", level="warn" if urgent else "info")
                    now_keys = {k for k, _, _ in found}
                    for key, name in self.HEALTH_KEYS.items():
                        if key not in now_keys and key in self.secretary.st["sent"]:
                            self.secretary.resolved(key, f"{name}: снова в норме")
                # Разведчик: объявления раз в N минут; после конца техработ - проверка окон
                every = self.cfg.getint("team", "scout_every_min", fallback=120)
                if every > 0 and time.time() - last_scout >= every * 60:
                    last_scout = time.time()
                    self.scout.run_once()
                done = self.scout.st.setdefault("rechecked", [])
                for w in self.scout.st["windows"]:
                    key = f"{w['game']}:{int(w['end'])}"
                    if w.get("act") and time.time() > w["end"] + 1200 and key not in done:
                        done.append(key)
                        self.scout._save()
                        self.log(f"Разведчик: техработы {w['game']} закончились - запускаю проверку окон")
                        self.submit("check", "после техработ")
                self.collect_tick()                      # Сборщик наград - раз в день после сброса
                self.fixer.poll()                        # ваши ответы «Принять/Не менять» по картинкам-якорям
                # приоритеты игр: в фоне - ниже обычного (система и агент не тормозят); «я играю» - обычный
                if self.cfg.get("resources", "priorities", fallback="on") != "off":
                    self.prio.apply(low=not self.paused())
                hm = time.strftime("%H:%M")
                if hm in self.predictor.extra_checks() and getattr(self, "_extra_done", "") != hm and not self.busy:
                    self._extra_done = hm
                    self.log(f"Предсказатель: в это время часто сбои - дополнительная проверка окон")
                    self.submit("check", "предсказатель")
                if self.backup.due() and not self.busy:
                    self.backup.run()
                hhmm = self.cfg.get("team", "digest_time", fallback="09:00")
                if (hhmm and hhmm != "off" and self.secretary.digest_due(hhmm) and not self.busy
                        and (self.last_state or time.time() - self.started > 1800)):
                    self.send_digest()
            except Exception as e:
                self.log(f"сторож ПК / секретарь: ошибка {e!r}", level="warn")
            time.sleep(60)

    # ---------- F12 ----------
    def hotkey_loop(self):
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, 0x4000, 0x7B):     # MOD_NOREPEAT, VK_F12
            # F12 занята (например, Steam) - запасная клавиша Pause/Break, ею никто не пользуется
            if not user32.RegisterHotKey(None, 1, 0x4000, 0x13):
                self.log("F12 и Pause заняты другими программами - останавливайте кнопкой «Стоп» в приложении", level="warn")
                return
            self.log("стоп-клавиша: Pause/Break (F12 занята другой программой)")
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:
                self.stop_all()

    # ---------- утренний старт ----------
    def morning(self):
        up = win.uptime_seconds()
        if up < 150:
            self.log(f"подготовка: ПК включён недавно, жду {int(150 - up)} с")
            time.sleep(150 - up)
        t0 = time.time()
        while time.time() - t0 < 600:
            r = subprocess.run(["ping", "-n", "1", "-w", "2000", "8.8.8.8"], capture_output=True,
                               creationflags=0x08000000)
            if r.returncode == 0:
                break
            if time.time() - t0 < 6:
                self.log("подготовка: интернета нет, жду (до 10 минут)", level="warn")
            time.sleep(5)
        if inputs.HUMAN["enabled"]:              # утренний старт не в одну и ту же секунду
            time.sleep(random.uniform(0, self.cfg.getint("human", "morning_max_sec", fallback=120)))
        self.wake_offline("утренний запуск")
        self.submit("full", "утренний автозапуск")

    def _simulate_collect(self):
        """Тот же сбор, что идёт по расписанию в 08:05: без вас, только навыки в режиме «Сам»; день не отмечается."""
        if not self.collector.has_auto():
            self.notify("🌅 Имитация утреннего сбора: нет навыков в режиме «Сам» - по расписанию сейчас ничего бы не запустилось "
                        "(переключите готовые навыки в «Сам» в приложении)")
            self.log("имитация утреннего сбора: нет навыков в режиме «Сам»")
            return
        self.collect_scheduled = True
        self.collect_simulated = True
        self.log("имитация утреннего сбора: запускаю как по расписанию (только «Сам»)")
        self.submit("collect", "имитация утреннего сбора")

    def wake_offline(self, why):
        """Снять офлайн-кач со всех аккаунтов: полный цикл откроет их окна и доведёт до фарма. -> сколько снято."""
        n, names = 0, []
        try:
            for g, nick, _slot in list(self.offline.accounts()):
                if self.registry.is_off(g, nick):
                    until = self.registry.offline(g).get(nick) or 0       # запомнить срок: не откроется окно - вернём офлайн
                    self.__dict__.setdefault("_woken", {})[(g, nick)] = until
                    self.registry.set_offline(g, nick, None)
                    self.offline.seen.pop((g, nick), None)
                    names.append(f"{g} {nick}")
                    n += 1
        except Exception as e:
            self.log(f"офлайн-кач: не удалось снять ({e!r})", level="warn")
        if n:
            self.log(f"офлайн-кач: {why} - снимаю офлайн у {n}: " + ", ".join(names))
            self.notify(f"☀️ Офлайн-кач снят ({why}): {n} акк. - открою окна и доведу до фарма")
        return n

    def windows_state(self):
        """{'игра|ник': открыто ли окно} по аккаунтам реестра (где это известно) - приложение показывает «окно закрыто»
        вместо «фармит» (01.12: три L2M без окон выглядели как «все фармят»)."""
        out = {}
        for g, nick, slot in list(self.offline.accounts()):
            p = self.offline.present(g, nick, slot)
            if p is not None:
                out[f"{g}|{nick}"] = bool(p)
        return out

    def restore_unopened_offline(self):
        """После полного цикла: у кого окно так и не открылось (например, не хватило видеопамяти), игровой офлайн продолжает
        идти - возвращаем отметку в приложении на остаток срока, а не оставляем «офлайн кончился». 01.12 утром так потерялись
        L2M Thyone, Hanniba, Brinisbar."""
        woken = self.__dict__.pop("_woken", {})
        now = time.time()
        slots = {(g, n): sl for g, n, sl in self.offline.accounts()}
        back = []
        for (g, nick), until in woken.items():
            if until - now < 600 or self.offline.present(g, nick, slots.get((g, nick))) is True:
                continue
            self.registry.set_offline(g, nick, (until - now) / 3600, "окно не открылось - офлайн в игре идёт")
            back.append(f"{g} {nick}")
        if back:
            self.log("офлайн-кач: окно не открылось, офлайн в игре идёт - возвращаю отметку: " + ", ".join(back), level="warn")
            self.notify("💤 Окна не открылись (не хватило ресурсов), они остались в офлайне до конца срока:\n" + "\n".join(back))
        return back

    # ---------- трей ----------
    def make_image(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        color = (230, 160, 40) if self.busy else (90, 110, 200) if self.paused() else (60, 170, 90)
        d.ellipse((4, 4, 60, 60), fill=color)
        d.text((22, 20), "v4", fill=(255, 255, 255))
        return img

    def update_icon(self):
        if self.icon:
            try:
                self.icon.icon = self.make_image()
                self.icon.title = "Игры v4: " + (f"идёт {KIND_TITLES.get(self.busy, self.busy)}" if self.busy else
                                                 "пауза «я играю» до " + time.strftime("%H:%M", time.localtime(self.pause_until))
                                                 if self.paused() else "ожидание")
            except Exception:
                pass

    def tray(self):
        import pystray
        it = pystray.MenuItem
        games = tuple((g, plug(g).title) for g in GAMES)
        bg = lambda fn: (lambda: threading.Thread(target=fn, daemon=True).start())
        check_skill = pystray.Menu(
            *[it(title, pystray.Menu(
                *[it(sk["title"], pystray.Menu((lambda g, k: lambda: self._skill_windows(g, k))(g, sk["id"])))
                  for sk in SKILLS if sk["game"] == g and sk["status"] != "record" and not sk.get("system")],
                it("💤 Уход в офлайн-кач", pystray.Menu((lambda g: lambda: self._skill_windows(g, "offline"))(g)))))
              for g, title in games])
        morning = pystray.Menu(
            *[it(title, pystray.Menu((lambda g: lambda: self._skill_windows(g, "morning"))(g))) for g, title in games])
        record = pystray.Menu(
            *[it(title, pystray.Menu(
                it("Весь сбор", (lambda g: lambda: self.record_start(g))(g)),
                *[it(sk["title"] + ("  (нужна запись)" if sk["status"] == "record" else ""),
                     (lambda g, k: lambda: self.record_start(g, k))(g, sk["id"]))
                  for sk in SKILLS if sk["game"] == g and not sk.get("system")],
                it("💤 Уход в офлайн-кач", (lambda g: lambda: self.record_start(g, "offline"))(g))))
              for g, title in games],
            it("⏹ Остановить запись", lambda: self.record_stop()))
        menu = pystray.Menu(
            # --- запуск ---
            it("Полный цикл (3 игры)", lambda: self.submit("full", "вручную")),
            it("☀️ Вывести из офлайна и запустить полный цикл", lambda: threading.Thread(
                target=lambda: (self.wake_offline("вручную"), self.submit("full", "вывод из офлайна")), daemon=True).start()),
            it("Собрать награды (3 игры)", lambda: self.submit("collect", "вручную")),
            it("🌅 Имитация утреннего сбора (как по расписанию)", lambda: self._simulate_collect()),
            it("Обновить алмазы", lambda: self.submit("diamonds", "вручную")),
            it("Проверить игры (чинить только упавшие)", lambda: self.submit("check", "вручную")),
            it("Только одна игра", pystray.Menu(
                *[it(title, (lambda g: lambda: self.submit(g, "вручную"))(g)) for g, title in games])),
            pystray.Menu.SEPARATOR,
            # --- навыки, офлайн, пауза ---
            it("🌅 Утренний прогон на одном окне (все навыки)", morning),
            it("Навыки", pystray.Menu(
                it("Проверить навык на одном окне", check_skill),
                it("Записать сценарий показом", record))),
            it("💤 Офлайн-кач", pystray.Menu(
                it("Все окна - в офлайн-кач", lambda: self.offline_submit({}, "вручную")),
                it("Закрытые окна → в офлайн-кач", bg(lambda: self.offline.mark_closed("трей"))))),
            it("Я играю (пауза)", pystray.Menu(
                it("на 1 час", lambda: self.set_pause(1)),
                it("на 2 часа", lambda: self.set_pause(2)),
                it("на 4 часа", lambda: self.set_pause(4)),
                it("снять паузу", lambda: self.set_pause(0)))),
            pystray.Menu.SEPARATOR,
            # --- сервис ---
            it("Telegram", pystray.Menu(
                it("Прислать сводку сейчас", bg(self.send_digest)),
                it("Отправить бэкап базы сейчас", bg(self.backup.run)))),
            it("Сервис", pystray.Menu(
                it("Тестировщик: проверить агента на сохранённых экранах", bg(self.tester.run)),
                it("Разборщик: открыть отчёт по последнему прогону", lambda: self.open_last_report()),
                it("Кладовщик и Сверщик: что известно сейчас", bg(self.crew_summary)),
                it("Открыть журнал", lambda: os.startfile(os.path.join(BASE, "v3_log.txt"))),
                it("Открыть папку снимков", lambda: os.startfile(os.path.join(BASE, "shots"))))),
            pystray.Menu.SEPARATOR,
            # --- управление ---
            it("Остановить текущий прогон (F12)", lambda: self.log.stop_flag.set()),
            it("Применить обновления (сервер, приложение, агент)",
               lambda: (self.deployer.request(reason="из трея"), self.notify("🔄 Обновление: применю, как только агент освободится"))),
            it("Перезапустить агента", lambda: self.restart_self()),
            it("Выход", lambda icon: self._exit_now(icon)),
        )
        self.icon = pystray.Icon("games_v4", self.make_image(), "Игры v4: ожидание", menu)
        threading.Thread(target=self._tray_menu_loop, daemon=True).start()
        self.icon.run()

    def _tray_menu_loop(self):
        """Списки окон в подменю трея pystray строит один раз и кэширует. Окна, которые вы открыли сами, в них не попадали
        (01.12). Раз в 5 с сверяем набор окон игр и, если он изменился, пересобираем меню."""
        last = None
        while True:
            time.sleep(5)
            try:
                sig = tuple((g, tuple(sorted(self.runner.raw_clients(g)))) for g in GAMES)
                if sig != last:
                    if last is not None and self.icon:
                        self.icon.update_menu()
                    last = sig
            except Exception:
                pass

    # ---------- офлайн-кач: отправить окна в офлайн ----------
    def _read_left_missing(self, force=False, games=None):
        """Настоящий остаток офлайна RF/Vampir - для аккаунтов, у которых его нет или он старше 20 ч.
        06.12: читали ТОЛЬКО в утреннем цикле; утро зависло, дозапуски из приложения не читали - весь день «≈8 ч»."""
        try:
            acc = self._open_accounts()
            want = {}
            for g in [g for g in GAMES if plug(g).reads_offline_left]:       # RF, Vampir: остаток виден только в окне игры
                if games is not None and g not in games:
                    continue

                def _stale(n, g=g):
                    v = self.registry._left().get(f"{g}|{n}")
                    return not v or self.registry.offline_left(g, n, max_age=20 * 3600) is None
                lst = [(n, h) for n, h in acc.get(g, []) if force or _stale(n)]
                if lst:
                    want[g] = lst
            if want:
                self.collector.read_left_all(want, self.registry.set_offline_left)
        except Stopped:
            raise
        except Exception as e:
            self.log(f"запас офлайна: чтение не вышло ({e!r})", level="warn")

    def _open_accounts(self):
        """Открытые окна включённых аккаунтов: g -> [(ник приложения, окно)], L2M - в порядке очереди."""
        out = {}
        for g in GAMES:
            lst = []
            for nick, slot in self.registry.all_accounts(g):
                if self.registry.is_off(g, nick):
                    continue
                h = None
                if not plug(g).title_has_nick:                # RF: ника в заголовке нет
                    ws_ = self.runner.raw_clients(g)
                    from core.cycle import nick_key as nk_
                    # карта запуска знает только окна, открытые агентом; окно, открытое вами, опознаётся как в сборщике
                    h = self.runner.map_window(g, nick, ws_) or next(
                        (w for w in ws_ if nk_(self.runner.acc_name(g, w)) == nk_(nick)), None)
                else:
                    from core.cycle import nick_key
                    h = next((w for w in self.runner.raw_clients(g)
                              if nick_key(self.runner.win_nick(g, w)) == nick_key(nick)), None)
                if h:
                    lst.append((nick, h))
            if plug(g).ordered_by_nick:
                lst.sort(key=lambda x: self.runner.order_key(g, x[0]))
            out[g] = lst
        return out

    def _offline_set(self, g, nick, left_min):
        hours = left_min / 60 if left_min else self.offline.hours.get(g, 8)
        if left_min:
            self.registry.set_offline_left(g, nick, left_min)
        self.registry.set_offline(g, nick, hours, "отправлено агентом" + (f", запас {left_min // 60} ч {left_min % 60} мин" if left_min else ""))

    # ---------- запись показом ----------
    def record_start(self, game, skill=None):
        if self.recorder.active:
            self.notify("🎬 Запись уже идёт - сначала «Остановить запись».")
            return
        self.set_pause(1, "запись показом")        # агент не трогает игры, пока вы показываете (текущий прогон - стоп)
        threading.Thread(target=self.recorder.start, args=(game, skill), daemon=True).start()

    def record_stop(self):
        threading.Thread(target=lambda: (self.recorder.stop(), self.set_pause(0, "запись показом закончена")),
                         daemon=True).start()

    def _skill_windows(self, g, skill):
        """Подменю трея: открытые окна игры по нику - выбрать, на каком проверить навык."""
        import pystray
        try:
            names = [self.runner.acc_name(g, h) for h in self.runner.raw_clients(g)]
        except Exception:
            names = []
        closed = []
        if plug(g).launch_picks_by_nick and skill == "morning":   # утренний прогон умеет сам запустить закрытое окно
            try:
                for r in self.registry._game_rows0(g):
                    n = r.get("nickname")
                    if n and r.get("slot") is not None and n not in names:
                        closed.append(n)
            except Exception:
                pass
        if plug(g).ordered_by_nick:
            names.sort(key=lambda n: self.runner.order_key(g, n))
            closed.sort(key=lambda n: self.runner.order_key(g, n))
        if not names and not closed:
            return [pystray.MenuItem("нет открытых окон", None, enabled=False)]
        return ([pystray.MenuItem(n, (lambda n: lambda: self._test_skill(g, skill, n))(n)) for n in names]
                + [pystray.MenuItem(f"{n} (закрыто - запущу)", (lambda n: lambda: self._test_skill(g, skill, n, True))(n))
                   for n in closed])

    def _test_skill(self, g, skill, nick, closed=False):
        if closed and skill == "morning":
            # закрытое окно: запуск лаунчером игры + полный прогон (как кнопка в приложении, «всё равно»)
            self.notify(f"🌅 Утренний прогон на окне {nick}: окно закрыто - запускаю его, потом награды")
            self.pick_jobs.append({"picks": [(g, nick)], "force": True})
            self.submit("collect_pick", f"утренний прогон (запуск окна) · {nick}")
            return
        if skill == "offline":
            self.offline_jobs.append({"only": (g, nick)})
            self.notify(f"🧪 Проверка ухода в офлайн на окне {nick} (с плёнкой): вопросы - в приложении (ПК → Пульт)")
            self.submit("offline_send", f"проверка офлайна · {nick}")
            return
        self.collect_only = (g, skill, nick)
        if skill == "morning":
            self.notify(f"🌅 Утренний прогон на окне {nick}: награды, карты, души, алхимия, потом сон. С плёнкой; "
                        "вопросы - в приложении (ПК → Пульт)")
            self.submit("collect", f"утренний прогон · {nick}")
            return
        self.notify(f"🧪 Проверка навыка «{skill}» на окне {nick}: вопросы - в приложении (ПК → Пульт)")
        self.submit("collect", f"проверка навыка {skill} · {nick}")

    def _exit_now(self, icon=None):
        """«Выход» из трея: гасим значок и точно завершаем процесс (фоновые потоки иначе держат его живым)."""
        self.log("выход из трея")
        try:
            self.log.stop_flag.set()
        except Exception:
            pass
        try:
            if icon:
                icon.stop()
        except Exception:
            pass
        threading.Timer(2.0, lambda: os._exit(0)).start()

    def _quit(self):
        """Выход для перезапуска деплоером (новый агент запускает restart.py)."""
        self.log.stop_flag.set()
        if self.statesync:
            self.statesync.stop()                   # память - обратно в v3
        if self.icon:
            self.icon.stop()
        else:
            os._exit(0)

    def deploy_loop(self):
        while True:
            time.sleep(20)
            try:
                self.deployer.tick()
            except Exception as e:
                self.log(f"деплой: ошибка {e!r}", level="error")

    def _hang_restart(self, gap):
        """Прогон молчит 15 мин: поток завис (так 06.12 Vampir висел 2 ч) - перезапускаем агента, раньше это делал только человек."""
        if getattr(self, "_hang_restarting", False):
            return
        self._hang_restarting = True
        self.log(f"прогон завис ({int(gap)} с тишины) - перезапускаю агента сам, стек в logs/hang_*.txt", level="error")
        self.restart_self()

    def restart_self(self):
        """Перезапуск через задачу «GameLauncher v3 RESTART» (создаётся setup_quick_start.bat): закроет этого агента
        и запустит нового, без окон и подтверждений."""
        self.log("перезапуск агента из трея")
        self.log.stop_flag.set()
        if self.statesync:
            self.statesync.push()                   # память - в v3 до перезапуска
        try:
            subprocess.Popen(["schtasks", "/run", "/tn", "GameLauncher v4 RESTART"], creationflags=0x08000000)
        except Exception as e:
            self.log(f"перезапуск не удался ({e!r}) - запустите setup_quick_start.bat один раз", level="error")

    def start(self, morning):
        self.morning_pending = bool(morning)       # утренний цикл ещё не прошёл - сбор наград ждёт его конца
        def _ollama():
            try:
                self.ai.ensure_running(self.log)
            except Exception as e:
                self.log(f"ИИ: не удалось запустить Ollama ({e!r})", level="warn")
        # в фоне: после включения ПК ждём автозагрузку Ollama до 3 минут - агент при этом уже работает
        threading.Thread(target=_ollama, daemon=True).start()
        self.log(f"=== агент v3 запущен (OCR: {'есть' if self.ocr.available else 'нет'}, приложение: "
                 f"{'подключено' if self.api.enabled else 'нет токена'}, Telegram: {'есть' if self.tg.token else 'нет'}, "
                 f"ИИ: {self.ai.status()[1]}) ===")
        def _skills():                      # список навыков - в приложение при старте (раньше - только при прогоне сборщика)
            try:
                time.sleep(6)
                self.collector.load_skills()
            except Exception as e:
                self.log(f"сборщик: список навыков не отправлен ({e!r})", level="warn")
        threading.Thread(target=_skills, daemon=True).start()
        try:
            self.registry.seed_from_diamonds(os.path.join(os.path.dirname(BASE), "diamonds.txt"))
        except Exception as e:
            self.log(f"реестр аккаунтов: разметка не удалась ({e!r})", level="warn")
        try:
            self.deployer.on_started()
        except Exception as e:
            self.log(f"деплой: метка запуска не записана ({e!r})", level="warn")
        for fn in (self.worker, self.poll_loop, self.watchdog_loop, self.hotkey_loop, self.team_loop, self.offline.loop,
                   self.deploy_loop, self.check_wait_loop, self.offline_schedule_loop):
            threading.Thread(target=fn, daemon=True).start()
        # агент обновили (код/картинки поменялись) - Тестировщик проверяет сохранённые экраны
        threading.Thread(target=lambda: (time.sleep(60), self.tester.check_on_start()), daemon=True).start()
        def _backfill():
            time.sleep(90)
            try:
                from core import metrics
                metrics.backfill(self.api, self.log.logdir, self.log)
            except Exception as e:
                self.log(f"табло: дозаливка не удалась ({e!r})", level="warn")
        threading.Thread(target=_backfill, daemon=True).start()
        if morning:
            threading.Thread(target=self.morning, daemon=True).start()
        self.tray()


if __name__ == "__main__":
    if not single_instance():
        ctypes.windll.user32.MessageBoxW(None, "Агент уже запущен (v3 или v4, значок в трее). Переключение - ярлыками «Agent v3» / «Agent v4».", "Игры v4", 0x40)
        sys.exit(0)
    try:
        Agent().start("--morning" in sys.argv)
    except Exception:
        # pythonw без консоли: ошибку запуска пишем в файл, иначе её не увидеть
        with open(os.path.join(BASE, "v3_crash.txt"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + traceback.format_exc() + "\n")
        ctypes.windll.user32.MessageBoxW(None, "Агент v4 не запустился. Подробности: v4\\v3_crash.txt", "Игры v4", 0x10)
        raise
