"""Agent v3: tray icon, commands from the app (instant), morning cycle, watchdog, Telegram.

Run: pythonw agent.py [--morning]
  --morning  - right after Windows login: wait for the network and run the full cycle.
Stop the current run: F12 or the "Stop" menu item.
"""
from autonomo.i18n import T  # noqa: E402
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
from autonomo import i18n  # noqa: E402  (message catalog)
from autonomo.plugins import get as plug  # noqa: E402  (game plugin: whatever is specific to each game)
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
GAME_KINDS = {"full", "check", "diamonds", "collect", "collect_pick", "offline_send"} | set(GAMES)     # jobs that touch the game windows
PAUSE_KINDS = {"pause1": 1, "pause2": 2, "pause4": 4, "resume": 0}   # "I'm playing" from the app
TITLES_G = TITLE                       # short game names - from plugins/<game>/layout.yaml
KIND_TITLES = {"offline_send": "окна в офлайн", "collect": "сбор наград", "collect_pick": "прогон выбранных окон", "diamonds": "алмазы", "full": "полный цикл", "check": "проверка", **{g: "только " + plug(g).title for g in GAMES}}


def load_cfg():
    cp = configparser.ConfigParser()
    cp.optionxform = str
    cp.read(CFG_PATH, encoding="utf-8")
    for s in ("app", "telegram", "watchdog", "paths", "team", "ai", "backup", "human", "ui"):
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
        # Autonomo transition period: one shared memory with v3 (take the fresher one at start, hand it back every 30 s and on exit)
        self.statesync = None
        try:
            from autonomo.platform.statesync import StateSync
            self.statesync = StateSync(BASE, os.path.join(os.path.dirname(BASE), "v3"))
            self.statesync.start()
        except Exception:
            self.statesync = None
        self.cfg = load_cfg()
        i18n.set_lang(self.cfg.get("ui", "lang", fallback="ru"))        # message language (autonomo/locales, plugins/*/locales)
        try:
            from core import shared as _shared
            _shared.configure(self.cfg)            # [speed] in config.ini - pace without code changes
        except Exception:
            pass
        try:
            # the only place that deletes files - core/safedel.py: only inside its own folders, with a deleted_log.txt journal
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
            steplog.install(BASE, self.log)       # step journal: all agent input (frames before/after)
        except Exception:
            pass
        self.log.hang_cb = self._hang_restart
        self.tg = Telegram(self.cfg.get("telegram", "token", fallback=""), self.cfg.get("telegram", "chat", fallback=""),
                           lambda chat: save_cfg_value("telegram", "chat", chat))
        # human-like rhythm: click and pause jitter, smooth cursor (turn off: [human] enabled = off)
        hc = self.cfg["human"]
        inputs.HUMAN.update(enabled=hc.get("enabled", "on") != "off", jitter=hc.getint("jitter_px", 3),
                            delay=hc.getint("delay_pct", 20) / 100, glide=hc.get("glide", "on") != "off")
        # click guard: the click must land in the window we work with (turn off: [safety] click_guard = off)
        sc = self.cfg["safety"] if self.cfg.has_section("safety") else {}
        inputs.GUARD.update(enabled=sc.get("click_guard", "on") != "off",
                            ignore_exes=tuple(x.strip().lower() for x in sc.get("click_guard_ignore", "").split(",") if x.strip()))
        inputs.LOG = self.log
        self.ocr = vision.Ocr("ru")
        self.ocr.on_error = lambda m: self.log(m, level="warn")
        self.ctx = Context(win, inputs, self.log, self.ocr, self.notify)
        # auto-labelling of frames for a future own detector (turn off: [ai] dataset = off)
        self.ctx.dataset = Dataset(BASE, self.log) if self.cfg.get("ai", "dataset", fallback="on") != "off" else None
        self.runner = Runner(BASE, self.ctx, self.cfg)
        self.q = queue.Queue()
        self.busy = ""
        self._hold_until = self._queue_hold = self._load_hold()      # Pause/F12 survives an agent restart (deploy, tray)
        self.last_check = time.time()
        self.last_full = 0.0
        self.dseen = ""
        self.wd_rand = random.random()
        self.icon = None
        # team of agents with no access to the games: PC Watchdog and Secretary
        self.secretary = Secretary(BASE, self.notify)
        self.deployer = Deployer(BASE, self.cfg.get("deploy", "app_dir",
                                                    fallback=os.path.join(os.path.expanduser("~"), "Desktop", "game-tracker")),
                                 self.log, self.notify, idle=lambda: not self.busy and self.q.empty(), quit_agent=self._quit,
                                 backend_url=self.cfg.get("app", "url", fallback="http://localhost:4000"),
                                 token=self.cfg.get("app", "token", fallback=""))
        self.guard = PcGuard()
        self.health = None
        self.last_state = None           # (ready, total, time) of the last check or full cycle
        try:                             # survives an agent restart (update): otherwise the summary says "no checks yet"
            with open(os.path.join(BASE, "last_state.json"), encoding="utf-8") as f:
                ls = json.load(f)
            if time.time() - ls[2] < 86400:
                self.last_state = tuple(ls)
        except (OSError, ValueError, IndexError, TypeError):
            pass
        self.started = time.time()
        # "I'm playing" mode: until this time the agents do not touch the games, their jobs are postponed
        self.pause_path = os.path.join(BASE, "pause.json")
        self.pause_until, self.deferred = 0.0, []
        try:
            with open(self.pause_path, encoding="utf-8") as f:
                d = json.load(f)
            self.pause_until, self.deferred = float(d.get("until", 0)), list(d.get("deferred", []))
        except (OSError, ValueError):
            pass
        # local neural network for the AI agents (Ollama on this PC); the model is loaded only for the duration of a question
        self.ai = LocalAI(self.cfg.get("ai", "url", fallback="http://localhost:11434"),
                          self.cfg.get("ai", "model", fallback="qwen3-vl:8b-instruct"))
        # AI agent "Scout": maintenance windows from official announcements; while they last, windows of that game are not repaired
        # AI agent "Operator": what to press on an unfamiliar game screen (learned rules first, then the neural network)
        from core.ai_operator import Operator
        self.operator = Operator(BASE, self.ai, self.api, self.log, self.ctx, self.notify, quiet=self.quiet_now)
        self.ctx.ai_unknown = self.operator.handle
        self.ctx.ai_seen = self.operator.seen
        self.ctx.ai_failed = self.operator.failed
        # Tester (real screens -> check after changes), Anchor Fixer, Failure Analysis, Predictor
        from core.tester import ReplayStore, Tester
        from core.anchor_fixer import AnchorFixer
        from core.analyst import Analyst, Predictor
        self.ctx.replay = ReplayStore(BASE, self.log)
        self.tester = Tester(BASE, self.runner.games, self.log, self.notify)
        self.tester.ocr = self.ocr                    # check of text-recognition snapshots
        from core.tester import check_samples
        self.fixer = AnchorFixer(BASE, self.runner.games, self.api, self.log, self.notify, win,
                                 verify=lambda games=None: check_samples(games or self.runner.games, os.path.join(BASE, "replay")))
        self.ctx.anchor_fix = self.fixer.on_unknown
        say = lambda key, text, urgent: self.secretary.say(key, text, urgent)
        from core.resources import Priorities, parse_cores
        import psutil as _ps
        self.prio = Priorities([g.exe for g in self.runner.games.values()], self.log,
                               cores=parse_cores(self.cfg.get("resources", "game_cores", fallback="2-"), _ps.cpu_count() or 1),
                               eco=self.cfg.get("resources", "eco", fallback="on") != "off",
                               fresh_sec=self.cfg.getint("resources", "fresh_sec", fallback=300))
        self.analyst = Analyst(BASE, self.ai, self.log, say)
        self.predictor = Predictor(BASE, self.log, say)
        self.scout = Scout(BASE, self.ai, self.api, self.log,
                           lambda text: self.secretary.say("scout:" + text[:80], text, True))
        self.runner.maintenance = self.scout.active
        self.runner.on_postpone = self.scout.postpone        # 09.12: a patch / closed server seen at launch
        # account registry (the "PC" page in the app): which launcher profiles to launch and check
        self.registry = Registry(self.api, BASE, self.log)
        reg = self.registry
        # offline farming: accounts closed on purpose are not opened, not read and not counted as a failure
        self.runner.slots = lambda g: [c for c in reg.slots(g) if not reg.is_off(g, reg.name(g, c))]
        self.runner.slot_name = reg.name
        self.runner.watch = lambda g: [n for n in reg.watch(g) if not reg.is_off(g, n)]
        self.runner.watch_all = reg.watch
        self.runner.is_off = reg.is_off
        for g in GAMES:
            plug(g).on_registry(self.runner, reg)        # L2M: the main Purple account is offline - the launcher does not open it
        hours = {g: self.cfg.getfloat("offline", g, fallback=plug(g).offline_hours_default) for g in GAMES}
        self.offline = OfflineWatch(self.runner, reg, self.api, self.log, self.notify, self.submit,
                                    lambda: self.busy, hours)
        self.runner.offline_lines = self.offline.lines
        self.runner.on_offline_left = lambda g, nick, mins: reg.set_offline_left(g, nick, mins)
        # Collector: which paid/irreversible actions you allowed ([collector] allow in config.ini)
        allow = {a.strip() for a in self.cfg.get("collector", "allow", fallback="").split(",") if a.strip()}
        self.collector = Collector(self.runner, self.log, self.notify, allow, self.api, BASE)
        from core.crew import Crew                  # Log Analyst, Storekeeper, Timekeeper (files only, no load)
        self.crew = Crew(BASE, self.log, say)
        self.collector.crew = self.crew
        self.offline_jobs = __import__('collections').deque()   # "go offline" jobs in queue order
        self.pick_jobs = __import__('collections').deque()      # "run selected windows" jobs (from the app)
        self.recorder = Recorder(self.runner, self.ctx, self.log, self.notify, BASE)
        # window queue (a game whose windows go in order) - from the app (numbers 1..9 on accounts); while there are no numbers - from
        # config.ini [l2m] characters. While there is only one such game - one list (runner.l2m_order, the launcher sees the same one)
        cfg_order = list(self.runner.l2m_order)
        ordered = [g for g in GAMES if plug(g).ordered_by_nick]

        def _order(rows):
            for g in ordered:
                names = reg.order(g)
                if not any(r.get("ord") for r in rows if r.get("slot") in (0, 1, 2)):
                    reg.seed_order(g, cfg_order)
                    continue
                if names and names != self.runner.l2m_order:
                    self.runner.l2m_order[:] = names            # the same list for launching (launch.l2m_order)
                    self.log(T("agent.queue_from_app", game=TITLE[g], names=', '.join(names)))
        reg.on_rows = _order
        self.runner.registry_rows = lambda: self.registry.rows
        self.runner.diamonds_app = self.diamonds_app
        # app database backup: once a day, an encrypted archive to Telegram
        self.backup = Backup(self.cfg, BASE, self.tg, self.log, lambda key, text, urgent: self.secretary.say(key, text, urgent))
        if not self.ocr.available:
            self.log(T("agent.windows_ocr_is_unavailable_working", error=self.ocr.error), level="warn")

    # ---------- notifications ----------
    def quiet_now(self):
        """Quiet hours ([team] quiet = 00:30-07:00): you are asleep - questions and non-critical messages wait until morning."""
        q = self.cfg.get("team", "quiet", fallback="00:30-07:00").strip()
        if not q or q == "off" or "-" not in q:
            return False
        a, b = [x.strip() for x in q.split("-", 1)]
        now = time.strftime("%H:%M")
        return a <= now < b if a <= b else (now >= a or now < b)

    URGENT_MARKS = ("⚠️", "❌", "🛑")

    BUNDLE_KEYS = ("Полный цикл", "Сбор наград", "Алмазы ·", "Офлайн-кач")

    def notify(self, text, photo=None):
        # 10.12: the reports of one run (cycle, collection, diamonds) go as ONE message, sent when the run ends
        if getattr(self, "_bundle", None) is not None and text.split("\n", 1)[0] and any(k in text.split("\n", 1)[0] for k in self.BUNDLE_KEYS):
            self._bundle.append(text)
            if photo:
                self._bundle_photo = photo
            return
        # quiet hours: non-critical (not ⚠️/❌) goes to the morning summary instead of waking you by phone
        if self.quiet_now() and not text.lstrip().startswith(self.URGENT_MARKS) and getattr(self, "secretary", None):
            q = self.secretary.st["queue"]
            short = text if len(text) < 600 else text[:600] + "…"
            if short not in q:
                q.append(short)
                self.secretary._save()
            return
        try:                                            # 10.12: what really went to Telegram - to show real examples later
            with open(os.path.join(BASE, "telegram_sent.log"), "a", encoding="utf-8") as _f:
                _f.write(f"=== {time.strftime('%Y-%m-%d %H:%M:%S')}\n{text}\n")
        except OSError:
            pass
        if not self.tg.send(text, photo):
            if self.tg.token:
                self.log(T("agent.telegram_not_sent", last_error=self.tg.last_error), level="warn")

    # ---------- running jobs one at a time ----------
    # checks you start yourself run at once; automatic ones (watchdog, end of pause/offline/maintenance...) wait
    # until you step away from the PC: a queued check brings all game windows to the foreground and gets in the way of work
    USER_CHECKS = ("вручную", "вы ответили: это вылет")
    AWAY_SEC = 180

    AUTO_SRC = ("сторож", "после техработ", "предсказатель", "после закрытия лаунчера", "(вы отошли)", "после паузы",
                "умная очередь", "утренний автозапуск", "вылет окна")        # launches without you: do not start for 30 minutes after Pause/F12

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
        """Pause/Break and F12: stop the current run, clear the queue and block auto-launches for 30 minutes."""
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
        self.log(T("agent.stop_pause_f12_the_current", n=n), level="warn")

    def submit(self, kind, source, cid=None):
        if cid is None and time.time() < getattr(self, "_hold_until", 0) and any(a in source for a in self.AUTO_SRC):
            if getattr(self, "_hold_logged", 0) < time.time() - 60:
                self._hold_logged = time.time()
                self.log(T("agent.is_not_started_you_stopped", source=source))
            return
        if (kind == "check" and cid is None and source not in self.USER_CHECKS
                and not source.endswith("(вы отошли)") and win.idle_seconds() < self.AWAY_SEC):
            if not getattr(self, "waiting_check", None):
                self.waiting_check = source
                self.log(T("agent.check_postponed_you_are_at", source=source))
            return
        self.q.put((kind, source, cid))

    def offline_submit(self, job, source, cid=None):
        """Sending to offline: job = {pick: [(game, nick)] | None - all, only: (game, nick) - check with a film,
                unattended: True - on schedule (nobody will answer: an unlearned window is skipped)}."""
        self.offline_jobs.append(job)
        self.submit("offline_send", source, cid)

    def offline_schedule_loop(self):
        """Scheduled offline from the app: rule = time + weekdays + all windows or selected accounts.
                Fires once a day within 30 min after the time (the PC may have been busy); skipped during an "I'm playing" pause."""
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
                        self.log(T("agent.offline_by_schedule_skipped_i", v=rule['time'], who=who))
                        self.notify(T("agent.offline_by_schedule_skipped_the", v=rule['time']))
                        continue
                    self.log(T("agent.offline_by_schedule", v=rule['time'], who=who))
                    self.offline_submit({"pick": pick or None, "unattended": True}, f"по расписанию {rule['time']}")
            except Exception as e:
                self.log(T("agent.offline_by_schedule_error", e=e), level="warn")

    def check_wait_loop(self):
        """Deferred automatic check: you have not touched the PC for 3 min - run it (however long we waited)."""
        while True:
            time.sleep(15)
            src = getattr(self, "waiting_check", None)
            if not src or self.busy or not self.q.empty() or self.paused():
                continue
            if win.idle_seconds() >= self.AWAY_SEC:
                self.waiting_check = None
                self.submit("check", f"{src} (вы отошли)")

    def _finish(self, rid, t_run, ok, summary, ready=None, total=None):
        """Run result to the app + quality-board metrics (computed from this run's journal)."""
        try:                                           # step journal: the run is over - no more waiting frames are written
            from core import steplog
            if steplog.INSTANCE is not None:
                steplog.INSTANCE.stop()
        except Exception:
            pass
        try:                                           # window lists in the tray menu are cached - refresh after a run
            if self.icon:
                self.icon.update_menu()
        except Exception:
            pass
        m = None
        try:
            from core import metrics
            m = metrics.for_run(self.log.logdir, t_run)
            if m and self.busy == "full":            # for the team diagram: the last full cycle
                self.last_score = {"at": time.strftime("%H:%M"), "secs": m.get("secs", 0),
                                   "guesses": sum((m.get("guess") or {}).values())}
        except Exception as e:
            self.log(T("agent.dashboard_metrics_were_not_calculated", e=e), level="warn")
        self.api.run_finish(rid, ok, summary, ready, total, metrics=m)

    def _notify_diamonds(self, ready, total):
        dl = getattr(self.runner, "diamond_lines", [])
        head = [f"{'💎' if ready == total else '⚠️'} Алмазы · {ready}/{total}", ""] + dl
        self.notify("\n".join(head))

    def _flush_bundle(self):
        """The run is over: everything collected into the bundle goes out as one message (urgent parts first)."""
        parts, photo = getattr(self, "_bundle", None) or [], getattr(self, "_bundle_photo", None)
        self._bundle, self._bundle_photo = None, None
        if not parts:
            return
        parts.sort(key=lambda t: 0 if t.lstrip().startswith(self.URGENT_MARKS) else 1)
        self.notify("\n\n━━━━━━━━\n\n".join(parts), photo)

    def diamonds_app(self, what, sent=0, total=0):
        """"Update diamonds" button in the app: "in progress" at the start and the result at the end (v1 used to do this)."""
        if what == "pending":
            self.api._req("GET", "/api/diamonds/pending")
        else:
            self.api._req("POST", "/api/diamonds/done", {"ok": sent > 0, "sent": sent, "total": total})

    # ---------- "I'm playing" mode ----------
    def paused(self):
        return time.time() < self.pause_until

    def _save_pause(self):
        try:
            with open(self.pause_path, "w", encoding="utf-8") as f:
                json.dump({"until": self.pause_until, "deferred": self.deferred}, f, ensure_ascii=False)
        except OSError:
            pass

    def set_pause(self, hours, source="трей"):
        """hours > 0 - pause for that many hours (from now); 0 - lift the pause."""
        if hours <= 0:
            if self.pause_until:
                self.pause_until = time.time() - 1     # the end of the pause is handled by team_loop
                self._save_pause()
                self.log(T("agent.i_m_playing_pause_lifted", source=source))
            return
        self.pause_until = time.time() + hours * 3600
        self._save_pause()
        until = time.strftime("%H:%M", time.localtime(self.pause_until))
        self.log(T("agent.i_m_playing_pause_until", until=until, source=source))
        if self.busy in GAME_KINDS:
            self.log.stop_flag.set()                 # you sat down to play - stop the current run, repeat it after the pause
        self.notify(T("agent.i_m_playing_mode_until", until=until))
        self.update_icon()

    def pause_tick(self):
        """The pause is over: do the postponed job (a full cycle beats a check) or just check the windows."""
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
        self.log(T("agent.pause_ended_log", what=', '.join(KIND_TITLES.get(k, k) for k in todo)))
        self.notify(T("agent.pause_ended_notify", what=T("agent.pause_ended_start_full") if todo == ['full'] else T("agent.pause_ended_check_later") if win.idle_seconds() < self.AWAY_SEC else T("agent.pause_ended_checking")))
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
                self.log(T("agent.i_m_playing_postponed_until", v=KIND_TITLES.get(kind, kind), until=until))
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
            self._bundle, self._bundle_photo = [], None
            try:                                       # step journal: its own folder for each run (and for the full cycle)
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
                    # windows were already put to sleep one by one right after reading - a second check pass is not needed
                    self._notify_diamonds(ready, total)
                elif kind == "offline_send":
                    job = self.offline_jobs.popleft() if self.offline_jobs else {}
                    ready, total, summary = self.collector.send_offline_all(
                        self._offline_set, self._open_accounts(), only=job.get("only"), pick=job.get("pick"),
                        unattended=job.get("unattended", False))
                elif kind == "collect_pick":
                    job = self.pick_jobs.popleft() if self.pick_jobs else {}
                    self._launch_closed_picks(job.get("picks") or [], bool(job.get("force")))
                    self.collector.unattended = bool(job.get("unattended"))      # smart queue - without you, only "Self"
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
                    if not only and not simulated:        # the simulation does not mark the day as collected
                        self._collect_mark()
                    if not only and not simulated:
                        self._read_left_missing()          # 06.12: "collect rewards" from the app also reads the offline reserve
                elif kind == "check":
                    ready, total, summary = self.runner.check_all(source)
                    self.last_check = time.time()
                    self._set_state(ready, total)
                else:
                    # diamonds after a full cycle - the same way as the "Update diamonds" button: numbers and results to Telegram,
                    # windows woken by reading go back to power saving (the first version used to launch "blind")
                    self.runner.skip_games = set()
                    self.runner.order_games = []
                    if kind == "full" and source.startswith("утренний"):
                        try:                                # scenario builder: games switched off for the morning
                            self.collector.load_scenarios()
                            self.runner.skip_games = set(((getattr(self.collector, "scen", {}) or {}).get("morning") or {})
                                                         .get("games_off") or [])
                            self.runner.order_games = list(((getattr(self.collector, "scen", {}) or {}).get("morning") or {})
                                                           .get("game_order") or [])
                        except Exception as e:
                            self.log(T("agent.scenarios_not_read_going_by", e=e), level="warn")
                    ready, total, summary = self.runner.full_cycle(only=None if kind == "full" else kind, source=source,
                                                                   diamonds=False)
                    self.last_full = time.time()
                    self.last_check = time.time()
                    if kind == "full":
                        self.restore_unopened_offline()
                        self._set_state(ready, total)
                        # diamonds were already read during the cycle (the window was awake) - only the unread ones here
                        dr, dt, _ = self.runner.read_diamonds(from_app=False, pre=getattr(self.runner, "_dia_done", {}))
                        self._notify_diamonds(dr, dt)
                        # once a day: the real offline reserve of RF/Vampir. 06.12: it was read ONLY in the morning cycle - the morning
                        # hung and was stopped, app-triggered launches did not read it, and "≈8 h" stayed all day.
                        # Now - in the morning and in any full cycle, if it has not been read yet today.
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
                self.log(T("agent.run_stopped_f12_menu"), level="warn")
                self._finish(rid, t_run, False, summary)
            except Exception as e:
                summary = f"ошибка: {e!r}"
                self.log(T("agent.agent_error", tb=traceback.format_exc()), level="error")
                self._finish(rid, t_run, False, summary)
            finally:
                self._flush_bundle()
                if getattr(self.runner, "launch_lost", False):     # closing the launcher took the windows down - bring them back up
                    self.runner.launch_lost = False
                    self.submit("check", "после закрытия лаунчера")
                if kind == "full":
                    self.morning_pending = False
                self.log.run_id = None
                if cid:
                    self.api.command_done(cid, ok, summary)
                self.busy = ""
                self.update_icon()
                if not self.paused() and self.q.empty():         # between runs the game windows are minimised ([windows])
                    try:
                        self.runner.park_all()
                    except Exception as e:
                        self.log(T("agent.windows_did_not_minimise", e=e), level="warn")
                threading.Thread(target=self._push_team, daemon=True).start()
                # failure analysis runs in the background, without delaying the next commands
                threading.Thread(target=self.analyst.after_run, args=(KIND_TITLES.get(kind, kind), t_run, ok),
                                 daemon=True).start()

    # ---------- commands from the app (long-poll) ----------
    def poll_loop(self):
        while True:
            if not self.api.enabled:
                time.sleep(60)
                continue
            t0 = time.time()
            state = ("busy:" + self.busy if self.busy else
                     "pause:" + time.strftime("%H:%M", time.localtime(self.pause_until)) if self.paused() else "idle")
            r = self.api.next_command(state, self.dseen)
            # "machine gun" guard: if the server answered instantly with no command - do not hammer it again right away
            if r is not None and not r.get("command") and not r.get("diamonds") and time.time() - t0 < 2:
                time.sleep(3)
            if r and r.get("diamonds"):
                # "Update diamonds" in the app: the request is picked up and executed by the first version that we launch
                self.dseen = r["diamonds"]
                self.log(T("agent.app_update_diamonds"))
                self.submit("diamonds", "по кнопке из приложения", "app")
            elif r and r.get("command"):
                c = r["command"]
                kind = c.get("kind")
                if kind == "stop":
                    # "Stop" in the app: stops the current run at once (polling runs in its own thread)
                    if self.busy:
                        self.log(T("agent.app_stop_stopping_the_run"))
                        self.log.stop_flag.set()
                    self.api.command_done(c.get("id"), True, "остановлено" if self.busy else "агент ничего не делал")
                elif kind == "offline_closed":
                    # "Closed windows -> offline" in the app: the windows are not touched, only marked
                    self.log(T("agent.app_closed_windows_to_offline"))
                    out = self.offline.mark_closed("приложение")
                    self.api.command_done(c.get("id"), True, f"в офлайн: {len(out)}")
                elif kind in PAUSE_KINDS:
                    self.set_pause(PAUSE_KINDS[kind], "приложение")
                    self.api.command_done(c.get("id"), True, "пауза снята" if not PAUSE_KINDS[kind] else
                                          "пауза до " + time.strftime("%H:%M", time.localtime(self.pause_until)))
                elif kind == "offline_send":
                    pick = [(a.get("game"), a.get("nick")) for a in ((c.get("args") or {}).get("accounts") or [])]
                    self.log(T("agent.app_offline", what=', '.join(f'{g} {n}' for (g, n) in pick) if pick else T("agent.all_windows")))
                    self.offline_submit({"pick": pick or None}, "по кнопке из приложения", c.get("id"))
                elif kind == "collect" and ((c.get("args") or {}).get("accounts")):
                    # "Run" selected windows from the app: in "Queue" order, those already run in this game day
                    # are skipped (unless "Anyway")
                    a = c.get("args") or {}
                    picks = [(x.get("game"), x.get("nick")) for x in a["accounts"] if x.get("game") and x.get("nick")]
                    self.log(T("agent.app_run_windows", names=', '.join(f'{g} {n}' for (g, n) in picks), force=T("agent.anyway") if a.get('force') else ''))
                    self.pick_jobs.append({"picks": picks, "force": bool(a.get("force"))})
                    self.submit("collect_pick", "по кнопке из приложения", c.get("id"))
                elif kind in KIND_TITLES:
                    self.log(T("agent.app_command", v=KIND_TITLES[kind]))
                    self.submit(kind, "по кнопке из приложения", c.get("id"))
            elif r is None:
                time.sleep(10)          # server unavailable - try again later

    # ---------- watchdog ----------
    def watchdog_loop(self):
        while True:
            time.sleep(60)
            every = self.cfg.getint("watchdog", "every_min", fallback=120)
            if inputs.HUMAN["enabled"]:          # the watchdog does not come strictly on the clock: ±15% on the interval
                every = every * (0.85 + 0.3 * self.wd_rand)
            if every <= 0 or self.busy or not self.q.empty() or self.paused():
                continue
            if time.time() - self.last_check < every * 60 or time.time() - self.last_full < 20 * 60:
                continue
            if win.idle_seconds() < 300:     # someone is working at the PC - check later
                continue
            self.last_check = time.time()
            self.wd_rand = random.random()
            self.submit("check", "сторож")

    # ---------- PC Watchdog and Secretary (do not touch the games) ----------
    HEALTH_KEYS = {"gpu_hot": "Температура видеокарты", "gpu_stuck": "Видеокарта", "vram": "Видеопамять",
                   "ram": "Оперативная память", "disk": "Системный диск", "commit": "Закреплённая память"}

    def _after_drops(self):
        """The Collector found crashed clients (the "Не удалось переместиться" window, character selection) - the check will bring the windows up.
                Offline farming that you set yourself is not opened by the check."""
        d = list(getattr(self.collector, "dropped", None) or [])
        if not d:
            return
        names = ", ".join(f"{g} {n}" for g, n in d)
        self.log(T("agent.collector_clients_crashed_after_the", names=names), level="warn")
        self.notify(T("agent.client_crash_after_the_run", names=names))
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
            self.notify(T("agent.no_run_reports_yet_one"))

    def crew_summary(self):
        lines = self.crew.store.summary() or ["запас материалов: данных пока нет (появятся после разбора сумки в алхимии)"]
        self.notify(T("agent.storekeeper_report", lines='\n'.join(lines), timekeeper=self.crew.time.describe()))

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
            t["collector"]["days"] = self.collector.days_today()      # {'game|nick': 'HH:MM'} - run in this game day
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
        """"_мусор_*" junk folders in the root: the agent does not delete them, it only reminds once a week (after 14 days)."""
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
        """Team pulse: who checked what - shows the agents are working even when there is nothing new."""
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
            self.log(T("agent.team_pulse", e=e), level="warn")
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
        try:                                     # copy of the summary on the PC - so it can be reviewed without Telegram
            with open(os.path.join(BASE, "digest_last.txt"), "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M") + "\n" + "\n".join(str(x) for x in lines))
        except OSError:
            pass
        self.log(T("agent.secretary_digest_sent"))

    # ---------- Collector: once a day ----------
    def _collect_path(self):
        return os.path.join(BASE, "collector_state.json")

    def _launch_closed_picks(self, picks, force):
        """L2M windows selected in the app that are closed: launch them from Purple one by one (if they still need a run
                and are not offline). Other games are not launched - only the already open ones."""
        try:
            from core.cycle import nick_key
            r = self.runner
            for pg in [g for g in GAMES if plug(g).launch_picks_by_nick]:      # L2M: from the Purple gear by nick
                have = {nick_key(r.win_nick(pg, h)) for h in r.raw_clients(pg)}
                miss = []
                for g, n in picks:
                    if g != pg or nick_key(n) in have:
                        continue
                    if not force and self.collector.day_done(g, n):
                        continue
                    miss.append(n)
                if miss:
                    for n in miss:                              # you picked the window yourself - it is online in the game again, the offline mark is removed
                        if self.registry.is_off(pg, n):
                            self.log(T("agent.window_launch_was_in_offline", n=n))
                            self.registry.set_offline(pg, n, None)
                    plug(pg).launch_picked(r, miss)
            # RF / Vampir: a closed window of a selected account - launch it from the launcher (even if the day's run was done: the window
            # is closed, so it must be launched; the reward collection itself will later skip "already run" ones unless "Anyway")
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
                        self.log(T("agent.window_launch_the_profile_is", v=TITLES_G.get(g, g), n=n))
                if want:
                    for n in want:
                        if self.registry.is_off(g, n):
                            self.log(T("agent.window_launch_was_in_offline", n=n))
                            self.registry.set_offline(g, n, None)
                    failed = r.launch_closed(g, want, "запуск из приложения")
                    if failed:
                        self.notify(T("agent.the_window_did_not_start", v=TITLES_G.get(g, g), v2=', '.join(failed)))
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(T("agent.launching_closed_windows_failed", e=e), level="error")

    def _collect_mark(self):
        with open(self._collect_path(), "w", encoding="utf-8") as f:
            json.dump({"last": time.strftime("%Y-%m-%d")}, f)

    def collect_tick(self):
        """Smart collection queue: every open window has a "debt" per game day. As soon as the agent is free, the cycle
                is finished and the window is open, it is collected (only skills in "Self"). A failure is retried after 2 min, 3 attempts in total,
                then a Telegram notification. There is no "after HH:MM" time: the debt is closed by readiness, not by the clock."""
        if not self.cfg.get("collector", "time", fallback="").strip():      # empty in config.ini - auto-collection is off
            return
        if self.busy or not self.q.empty() or self.paused() or self.quiet_now():
            return
        if time.time() < getattr(self, "_queue_hold", 0):
            return                              # you stopped the run (Pause/F12) - auto-collection stays away for 30 minutes
        if getattr(self, "morning_pending", False) and win.uptime_seconds() < 3600:
            return                              # the PC was just switched on: the morning cycle brings up the windows first, then collection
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
                        self.notify(T("agent.reward_collection_failed_in_3", g=g, nick=nick))
                    continue
                if now >= st["next"]:
                    owed.append((g, nick))
        if not owed:
            return
        for k in owed:
            debt[k]["n"] += 1
            debt[k]["next"] = now + 120
        self.log(T("agent.smart_queue_debt", items=', '.join(T("agent.debt_item", g=g, n=n, att=debt[g, n]['n']) for (g, n) in owed)))
        self.pick_jobs.append({"picks": owed, "force": False, "unattended": True})
        self.submit("collect_pick", "умная очередь: долг сбора")

    def team_loop(self):
        last_snap = 0.0
        last_scout = time.time() - 6900       # first look at announcements ~5 minutes after start
        while True:
            try:
                self.pause_tick()
                if time.time() - last_snap >= 60:          # once a minute - live diagram in the app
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
                            self.log(T("agent.pc_watchdog", text=text), level="warn" if urgent else "info")
                    now_keys = {k for k, _, _ in found}
                    for key, name in self.HEALTH_KEYS.items():
                        if key not in now_keys and key in self.secretary.st["sent"]:
                            self.secretary.resolved(key, f"{name}: снова в норме")
                # Scout: announcements every N minutes; after maintenance ends - a window check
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
                        self.log(T("agent.scout_maintenance_of_is_over", v=w['game']))
                        self.submit("check", "после техработ")
                self.collect_tick()                      # Collector - once a day after the reset
                self.fixer.poll()                        # your "Accept/Keep" answers about anchor pictures
                hm = time.strftime("%H:%M")
                if hm in self.predictor.extra_checks() and getattr(self, "_extra_done", "") != hm and not self.busy:
                    self._extra_done = hm
                    self.log(T("agent.predictor_failures_are_frequent_at"))
                    self.submit("check", "предсказатель")
                if self.backup.due() and not self.busy:
                    self.backup.run()
                hhmm = self.cfg.get("team", "digest_time", fallback="09:00")
                if (hhmm and hhmm != "off" and self.secretary.digest_due(hhmm) and not self.busy
                        and (self.last_state or time.time() - self.started > 1800)):
                    self.send_digest()
            except Exception as e:
                self.log(T("agent.pc_watchdog_secretary_error", e=e), level="warn")
            time.sleep(60)

    # ---------- F12 ----------
    def hotkey_loop(self):
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, 0x4000, 0x7B):     # MOD_NOREPEAT, VK_F12
            # F12 is taken (e.g. by Steam) - fallback key Pause/Break, nobody uses it
            if not user32.RegisterHotKey(None, 1, 0x4000, 0x13):
                self.log(T("agent.f12_and_pause_are_taken"), level="warn")
                return
            self.log(T("agent.stop_key_pause_break_f12"))
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:
                self.stop_all()

    # ---------- morning start ----------
    def morning(self):
        up = win.uptime_seconds()
        if up < 150:
            self.log(T("agent.preparation_the_pc_was_turned", v=int(150 - up)))
            time.sleep(150 - up)
        t0 = time.time()
        while time.time() - t0 < 600:
            r = subprocess.run(["ping", "-n", "1", "-w", "2000", "8.8.8.8"], capture_output=True,
                               creationflags=0x08000000)
            if r.returncode == 0:
                break
            if time.time() - t0 < 6:
                self.log(T("agent.preparation_no_internet_waiting_up"), level="warn")
            time.sleep(5)
        if inputs.HUMAN["enabled"]:              # the morning start is not at the same second every day
            time.sleep(random.uniform(0, self.cfg.getint("human", "morning_max_sec", fallback=120)))
        self.wake_offline("утренний запуск")
        self.submit("full", "утренний автозапуск")

    def _simulate_collect(self):
        """The same collection that runs on schedule at 08:05: without you, only skills in "Self" mode; the day is not marked."""
        if not self.collector.has_auto():
            self.notify(T("agent.morning_collection_imitation_no_skills"))
            self.log(T("agent.morning_collection_imitation_no_skills"))
            return
        self.collect_scheduled = True
        self.collect_simulated = True
        self.log(T("agent.morning_collection_imitation_starting_as"))
        self.submit("collect", "имитация утреннего сбора")

    def wake_offline(self, why):
        """Take all accounts out of offline farming: the full cycle opens their windows and brings them to farming. -> how many were released."""
        n, names = 0, []
        try:
            for g, nick, _slot in list(self.offline.accounts()):
                if self.registry.is_off(g, nick):
                    until = self.registry.offline(g).get(nick) or 0       # remember the deadline: if the window does not open - put offline back
                    self.__dict__.setdefault("_woken", {})[(g, nick)] = until
                    self.registry.set_offline(g, nick, None)
                    self.offline.seen.pop((g, nick), None)
                    names.append(f"{g} {nick}")
                    n += 1
        except Exception as e:
            self.log(T("agent.offline_farming_could_not_be", e=e), level="warn")
        if n:
            self.log(T("agent.offline_lifting", why=why, n=n, names=', '.join(names)))
            self.notify(T("agent.offline_farming_lifted_acc_i", why=why, n=n))
        return n

    def windows_state(self):
        """{'game|nick': is the window open} per registry account (where known) - the app shows "window closed"
                instead of "farming" (01.12: three L2M with no windows looked like "all farming")."""
        out = {}
        for g, nick, slot in list(self.offline.accounts()):
            p = self.offline.present(g, nick, slot)
            if p is not None:
                out[f"{g}|{nick}"] = bool(p)
        return out

    def restore_unopened_offline(self):
        """After the full cycle: whoever's window never opened (e.g. not enough video memory), the in-game offline keeps
                running - restore the mark in the app for the rest of the term instead of leaving "offline ended". On 01.12 morning
                Several L2M accounts were lost this way."""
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
            self.log(T("agent.offline_window_not_opened", names=', '.join(back)), level="warn")
            self.notify(T("agent.windows_not_opened_notify", names='\n'.join(back)))
        return back

    # ---------- tray ----------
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
            # --- launch ---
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
            # --- skills, offline, pause ---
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
            # --- service ---
            it("Telegram", pystray.Menu(
                it("Прислать сводку сейчас", bg(self.send_digest)),
                it("Отправить бэкап базы сейчас", bg(self.backup.run)))),
            it("Сервис", pystray.Menu(
                it("Тестировщик: проверить агента на сохранённых экранах", bg(self.tester.run)),
                it("Разборщик: открыть отчёт по последнему прогону", lambda: self.open_last_report()),
                it("Кладовщик и Сверщик: что известно сейчас", bg(self.crew_summary)),
                it("Открыть журнал", lambda: os.startfile(os.path.join(BASE, "agent_log.txt"))),
                it("Открыть папку снимков", lambda: os.startfile(os.path.join(BASE, "shots"))))),
            pystray.Menu.SEPARATOR,
            # --- control ---
            it("Остановить текущий прогон (F12)", lambda: self.log.stop_flag.set()),
            it("Применить обновления (сервер, приложение, агент)",
               lambda: (self.deployer.request(reason="из трея"), self.notify(T("agent.update_i_will_apply_it")))),
            it("Перезапустить агента", lambda: self.restart_self()),
            it("Выход", lambda icon: self._exit_now(icon)),
        )
        self.icon = pystray.Icon("games_v4", self.make_image(), "Игры v4: ожидание", menu)
        threading.Thread(target=self._tray_menu_loop, daemon=True).start()
        self.icon.run()

    def _tray_menu_loop(self):
        """pystray builds the window lists in the tray submenu once and caches them. Windows you opened yourself were not in them
                (01.12). Every 5 s we compare the set of game windows and rebuild the menu if it changed."""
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

    # ---------- offline farming: send windows offline ----------
    def _read_left_missing(self, force=False, games=None):
        """The real offline reserve of RF/Vampir - for accounts that have none or whose value is older than 20 h.
                06.12: it was read ONLY in the morning cycle; the morning hung, app-triggered launches did not read it - "≈8 h" all day."""
        try:
            acc = self._open_accounts()
            want = {}
            for g in [g for g in GAMES if plug(g).reads_offline_left]:       # RF, Vampir: the reserve is visible only in the game window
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
            self.log(T("agent.offline_reserve_reading_failed", e=e), level="warn")

    def _open_accounts(self):
        """Open windows of enabled accounts: g -> [(app nick, window)], L2M in queue order."""
        out = {}
        for g in GAMES:
            lst = []
            for nick, slot in self.registry.all_accounts(g):
                if self.registry.is_off(g, nick):
                    continue
                h = None
                if not plug(g).title_has_nick:                # RF: there is no nick in the title
                    ws_ = self.runner.raw_clients(g)
                    from core.cycle import nick_key as nk_
                    # the launch map knows only windows opened by the agent; a window you opened is recognised as in the Collector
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

    # ---------- recording by demonstration ----------
    def record_start(self, game, skill=None):
        if self.recorder.active:
            self.notify(T("agent.a_recording_is_already_going"))
            return
        self.set_pause(1, "запись показом")        # the agent does not touch the games while you demonstrate (current run - stop)
        threading.Thread(target=self.recorder.start, args=(game, skill), daemon=True).start()

    def record_stop(self):
        threading.Thread(target=lambda: (self.recorder.stop(), self.set_pause(0, "запись показом закончена")),
                         daemon=True).start()

    def _skill_windows(self, g, skill):
        """Tray submenu: open game windows by nick - pick the one to test a skill on."""
        import pystray
        try:
            names = [self.runner.acc_name(g, h) for h in self.runner.raw_clients(g)]
        except Exception:
            names = []
        closed = []
        if plug(g).launch_picks_by_nick and skill == "morning":   # the morning run can launch a closed window by itself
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
            # closed window: launch via the game launcher + full run (like the button in the app, "anyway")
            self.notify(T("agent.morning_run_on_window_the", nick=nick))
            self.pick_jobs.append({"picks": [(g, nick)], "force": True})
            self.submit("collect_pick", f"утренний прогон (запуск окна) · {nick}")
            return
        if skill == "offline":
            self.offline_jobs.append({"only": (g, nick)})
            self.notify(T("agent.offline_check_on_window_with", nick=nick))
            self.submit("offline_send", f"проверка офлайна · {nick}")
            return
        self.collect_only = (g, skill, nick)
        if skill == "morning":
            self.notify(T("agent.morning_run_on_window_rewards", nick=nick))
            self.submit("collect", f"утренний прогон · {nick}")
            return
        self.notify(T("agent.skill_check_on_window_questions", skill=skill, nick=nick))
        self.submit("collect", f"проверка навыка {skill} · {nick}")

    def prio_loop(self):
        """Game windows: the background ones give way, the foreground one (the agent's or yours) gets everything (core/resources.py)."""
        if self.cfg.get("resources", "priorities", fallback="on") == "off":
            return
        err = 0
        while True:
            try:
                self.prio.tick()
            except Exception as e:
                if time.time() - err > 600:          # never silent, never a flood
                    err = time.time()
                    self.log(T("agent.priorities_error", e=e), level="warn")
            time.sleep(0.5)        # the window the agent focuses gets full speed at once

    def _exit_now(self, icon=None):
        """"Exit" from the tray: remove the icon and end the process for sure (background threads would otherwise keep it alive)."""
        self.log(T("agent.exit_from_the_tray"))
        try:
            self.prio.restore()                      # game windows back to normal: the agent no longer follows the front window
        except Exception:
            pass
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
        """Exit for a restart by the deployer (the new agent runs restart.py)."""
        self.log.stop_flag.set()
        if self.statesync:
            self.statesync.stop()                   # memory - back to v3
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
                self.log(T("agent.deploy_error", e=e), level="error")

    def _hang_restart(self, gap):
        """The run is silent for 15 min: the thread hung (that is how Vampir hung for 2 h on 06.12) - restart the agent, before only a human did that."""
        if getattr(self, "_hang_restarting", False):
            return
        self._hang_restarting = True
        self.log(T("agent.the_run_hung_s_of", v=int(gap)), level="error")
        self.restart_self()

    def restart_self(self):
        """Restart through the "GameLauncher v3 RESTART" task (created by setup_quick_start.bat): closes this agent
                and starts a new one, with no windows and no confirmations."""
        self.log(T("agent.agent_restart_from_the_tray"))
        self.log.stop_flag.set()
        if self.statesync:
            self.statesync.push()                   # memory - into v3 before the restart
        try:
            subprocess.Popen(["schtasks", "/run", "/tn", "GameLauncher v4 RESTART"], creationflags=0x08000000)
        except Exception as e:
            self.log(T("agent.restart_failed_run_setup_quick", e=e), level="error")

    def start(self, morning):
        self.morning_pending = bool(morning)       # the morning cycle has not finished yet - reward collection waits for its end
        def _ollama():
            try:
                self.ai.ensure_running(self.log)
            except Exception as e:
                self.log(T("agent.ai_could_not_start_ollama", e=e), level="warn")
        # in the background: after the PC is switched on we wait up to 3 minutes for Ollama to autostart - the agent is already working meanwhile
        threading.Thread(target=_ollama, daemon=True).start()
        self.log(T('agent.agent_v3_started_ocr_app', v=T("common.present") if self.ocr.available else T("common.no"), v2=T("common.connected") if self.api.enabled else T("common.no_token"), v3=T("common.present") if self.tg.token else T("common.no"), v4=self.ai.status()[1]))
        def _skills():                      # skill list - to the app at start (before - only during a Collector run)
            try:
                time.sleep(6)
                self.collector.load_skills()
            except Exception as e:
                self.log(T("agent.collector_the_skill_list_was", e=e), level="warn")
        threading.Thread(target=_skills, daemon=True).start()
        try:
            self.registry.seed_from_diamonds(os.path.join(os.path.dirname(BASE), "diamonds.txt"))
        except Exception as e:
            self.log(T("agent.account_registry_marking_failed", e=e), level="warn")
        try:
            self.deployer.on_started()
        except Exception as e:
            self.log(T("agent.deploy_the_launch_mark_was", e=e), level="warn")
        for fn in (self.worker, self.poll_loop, self.watchdog_loop, self.hotkey_loop, self.team_loop, self.offline.loop,
                   self.deploy_loop, self.check_wait_loop, self.offline_schedule_loop, self.prio_loop):
            threading.Thread(target=fn, daemon=True).start()
        # the agent was updated (code/pictures changed) - the Tester checks the saved screens
        threading.Thread(target=lambda: (time.sleep(60), self.tester.check_on_start()), daemon=True).start()
        def _backfill():
            time.sleep(90)
            try:
                from core import metrics
                metrics.backfill(self.api, self.log.logdir, self.log)
            except Exception as e:
                self.log(T("agent.dashboard_back_filling_failed", e=e), level="warn")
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
        # pythonw has no console: write the startup error to a file, otherwise it cannot be seen
        with open(os.path.join(BASE, "agent_crash.txt"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + traceback.format_exc() + "\n")
        ctypes.windll.user32.MessageBoxW(None, "Агент v4 не запустился. Подробности: v4\\agent_crash.txt", "Игры v4", 0x10)
        raise
