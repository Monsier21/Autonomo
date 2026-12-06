"""Сценарии: полный цикл трёх игр, умная проверка (сторож), запуск чтения алмазов."""
import configparser
import json
import re
import os
from urllib.parse import urlencode

import numpy as np
import subprocess
import time

from . import vision
from .engine import ClientRun, GameDef
from .launchers import NETMARBLE_EXE, Launchers

GAMES = ["rf", "vampir", "l2m"]

from .shared import nick_key, _LOOK   # noqa: F401  (одно определение для всех прогонов - core/shared.py)
from .errors import GameTimeout, Stopped


class Context:
    """Всё, что нужно движку: окна, мышь, снимок экрана, OCR, журнал, реакция на неизвестный экран."""

    def __init__(self, win, inp, log, ocr, notify):
        self.win, self.inp, self.log, self.ocr = win, inp, log, ocr
        self.notify = notify             # функция (text, photo) -> отправка в Telegram
        self.unknown_sent = set()
        self.ai_unknown = None           # ИИ-оператор для незнакомых экранов: (игра, клиент, окно, снимок) -> сделал ли что-то
        from .pace import Pace
        self.pace = Pace(self.grab, log, log.sleep)   # отклик окон: «нажал -> убедился» во всех прогонах

    def grab(self):
        return vision.grab()

    def on_unknown(self, game, c, shot, txt):
        key = (game.id if game else "launcher", c)
        if key in self.unknown_sent:
            return
        self.unknown_sent.add(key)
        title = game.title if game else "лаунчер"
        self.notify(f"Неизвестный экран: {title}" + (f" клиент {c}" if c else "")
                    + (f"\nТекст на экране: {txt[:300]}" if txt else "") + "\nСкрипт пробует дальше.", shot)


class Runner:
    # офлайн-кач (переопределяет агент): значения по умолчанию на уровне класса
    watch_all = None
    is_off = staticmethod(lambda g, n: False)
    offline_lines = staticmethod(lambda: [])

    def __init__(self, base, ctx, cfg):
        self.base = base
        self.ctx = ctx
        self.log = ctx.log
        self.win = ctx.win
        self.cfg = cfg
        anchors_root = os.path.join(base, "anchors")
        self.games = {g: GameDef(os.path.join(base, "games", g + ".yaml"), anchors_root) for g in GAMES}
        self.launch = Launchers(ctx, vision.load_anchors(os.path.join(anchors_root, "launch")), self.games)
        # выключатель: агент не трогает меню учётных записей Purple (смена профиля, запуск аккаунтов профиля 2)
        self.launch.pu_switch_on = cfg.get("purple", "switch_profiles", fallback="off").strip().lower() in ("on", "1", "yes")
        # все аккаунты L2M в шестерёнке одной учётной записи (NickName): запуск строками, без смены профиля
        self.launch.rows_mode = cfg.get("purple", "rows_mode", fallback="on").strip().lower() in ("on", "1", "yes")
        # порядок персонажей L2M при запусках и проверках (сверху вниз)
        self.l2m_order = [x.strip() for x in cfg.get("l2m", "order", fallback="").split(",") if x.strip()]
        self.launch.l2m_order = self.l2m_order
        try:
            self.launch.launch_ahead = int(cfg.get("purple", "launch_ahead", fallback="1").strip() or 1)
        except ValueError:
            self.launch.launch_ahead = 1
        self.launch.notify = ctx.notify
        # запуск с оглядкой на видеопамять: следующее окно - только если свободно не меньше min_free_vram_mb
        from .resources import VramGate
        self.launch.vram_gate = VramGate(self.log, ctx.notify, cfg.getint("resources", "min_free_vram_mb", fallback=1500),
                                         cfg.getint("resources", "vram_wait_sec", fallback=180), park=self.park_idle)
        self.launch.accounts = lambda: (getattr(self, "registry_rows", lambda: [])() or [])
        self.maintenance = lambda g: None     # Разведчик подставляет сюда «идут ли сейчас техработы игры g»
        self.slots = lambda g: [1, 2]         # реестр аккаунтов: какие профили лаунчера (1, 2) включены
        self.watch = lambda g: []             # реестр: ники «открываю сам» - агент их не запускает, но ведёт так же
        self.watch_all = None                 # то же без учёта офлайн-кача (для целей алмазов: номера не сдвигаются)
        self.is_off = lambda g, n: False      # офлайн-кач: окно закрыто намеренно - не открывать, не читать, не сбой
        self.offline_lines = lambda: []       # строки «💤 ... офлайн до» для итогов
        self.diamonds_app = lambda *a: None   # агент: отметки кнопки «Обновить алмазы» в приложении (pending / done)
        self.slot_name = lambda g, c: None    # реестр: ник аккаунта профиля c
        self.map_file = cfg.get("paths", "clients_map", fallback=os.path.join(base, "clients_map.ini"))

    # ---------- окна клиентов ----------
    def win_nick(self, g, h):
        """Ник из заголовка окна (Vampir: «VAMPIR - Ник», L2M: «Lineage2M l Ник»); у RF ника в заголовке нет."""
        t = self.win.title(h)
        if g == "vampir" and " - " in t:
            return t.split(" - ", 1)[1].strip()
        if g == "l2m" and len(t.split()) >= 2:
            return t.split()[-1]
        return ""

    def order_key(self, g, nick):
        """Место ника в порядке персонажей (для L2M - [l2m] order в config.ini); неизвестные - в конце."""
        order = getattr(self, "l2m_order", None)
        if g != "l2m" or not order:
            return 0
        from .launchers import Launchers
        c = Launchers.canon(None, nick, order) if nick else ""
        return order.index(c) if c in order else 99

    def watch_windows(self, g, all_=False):
        """[(ник, окно или 0)] для аккаунтов «открываю сам» этой игры (all_ - и те, что в офлайн-каче)."""
        src = self.watch_all if all_ and self.watch_all else self.watch
        names = sorted(src(g), key=lambda n: self.order_key(g, n))
        if not names:
            return []
        ws = self.raw_clients(g)
        keys = {h: nick_key(self.win_nick(g, h)) for h in ws}
        out, used = [], set()
        for n in names:
            k = nick_key(n)
            h = next((w for w in ws if w not in used and keys[w] and keys[w] == k), 0)
            if h:
                used.add(h)
            out.append((n, h))
        return out

    def clients(self, g):
        """Окна, которыми агент управляет сам (запуск, профили 1-2): все окна игры, кроме окон «открываю сам»."""
        ws = self.raw_clients(g)
        mine = {h for _, h in self.watch_windows(g) if h}
        return [h for h in ws if h not in mine]

    def watch_pass(self, g):
        """Полный цикл для окон «открываю сам»: довести каждое до фарма. [(ник, ок, секунд, причина)]."""
        out = []
        if g == "l2m" and (getattr(self.launch, "pu_switch_on", False) or getattr(self.launch, "rows_mode", False)):
            miss = [n for n, h in self.watch_windows(g) if not h]
            if miss:
                self.launch_l2m_missing(miss, "полный цикл")
        for i, (n, h) in enumerate(self.watch_windows(g), 3):
            if not h:
                out.append((n, False, 0, "окно не открылось" if g == "l2m" else "окно не открыто - откройте вручную"))
                continue
            t = time.time()
            ok, r = self.run_client(g, h, i)
            out.append((n, ok, int(time.time() - t), "" if ok else r.fail_reason))
            self.log(f"{self.games[g].title} {n} ({'Purple 2' if g == 'l2m' else 'открываю сам'}): "
                     f"{'ГОТОВО' if ok else 'ПРОВАЛ'} за {int(time.time() - t)} с")
        return out

    def raw_clients(self, g):
        gd = self.games[g].d
        if gd.get("title_prefix"):
            return self.win.windows_of(title_prefix=gd["title_prefix"], skip_exes=tuple(gd.get("skip_exes", [])),
                                       only_exe=gd.get("exe"))
        return self.win.windows_of(exe_name=gd["exe"])

    def ordered(self, g):
        return sorted(self.clients(g), key=lambda h: (self.win.proc_start(h), h))

    def get_win(self, g, c, exclude=(), single=False):
        ws = [h for h in self.ordered(g) if h not in exclude]
        if g == "l2m":
            # L2M: окно профиля c - по нику в заголовке (после перезапуска порядок окон меняется)
            try:
                nk = self.slot_name(g, c)
            except Exception:
                nk = None
            if nk:
                h = next((w for w in self.raw_clients(g) if w not in exclude
                          and nick_key(self.win_nick(g, w)) == nick_key(nk)), 0)
                if h:
                    return h
                # окна с этим ником нет: можно взять только окно БЕЗ ника (ещё не вошло в мир) - но никогда
                # окно другого персонажа (раньше новый Муха без ника превращал Отто в «клиент 1», а Отто терялся)
                return next((w for w in ws if not self.win_nick(g, w).strip()), 0)
        titles = self.games[g].d.get("titles")
        if titles:
            for h in ws:
                if titles[c - 1] in self.win.title(h):
                    return h
        if exclude or single:       # единственный включённый аккаунт - берём первое найденное окно
            return ws[0] if ws else 0
        return ws[c - 1] if c <= len(ws) else 0

    def save_map(self, g, key, h):
        """Карта «аккаунт -> окно» для чтения алмазов в v1 (у окон RF одинаковые заголовки)."""
        if not h or not key or key.startswith("акк"):
            return
        try:
            cp = configparser.ConfigParser()
            cp.optionxform = str
            enc = "ascii"
            if os.path.exists(self.map_file):
                with open(self.map_file, "rb") as fb:
                    head = fb.read(3)
                # v1 (AutoHotkey) пишет этот файл в UTF-16 - читаем и пишем в той же кодировке
                enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig" if head == b"\xef\xbb\xbf" else "utf-8")
                cp.read(self.map_file, encoding=enc)
            sec = self.games[g].exe.lower()
            if not cp.has_section(sec):
                cp.add_section(sec)
            cp.set(sec, key.lower(), f"{h},{self.win.pid(h)}")
            with open(self.map_file, "w", encoding=("utf-16" if enc == "utf-16" else "ascii"), errors="ignore") as f:
                cp.write(f, space_around_delimiters=False)
            self.log(f"карта окон: '{key}' -> окно {h}")
        except Exception as e:
            self.log(f"карта окон: не записана ({e})", level="warn")

    # ---------- закрыть лаунчеры после запуска игр ----------
    LAUNCHERS = ((NETMARBLE_EXE, ("netmarble launcher.exe",), ("rf", "vampir")),
                 ("purple.exe", ("purple.exe", "purplelauncher.exe"), ("l2m",)))

    def close_launchers(self):
        """Лаунчеры нужны только для старта игр: после запуска закрываем их (меньше памяти и нагрузки на видеокарту).
        Безопасно: если закрытие лаунчера вдруг закрыло и окна игры - больше этот лаунчер не закрываем никогда."""
        if self.cfg.get("launchers", "close_after", fallback="on") == "off":
            return
        import psutil
        path = os.path.join(self.base, "launchers_close.json")
        try:
            with open(path, encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
        for key, names, games in self.LAUNCHERS:
            if state.get(key) == "unsafe":
                continue
            procs = [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in names]
            if not procs:
                continue
            before = {g: set(self.clients(g)) for g in games}
            try:
                for p in procs:
                    p.terminate()
            except psutil.AccessDenied:
                self.log(f"лаунчер {key}: нет прав закрыть - оставляю открытым", level="warn")
                continue
            except psutil.NoSuchProcess:
                pass
            self.log.sleep(12)
            lost = [g for g in games if before[g] - set(self.clients(g))]
            if lost:
                state[key] = "unsafe"
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(state, f)
                msg = (f"⚠️ Закрытие лаунчера {key} закрыло и окна {', '.join(self.SHORT[g] for g in lost)}. "
                       "Больше этот лаунчер не закрываю; окна сейчас подниму проверкой.")
                self.log(msg, level="warn")
                self.ctx.notify(msg, None)
                self.launch_lost = True
            else:
                self.log(f"лаунчер {key} закрыт, окна игр на месте")

    def launch_game(self, g, want=(1, 2), need=None, names=None):
        self.launched = True
        cl = lambda: self.clients(g)
        if g == "rf":
            return self.launch.launch_rf(cl, self.save_map, want, need)
        if g == "vampir":
            return self.launch.launch_vampir(cl, self.save_map, want, need, names)
        rows = getattr(self.launch, "rows_mode", False)
        if rows:
            # окна без ника в заголовке (игра ещё не вошла в мир - например, упёрлась в выбор персонажа под нагрузкой)
            # сначала доводим до мира: после входа в заголовке появится ник, и мы не запустим этот аккаунт второй раз
            for h in list(self.raw_clients(g)):
                if not self.win_nick(g, h).strip():
                    self.log(f"Lineage2M: окно {h} без ника в заголовке (не вошло в мир) - довожу его до охоты")
                    self.run_client(g, h, 3)
            # основной аккаунт (Муха) есть - по НИКУ в заголовке, а не по числу окон (новые окна без ника не в счёт)
            nick1 = self.slot_name(g, 1)
            if nick1 and self.is_off(g, nick1):
                # 01.12 (ваша поправка): остальные аккаунты из шестерёнки Purple открываются и без запущенного основного.
                # Основной в офлайн-каче не трогаем, остальные запускаем как обычно.
                self.log(f"Lineage2M: {nick1} в офлайн-каче - его не открываю, остальные аккаунты запускаю из шестерёнки")
            if nick1:
                key1 = nick_key(nick1)
                cl = lambda: [h for h in self.raw_clients(g) if nick_key(self.win_nick(g, h)) == key1]
        ok = self.launch.launch_l2m(cl, self.ctx.on_unknown, want)
        if rows and 2 in want:
            # второй аккаунт (Отто) - строка шестерёнки, как и остальные: запуск по нику
            # одним проходом по шестерёнке: второй аккаунт и все аккаунты «Purple 2», чьих окон нет
            nick2 = self.slot_name(g, 2)
            have = {nick_key(self.win_nick(g, h)) for h in self.raw_clients(g)}
            miss = ([nick2] if nick2 and nick_key(nick2) not in have else []) + [n for n, h in self.watch_windows(g) if not h]
            if miss:
                self.launch_l2m_missing(miss, "запуск", wait=0, catch=False)
            ok = all(nick_key(n) in {nick_key(self.win_nick(g, h)) for h in self.raw_clients(g)}
                     for n in [self.slot_name(g, 1), self.slot_name(g, 2)] if n and not self.is_off(g, n))
        return ok

    def closed_profile_slots(self, g, want, ws, missing):
        """Какие из профилей want (слоты) без окна: по нику профиля и заголовкам открытых окон ws. -> ([слоты], {слот: ник});
        пусто, если ники не определились или число не сошлось с missing (тогда запуск идёт по-старому, по числу окон)."""
        open_keys = {nick_key(self.acc_name(g, h)) for h in ws}
        names = {sl: self.slot_name(g, sl) for sl in want}
        miss = [sl for sl in want if names[sl] and nick_key(names[sl]) not in open_keys]
        if all(names.values()) and len(miss) == missing:
            return miss, names
        return [], names

    def launch_closed(self, g, slots_by_nick, why):
        """RF / Vampir: дозапуск ЗАКРЫТЫХ аккаунтов из лаунчера по команде (приложение, трей); открытые окна не трогаем.
        slots_by_nick: {ник: профиль 1|2}. Новое окно сразу доводится до фарма (как в полном цикле). Возвращает ники,
        чьё окно не появилось."""
        before = set(self.raw_clients(g))
        want = sorted(set(slots_by_nick.values()))
        self.log(f"{self.games[g].title} ({why}): запускаю закрытые аккаунты {', '.join(slots_by_nick)} из лаунчера")
        try:
            self.launch_game(g, want, need=len(self.clients(g)) + len(want),
                             names={sl: n for n, sl in slots_by_nick.items()})
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"{self.games[g].title} ({why}): запуск из лаунчера не удался: {e!r}", level="error")
        new = [h for h in self.raw_clients(g) if h not in before]
        done = set()
        for h in new:
            nm = nick_key(self.acc_name(g, h))
            c = next((sl for n, sl in slots_by_nick.items() if nick_key(n) == nm), None)
            if c is None and len(new) == 1 and len(slots_by_nick) == 1:
                c = next(iter(slots_by_nick.values()))
            if c is None:
                continue
            done.add(c)
            self.run_client(g, h, c)
        return [n for n, sl in slots_by_nick.items() if sl not in done]

    def launch_l2m_missing(self, miss, why, wait=60, catch=True):
        """Единственное место запуска недостающих L2M из шестерёнки Purple (полный цикл, проверка, запуск):
        по очереди персонажей; каждое новое окно сразу доводится до охоты и сна (on_new)."""
        g = "l2m"
        self.log(f"Lineage2M ({why}): нет окон {', '.join(miss)} - запускаю из шестерёнки по очереди")
        self.launched = True
        try:
            self.launch.launch_l2m_profile2(lambda: self.raw_clients(g), miss, lambda h: self.win_nick(g, h),
                                            on_new=lambda h: self.run_client(g, h, 3))
        except Exception as e:
            if isinstance(e, Stopped) or not catch:
                raise
            self.log(f"Lineage2M ({why}): запуск из шестерёнки не удался: {e!r}", level="error")
        t0 = time.time()                       # ники в заголовках новых окон появляются не сразу
        keys = {nick_key(n) for n in miss}
        while time.time() - t0 < wait and keys - {nick_key(self.win_nick(g, h)) for h in self.raw_clients(g)}:
            self.log.sleep(3)

    # ---------- окно: разбудить / свернуть (одно место для всех прогонов) ----------
    WAKE_SWIPE = {"l2m": 0.29, "rf": 0.22, "vampir": 0.22}     # длина протяжки - доля ширины окна

    def wake(self, g, h, force=False):
        """Окно на передний план и на место; спит (тёмный экран) - протяжка по центру и ждём картинку.
        Используют чтение алмазов, Сборщик и проверки."""
        from . import l2m_diamonds as L2
        was_min = self.win.is_min(h)
        self.win.activate(h)
        if was_min:
            self.settle_restored(h)                  # окно было свёрнуто: ждём, пока перестанет лагать, и только потом работаем
        self.log.sleep(0.4)
        self.games[g].normalize(self.win, h)
        x, y, w, hh = self.win.rect(h)
        a = self.ctx.grab().crop(x, y, w, hh)
        if not force and (a is None or not L2.asleep(a)):
            return False
        if g == "l2m":
            # 05.12: окно спит - на экране экономии сразу видно, шло ли расписание. Запоминаем: в конце аккаунта окно не
            # усыпляем и не будим заново, а сразу запускаем расписание из бодрствующего мира (экономим цикл сон/пробуждение)
            try:
                lost = self.l2m_schedule_lost(h, True)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                lost = False
            self.__dict__.setdefault("_l2m_lost", {})[h] = lost
            if lost:
                self.log(f"Lineage2M окно {h}: на экране экономии «Идет автоохота» - расписание кончилось, запущу в конце захода")
        cx, cy = x + w // 2, y + hh // 2
        self.ctx.inp.swipe(cx, cy, cx + int(w * self.WAKE_SWIPE.get(g, 0.25)), cy, steps=30, dur=0.45)
        t0 = time.time()
        self.log.sleep(0.4)
        k = self.ctx.pace.factor(h) if getattr(self.ctx, "pace", None) else 1.0
        while time.time() - t0 < 3 * k and not force:
            a = self.ctx.grab().crop(x, y, w, hh)
            if a is not None and not L2.asleep(a):
                break
            self.log.sleep(0.2)
        self.log.sleep(2.0 if force else 0.5)
        return True

    def park_games(self):
        """Игры, чьи окна сворачиваем после работы ([windows] minimize в config.ini)."""
        return {x.strip() for x in self.cfg.get("windows", "minimize", fallback="").split(",") if x.strip()}

    def park(self, g, h):
        """Свернуть окно, которое прошло все навыки и ушло в сон (в панель задач): свёрнутое окно не занимает видеопамять и
        не нагружает видеокарту. Фокус не отбираем (SW_SHOWMINNOACTIVE). Развернёт wake() с ожиданием спокойной картинки.
        True - свернули."""
        if g not in self.park_games() or not self.win.exists(h) or self.win.is_min(h):
            return False
        self.win.minimize(h)
        return True

    def park_idle(self):
        """Освободить видеопамять перед запуском следующего окна: свернуть те окна, что уже отработали (прошли run_client),
        но были развёрнуты для проверки/алмазов. Окна, которые ещё грузятся, не трогаем. -> сколько свернули."""
        from .resources import vram_free_mb
        before = vram_free_mb()
        n = 0
        for g in self.park_games():            # окно, которое ещё грузится, на этот момент не существует: запуск идёт по одному
            if g not in self.games:
                continue
            for h in self.raw_clients(g):
                if self.park(g, h):
                    n += 1
        self._vram_diag(n)
        if n:
            self.log(f"окна: свернул {n} отработавших - освобождаю видеопамять")
            self.log.sleep(3)                        # драйверу нужно время отдать память
            after = vram_free_mb()
            if before is not None and after is not None:      # замер: отдаёт ли свёрнутое окно видеопамять на самом деле
                self.log(f"окна: видеопамять свободно {before} -> {after} МБ после сворачивания ({after - before:+d})")
        return n

    def _vram_diag(self, parked):
        """Кто держит видеопамять, когда её не хватает: сколько окон открыто/свёрнуто и висит ли модель Ollama в видеопамяти.
        Без этого не понять, поможет ли сворачивание (01.12: свободно ~570 МБ, а сворачивать было нечего)."""
        try:
            tot = mn = 0
            for g in self.games:
                for h in self.raw_clients(g):
                    tot += 1
                    mn += 1 if self.win.is_min(h) else 0
            ai = ""
            try:
                import json as _j
                import urllib.request as _u
                url = self.cfg.get("ai", "url", fallback="http://localhost:11434").rstrip("/")
                with _u.urlopen(url + "/api/ps", timeout=3) as r:
                    ms = _j.load(r).get("models") or []
                ai = "; Ollama в видеопамяти: " + (", ".join(f"{m.get('name')} {int(m.get('size_vram', 0)) // 2**20} МБ" for m in ms) or "нет")
            except (OSError, ValueError):
                ai = "; Ollama: не ответила"
            self.log(f"ресурсы: окон игр {tot}, из них свёрнуто {mn} (свернул сейчас {parked}){ai}")
        except (OSError, AttributeError, TypeError, ValueError, KeyError):
            pass

    def settle_restored(self, h):
        """Только что развёрнутое окно ~1-3 с рисует старое/чёрное и лагает: ждём спокойную картинку (дольше, если игра
        тормозит), чтобы не кликать по недорисованному экрану."""
        t0 = time.time()
        pace = getattr(self.ctx, "pace", None)
        if pace:
            limit = min(12.0, 5.0 * pace.factor(h))
            while time.time() - t0 < limit:          # stable ограничен 2 с - после разворачивания ждём дольше, кругами
                if pace.stable(self.win.rect(h), h, timeout=2.0):
                    break
        else:
            self.log.sleep(2.0)
        dt = time.time() - t0
        if dt > 3:
            self.log(f"окно {h}: после разворачивания успокоилось за {dt:.0f} с")

    def park_all(self):
        """После прогона - свернуть окна игр из [windows] minimize. Перед любым действием агент окно разворачивает (wake /
        win.activate). Одно место, вызывается после каждого прогона."""
        n = 0
        for g in self.park_games():
            if g not in self.games:
                continue
            for h in self.raw_clients(g):
                if self.park(g, h):
                    n += 1
        if n:
            self.log(f"окна игр свёрнуты ({n}) - меньше нагрузка на видеокарту")

    def run_client(self, g, h, c):
        self.log.ctx = {"game": g, "client": c}
        try:
            if g == "l2m":
                try:
                    self.wake(g, h)                  # окно спит (экран экономии, расписание кончилось) - протяжка по центру
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    self.log(f"Lineage2M окно {h}: разбудить перед запуском не удалось ({e!r})", level="warn")
            r = ClientRun(self.games[g], h, c, self.ctx)
            ok = r.run()
            if ok:
                self.diamond_inline(g, h)            # полный цикл: окно бодрствует - алмазы читаем сразу
            if ok and g == "l2m":
                self.l2m_sleep_if_awake(h)
            if ok:
                self.__dict__.setdefault("_done_wins", set()).add(h)
                self.park(g, h)                      # прошёл навыки и спит - сворачиваем (видеопамять для следующих окон)
            return ok, r
        finally:
            self.log.ctx = {}

    def diamond_inline(self, g, h):
        """Во время полного цикла: окно только что дошло до фарма - читаем его алмазы сразу, без отдельного
        прохода с повторным пробуждением. L2M ещё не спит (читается без пробуждения и потом засыпает),
        RF/Vampir будятся один раз и сразу возвращаются в энергосбережение. Не прочитано - дочитает конец цикла."""
        st = getattr(self, "_dia", None)
        if not st or st.get("busy"):
            return
        st["busy"] = True
        try:
            for idx, game, nick, exe, match, kind in st["targets"]:
                if kind != g or idx in st["done"] or self.is_off(kind, nick):
                    continue
                if self.target_window(kind, match, nick) != h:
                    continue
                if kind == "l2m":
                    # L2M сразу после запуска расписания часто ещё телепортируется (панели не видно) - первая неудача
                    # тихая: ждём, пока экран успокоится, и читаем ещё раз; снова нет - дочитает конец цикла
                    self._quiet_dia = True
                    try:
                        line = self.read_l2m_diamond(idx, game, nick, h)
                        if not ("отправлено:" in line or "проба:" in line or "отложено:" in line):
                            pace = getattr(self.ctx, "pace", None)
                            x, y, w, hh = self.win.rect(h)
                            if pace:
                                pace.stable((x, y, w, hh), h, timeout=8.0)
                            else:
                                self.log.sleep(4.0)
                            line = self.read_l2m_diamond(idx, game, nick, h)
                    finally:
                        self._quiet_dia = False
                else:
                    line = self.read_rv_diamond(idx, game, nick, kind, h)
                good = "отправлено:" in line or "проба:" in line or "отложено:" in line
                if not good and "НЕ РАСПОЗНАНО" in line and kind == "l2m":
                    self.log(f"алмазы {game} / {nick}: во время цикла не видно (телепорт/загрузка) - дочитаю в конце")
                    return
                self.log(line.replace(" | ", " ").split(' {"')[0] + " (во время цикла)", level="info" if good else "warn")
                if good:
                    st["done"][idx] = line
                if kind != "l2m":
                    self.settle_window(kind, h, fresh=True)
                return
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"алмазы во время цикла ({g}): {e!r} - дочитаю в конце", level="warn")
        finally:
            st["busy"] = False

    def l2m_schedule_lost(self, h, asleep):
        """Расписание L2M кончилось: на экране экономии (asleep) «Идет автоохота» без «Автоматическое расписание в
        процессе»; в бодрствующем мире - та же надпись «Идет автоохота». Не прочитали - считаем, что всё в порядке."""
        try:
            if not (getattr(self.ctx, "ocr", None) and self.ctx.ocr.available):
                return False
            x, y, w, hh = self.win.rect(h)
            for att in range(4 if asleep else 1):
                txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(self.ctx.grab().pil(x, y, w, hh))))
                if not asleep:
                    return "идет автоохот" in txt and "расписание в процессе" not in txt
                if self.l2m_idle_eco(txt):
                    return True
                if "расписание в процессе" in txt:
                    return False                  # расписание точно идёт
                # 05.12 17:03: сразу после перехода в экономию экран ещё рисуется - один снимок промахнулся (в кадре
                # потом «Идет автоохота»); читаем несколько раз
                self.log.sleep(1.0)
            return False
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            return False

    def l2m_sleep_if_awake(self, h, resched=None):
        """L2M дошёл до охоты по расписанию, но окно не спит (рисует мир, грузит видеокарту) - сразу включаем
        экономию энергии, до перехода к следующему окну. Уже спящее (почти чёрное) окно не трогаем."""
        from . import l2m_diamonds as L2
        try:
            x, y, w, hh = self.win.rect(h)
            a = self.ctx.grab().crop(x, y, w, hh)
            asleep = a is not None and L2.asleep(a)
            guard = getattr(self, "_resched", False)
            known = self.__dict__.setdefault("_l2m_lost", {}).pop(h, False)     # узнали при пробуждении окна (wake)
            lost = known
            ok = True
            if not (lost and not guard):
                ok = True if asleep else self.l2m_to_sleep(h)
                # 05.12 16:44: в бодрствующем мире надписи «Идет автоохота» нет - она только на экране экономии: после
                # перехода в экономию (или если окно уже спало) читаем этот экран
                lost = bool(ok) and not guard and self.l2m_schedule_lost(h, True)
            if lost and not guard:
                # расписание кончилось: запускаем заново. Если это стало известно при пробуждении - прямо из бодрствующего
                # окна, без лишнего цикла «сон - пробуждение»
                self.log(f"Lineage2M окно {h}: расписание кончилось (на экране экономии было «Идет автоохота») - запускаю заново"
                         + (" прямо из бодрствующего окна" if known else ""))
                self._resched = True
                try:
                    if resched is not None:
                        # 05.12 16:52: движок запуска (run_client) зацикливался на ≡ - запускаем из сборщика через меню
                        if asleep or not known:
                            self.wake("l2m", h, force=True)      # окно на экране экономии - будим
                            self.__dict__.setdefault("_l2m_lost", {}).pop(h, None)
                        okr = bool(resched())
                        self.l2m_to_sleep(h)
                        return okr
                    return bool(self.run_client("l2m", h, 1)[0])
                finally:
                    self._resched = False
            return ok
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"Lineage2M окно {h}: не удалось включить экономию энергии ({e!r})", level="warn")
            return False

    # ---------- полный цикл одной игры ----------
    def game_full(self, g):
        gd = self.games[g]
        want = list(self.slots(g))
        single = len(want) == 1
        status = {c: False for c in want}
        last_fail = None
        self.info = getattr(self, "info", {})
        self.info[g] = {}
        for att in (1, 2, 3):
            self.log(f"--- {gd.title}: попытка {att} из 3 ---")
            if not self.launch_game(g, want):
                self.log(f"{gd.title}: окон меньше нужного, продолжаю с тем что есть", level="warn")
            used, hmap = [], {}
            if g == "l2m":   # окна L2M появляются не сразу
                t0 = time.time()
                while time.time() - t0 < 120 and len(self.clients(g)) < 1:
                    self.log.sleep(1.5)
            for c in want:
                h = self.get_win(g, c, exclude=used if c == 2 and g == "vampir" else (), single=single)
                if c == 2 and h in used:
                    h = 0
                if not h:
                    self.log(f"{gd.title} клиент {c}: окно не найдено", level="error")
                    status[c] = False
                    continue
                used.append(h)
                hmap[c] = h
                t = time.time()
                ok, r = self.run_client(g, h, c)
                status[c] = ok
                if not ok:
                    last_fail = r
                self.info[g][c] = (self.acc_name(g, h), ok, int(time.time() - t), att, "" if ok else r.fail_reason)
                self.log(f"{gd.title} клиент {c}: {'ГОТОВО' if ok else 'ПРОВАЛ'} за {int(time.time() - t)} с (попытка {att})")
            if all(status.values()):
                break
            if att == 3:
                break
            ok_wins = [hmap[c] for c in want if status[c] and hmap.get(c)]
            for c in want:
                if not status[c]:
                    h = self.get_win(g, c, exclude=ok_wins, single=single)
                    if h in ok_wins:
                        h = 0
                    if h:
                        self.log(f"перезапуск: закрываю {gd.title} клиент {c}")
                        self.win.kill_process_of(h)
                        self.log.sleep(3)
            self.log.sleep(8)
            status = {c: False for c in want}
        return status, last_fail

    # ---------- полный цикл трёх игр ----------
    def games_sequence(self):
        """Порядок игр в полном цикле: из конструктора сценариев («Утро»), иначе RF, Vampir, Lineage2M; недостающие - в конце."""
        order = [g for g in (getattr(self, "order_games", None) or []) if g in GAMES]
        return order + [g for g in GAMES if g not in order]

    def full_cycle(self, only=None, source="вручную", diamonds=True):
        self.log.cleanup()
        t_all = time.time()
        self.log(f"=== ПОЛНЫЙ ЦИКЛ v3 начат ({source})" + (f", только {only}" if only else "") + " ===")
        self._dia, self._dia_done = None, {}
        if not only:
            try:
                self.sync_diamond_targets()
                self._dia = {"targets": self.diamond_targets(), "done": {}, "busy": False}
            except Exception as e:
                self.log(f"алмазы во время цикла выключены ({e!r}) - прочитаю после", level="warn")
        summary, ready, total, fails = [], 0, 0, []
        for g in self.games_sequence():
            if only and only != g:
                continue
            if g in getattr(self, "skip_games", ()):
                self.log(f"{self.games[g].title}: выключена в конструкторе сценариев («Утро») - пропускаю")
                summary.append(f"⏸ {self.SHORT[g]}: выключена в сценарии")
                continue
            want = list(self.slots(g))
            nwatch = len(list(self.watch(g)))
            if not want and not nwatch:
                self.log(f"{self.games[g].title}: все аккаунты выключены в приложении или в офлайн-каче - пропускаю")
                summary.append(f"⏸ {self.SHORT[g]}: все аккаунты выключены или в офлайн-каче")
                continue
            mw = self.maintenance(g)
            if mw:
                self.log(f"{self.games[g].title}: идут техработы до {time.strftime('%H:%M', time.localtime(mw['end']))} - пропускаю")
                summary.append(f"🛠 {self.SHORT[g]}: техработы до {time.strftime('%H:%M', time.localtime(mw['end']))}, пропущено "
                               "(после окончания запущу проверку)")
                total += len(want) + nwatch
                continue
            # лимит на игру, мин (config.ini [cycle] limit_rf / limit_vampir / limit_l2m; 0 - без лимита). По журналам
            # 02-04.12: RF и Vampir в норме 1-3 мин (зависший Vampir 04.12 съел 20 мин), L2M с 9 окнами 20-23 мин
            dflt = {"rf": 15, "vampir": 15, "l2m": 40}[g]
            try:
                limit = int(self.cfg.get("cycle", f"limit_{g}", fallback=str(dflt)))
            except (ValueError, TypeError, AttributeError):
                limit = dflt
            self.log.deadline = time.time() + limit * 60 if limit > 0 else None      # лимит времени на игру
            try:
                st, lf = self.game_full(g) if want else ({}, None)
            except GameTimeout:
                self.log(f"{self.games[g].title}: не уложилась в {limit} мин - пропускаю, остальные игры идут дальше",
                         level="error")
                st, lf = {c: False for c in want}, None
                self.info[g] = {c: (self.slot_name(g, c) or f"клиент {c}", False, limit * 60, 3,
                                    f"лимит времени {limit} мин") for c in want}
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                self.log(f"ОШИБКА в игре {g}: {e!r}", level="error")
                st, lf = {c: False for c in want}, None
            finally:
                self.log.deadline = None
            total += len(want)
            ready += sum(1 for v in st.values() if v)
            parts, n_ok, n_all = [], 0, 0
            for c in want:
                nm, ok, secs, att, why = self.info.get(g, {}).get(c, (f"клиент {c}", False, 0, 3, "окно не найдено"))
                n_all += 1
                n_ok += 1 if ok else 0
                if not ok:
                    parts.append(f"{nm}: {why}")
            try:
                wp = self.watch_pass(g)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                self.log(f"ОШИБКА в окнах «открываю сам» {g}: {e!r}", level="error")
                wp = []
            total += len(wp)
            ready += sum(1 for x in wp if x[1])
            n_all += len(wp)
            n_ok += sum(1 for x in wp if x[1])
            parts += [f"{n}: {why}" for n, ok, secs, why in wp if not ok]
            # одна строка на игру; по именам - только то, что не получилось
            summary.append(f"{'✅' if n_ok == n_all else '❌'} {self.SHORT[g]} {n_ok}/{n_all}"
                           + ("" if not parts else "\n   " + "\n   ".join(parts)))
            if lf:
                fails.append(lf)
            self.log.sleep(1)
        if self._dia:
            self._dia_done = self._dia["done"]
        self._dia = None
        secs = int(time.time() - t_all)
        text = "\n".join(summary + self.offline_lines())
        self.log(f"=== ПОЛНЫЙ ЦИКЛ v3 закончен за {secs} с: готово {ready} из {total} ===")
        head = (f"{'✅' if ready == total else '⚠️'} Полный цикл · {ready}/{total} · {secs // 60} мин {secs % 60:02d} с"
                + ("" if source.startswith("по кнопке") else f"\n{source}"))
        last = fails[-1] if fails else None
        self.ctx.notify(head + "\n\n" + text, last.fail_shot if last else None)
        with open(os.path.join(self.base, "v3_last_run.txt"), "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + text + "\n")
        self.close_launchers()
        if not only and diamonds:
            self.diamonds_after_cycle()
        return ready, total, text

    # ---------- цели чтения алмазов: аккаунты «открываю сам» ----------
    AUTO_MARK = "# --- ниже пишет агент v3: аккаунты «открываю сам» (не редактировать вручную) ---"

    def sync_diamond_targets(self):
        """Дописывает в diamonds.txt первой версии строки для аккаунтов «открываю сам», чтобы их алмазы тоже читались.
        Свои строки (выше отметки) не трогает. Окно ищется по нику из заголовка окна (как его пишет игра: Мұха, 06aHa),
        а в приложение число уходит под ником из приложения. Порядок строк стабилен - номера целей у v1 не сдвигаются."""
        path = os.path.join(os.path.dirname(self.base), "diamonds.txt")
        titles_path = os.path.join(self.base, "diamond_titles.json")
        try:
            with open(path, encoding="utf-8-sig") as f:
                text = f.read()
        except OSError:
            return
        try:
            with open(titles_path, encoding="utf-8") as f:
                seen = json.load(f)
        except (OSError, ValueError):
            seen = {}
        own = text.split(self.AUTO_MARK)[0].rstrip("\n")
        own_keys = {(p[0].strip().lower(), nick_key(p[1])) for p in
                    (ln.split("|") for ln in own.splitlines() if ln.strip() and not ln.lstrip().startswith("#")) if len(p) >= 5}
        lines = []
        for g in GAMES:
            if g == "rf":
                continue                    # у RF в заголовке окна нет ника - такие окна не различить
            gd = self.games[g]
            rows = [r for r in (getattr(self, "registry_rows", lambda: [])() or [])
                    if r.get("slot") == 0 and r.get("enabled", True) and r.get("game")]
            for n, h in self.watch_windows(g, all_=True):
                if h:
                    seen[f"{g}:{n}"] = self.win_nick(g, h)
                title = seen.get(f"{g}:{n}")
                game_name = next((r["game"] for r in rows if r.get("nickname") == n), None)
                if not title or not game_name or (game_name.lower(), nick_key(n)) in own_keys:
                    continue
                lines.append(f"{game_name}|{n}|{gd.exe}|{title}|{g}")
        new = own + "\n" + (("\n" + self.AUTO_MARK + "\n" + "\n".join(sorted(lines)) + "\n") if lines else "")
        if new != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
            self.log(f"алмазы: цели обновлены, аккаунтов «открываю сам»: {len(lines)}")
        with open(titles_path, "w", encoding="utf-8") as f:
            json.dump(seen, f, ensure_ascii=False)

    def diamond_targets(self):
        """Цели из diamonds.txt первой версии: [(номер, игра, ник, exe, как найти окно, тип)] - номер как его считает v1."""
        path = os.path.join(os.path.dirname(self.base), "diamonds.txt")
        out = []
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                p = [x.strip() for x in line.split("|")]
                if len(p) < 5:
                    continue
                out.append((len(out) + 1, p[0], p[1], p[2], p[3], p[4]))
        return out

    def map_window(self, kind, nick, ws):
        """Окно аккаунта по карте запуска (clients_map.ini: ник -> окно,pid) - если окно ещё живо и pid тот же."""
        try:
            with open(self.map_file, "rb") as fb:
                head = fb.read(3)
            enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            cp = configparser.ConfigParser()
            cp.read(self.map_file, encoding=enc)
            sec = self.games[kind].exe.lower()
            v = cp.get(sec, nick.lower(), fallback="")
            if not v:
                return 0
            p = v.split(",")
            h = int(p[0])
            if h in ws and (len(p) < 2 or not p[1].strip() or str(self.win.pid(h)) == p[1].strip()):
                return h
        except Exception:
            pass
        return 0

    def target_window(self, kind, match, nick=None):
        """Окно цели: по нику в заголовке, иначе по карте запуска (какое окно какого аккаунта),
        и только если ничего нет - по номеру запуска (#N). Порядок запуска меняется после перезапуска клиента,
        поэтому одинаковые заголовки (RF) нельзя сопоставлять только по #N - числа уйдут не тому аккаунту."""
        if kind not in self.games:
            return 0
        ws = self.raw_clients(kind)
        num = 0
        for s in match.split(";"):
            s = s.strip()
            if s.startswith("#"):
                num = int(s[1:] or 0)
            elif s:
                h = next((w for w in ws if s in self.win.title(w)), 0)
                if h:
                    return h
        if nick and kind != "l2m":
            h = self.map_window(kind, nick, ws)
            if h:
                return h
        own = self.ordered(kind)
        return own[num - 1] if 0 < num <= len(own) else 0

    def settle_window(self, g, h, fresh=False):
        """После чтения алмазов - сразу вернуть окно в сон/экономию, пока не перешли к следующему (иначе все окна
        одновременно просыпаются и ПК захлёбывается)."""
        try:
            if g == "l2m":
                # окно только что читали и оно на переднем плане: сразу смотрим значок расписания, без повторной активации
                gd = self.games[g]
                n, _ = gd.detect(self.ctx.grab(), self.win, h, ["l2m_done"])
                if n == "l2m_done":
                    return self.l2m_to_sleep(h)
            st, what = self.client_state(g, h)
            if g != "l2m":
                self.log(f"укладка: {self.games[g].title} окно {h} - экран '{str(what)[:60]}' ({st})")   # 06.12: у первого RF-окна след не оставался
            if g == "l2m" and st == "ok" and what == "l2m_done":
                return self.l2m_to_sleep(h)
            if g == "vampir" and st == "bad" and what in ("v_support_toast", "world_menu"):
                if self.vampir_quick_eco(h):
                    return True
            if st == "?" and fresh:
                # окно секунды назад дошло до фарма (цикл это подтвердил) - экран просто не узнан после чтения
                # (панель алмазов, всплывашка). Заново гнать расписание нельзя: RF «Начать развед.» не меняется
                # (29.11 - два ложных «ПРОВАЛ» и ~90 с впустую). Оставляем - игра уснёт сама.
                self.log(f"алмазы: {self.games[g].title} окно {h} - только что дошло до фарма, не трогаю")
                return True
            if st == "bad" or (st == "?" and g != "l2m"):
                # «?» - окно проснулось, но экран не узнан (например, расписание RF закончилось и персонаж просто
                # стоит в мире): раньше оставляли как есть - окно не спало. Теперь ведём его до сна обычным путём.
                if st == "?":
                    self.log(f"алмазы: {self.games[g].title} окно {h} - после чтения экран не узнан, укладываю обычным путём")
                ok, _ = self.run_client(g, h, 1)
                return ok
            return True
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            self.log(f"алмазы: окно {h} не удалось вернуть в сон ({e!r})", level="warn")
            return False

    # ---------- алмазы L2M: читает сам агент (шаблоны цифр), без первой версии ----------
    def _v1_settings(self):
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str
        try:
            cp.read(os.path.join(os.path.dirname(self.base), "settings.ini"), encoding="utf-8-sig")
        except Exception:
            pass
        return cp["settings"] if cp.has_section("settings") else {}

    def _last_path(self):
        return os.path.join(os.path.dirname(self.base), "diamonds_last.ini")

    def _last_rw(self, idx, value=None):
        """diamonds_last.ini общий с v1 (она пишет UTF-16): прочитать/записать прошлое значение цели idx."""
        path = self._last_path()
        enc = "utf-8"
        text = "[last]\n"
        try:
            raw = open(path, "rb").read()
            enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            text = raw.decode(enc)
        except OSError:
            pass
        lines = text.splitlines()
        key = f"t{idx}="
        old = next((l[len(key):].strip() for l in lines if l.strip().lower().startswith(key)), "")
        if value is None:
            return old
        lines = [l for l in lines if not l.strip().lower().startswith(key)]
        if not any(l.strip().lower() == "[last]" for l in lines):
            lines.insert(0, "[last]")
        lines.append(f"{key}{value}")
        with open(path, "w", encoding=("utf-16" if enc == "utf-16" else "utf-8")) as f:
            f.write("\n".join(lines) + "\n")
        return old

    def _diamond_http(self, method, path, body):
        import requests
        st = self._v1_settings()
        tok = st.get("DiamondsToken", "")
        if not tok:
            return 0, "нет токена"
        # PUT «установить число» - повторять безопасно. Бэкенд иногда отвечает дольше 10 с (30.11 12:10-12:16: три отправки
        # подряд ReadTimeout, потом всё снова быстро): ждём до 25 с и пробуем ещё до 3 раз с паузой.
        last = 0, ""
        # 06.12 21:51-22:10: приложение не отвечало - три окна по 3 x 25 с (~4 мин прогона впустую). Если приложение уже
        # не ответило в этом прогоне (5 мин), пробуем один раз и коротко; неотправленное число досылаем в конце прогона.
        slow = time.time() < getattr(self, "_app_slow_until", 0)
        tries, tmo = (1, 6) if slow else (3, 25)
        for att in range(tries):
            try:
                r = requests.request(method, st.get("DiamondsUrl", "http://localhost:4000").replace("//localhost", "//127.0.0.1").rstrip("/") + path,
                                     data=json.dumps(body, ensure_ascii=False).encode("utf-8"), timeout=tmo,
                                     headers={"X-Diamonds-Token": tok, "Content-Type": "application/json"})
                self._app_slow_until = 0
                return r.status_code, r.text[:200]
            except Exception as e:
                last = 0, f"ошибка запроса: {e!r}"[:200]
                self._app_slow_until = time.time() + 300
                if att < tries - 1:
                    self.log(f"алмазы: приложение не ответило ({e.__class__.__name__}) - повтор {att + 2} из {tries}", level="warn")
                    self.log.sleep(4.0)
        return last

    def flush_pending_diamonds(self):
        """Конец прогона: дослать числа алмазов, которые не ушли (приложение не отвечало). -> (отправлено, осталось)."""
        pend = getattr(self, "_dia_pending", None) or {}
        if not pend:
            return 0, 0
        self._app_slow_until = 0                           # к концу прогона приложение могло ожить - полные попытки
        sent = 0
        for key, body in list(pend.items()):
            code, text = self._diamond_http("PUT", "/api/diamonds", body)
            if code == 200:
                sent += 1
                pend.pop(key, None)
                self.log(f"алмазы {body['game']} / {body['nickname']}: дослано в конце прогона: {body['amount']}")
            else:
                self.log(f"алмазы {body['game']} / {body['nickname']}: и в конце прогона не отправлено ({code} {text[:80]})",
                         level="warn")
                if code == 0:
                    break                                  # приложение по-прежнему молчит - остальные не мучаем
        return sent, len(pend)

    def _diamond_shot(self, img, tag):
        try:
            from PIL import Image
            import numpy as np
            d = os.path.join(self.base, "shots")          # снимки агента: хранятся 7 дней
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, time.strftime("%Y%m%d-%H%M%S") + f"_diamond_fail_{tag}.png")
            Image.fromarray(np.clip(img, 0, 255).astype("uint8")).save(p)
            return p
        except Exception:
            return None

    def read_diamond_for(self, g, h, nick):
        """Алмазы ОДНОГО окна сразу после сбора наград (утренний прогон, «Собрать награды»): тем же путём, что кнопка
        «Обновить алмазы» - прочитать с панели, сверить дважды, отправить в приложение только число. None - цели нет."""
        for idx, game, nk, exe, match, kind in self.diamond_targets():
            if kind != g or nick_key(nk) != nick_key(nick):
                continue
            if self.is_off(kind, nick):
                return None
            if kind == "l2m":
                return self.read_l2m_diamond(idx, game, nk, h)
            return self.read_rv_diamond(idx, game, nk, kind, h)
        return None

    def read_l2m_diamond(self, idx, game, nick, h):
        """Одно окно L2M: поставить на место, разбудить если спит, прочитать число дважды (должно совпасть), отправить."""
        from . import l2m_diamonds as L2
        tag = f"алмазы {game} / {nick}: "
        gd = self.games["l2m"]
        self.win.activate(h)
        self.log.sleep(0.4)
        gd.normalize(self.win, h)

        def snap():
            x, y, w, hh = self.win.rect(h)
            a = self.ctx.grab().crop(x, y, w, hh)
            return a if a is not None else None

        img = snap()
        if img is None:
            return tag + "НЕТ ОКНА"
        val, why = L2.read_image(img)
        if val is None and L2.asleep(img):
            self.read_offline_left("l2m", h)          # спящий экран: заодно точный запас офлайна
            self.wake("l2m", h)
            img = snap()
        reads = []
        for i in range(8):                       # до ~6 с: всплывающие сообщения могут закрыть панель
            img = snap() if i or val is None else img
            v, why = L2.read_image(img) if img is not None else (None, "нет снимка")
            if v is not None:
                reads.append(v)
                if len(reads) >= 2 and reads[-1] == reads[-2]:
                    break
            self.log.sleep(0.35 if v is not None else 0.8)
        if len(reads) < 2 or reads[-1] != reads[-2]:
            if getattr(self, "_quiet_dia", False):       # во время цикла: не сбой, дочитаем позже
                return tag + "НЕ РАСПОЗНАНО, ничего не отправлено"
            shot = self._diamond_shot(img, "l2m") if img is not None else None
            self.log(f"{tag}не прочитано ({why}; чтения {reads})", level="warn", shot=shot)
            self._diamond_http("PUT", "/api/diamonds/fail", {"game": game, "nickname": nick, "reason": "число не распознано"})
            return tag + "НЕ РАСПОЗНАНО, ничего не отправлено"
        amount = reads[-1]

        def reread():
            im = snap()
            return L2.read_image(im)[0] if im is not None else None
        return self._diamond_send(idx, game, nick, amount, reread=reread, shot=lambda: snap())

    # области чтения - как в первой версии (координаты окна при размере ww x wh)
    DIAMOND_KINDS = {
        "rf": {"ww": 2576, "wh": 1408,
               "rects": [[923, 88, 175, 45], [923, 37, 175, 45], [923, 55, 175, 45], [923, 19, 175, 45],
                         [923, 108, 175, 45], [923, 126, 175, 45]],
               "alt": {"open": [1603, 57], "rect": [1440, 100, 520, 60], "opts": [[4, 190], [3, 190], [2, 160]]}},
        "vampir": {"ww": 2576, "wh": 1408, "rect": [1060, 288, 520, 60], "rect_val": [1380, 288, 200, 60], "open": [1486, 80],
                   "opts": [[4, 190], [3, 190], [2, 160]]},
    }

    def _ocr_text(self, pil, lang=None):
        ocr = self.ctx.ocr
        if lang == "en":
            if getattr(self, "_ocr_en", None) is None:
                self._ocr_en = vision.Ocr("en-US")
                if self._ocr_en.lang != "en-US":
                    self._ocr_en = False
            ocr = self._ocr_en or ocr
        if not ocr or not ocr.available:
            return ""
        return "\n".join(l["text"] for l in ocr.read(pil))

    def read_rv_diamond(self, idx, game, nick, kind, h):
        """RF / Vampir: тот же способ, что в первой версии (шаблоны цифр RF, OCR строки «Обычный алмаз» Vampir),
        но внутри агента: окно на место -> разбудить если спит -> прочитать -> отправить."""
        from . import diamond_ocr as DO
        from . import l2m_diamonds as L2
        K = self.DIAMOND_KINDS[kind]
        tag = f"алмазы {game} / {nick}: "
        tpl = os.path.join(os.path.dirname(self.base), "rf_digits.txt")
        gd = self.games[kind]
        self.win.activate(h)
        self.log.sleep(0.3)
        gd.normalize(self.win, h)
        wx, wy, ww, wh = self.win.rect(h)
        sx, sy = ww / K["ww"], wh / K["wh"]
        P = lambda x, y: (wx + round(x * sx), wy + round(y * sy))

        def crop(r, scr=None):
            X, Y = P(r[0], r[1])
            return (scr or self.ctx.grab()).crop(X, Y, round(r[2] * sx), round(r[3] * sy))

        def window():
            return self.ctx.grab().crop(wx, wy, ww, wh)

        def wake():
            self.wake(kind, h)

        def vampir_list_open():
            scr = self.ctx.grab()
            lo, hi, n = 255, 0, 0
            for x, y in [[1300, 181], [1300, 238], [1300, 311], [1250, 262], [1350, 262], [1060, 262], [1100, 205],
                         [1400, 205], [1500, 262]]:
                px = scr.pixel(*P(x, y))
                if px is not None:
                    m = int(max(px[:3]))
                    lo, hi, n = min(lo, m), max(hi, m), n + 1
            return n >= 7 and hi < 50 and hi - lo <= 14

        st = {"clicked": False, "alt": 0, "alt_open": False}
        raws = []

        def read_rf():
            scr = self.ctx.grab()
            for r in K["rects"]:
                a = crop(r, scr)
                if a is None:
                    continue
                d = DO.rf_tpl(a, tpl)
                raws.append(d or "-")
                if DO.valid(d):
                    return d
            return ""

        def read_rf_alt():
            alt = K["alt"]
            for i in range(4):
                if i >= 1 and not st["alt_open"] and st["alt"] < 2 and i in (1, 3):
                    self.log(f"  {tag}значения в верхней строке нет - раскрываю список по кружку i")
                    self.ctx.inp.click(*P(*alt["open"]))
                    st["alt"] += 1
                    st["clicked"] = True
                if i >= 1:
                    self.log.sleep(0.7)
                a = crop(alt["rect"])
                if a is None:
                    continue
                res, txt = "", ""
                for sc, thr in alt["opts"]:
                    txt = self._ocr_text(DO.binarize(a, thr=thr, scale=sc), "en")
                    if "лмаз" in txt:
                        st["alt_open"] = True
                    res = DO.alt_digits_line(txt)
                    if res:
                        break
                if not res:
                    txt = self._ocr_text(DO.binarize(a, thr=190, scale=4))
                    if "лмаз" in txt:
                        st["alt_open"] = True
                    res = DO.alt_digits_line(txt)
                raws.append("i:" + txt.replace("\n", " ")[:40])
                if DO.valid(res):
                    st["alt_open"] = True
                    return res
            return ""

        def read_vampir(do_open=True):
            if do_open and not vampir_list_open():
                self.ctx.inp.click(*P(*K["open"]))
                st["clicked"] = True
                self.log.sleep(0.35)
            a = crop(K["rect"])
            if a is None:
                return ""
            first = ""
            for sc, thr in K["opts"]:
                txt = self._ocr_text(DO.binarize(a, thr=thr, scale=sc))
                raws.append(txt.replace("\n", " ")[:40] or "-")
                d = DO.parse_digits_row(txt)
                if not d and DO.row_has_label(txt):
                    # 01.12 13:57 Hanniba (1 871): подпись читается, число - нет (большой разрыв, тысячи с пробелом): читаем
                    # правую часть строки отдельно и склеиваем цифры. Дальше действует та же сверка двух проходов
                    b = crop(K["rect_val"])
                    if b is not None:
                        # 01.12 15:01: русский OCR на узкой вырезке с числом отдаёт пустоту (на кадре число отлично читается
                        # другим движком) - пробуем английский распознаватель цифр и большие поля вокруг числа
                        for lg, pd in ((None, 12), ("en", 12), ("en", 50), (None, 50)):
                            txt2 = self._ocr_text(DO.binarize(b, thr=thr, scale=sc, pad=pd), lg)
                            raws.append(f"v{lg or 'ru'}{pd}:" + (txt2.replace("\n", " ")[:20] or "-"))
                            d = DO.parse_value_only(txt2)
                            if d:
                                break
                        if not d:
                            # OCR движка число не отдаёт совсем - читаем цифры по эталонам шрифта (core/vdigits.py)
                            from . import vdigits
                            t_ = vdigits.read(b)
                            raws.append("tpl:" + (t_ or "-"))
                            d = t_ if DO.valid(t_) else ""
                if not d:
                    continue
                if not first:
                    first = d
                    continue
                if d != first:
                    return ""          # проходы не совпали - не угадываем
                break
            return first if DO.valid(first) else ""

        def sleep_screen():
            from .shared import sleep_screen as _ss
            return _ss(self.ctx, gd, self.win, h, kind, lambda: self._ocr_text(self.ctx.grab().pil(wx, wy, ww, wh)))

        img = window()
        woke = False
        if img is not None and L2.asleep(img):
            wake()
            woke = True
        read = read_rf if kind == "rf" else read_vampir
        val = read()
        if not val and not woke:
            if sleep_screen():
                self.wake(kind, h, force=True)
            else:
                wake()
            woke = True
            val = read()
        if not val and kind == "vampir" and not st["clicked"]:
            self.ctx.inp.click(*P(*K["open"]))           # список сочли раскрытым, а числа нет - кликаем принудительно
            st["clicked"] = True
            self.log.sleep(0.35)
            val = read_vampir(False)
        if not val and kind == "rf":
            val = read_rf_alt()
        tries = 0
        while not val and tries < 4:                    # цифры могли закрыть всплывающим сообщением - ждём и читаем снова
            tries += 1
            self.log.sleep(1.0)
            val = read() or (read_rf_alt() if kind == "rf" and st["alt"] < 3 else "")
        if kind == "rf" and val and not st["alt_open"]:
            # верхняя строка RF: число принимаем, только если второе чтение совпало (после пробуждения картинка дорисовывается)
            self.log.sleep(0.3)
            again = read_rf()
            if again != val:
                self.log.sleep(0.5)
                val2 = read_rf()
                val = val2 if val2 and val2 == again else ""
        if not val:
            shot = self._diamond_shot(window(), kind)
            self.log(f"{tag}не прочитано (чтения: {raws[-6:]})", level="warn", shot=shot)
            self._diamond_http("PUT", "/api/diamonds/fail", {"game": game, "nickname": nick, "reason": "число не распознано"})
            return tag + "НЕ РАСПОЗНАНО, ничего не отправлено"
        def reread():
            v = read()
            return int(v) if v else None
        return self._diamond_send(idx, game, nick, int(val), reread=reread, shot=window)

    @staticmethod
    def diamond_suspicious(amount, last):
        """0 или падение больше чем вдвое (от 20+) - может быть ошибкой чтения (продажа тоже бывает - не блокируем)."""
        try:
            lv = int(str(last)) if last not in (None, "") else None
        except ValueError:
            lv = None
        if amount == 0:
            return "0" + (f" (было {lv})" if lv else "")
        if lv and lv >= 20 and amount < lv / 2:
            return f"упало с {lv} до {amount}"
        return ""

    ZERO_REREADS = 5

    def _app_amount(self, game, nick):
        """(сколько сейчас записано в приложении, дата последней продажи). Не узнали - (None, None)."""
        query = urlencode({"game": game, "nickname": nick})
        code, text = self._diamond_http("GET", "/api/agent/diamonds/current?" + query, {})
        if code != 200:
            return None, None
        try:
            data = json.loads(text)
            return float(data["amount"]), data.get("last_sale")
        except (ValueError, KeyError, TypeError):
            return None, None

    def _diamond_zero_unexplained(self, idx, game, nick, current, reread, shot):
        """Прочитан 0, а продажи или правки в приложении нет: перечитываем, не отправляем, спрашиваем в Telegram."""
        tag = f"алмазы {game} / {nick}: "
        reads = []
        for _ in range(self.ZERO_REREADS if reread else 0):
            self.log.sleep(1.0)
            try:
                reads.append(reread())
            except (OSError, ValueError, TypeError, AttributeError):
                reads.append(None)
        other = [v for v in reads if v not in (None, 0)]
        confirmed = not other and reads.count(0) >= 2
        if current is None:
            why = "приложение не ответило"
        else:
            why = f"в приложении {current:g}"
        if other:
            why += f"; при перечитывании {other[-1]}"
        elif not confirmed:
            why += "; перечитать не удалось"
        img = shot() if shot else None
        sh = self._diamond_shot(img, game.lower()[:3]) if img is not None else None
        self.log(f"{tag}подозрительный 0 ({why}) чтения {reads} - НЕ отправляю", level="warn", shot=sh)
        self._diamond_http("PUT", "/api/diamonds/fail",
                           {"game": game, "nickname": nick, "reason": f"подозрительный 0: {why}"})
        if confirmed and current is not None:
            asked = self.__dict__.setdefault("_zero_asked", {})
            day = time.strftime("%Y-%m-%d")
            if asked.get(idx) != day:
                asked[idx] = day
                self.ctx.notify(f"❓ {game} / {nick}: в игре читается 0 алмазов, а в приложении {current:g}. "
                                "Продажи или правки на 0 нет. Если 0 верный - оформите продажу или поставьте 0 "
                                "в приложении, и агент его примет.", sh)
        return tag + f"⚠️ подозрительный 0 ({why}) - не отправлен"

    def _diamond_send(self, idx, game, nick, amount, reread=None, shot=None):
        tag = f"алмазы {game} / {nick}: "
        last = self._last_rw(idx)
        sus = self.diamond_suspicious(amount, last)
        if amount == 0:
            # ноль судим не по своему прошлому чтению, а по приложению: там 0 после продажи или вашей правки
            current, last_sale = self._app_amount(game, nick)
            if current != 0:
                return self._diamond_zero_unexplained(idx, game, nick, current, reread, shot)
            sus = ""
            self.log(f"{tag}0 объясним: в приложении уже 0" + (f" (последняя продажа {last_sale[:10]})" if last_sale else ""))
        if sus and reread:
            # сомнительное число - перечитать ещё раз через секунду; не совпало - не отправляем вовсе
            self.log.sleep(1.0)
            try:
                again = reread()
            except Exception:
                again = None
            if again != amount:
                img = shot() if shot else None
                sh = self._diamond_shot(img, game.lower()[:3]) if img is not None else None
                self.log(f"{tag}сомнительно ({sus}), повторное чтение дало {again} - НЕ отправляю", level="warn", shot=sh)
                self._diamond_http("PUT", "/api/diamonds/fail",
                                   {"game": game, "nickname": nick, "reason": f"сомнительно: {sus}, перечитал {again}"})
                return tag + f"⚠️ НЕ РАСПОЗНАНО: {sus}, повторное чтение {again} - не отправлено"
        if sus:
            img = shot() if shot else None
            sh = self._diamond_shot(img, game.lower()[:3]) if img is not None else None
            # повторяемая ошибка чтения проходит «перечитал, совпало» (RF «1 068» -> 10): первое такое чтение держим,
            # отправляем только если то же число увидели и в следующем прогоне
            held = getattr(self, "_sus_held", None)
            if held is None:
                held = self._sus_held = {}
            if reread and held.get(idx) != amount:
                held[idx] = amount
                self.log(f"{tag}⚠️ сомнительно: {sus} - держу, отправлю если в следующем прогоне то же число", level="warn", shot=sh)
                return tag + f"⚠️ сомнительно: {sus} - не отправлено до подтверждения в следующем прогоне"
            held.pop(idx, None)
            self.log(f"{tag}⚠️ сомнительно: {sus} - подтверждено повторным прогоном; отправляю, проверьте в игре", level="warn", shot=sh)
        if last and last != str(amount):
            self.log(f"{tag}было {last}, стало {amount}")
        self._last_rw(idx, amount)
        if str(self._v1_settings().get("DiamondsDryRun", "1")).strip() == "1":
            return tag + f"проба: прочитано {amount} (не отправлено)"
        body_ = {"game": game, "nickname": nick, "amount": amount}
        code, text = self._diamond_http("PUT", "/api/diamonds", body_)
        if code == 200:
            (getattr(self, "_dia_pending", None) or {}).pop(f"{game}|{nick}", None)
            return tag + f"отправлено: {amount}" + (f" ⚠️ проверьте: {sus}" if sus else "") + f" | {code} {text}"
        if code == 0:                                      # приложение не ответило - не ошибка чтения: дошлём в конце прогона
            self.__dict__.setdefault("_dia_pending", {})[f"{game}|{nick}"] = body_
            return tag + f"отложено: {amount} - приложение не ответило, дошлю в конце прогона"
        return tag + f"ОШИБКА отправки: {code} {text}"

    def read_diamonds(self, from_app=True, pre=None):
        """Алмазы всех целей из diamonds.txt - целиком внутри агента, по одному окну:
        прочитать -> сразу вернуть окно в сон -> следующее. Одновременно бодрствует только одно окно.
        В приложение уходит только количество (PUT /api/diamonds)."""
        pre = pre or {}
        try:
            if not pre:
                self.sync_diamond_targets()
        except Exception as e:
            self.log(f"алмазы: не обновил цели «открываю сам» ({e!r}) - читаю как раньше", level="warn")
        if from_app:
            self.diamonds_app("pending")         # кнопка в приложении: «выполняется»
        targets = self.diamond_targets()
        t0 = time.time()
        res = [pre[t[0]] for t in targets if t[0] in pre]
        targets = [t for t in targets if t[0] not in pre]
        if pre:
            self.log(f"алмазы: {len(res)} прочитаны во время цикла, дочитываю {len(targets)}")
        else:
            self.log(f"алмазы: читаю {len(targets)} окон по одному (прочитал - усыпил - следующее)")
        # L2M - в порядке персонажей ([l2m] order); номер цели (idx) не меняется - прошлые значения не путаются
        targets = sorted(targets, key=lambda t: (t[5] == "l2m", self.order_key(t[5], t[2]) if t[5] == "l2m" else t[0]))
        for idx, game, nick, exe, match, kind in targets:
            self.log.check_stop()
            if kind not in self.games:
                line = f"алмазы {game} / {nick}: ОШИБКА, неизвестная игра {kind}"
                res.append(line)
                self.log(line, level="warn")
                continue
            if self.is_off(kind, nick):
                self.log(f"алмазы {game} / {nick}: офлайн-кач - окна нет намеренно, пропускаю")
                continue
            h = self.target_window(kind, match, nick)
            if not h:
                line = f"алмазы {game} / {nick}: НЕТ ОКНА"
                self._diamond_http("PUT", "/api/diamonds/fail", {"game": game, "nickname": nick, "reason": "окно игры не найдено"})
            else:
                try:
                    if kind == "l2m":
                        line = self.read_l2m_diamond(idx, game, nick, h)
                    else:
                        line = self.read_rv_diamond(idx, game, nick, kind, h)
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    line = f"алмазы {game} / {nick}: ОШИБКА чтения ({e!r})"[:300]
            res.append(line)
            self.log(line.replace(" | ", " ").split(' {"')[0], level="info" if ("отправлено:" in line or "отложено:" in line) else "warn")
            if h:
                self.settle_window(kind, h)
        try:
            self.flush_pending_diamonds()                  # не ушедшие (приложение молчало) - ещё раз в конце
        except Exception as e:
            if isinstance(e, Stopped):
                raise
        sent = sum(1 for l in res if "отправлено:" in l)
        secs = int(time.time() - t0)
        self.log(f"алмазы: отправлено {sent} из {len(res)} за {secs // 60} мин {secs % 60} с")
        if from_app:
            self.diamonds_app("done", sent, len(res))
        vals, errs = {}, []
        # сервер аккаунта (из приложения): у игры несколько серверов - строки «L2M Эрика 5: …» и «L2M Барц 2: …»
        srv, per_game = {}, {}
        for r in (getattr(self, "registry_rows", lambda: [])() or []):
            gk, sv = str(r.get("game", "")).lower(), str(r.get("server") or "").strip()
            srv[(gk, nick_key(str(r.get("nickname", ""))))] = sv
            per_game.setdefault(gk, set()).add(sv)
        for l in res:
            m = re.match(r"алмазы (.+?) / (.+?): (.*)", l)
            if not m:
                continue
            g = {"rf online": "RF", "vampir": "Vampir", "l2m": "L2M"}.get(m.group(1).lower(), m.group(1))
            sv = srv.get((m.group(1).lower(), nick_key(m.group(2))), "")
            if sv and len(per_game.get(m.group(1).lower(), ())) > 1:
                g = f"{g} {sv}"
            st = m.group(3)
            if st.startswith("отправлено:"):
                n = st.split(':')[1].split()[0]
                warn = " ⚠️" if "⚠️ проверьте" in st else ""
                vals.setdefault(g, []).append((f"{m.group(2)} {int(n):,}".replace(",", " ") if n.isdigit() else f"{m.group(2)} {n}") + warn)
                if warn:
                    errs.append(f"⚠️ {g} {m.group(2)}: {st.split('проверьте:')[1].split(' | ')[0].strip()} - проверьте в игре")
            else:
                errs.append(f"❌ {g} {m.group(2)}: {st.split(',')[0].lower()}")
        # «RF: Brinisbar 374 · Hanniba 120» - одна строка на игру, ошибки отдельно
        self.diamond_lines = [f"{g}: " + " · ".join(v) for g, v in vals.items()] + errs + self.offline_lines()
        return sent, len(res), f"алмазы: отправлено {sent} из {len(res)} за {secs // 60} мин {secs % 60} с"

    def diamonds_after_cycle(self):
        """После полного цикла - то же чтение по одному окну, итог в Telegram."""
        self.log.sleep(3)
        sent, total, summary = self.read_diamonds(from_app=False, pre=getattr(self, "_dia_done", {}))
        self.ctx.notify("\n".join([f"{'💎' if sent == total else '⚠️'} Алмазы · {sent}/{total}", ""] + getattr(self, "diamond_lines", [])))

    # ---------- умная проверка: здоровые окна не трогаем ----------
    GOOD = {"rf": ["rf_done", "rf_sleep"], "vampir": ["economy", "v_sleep"], "l2m": ["l2m_done"]}
    # «плохие» экраны: выбило на вход, или окно проснулось (тогда агент снова уводит его в энергосбережение / поддержку)
    BAD = {"rf": ["rf_patch", "rf_tap", "rf_hero", "rf_results", "rf_sched_on", "rf_sched_on2"],
           "vampir": ["login_touch", "char_start", "server_dialog", "v_support_toast", "world_menu"],
           "l2m": ["l2m_timeout", "l2m_off", "l2m_charsel", "l2m_tap", "l2m_tap2", "l2m_enter", "l2m_conn", "l2m_event"]}
    BAD_TEXT = {"rf": ["завершения загрузки патча", "расписание в процессе"],
                "vampir": ["коснитесь экрана", "возродиться на базе", "вас убил", "обычный алмаз"],
                "l2m": ["после долгого ожидания", "выбор персонажа", "коснитесь экрана", "информация об игре не в сети"]}
    # текст «всё работает» (спящие экраны) - проверяется раньше «плохого» текста
    GOOD_TEXT = {"rf": ["режима энергосбережения"], "vampir": ["спящего режима"],
                 "l2m": ["автоматическое расписание в процессе", "режим экономии энергии"]}

    @staticmethod
    def l2m_idle_eco(txt):
        """Экран экономии энергии L2M без идущего расписания: «Режим экономии энергии» + «Идет автоохота», но нет
        «Автоматическое расписание в процессе» (txt - уже нормализованный текст окна)."""
        return ("эконом" in txt and "автоохот" in txt and "расписание в процессе" not in txt)

    def client_state(self, g, h):
        gd = self.games[g]
        self.win.activate(h)
        self.log.sleep(0.7)
        gd.normalize(self.win, h)
        for _ in range(2):
            scr = self.ctx.grab()
            n, _ = gd.detect(scr, self.win, h, self.GOOD[g] + self.BAD[g])
            if n in self.GOOD[g]:
                return "ok", n
            if n:
                return "bad", n
            self.log.sleep(0.8)
        # картинки не узнаны - читаем текст окна
        if self.ctx.ocr and self.ctx.ocr.available:
            x, y, w, hh = self.win.rect(h)
            txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(scr.pil(x, y, w, hh))))
            if g == "l2m" and self.l2m_idle_eco(txt):
                # 05.12: расписание кончилось - на экране экономии «Идет автоохота.» вместо «Автоматическое расписание в
                # процессе...». Это не «всё работает»: расписание надо запустить заново
                return "bad", "текст: идет автоохота (расписание кончилось)"
            for t in self.GOOD_TEXT[g]:
                if t in txt:
                    return "ok", "текст: " + t
            for t in self.BAD_TEXT[g]:
                if t in txt:
                    return "bad", "текст: " + t
            return "?", txt[:200]
        return "?", ""

    def l2m_to_sleep(self, h, tries=4):
        """L2M охотится по расписанию, но окно не спит: молния слева -> батарейка «Включить режим экономии энергии».
        Сразу после запуска расписания персонаж телепортируется/бежит, и игра клики не принимает - поэтому:
        ждём, пока картинка успокоится, жмём батарейку только если окно экономии действительно открылось,
        проверяем по потемнению и повторяем до tries раз. Окно не бросаем проснувшимся."""
        from . import l2m_diamonds as L2
        gd = self.games["l2m"]

        def dark():
            """Сон - тёмный экран на двух снимках подряд (мир на миг темнеет при закрытии сумки/окон)."""
            x, y, w, hh = self.win.rect(h)
            a = self.ctx.grab().crop(x, y, w, hh)
            if a is None or not L2.asleep(a):
                return False
            self.log.sleep(0.5)
            a = self.ctx.grab().crop(x, y, w, hh)
            return a is not None and L2.asleep(a)

        def panel():
            """Открыто ли окно «Включить режим экономии энергии» (оно тоже затемняет мир - темнота ещё не сон)."""
            if not (getattr(self.ctx, "ocr", None) and self.ctx.ocr.available):
                return None
            x, y, w, hh = self.win.rect(h)
            txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(
                self.ctx.grab().pil(x + 560, y + hh - 1080 + 300, 800, 480))))
            # окно экономии - по его кнопке «Включить режим экономии энергии». Надпись «Автоматическое расписание
            # в процессе» для этого не годится: она есть и в обычном мире, по центру экрана
            return "включить" in txt and ("эконом" in txt or "энерги" in txt)

        def calm(limit=8.0):
            """Персонаж после запуска расписания телепортируется/бежит - ждём, пока картинка успокоится.
            Мир анимирован всегда: «спокойно» = меняется ровно (общая проверка темпа), а не «не меняется»
            (раньше здесь ждали неподвижную картинку - и почти всегда зря все 8 с)."""
            p = getattr(self.ctx, "pace", None)
            if p:
                p.stable(self.win.rect(h), h, timeout=2.0)
                return
            self.log.sleep(1.0)

        def battery(att):
            _, cpos = gd.frame(self.win, h)
            self.ctx.inp.click(*cpos(960, 545))       # батарейка в центре
            t0 = time.time()
            k = self.ctx.pace.factor(h) if getattr(self.ctx, "pace", None) else 1.0
            while time.time() - t0 < 4 * k:
                self.log.sleep(0.4)
                if dark() and panel() is not True:
                    self.log(f"проверка: Lineage2M окно {h} - переведено в режим экономии энергии"
                             + (f" (с {att}-й попытки)" if att > 1 else ""))
                    self.log.sleep(0.5)
                    self.read_offline_left("l2m", h)
                    return True
            return False

        for att in range(1, tries + 1):
            self.log.check_stop()
            self.win.activate(h)
            self.log.sleep(0.4)
            pn = panel()
            if pn:                                    # окно экономии уже открыто (открылось с опозданием) - молнию
                if battery(att):                      # не жмём: второй клик его закрыл бы
                    return True
                continue
            if dark():
                self.log(f"проверка: Lineage2M окно {h} - режим экономии энергии включён")
                self.read_offline_left("l2m", h)
                return True
            calm(8.0 if att == 1 else 4.0)
            _, cpos = gd.frame(self.win, h)
            self.ctx.inp.click(*cpos(54, 484))        # молния слева
            opened = False
            t0 = time.time()
            k = self.ctx.pace.factor(h) if getattr(self.ctx, "pace", None) else 1.0
            while time.time() - t0 < 5 * k and not opened:
                self.log.sleep(0.5)
                p2 = panel()
                opened = True if p2 is None else p2
            if not opened and att < 3:
                self.log(f"проверка: Lineage2M окно {h} - окно экономии не открылось (попытка {att}), повторю")
                self.log.sleep(1.5)
                continue
            if battery(att):
                return True
        scr = self.ctx.grab()
        shot = self.log.shot(scr, "unknown_l2m_sleep")
        self.log(f"проверка: Lineage2M окно {h} - экономию энергии включить не удалось за {tries} попытки", level="warn", shot=shot)
        self.ctx.on_unknown(gd, 0, shot, "")
        return False

    # ---------- запас офлайна: сколько игра даст фармить без окна (точное время с экрана игры) ----------
    OFFLINE_RE = re.compile(r"осталось[:\s]*(?:(\d{1,2})\s*ч\.?)?\s*(?:(\d{1,2})\s*мин)?")
    on_offline_left = None              # (игра, ник из заголовка, минут) -> сохранить (ставит агент)

    def read_offline_left(self, g, h):
        """L2M в экономии энергии показывает «Осталось 9 ч. 18 мин.» у кнопки «Игра без подключения к сети».
        Читаем и запоминаем для аккаунта: этим временем агент потом ставит офлайн-кач (а не примерными 12 ч)."""
        if not (getattr(self.ctx, "ocr", None) and self.ctx.ocr.available):
            return None
        try:
            x, y, w, hh = self.win.rect(h)
            txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(
                self.ctx.grab().pil(x + w // 2, y + hh // 2, w - w // 2, hh - hh // 2), 2)))
            m = self.OFFLINE_RE.search(txt)
            if not m or not (m.group(1) or m.group(2)):
                return None
            mins = int(m.group(1) or 0) * 60 + int(m.group(2) or 0)
            if not 1 <= mins <= 24 * 60:
                return None
            nick = self.win_nick(g, h)
            last = getattr(self, "_left_seen", {})
            if last.get((g, nick)) != mins:              # в журнал - только когда запас изменился
                self.log(f"офлайн-кач: {self.SHORT.get(g, g)} {nick} - запас офлайна {mins // 60} ч {mins % 60} мин")
            last[(g, nick)] = mins
            self._left_seen = last
            if self.on_offline_left:
                self.on_offline_left(g, nick, mins)
            return mins
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            return None

    def vampir_dead(self, h):
        """Полоска здоровья вверху слева пустая (0/...) - персонаж убит. Красная полоса: x 104..380, y 45..54."""
        self.win.activate(h)
        self.games["vampir"].normalize(self.win, h)
        scr = self.ctx.grab()
        _, cpos = self.games["vampir"].frame(self.win, h)
        red = 0
        for y in (47, 52):
            for x in range(106, 380, 6):
                p = scr.pixel(*cpos(x, y))
                if p is not None and p[0] > 140 and p[1] < 90 and p[2] < 90:
                    red += 1
        return red < 3

    def vampir_quick_eco(self, h):
        """Vampir проснулся в мире. Сначала просто жмём экономный режим (без меню): если на спящем экране написано
        «Режим поддержки» - поддержка и так шла, готово. Иначе вернёт False - тогда пойдём полным путём через меню."""
        gd = self.games["vampir"]
        self.win.activate(h)
        gd.normalize(self.win, h)
        _, cpos = gd.frame(self.win, h)
        self.ctx.inp.click(*cpos(64, 1120))
        self.log.sleep(3)
        scr = self.ctx.grab()
        n, _ = gd.detect(scr, self.win, h, ["v_sleep", "economy"])
        txt = ""
        if self.ctx.ocr and self.ctx.ocr.available:
            x, y, w, hh = self.win.rect(h)
            txt = vision.norm_text(" ".join(l["text"] for l in self.ctx.ocr.read(scr.pil(x, y, w, hh))))
        if (n or "спящего режима" in txt) and ("режим поддержки" in txt or not (self.ctx.ocr and self.ctx.ocr.available)):
            return True
        self.log(f"проверка: Vampir окно {h} - после экономного режима «Режим поддержки» не видно, включаю поддержку через меню")
        if n or "спящего режима" in txt:
            self.vampir_wake(h)
        return False

    def vampir_wake(self, h):
        """Выход из спящего режима - общий wake."""
        self.wake("vampir", h)

    # что было на экране -> понятное объяснение для сообщения
    WHY = {
        "rf_sched_on": "окно проснулось (расписание шло) → снова энергосбережение",
        "rf_sched_on2": "окно проснулось (расписание шло) → снова энергосбережение",
        "rf_patch": "лаунчер ставил патч → клиент перезапущен",
        "rf_tap": "выбило на экран входа → вошёл, расписание запущено",
        "rf_hero": "выбило на выбор героя → вошёл, расписание запущено",
        "rf_results": "висели итоги офлайн-охоты → закрыл, расписание запущено",
        "v_support_toast": "окно проснулось (поддержка шла) → снова экономный режим",
        "world_menu": "окно проснулось → поддержка подтверждена, экономный режим",
        "login_touch": "выбило на экран входа → вошёл, поддержка включена",
        "char_start": "выбило на выбор персонажа → вошёл, поддержка включена",
        "server_dialog": "выбило на выбор сервера → вошёл, поддержка включена",
        "l2m_timeout": "выбило «после долгого ожидания» → вошёл, расписание запущено",
        "l2m_off": "офлайн-охота закончилась → расписание запущено заново",
        "l2m_charsel": "выбило на выбор персонажа → вошёл, расписание запущено",
        "l2m_tap": "выбило на заставку → вошёл, расписание запущено",
        "l2m_tap2": "выбило на заставку → вошёл, расписание запущено",
        "l2m_enter": "висело подключение к серверу → вошёл, расписание запущено",
        "l2m_conn": "висело подключение к серверу → вошёл, расписание запущено",
        "l2m_event": "висело окно события → закрыл, расписание запущено",
    }
    SHORT = {"rf": "RF", "vampir": "Vampir", "l2m": "L2M"}

    def acc_name(self, g, h):
        """Имя аккаунта окна для сообщений: из заголовка (Vampir, L2M) или из карты запуска (RF)."""
        try:
            t = self.win.title(h)
            if g == "vampir" and " - " in t:
                return t.split(" - ", 1)[1].strip() or "?"
            if g == "l2m" and len(t.split()) >= 2:
                return t.split()[-1]
            cp = configparser.ConfigParser()
            with open(self.map_file, "rb") as fb:
                head = fb.read(3)
            # карту пишет и первая версия (AutoHotkey, UTF-16) - читаем в той кодировке, в какой она лежит
            enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            cp.read(self.map_file, encoding=enc)
            sec = self.games[g].exe.lower()
            if cp.has_section(sec):
                for k, v in cp.items(sec):
                    if v.split(",")[0] == str(h):
                        return k.capitalize()
        except Exception:
            pass
        # ника в заголовке нет и в карте окна нет: по порядку запуска окно 1 = профиль 1 из реестра
        try:
            ws = self.ordered(g)
            if h in ws and ws.index(h) < 2:
                n = self.slot_name(g, ws.index(h) + 1)
                if n:
                    return n
        except Exception:
            pass
        return f"окно {h}"

    def check_all(self, source="сторож", head_lines=None):
        """Проверка всех окон. Здоровые не трогаем; проснувшиеся укладываем; выбитые/убитые/пропавшие чиним.
        Сообщение в Telegram: по строке на каждое окно, с которым что-то делали, плюс список нетронутых."""
        self.log.cleanup()
        self.launched = False
        self.log(f"=== ПРОВЕРКА клиентов ({source}) ===")
        ready, total, fails = 0, 0, []
        lines, quiet, problems = [], [], 0
        for g in GAMES:
            gd = self.games[g]
            want = list(self.slots(g))
            wl = self.watch_windows(g)
            if not want and not wl:
                continue                       # все аккаунты игры выключены в приложении - окна не трогаем
            mw = self.maintenance(g)
            if mw:
                # сервер закрыт - чинить бесполезно (только выбьет снова); после окончания агент сам запустит проверку
                total += len(want) + len(wl)
                ready += len(self.clients(g))
                lines.append(f"🛠 {self.SHORT[g]}: техработы до {time.strftime('%H:%M', time.localtime(mw['end']))} - окна не трогаю")
                continue
            ws = self.clients(g)
            todo = []          # (окно, объяснение)
            total += len(want) + len(wl)
            miss = [n for n, h in wl if not h]
            if miss and g == "l2m" and (getattr(self.launch, "pu_switch_on", False) or getattr(self.launch, "rows_mode", False)):
                # окна аккаунтов второго профиля Purple агент запускает сам (вылетело днём - откроется на проверке)
                self.launch_l2m_missing(miss, "проверка", wait=90)
                wl2 = self.watch_windows(g)
                for n, h in wl2:
                    if n not in miss:
                        continue
                    if h:
                        todo.append((h, "окна не было (вылетело) → запущено заново, расписание включено"))
                    else:
                        problems += 1
                        lines.append(f"❌ {self.SHORT[g]} {n}: окна не было, запустить не удалось")
                wl = [(n, h) for n, h in wl2 if n not in miss]
                ws = [h for h in ws if h not in {h2 for _, h2 in wl2 if h2}]
            else:
                for n in miss:
                    problems += 1
                    lines.append(f"❌ {self.SHORT[g]} {n}: окно закрыто - откройте вручную")
            for h in sorted(ws + [h for _, h in wl if h], key=lambda w: self.order_key(g, self.win_nick(g, w))):
                name = f"{self.SHORT[g]} {self.acc_name(g, h)}"
                st, what = self.client_state(g, h)
                if st == "bad" and g == "vampir" and what in ("v_support_toast", "world_menu"):
                    # проснулся в мире: сначала просто экономный режим (поддержка обычно и так идёт)
                    self.log(f"проверка: {name} - окно проснулось, включаю экономный режим")
                    if self.vampir_quick_eco(h):
                        ready += 1
                        lines.append(f"✅ {name}: окно проснулось (поддержка шла) → снова экономный режим")
                    else:
                        todo.append((h, "окно проснулось, поддержка была выключена → включил поддержку и экономный режим"))
                elif st == "bad":
                    self.log(f"проверка: {name} - экран '{what}', чиню")
                    why = self.WHY.get(what, f"экран «{what.replace('текст: ', '')}» → вернул в работу")
                    if what in ("rf_sched_on", "rf_sched_on2", "v_support_toast"):
                        why = self.WHY[what]
                    todo.append((h, why))
                elif g == "vampir" and st == "ok" and self.vampir_dead(h):
                    self.log(f"проверка: {name} - полоска здоровья пустая (персонаж убит), бужу и возрождаю")
                    self.vampir_wake(h)
                    todo.append((h, "персонаж был убит → возрождён, поддержка и экономный режим включены"))
                else:
                    ready += 1
                    if g == "l2m" and st == "ok" and what == "l2m_done":
                        ok2 = self.l2m_to_sleep(h)
                        lines.append(("✅ " if ok2 else "⚠️ ") + name + ": окно проснулось (охота шла) → "
                                     + ("снова экономия энергии" if ok2 else "экономию включить не удалось, охота идёт"))
                    elif st == "?" and g != "l2m":
                        shot = self.log.shot(self.ctx.grab(), f"unknown_check_{g}")
                        self.log(f"проверка: {name} - экран не узнан" + (f" («{what}»)" if what else "") + ", не трогаю",
                                 level="warn", shot=shot)
                        self.ctx.on_unknown(gd, 0, shot, what)
                        lines.append(f"❔ {name}: экран не узнал, не трогал (снимок отдельно)")
                    else:
                        quiet.append(name)
            missing = len(want) - len(ws) if want else 0
            if missing > 0:
                self.log(f"проверка: {gd.title} - окон {len(ws)} из 2, запускаю недостающие")
                before = set(ws)
                lg_want, lg_need, lg_names = want, None, None
                if g in ("rf", "vampir"):
                    # 05.12: раньше лаунчер жал «Запустить игру» первому профилю, даже если его окно уже открыто (дубль, 45 с
                    # впустую, дальше переключение профиля не срабатывало): запускаем только профили без окна
                    miss_slots, names = self.closed_profile_slots(g, want, ws, missing)
                    if miss_slots:
                        lg_want, lg_need = miss_slots, len(ws) + len(miss_slots)
                        lg_names = {sl: names[sl] for sl in miss_slots}
                        self.log(f"проверка: {gd.title} - нет окон у {', '.join(names[sl] for sl in miss_slots)}, "
                                 "запускаю только их")
                try:
                    self.launch_game(g, lg_want, need=lg_need, names=lg_names)
                except Exception as e:
                    if isinstance(e, Stopped):
                        raise
                    self.log(f"проверка: запуск {gd.title} не удался: {e!r}", level="error")
                t0 = time.time()
                new = []
                while time.time() - t0 < 120:
                    new = [h for h in self.clients(g) if h not in before]
                    if len(new) >= missing:
                        break
                    self.log.sleep(2)
                todo += [(h, "окна не было (вылетело) → запущено заново, расписание включено") for h in new]
                if len(new) < missing:
                    problems += 1
                    lines.append(f"❌ {self.SHORT[g]}: окна не было, запустить не удалось")
            for i, (h, why) in enumerate(todo, 1):
                ok, r = self.run_client(g, h, i)
                name = f"{self.SHORT[g]} {self.acc_name(g, h)}"
                if ok:
                    ready += 1
                    lines.append(f"✅ {name}: {why}")
                else:
                    problems += 1
                    fails.append(r)
                    lines.append(f"❌ {name}: {why.split(' → ')[0]} → починить НЕ получилось ({r.fail_reason})")
        ready = min(ready, total)
        if self.launched:
            self.close_launchers()
        self.log(f"=== ПРОВЕРКА закончена: работают {ready} из {total} ===")
        acted = bool(lines)
        if acted or head_lines or source not in ("сторож", "после чтения алмазов"):
            head = f"{'✅' if ready == total else '⚠️'} Проверка · {ready}/{total}" + (
                "" if source.startswith("по кнопке") else f" · {source}")
            body = list(head_lines or [])
            if lines:
                body += [""] + lines
            if quiet:
                body += [f"остальные {len(quiet)} спят и фармят"]
            off = self.offline_lines()
            if off:
                body += off
            last = fails[-1] if fails else None
            self.ctx.notify(head + "\n" + "\n".join(body), last.fail_shot if last else None)
        summary = "; ".join(l[2:] for l in lines) or "всё в порядке, ничего не трогал"
        return ready, total, summary
