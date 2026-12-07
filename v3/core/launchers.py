"""Лаунчеры: Netmarble (RF Online, Vampir) и Purple (Lineage2M). Логика перенесена из проверенной v2."""
import os
import re
import subprocess
import time

import psutil
from .errors import Stopped

NETMARBLE_EXE = "netmarble launcher.exe"
NETMARBLE_PATH = r"C:\Program Files\Netmarble\Netmarble Launcher\Netmarble Launcher.exe"
PURPLE_EXE = "purple.exe"
PURPLE_PATH = r"C:\Program Files (x86)\NCSOFT\Purple\PurpleLauncher.exe"


class Launchers:
    def __init__(self, ctx, anchors, games):
        self.ctx = ctx
        self.win = ctx.win
        self.inp = ctx.inp
        self.log = ctx.log
        self.a = anchors          # якоря лаунчеров (anchors/launch)
        self.games = games        # id -> GameDef

    def vram_ok(self, what):
        """Запуск с оглядкой на видеопамять (VramGate от Runner); без него - всегда можно."""
        g = getattr(self, "vram_gate", None)
        return g.ok(what) if g else True

    # ---------- примитивы ----------
    def grab(self):
        return self.ctx.grab()

    def find_rel(self, h, name, margin=40):
        x, y, _w, _h = self.win.rect(h)
        a = self.a[name]
        return a.find(self.grab(), x + a.x, y + a.y, margin)

    def find_screen(self, name, margin=80):
        a = self.a[name]
        return a.find(self.grab(), a.x, a.y, margin)

    def _front(self, h):
        """Во время запуска «наперёд» новое окно игры может перехватить фокус: перед кликом/Esc лаунчер
        возвращается наверх; не вышло - действие не делаем (False). В обычном режиме всегда True."""
        fg = getattr(self.win, "foreground", None)
        if not h or not fg or getattr(self, "_pending", None) is None:
            return True
        try:
            same = lambda: fg() == h or self.win.pid(fg()) == self.win.pid(h)
            if same():
                return True
            self.win.activate(h)
            self.log.sleep(0.4)
            if same():
                return True
        except Exception as e:
            if isinstance(e, Stopped):
                raise
            return True
        self.log("лаунчер не на переднем плане - действие пропущено", level="warn")
        return False

    def lclick(self, h, x, y, rw=1616, rh=1028):
        # окно лаунчера должно быть сверху: новое окно игры (запуск «наперёд») может перехватить фокус -
        # тогда клик ушёл бы не туда. Сверху чужое окно - возвращаем лаунчер, не вышло - клик не делаем.
        if not self._front(h):
            return
        wx, wy, ww, wh = self.win.rect(h)
        self.inp.click(wx + x * ww / rw, wy + y * wh / rh, hover=True, after=0)

    def dismiss_dialog(self, why):
        """Окно лаунчера «Игра запущена» блокирует клики: жмём OK. True - окно было."""
        was = False
        for _ in range(3):
            p = self.find_screen("launcher_dialog")
            if not p:
                return was
            was = True
            self.log(f"запуск: окно лаунчера 'Игра запущена' ({why}), нажимаю OK")
            self.inp.click(p[0] + 165, p[1] + 138, after=0)
            self.log.sleep(1.2)
        return was

    def find_launcher(self, exe, minw, minh, timeout, start_path):
        t0 = time.time()
        started = False
        while time.time() - t0 < timeout:
            self.log.check_stop()
            best, area = 0, 0
            for h in self.win.list_windows():
                if self.win.exe(h) != exe:
                    continue
                if self.win.is_min(h):
                    self.win.restore(h)
                    time.sleep(0.6)
                _x, _y, w, hh = self.win.rect(h)
                if w >= minw and hh >= minh and w * hh > area:
                    best, area = h, w * hh
            if best:
                return best
            el = time.time() - t0
            running = any(p.info["name"] and p.info["name"].lower() == exe for p in psutil.process_iter(["name"]))
            if not started and ((el > 1 and not running) or el > 8):
                started = True
                self.log(f"запуск: лаунчер {exe} не открыт, запускаю")
                try:
                    subprocess.Popen([start_path], cwd=os.path.dirname(start_path))
                except Exception as e:
                    self.log(f"запуск: не удалось запустить {start_path}: {e}", level="error")
            self.log.sleep(0.5)
        return 0

    def nav_wait(self, lh, step, max_sec):
        t0 = time.time()
        self.log.sleep(0.4)
        while time.time() - t0 < max_sec:
            is_list = bool(self.find_rel(lh, "nl_list", 30))
            if step == 1 and is_list:
                self.log.sleep(0.3)
                return
            if step != 1 and not is_list:
                self.log.sleep(0.8)
                return
            self.log.sleep(0.15)

    def cur_acc_vampir(self):
        if self.find_screen("acc_brinisbar", 110):
            return "brinisbar"
        if self.find_screen("acc_hanniba", 110):
            return "hanniba"
        return ""

    def rf_acc(self, lh):
        if self.find_rel(lh, "rfl_brin", 30):
            return "brinisbar"
        if self.find_rel(lh, "rfl_hann", 30):
            return "hanniba"
        return ""

    def other_clients(self, g):
        """Окна другой игры того же лаунчера (Netmarble: RF и Vampir)."""
        try:
            return set(self.win.windows_of(exe_name=self.games[g].d["exe"]))
        except Exception:
            return set()

    def settle_launcher(self, lh, min_age=15):
        """Только что запущенный лаунчер ещё грузит список игр - клики по нему попадают не туда.
        Ждём, пока процессу лаунчера будет хотя бы min_age секунд."""
        st = self.win.proc_start(lh)
        age = time.time() - st if st else 999
        if age < min_age:
            self.log(f"запуск: лаунчер только что открылся, жду {int(min_age - age) + 1} с, пока он загрузится")
            self.log.sleep(min_age - age + 1)

    def rf_nav(self, lh):
        for i, (x, y, ms) in enumerate([(40, 28, 3.5), (185, 228, 3.5)], 1):
            self.dismiss_dialog("перед навигацией RF")
            self.win.activate(lh)
            self.lclick(lh, x, y)
            self.log(f"запуск RF: навигация лаунчера ({x},{y})")
            self.nav_wait(lh, i, ms)
        t3 = time.time()
        while time.time() - t3 < 30 and not self.rf_acc(lh):
            self.log.sleep(0.7)

    def switch_account(self, lh, cur, xy, read):
        for i in range(1, 5):
            self.dismiss_dialog("перед переключением")
            self.win.activate(lh)
            self.lclick(lh, *xy)
            self.log(f"запуск: клик по второму профилю, попытка {i}")
            nc = ""
            t5 = time.time()
            while time.time() - t5 < 7:
                self.log.sleep(0.3)
                nc = read()
                if nc and nc != cur:
                    break
            if nc and nc != cur:
                self.log.sleep(0.8)
            self.dismiss_dialog("после переключения")
            nc = read()
            if nc and nc != cur:
                return True
        self.log("запуск: не удалось переключить аккаунт в лаунчере", level="warn")
        return False

    # ---------- Netmarble: RF Online ----------
    def launch_rf(self, clients, save_map, want=(1, 2), need=None):
        need = need or len(want)   # need больше len(want) - дозапуск одного аккаунта при уже открытых других
        if len(clients()) >= need:
            self.log("запуск RF: нужные клиенты уже открыты")
            return True
        lh = self.find_launcher(NETMARBLE_EXE, 800, 500, 60, NETMARBLE_PATH)
        if not lh:
            self.log("запуск RF: окно Netmarble Launcher не найдено", level="error")
            return False
        self.settle_launcher(lh)
        self.win.activate(lh)
        self.log.sleep(0.8)
        self.rf_nav(lh)
        done = set()
        for idx in (1, 2):
            cur = self.rf_acc(lh)
            key = cur or f"акк{idx}"
            self.log(f"запуск RF: аккаунт в лаунчере '{key}'" + ("" if idx in want else " - выключен в приложении, не запускаю"))
            if key not in done and idx in want:
                r = self.rf_launch_checked(lh, key, clients, save_map, quick=(idx == 2))
                if r == "wrong":
                    # лаунчер стоял на странице другой игры: заходим на страницу RF заново и повторяем этот аккаунт
                    self.log.sleep(3)
                    self.rf_nav(lh)
                    cur = self.rf_acc(lh)
                    key = cur or key
                    r = self.rf_launch_checked(lh, key, clients, save_map, quick=(idx == 2))
                done.add(key)
                self.log(f"запуск RF: клиентов открыто {len(clients())}")
            if idx == 1 and 2 not in want:
                break
            if idx == 1 and not self.switch_account(lh, cur, (382, 792), lambda: self.rf_acc(lh)):
                break
        t2 = time.time()
        while time.time() - t2 < 60 and len(clients()) < need:
            self.dismiss_dialog("финал RF")
            self.log.sleep(1)
        self.log(f"запуск RF: итого клиентов {len(clients())}")
        return len(clients()) >= need

    def rf_launch_checked(self, lh, key, clients, save_map, quick=False):
        """Запуск аккаунта RF с проверкой «патча другого приложения» (кнопка «Проверка» закрывает окно - запускаем снова)."""
        g = self.games["rf"]
        no_win = 0
        vprev = self.other_clients("vampir")
        if not self.vram_ok(f"RF {key}"):
            return False
        for att in range(1, 21):
            prev = set(clients())
            self.dismiss_dialog("перед запуском RF " + key)
            self.win.activate(lh)
            self.lclick(lh, 225, 888)
            self.log(f"запуск RF: нажал 'Запустить игру' для '{key}'" + (f" (повтор {att})" if att > 1 else ""))
            self.log.sleep(2.5)
            dlg = self.dismiss_dialog("после запуска RF " + key)
            h = 0
            t1 = time.time()
            while time.time() - t1 < 45 and not h:
                new = [w for w in clients() if w not in prev]
                if new:
                    h = new[0]
                    break
                if self.other_clients("vampir") - vprev:
                    self.log(f"запуск RF: лаунчер открыл Vampir вместо RF (был на странице Vampir) - "
                             "окно Vampir оставляю, возвращаюсь на страницу RF", level="warn")
                    return "wrong"
                if dlg and time.time() - t1 > 8:
                    # «Игра запущена» и нового окна нет: этот аккаунт RF уже был открыт
                    self.log(f"запуск RF: '{key}' уже запущен")
                    return True
                self.dismiss_dialog("ожидание окна RF " + key)
                self.log.sleep(1)
            if not h:
                no_win += 1
                if no_win >= 3:
                    self.log(f"запуск RF: окно '{key}' не появилось за 45 с ({no_win}-й раз), сдаюсь", level="error")
                    return False
                self.log(f"запуск RF: окно '{key}' не появилось за 45 с - лаунчер, видимо, ещё обновляется; жму снова", level="warn")
                self.log.sleep(5)
                continue
            save_map("rf", key, h)
            if quick:
                self.log(f"запуск RF: окно '{key}' появилось ({int(time.time() - t1)} с)")
                return True
            st = ""
            t2 = time.time()
            while time.time() - t2 < 60 and not st:
                if not self.win.exists(h):
                    st = "closed"
                    break
                g.normalize(self.win, h)
                scr = self.grab()
                n, _ = g.detect(scr, self.win, h, ["rf_patch", "rf_tap", "rf_hero", "rf_results", "rf_world", "rf_done", "rf_sleep"])
                if n == "rf_patch":
                    st = "patch"
                elif n:
                    st = "ok"
                else:
                    self.log.sleep(0.4)
            if st in ("ok", ""):
                self.log(f"запуск RF: '{key}' " + ("загружается нормально" if st else "- экран игры за 60 с не распознан, продолжаю")
                         + f" ({int(time.time() - t1)} с)")
                return True
            if st == "patch":
                self.log(f"запуск RF: '{key}' - лаунчер ещё ставит патч, закрываю окно и повторю через 20 с", level="warn")
                self.win.activate(h)
                _, cpos = g.frame(self.win, h)
                self.inp.click(*cpos(1288, 911))
                t3 = time.time()
                while time.time() - t3 < 10 and self.win.exists(h):
                    self.log.sleep(0.5)
                if self.win.exists(h):
                    self.win.close(h)
                    self.log.sleep(2)
            else:
                self.log(f"запуск RF: окно '{key}' закрылось само, повторю через 20 с", level="warn")
            self.log.sleep(20)
        self.log(f"запуск RF: '{key}' так и не запустился за 20 попыток", level="error")
        return False

    # ---------- Netmarble: Vampir ----------
    def launch_vampir(self, clients, save_map, want=(1, 2), need=None, names=None):
        need = need or len(want)
        if len(clients()) >= need:
            self.log("запуск: нужные клиенты Vampir уже открыты")
            return True
        lh = self.find_launcher(NETMARBLE_EXE, 800, 500, 60, NETMARBLE_PATH)
        if not lh:
            self.log("запуск: окно Netmarble Launcher не найдено", level="error")
            return False
        self.settle_launcher(lh)
        self.win.activate(lh)
        self.log.sleep(0.8)
        for i, (x, y, ms) in enumerate([(43, 28, 3.5), (221, 454, 3.0)], 1):
            self.dismiss_dialog("перед навигацией")
            self.win.activate(lh)
            self.lclick(lh, x, y)
            self.log(f"запуск: навигация лаунчера ({x},{y})")
            self.nav_wait(lh, i, ms)
        t3 = time.time()
        while time.time() - t3 < 30 and not self.cur_acc_vampir():
            self.log.sleep(0.7)
        if names:
            return self._launch_vampir_named(lh, clients, save_map, want, need, names)
        done = set()
        for idx in (1, 2):
            cur = self.cur_acc_vampir()
            key = cur or f"акк{idx}"
            self.log(f"запуск: аккаунт в лаунчере '{key}'" + ("" if idx in want else " - выключен в приложении, не запускаю"))
            if key not in done and idx in want:
                if not self.vram_ok(f"Vampir {key}"):
                    break
                before = len(clients())
                prev = set(clients())
                self.dismiss_dialog("перед запуском " + key)
                self.win.activate(lh)
                self.lclick(lh, 265, 891)
                self.log(f"запуск: нажал 'Запустить игру' для '{key}'")
                self.log.sleep(2.5)
                self.dismiss_dialog("после запуска " + key)
                t1 = time.time()
                while time.time() - t1 < 45 and len(clients()) <= before:
                    self.dismiss_dialog("ожидание окна " + key)
                    self.log.sleep(1)
                done.add(key)
                for w in clients():
                    if w not in prev:
                        save_map("vampir", key, w)
                        break
                self.log(f"запуск: клиентов открыто {len(clients())}")
            if idx == 1 and 2 not in want:
                break
            if idx == 1 and not self.switch_account(lh, cur, (383, 799), self.cur_acc_vampir):
                break
        t2 = time.time()
        while time.time() - t2 < 60 and len(clients()) < need:
            self.dismiss_dialog("финал")
            self.log.sleep(1)
        self.log(f"запуск: итого клиентов {len(clients())}")
        return len(clients()) >= need

    def _launch_vampir_named(self, lh, clients, save_map, want, need, names):
        """05.12: запуск Vampir по НИКУ профиля. Раньше профиль определялся порядком (первый/второй), и когда якорь ника в
        лаунчере не опознавался, агент переключался «вслепую» и запускал не тот аккаунт (Brinisbar вместо Hanniba).
        Здесь «Запустить игру» жмём, только когда в лаунчере опознан именно нужный ник; не вышло - не запускаем."""
        from .cycle import nick_key
        for slot in sorted(want):
            nick = names.get(slot) or ""
            tkey = nick_key(nick)
            ok = False
            for att in range(1, 4):
                cur = self.cur_acc_vampir()
                if cur and nick_key(cur) == tkey:
                    ok = True
                    break
                self.log(f"запуск: в лаунчере '{cur or 'не опознан'}', нужен '{nick}' - переключаю профиль (попытка {att})")
                self.dismiss_dialog("перед переключением")
                self.win.activate(lh)
                # значки профилей в лаунчере: выбранный раскрыт в строку с ником, второй - значок рядом. Профиль 1 слева (58,799),
                # профиль 2 справа (383,799); клик по раскрытой строке выбранного профиля безвреден (05.12: прежний клик
                # всегда по (383,799) из состояния «выбран профиль 2» попадал в его же строку и ничего не менял)
                self.lclick(lh, *((58, 799) if slot == 1 else (383, 799)))
                t5 = time.time()
                while time.time() - t5 < 7:
                    self.log.sleep(0.3)
                    now = self.cur_acc_vampir()
                    if now and now != cur:
                        break
                self.log.sleep(0.8)
                self.dismiss_dialog("после переключения")
            if not ok:
                self.log(f"запуск: в лаунчере не удалось выбрать профиль '{nick}' - не запускаю (чтобы не открыть чужой аккаунт)",
                         level="warn")
                continue
            if not self.vram_ok(f"Vampir {nick}"):
                break
            before = len(clients())
            prev = set(clients())
            self.dismiss_dialog("перед запуском " + nick)
            self.win.activate(lh)
            self.lclick(lh, 265, 891)
            self.log(f"запуск: нажал 'Запустить игру' для '{nick}'")
            self.log.sleep(2.5)
            self.dismiss_dialog("после запуска " + nick)
            t1 = time.time()
            while time.time() - t1 < 45 and len(clients()) <= before:
                self.dismiss_dialog("ожидание окна " + nick)
                self.log.sleep(1)
            for w in clients():
                if w not in prev:
                    save_map("vampir", cur, w)
                    break
            self.log(f"запуск: клиентов открыто {len(clients())}")
        t2 = time.time()
        while time.time() - t2 < 60 and len(clients()) < need:
            self.dismiss_dialog("финал")
            self.log.sleep(1)
        self.log(f"запуск: итого клиентов {len(clients())}")
        return len(clients()) >= need

    # ---------- Purple: профили (учётные записи Purple) и многоаккаунт через шестерёнку ----------
    # окно Purple ставится в (726,349) размером 1266x820 - координаты ниже относительно его левого верхнего угла
    PU_PROFILES = {1: ("NickName", "fr"), 2: ("06aHa", "mo")}   # (имя в шапке, начало почты в «Смене аккаунта»)

    def _pu_lines(self, ph, rx, ry, rw, rh, scale=2):
        """Текст области окна Purple: [(текст в нижнем регистре, x, y экрана - центр строки)]."""
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return []
        x, y, _w, _h = self.win.rect(ph)
        pil = self.grab().pil(x + rx, y + ry, rw, rh)
        out = []
        for l in ocr.read(pil, scale):
            t = (l["text"] or "").lower().replace("ё", "е")
            out.append((t, x + rx + l["x"] + l["w"] / 2, y + ry + l["y"] + l["h"] / 2))
        return out

    def _pu_find(self, ph, words, region, scale=2):
        for t, sx, sy in self._pu_lines(ph, *region, scale=scale):
            if any(w in t for w in words):
                return sx, sy, t
        return None

    def pu_profile(self, ph):
        """Чьё имя в шапке Purple (справа вверху, рядом с аватаркой)."""
        return " ".join(t for t, _, _ in self._pu_lines(ph, 1020, 8, 220, 38, scale=3))

    def pu_is_profile(self, ph, n):
        """Purple на профиле n? Только что запущенный Purple несколько секунд грузит шапку (имени ещё нет) -
        ждём имя до 30 с, а не решаем «не тот профиль» сразу (утром из-за этого терялась первая попытка L2M)."""
        from .cycle import nick_key
        name = nick_key(self.PU_PROFILES[n][0])
        t0 = time.time()
        while True:
            self.win.activate(ph)                 # иначе шапку Purple может закрывать окно игры
            self.log.sleep(0.6)
            cur = nick_key(self.pu_profile(ph).replace(" ", ""))
            if name in cur:
                return True
            if cur.strip() or time.time() - t0 > 30:
                return False                      # имя прочиталось и оно другое (или так и не появилось)
            self.log.sleep(2)

    def pu_switch_profile(self, ph, n):
        """Переключить учётную запись Purple: аватарка -> «Смена аккаунта» -> почта -> «Войти через другую?» OK."""
        name, mail = self.PU_PROFILES[n]
        if self.pu_is_profile(ph, n):
            return True
        if not getattr(self, "pu_switch_on", False):
            self.log(f"запуск L2M: Purple не на профиле {n} ({name}), а переключение профилей выключено "
                     "([purple] switch_profiles = off) - меню учётных записей не трогаю", level="warn")
            return False
        for att in range(1, 4):
            self.log(f"запуск L2M: Purple сейчас «{self.pu_profile(ph).strip() or '?'}» - переключаю на профиль {n} ({name}), попытка {att}")
            self.win.activate(ph)
            self.lclick(ph, 1080, 26, 1266, 820)                       # имя/аватарка в шапке
            self.log.sleep(1.5)
            p = self._pu_find(ph, ["смена аккаунта"], (760, 420, 500, 240))
            if not p:
                self.log("запуск L2M: меню профиля не открылось (нет «Смена аккаунта»)", level="warn")
                self._pu_escape()
                continue
            self.inp.click(p[0], p[1], hover=True, after=0)
            self.log.sleep(1.5)
            # Список других учётных записей. ВАЖНО: строка «Войти через другой аккаунт» над почтой РАЗЛОГИНИВАЕТ Purple -
            # поэтому никаких кликов «по месту»: жмём только строку, в которой прочитана почта, и только почту из настроек.
            q = self._pu_find_mail(ph, mail)
            if not q:
                self._pu_escape()
                shot = self.log.shot(self.grab(), "purple_profile")
                self.log(f"запуск L2M: в «Смене аккаунта» не прочитал почту {mail}*** - ничего не нажимаю", level="warn", shot=shot)
                continue
            self.inp.click(q[0], q[1], hover=True, after=0)
            # подтверждение «Войти через другую учетную запись?» - ждём до 6 с и жмём только найденную кнопку OK
            okb = None
            t0 = time.time()
            while time.time() - t0 < 6 and not okb:
                self.log.sleep(0.6)
                if self._pu_find(ph, ["другую учетную", "другую учётную"], (380, 300, 520, 200)):
                    okb = next(((sx, sy) for t, sx, sy in self._pu_lines(ph, 380, 300, 520, 220)
                                if t.strip().replace("0", "о") in ("ок", "ok", "оk")), None)
            if not okb:
                self._pu_escape()
                shot = self.log.shot(self.grab(), "purple_profile")
                self.log("запуск L2M: окно «Войти через другую учетную запись?» с кнопкой OK не найдено - ничего не нажимаю",
                         level="warn", shot=shot)
                continue
            self.inp.click(okb[0], okb[1], hover=True, after=0)
            t0 = time.time()
            while time.time() - t0 < 45:
                self.log.sleep(2)
                if self.pu_is_profile(ph, n):
                    self.log(f"запуск L2M: Purple переключён на профиль {n} ({name})")
                    self.log.sleep(2)
                    return True
        shot = self.log.shot(self.grab(), "purple_profile")
        self.log(f"запуск L2M: не удалось переключить Purple на профиль {n} ({name})", level="error", shot=shot)
        return False

    def _pu_escape(self):
        """Закрыть открытое меню Purple клавишей Esc (кликать «в пустое место» рискованно)."""
        import ctypes
        if not self._front(getattr(self, "_ph", 0)):
            return                                     # Esc ушёл бы в окно игры
        ctypes.windll.user32.keybd_event(0x1B, 0, 0, 0)
        time.sleep(0.05)
        ctypes.windll.user32.keybd_event(0x1B, 0, 2, 0)
        self.log.sleep(0.8)

    def _pu_find_mail(self, ph, mail):
        """Строка с почтой нужной учётной записи в подменю «Смена аккаунта» -> (x, y) экрана или None.
        Почта со звёздочками серым шрифтом - читаем по чёрно-белой увеличенной копии. Только строка, где прочитаны
        «@»/домен и начало почты из настроек. Строки «Войти через другой аккаунт» и «Выход» не трогаем никогда."""
        from .diamond_ocr import binarize
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return None
        x, y, _w, _h = self.win.rect(ph)
        rx, ry, rw, rh = x + 1100, y + 430, 520, 230
        a = self.grab().crop(rx, ry, rw, rh)
        if a is None:
            return None
        found = []
        for thr, sc in ((150, 3), (120, 3), (180, 4)):
            for l in ocr.read(binarize(a, thr=thr, sat=70, scale=sc)):
                t = (l["text"] or "").lower()
                cx = rx + (l["x"] + l["w"] / 2 - 12) / sc
                cy = ry + (l["y"] + l["h"] / 2 - 12) / sc
                found.append((t, cx, cy))
            mails = [(t, cx, cy) for t, cx, cy in found
                     if ("@" in t or "icloud" in t or "mail." in t or ".com" in t or ".ru" in t)
                     and "войти" not in t and "выход" not in t]
            hit = next(((cx, cy) for t, cx, cy in mails
                        if re.search(r"(^|[^a-z])" + re.escape(mail.lower()), re.sub(r"^\W*nc\s*", " ", t))), None)
            if hit:
                return hit
            if len({round(cy / 10) for _, _, cy in mails}) == 1 and mails:
                # в списке одна почта (вторая учётная запись) - это она, даже если начало прочиталось криво
                return mails[0][1:]
        self.log(f"запуск L2M: в подменю прочитано: {' | '.join(t for t, _, _ in found)[:200] or 'ничего'}")
        return None

    def pu_panel_open(self, ph):
        """Панель «Многоаккаунтная учетная запись» открыта? (по тексту заголовка - картинка-якорь тут ненадёжна,
        а лишний клик по кнопке с человечками панель ЗАКРЫВАЕТ)."""
        return bool(self._pu_find(ph, ["многоаккаунт", "учетная запись"], (800, 495, 460, 70)))

    def pu_open_panel(self, ph):
        """Открыть панель многоаккаунта, только если она закрыта (кнопка с человечками - переключатель)."""
        if self.pu_panel_open(ph):
            return True
        self.lclick(ph, 1215, 719, 1266, 820)
        self.log.sleep(1.3)
        return self.pu_panel_open(ph)

    def pu_state(self, ph):
        prun = bool(self.find_rel(ph, "pu_running"))
        if self.find_rel(ph, "pu_multi"):
            return "multi", prun
        if self.find_rel(ph, "pu_play"):
            return "play", prun
        if self.find_rel(ph, "pu_home"):
            return "home", prun
        return ("running" if prun else ""), prun

    def pu_main_running(self, ph, raw, timeout=150):
        """Довести страницу игры до «основной запущен» (нажать «Запустить», если надо). True - основной идёт."""
        t0 = time.time()
        clicked = False
        before = len(raw())
        before_set = set(raw())
        while time.time() - t0 < timeout:
            self.log.check_stop()
            self.win.activate(ph)
            self.log.sleep(0.6)
            if self._pu_gear_open(ph):
                # окно шестерёнки осталось открытым (например, прогон остановили посреди выбора) - закрываем Esc
                self.log("запуск L2M: окно шестерёнки осталось открытым - закрываю")
                self._pu_close_gear(ph)
                continue
            st, prun = self.pu_state(ph)
            if st == "multi" and not clicked:
                prun = True          # панель многоаккаунта есть только при запущенном основном аккаунте
            if prun:
                if clicked:
                    # «Запущено» появляется сразу, а окно игры - через 20-40 с: ждём его, иначе следующее окно спутаем
                    t1 = time.time()
                    while time.time() - t1 < 90 and len(raw()) <= before:
                        self.log.sleep(1)
                    self.log(f"запуск L2M: основной аккаунт профиля 2 - окно {'открылось' if len(raw()) > before else 'НЕ открылось'}")
                    self._handover(raw, before_set)
                return True
            if st == "home":
                self.lclick(ph, 416, 251, 1266, 820)
                self.log.sleep(1.5)
            elif st == "play" and not clicked:
                if getattr(self, "main_off", lambda: False)():
                    # 01.12 (ваша поправка): строки шестерёнки открываются и без основного - его не запускаем, идём дальше
                    self.log("запуск L2M: основной аккаунт в офлайн-каче - не запускаю его, открываю остальные из шестерёнки")
                    return True
                before = len(raw())
                before_set = set(raw())
                if not self.vram_ok("L2M основной аккаунт"):
                    return False
                self.log("запуск L2M: профиль 2 - запускаю основной аккаунт")
                self.lclick(ph, 1070, 718, 1266, 820)
                clicked = True
                t1 = time.time()
                while time.time() - t1 < 90 and len(raw()) <= before and not self.find_rel(ph, "pu_running"):
                    self.log.sleep(1)
            else:
                if time.time() - t0 > 20 and not getattr(self, "_pu_wait_said", False):
                    self._pu_wait_said = True
                    self.log(f"запуск L2M: жду страницу игры в Purple (сейчас экран «{st or 'не узнан'}»)", level="warn",
                             shot=self.log.shot(self.grab(), "purple_main_wait"))
                self.log.sleep(1.5)
        self._pu_wait_said = False
        self.log("запуск L2M: основной аккаунт не запустился за отведённое время", level="warn",
                 shot=self.log.shot(self.grab(), "purple_main_fail"))
        return False

    def _pu_rows(self, ph):
        """Окно шестерёнки: строки аккаунтов [(y экрана, отмечен?)] сверху вниз."""
        x, y, _w, _h = self.win.rect(ph)
        scr = self.grab()
        rows = []
        for t, sx, sy in self._pu_lines(ph, 380, 40, 560, 740):
            # строка аккаунта - это любая строка с квадратом-галочкой слева (почта или имя, например Google «Mage»);
            # заголовок, «Добавить аккаунт», подсказка «Нельзя выбрать более 1», OK - не строки
            if any(w in t for w in ("управление", "добавить", "нельзя", "выбрать более")) or t.strip() in ("ок", "ok", "оk"):
                continue
            px = [scr.pixel(x + 450 + dx, int(sy) + dy) for dx in (-3, 0, 3) for dy in (-3, 0, 3)]
            px = [p for p in px if p is not None]
            bright = sum(int(min(p[:3])) for p in px) / max(1, len(px))
            edge = max((int(min(p[:3])) for p in (scr.pixel(x + 450 + dx, int(sy)) for dx in range(6, 12))
                        if p is not None), default=0)
            if bright > 110 or edge >= 40:               # отмечен (белый ~240) или пустой квадрат со светлой рамкой (~56)
                if not any(abs(int(sy) - r[0]) < 20 for r in rows):
                    rows.append((int(sy), bright > 110, ""))
        rows.sort()
        # метка каждой строки - по отдельной чёрно-белой полоске справа от значка «nc» (общий OCR дробит почту)
        scr2 = self.grab()
        return [(ry, on, self._row_key(ph, ry) or self.mail_key(t0), self._row_sig(scr2, ph, ry)) for (ry, on, t0) in rows]

    @staticmethod
    def _sig_dist(a, b):
        try:
            return bin(int(a, 16) ^ int(b, 16)).count("1")
        except (ValueError, TypeError):
            return 999

    def _row_sig(self, scr, ph, ry):
        """«Отпечаток» строки шестерёнки по картинке текста почты (без OCR): одна и та же строка рисуется одинаково,
        где бы Purple её ни поставил. 96x10 точек -> 240 hex."""
        import numpy as np
        from PIL import Image
        x, _y, _w, _h = self.win.rect(ph)
        if scr is None:
            return ""
        a = scr.crop(x + 503, ry - 11, 300, 22)
        if a is None:
            return ""
        g = np.clip(np.asarray(a).astype(int).min(axis=2), 0, 255)
        strong = g > 150                                      # рамка текста - по ярким точкам (устойчиво к шуму)
        cols, rws = np.where(strong.any(axis=0))[0], np.where(strong.any(axis=1))[0]
        if not len(cols):
            return ""
        g = g[rws[0]:rws[-1] + 1, cols[0]:cols[-1] + 1].astype("uint8")
        im = np.asarray(Image.fromarray(g).resize((96, 10), Image.BOX)).astype(int)
        bits = (im > im.mean()).flatten()
        return "%0240x" % int("".join("1" if b else "0" for b in bits), 2)

    def _row_key(self, ph, ry):
        from .diamond_ocr import binarize
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return ""
        x, _y, _w, _h = self.win.rect(ph)
        a = self.grab().crop(x + 500, ry - 14, 300, 28)
        if a is None:
            return ""
        for thr in (150, 110):
            ls = [l["text"] for l in ocr.read(binarize(a, thr=thr, sat=70, scale=3)) if (l["text"] or "").strip()]
            k = self.mail_key(" ".join(ls))
            if k:
                return k
        return ""

    _LAT = str.maketrans("аеорсхукмтнвді", "aeopcxykmthbgi")

    @staticmethod
    def latin(t):
        """Почты - латиницей: OCR путает похожие буквы (м-a-д-е -> mage)."""
        return (t or "").lower().translate(Launchers._LAT)

    @staticmethod
    def mail_key(t):
        """Метка строки шестерёнки: начало почты до звёздочек («sh», «moraine_ba», «corgi.yello») или имя («mage»)."""
        t = (t or "").lower().strip()
        t = re.sub(r"^(nc|пс|g|[^\w])+\s*", "", t)             # значок «nc»/«G» перед почтой
        t = re.split(r"[*•@\s]", t)[0]
        k = Launchers.latin(re.sub(r"[^\w.]", "", t))[:16]   # «маде» и «mage» - одно и то же
        if re.search(r"(cl|c1|ci)[o0]ud|\.(com|ru|net)$|mail\.", k):
            return ""                                         # прочитался только домен - не метка
        return k

    def _pu_gear(self, ph):
        """Открыть «Управление многоаккаунтной учетной записью» (шестерёнка в панели). True - открыто."""
        for att in range(3):
            self.win.activate(ph)
            self.log.sleep(0.5)
            if self._pu_gear_open(ph):            # окно уже открыто (осталось с прошлого шага)
                return True
            self.pu_open_panel(ph)                # шестерёнка живёт в панели многоаккаунта - сначала открыть панель
            self.lclick(ph, 1208, 532, 1266, 820)
            self.log.sleep(1.5)
            if self._pu_gear_open(ph):
                return True
            self.log.shot(self.grab(), f"purple_gear_fail{att + 1}")
            self.log.sleep(1)
        return False

    def _pu_close_gear(self, ph):
        """Закрыть оставшееся окно шестерёнки: Esc, а если Purple Esc не понял - OK (только смена выбранной строки)."""
        self._pu_escape()
        if self._pu_gear_open(ph):
            self._pu_ok(ph)
            self.log.sleep(1.2)
        return not self._pu_gear_open(ph)

    def _pu_gear_open(self, ph):
        """Открыто ли окно «Управление многоаккаунтной учетной записью» (с 8 строками оно выше - ищем широко)."""
        return bool(self._pu_find(ph, ["управление много", "добавить аккаунт"], (300, 0, 700, 420)))

    def pu_play_ready(self, ph):
        """Кнопка запуска выбранного аккаунта в панели многоаккаунта активна (ярко-синяя/фиолетовая), а не серая."""
        x, y, _w, _h = self.win.rect(ph)
        a = self.grab().crop(x + 1165, y + 592, 62, 62)
        if a is None:
            return False
        a = a.astype(int)
        blue = ((a[:, :, 2] > 200) & (a[:, :, 2] - a[:, :, 1] > 110)).sum()
        return blue >= 25

    def _pu_panel_name(self, ph):
        """Ник выбранного аккаунта в панели «Многоаккаунтная учетная запись» (строка с кнопкой запуска)."""
        from .diamond_ocr import binarize
        ocr = self.ctx.ocr
        if not (ocr and ocr.available):
            return ""
        x, y, _w, _h = self.win.rect(ph)
        scr = self.grab()
        a = scr.crop(x + 893, y + 598, 290, 28)          # только строка ника (правее значка «nc», выше сервера)
        if a is None:
            return ""
        from PIL import Image
        import numpy as np
        plain = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
        for img, sc in ((plain, 3), (binarize(a, thr=120, sat=70, scale=3), 1), (binarize(a, thr=90, sat=70, scale=3), 1)):
            ls = [l["text"].strip() for l in ocr.read(img, sc) if l["text"].strip()]
            if ls:
                return ls[0]
        return ""

    # ---------- защита: опасные нажатия в Purple запрещены кодом ----------
    # Табу: корзинки (удалить аккаунт) в конце строк шестерёнки, «Выход», «Войти через другой аккаунт», любые
    # подтверждения удаления/выхода. Если такое окно всё же появилось - только «Отмена»/Esc, никогда OK.
    DANGER = ("удал", "выход", "выйти", "разлогин", "войти через другой", "другую учетную", "другую учётную",
              "отвяз", "logout", "log out", "delete", "remove")

    def pu_danger(self, ph):
        """На экране Purple вопрос об удалении/выходе? -> текст или ''."""
        txt = " ".join(t for t, _, _ in self._pu_lines(ph, 250, 150, 800, 560))
        return next((d for d in self.DANGER if d in txt), "") and txt[:160]

    def pu_cancel_danger(self, ph):
        """Опасный вопрос на экране - отвечаем «Отмена» (или Esc). True - был такой вопрос."""
        why = self.pu_danger(ph)
        if not why:
            return False
        c = next(((sx, sy) for t, sx, sy in self._pu_lines(ph, 250, 150, 800, 560) if t.strip() in ("отмена", "нет", "cancel")),
                 None)
        if c:
            self.inp.click(c[0], c[1], hover=True, after=0)
            self.log.sleep(1)
        else:
            self._pu_escape()
        shot = self.log.shot(self.grab(), "purple_danger")
        self.log(f"запуск L2M: Purple спрашивает об удалении/выходе («{why}») - ответил «Отмена», дальше не иду",
                 level="error", shot=shot)
        return True

    def _pu_gear_click(self, ph, x, y):
        """Клик в окне шестерёнки: только колонка галочек (корзинки справа в строках - табу)."""
        wx, _wy, _w, _h = self.win.rect(ph)
        if x > wx + 450 + 40:
            self.log(f"запуск L2M: клик ({x},{y}) вне колонки галочек - отменён (защита от корзинок)", level="error")
            return False
        if not self._front(getattr(self, "_ph", 0)):
            return False
        self.inp.click(x, y, hover=True, after=0)
        return True

    def _pu_ok(self, ph):
        """OK внизу окна шестерёнки - только если это и правда окно шестерёнки и в нём нет вопроса об удалении/выходе."""
        if self.pu_danger(ph):
            self.pu_cancel_danger(ph)
            raise RuntimeError("Purple показал вопрос об удалении/выходе - запуск остановлен")
        if not self._pu_gear_open(ph):
            self.log("запуск L2M: это не окно шестерёнки - OK не нажимаю", level="warn")
            self._pu_escape()
            return
        b = next(((sx, sy) for t, sx, sy in self._pu_lines(ph, 380, 40, 560, 760)
                  if t.strip().replace("0", "о") in ("ок", "ok", "оk")), None)
        if b and self._front(ph):
            self.inp.click(b[0], b[1], hover=True, after=0)
        else:
            self.log("запуск L2M: кнопку OK в шестерёнке не прочитал - закрываю Esc, ничего не нажимаю", level="warn")
            self._pu_escape()

    def _pu_ok_sure(self, ph, tries=3):
        """OK в шестерёнке и убедиться, что окно закрылось: под нагрузкой Purple иногда «съедает» клик,
        окно остаётся открытым, а выбор не применяется (так Thyone в 11:56 «запустили» под закрытым окном)."""
        for _ in range(tries):
            if not self._pu_gear_open(ph):
                return True
            self._pu_ok(ph)
            t = time.time()
            while time.time() - t < 5:
                self.log.sleep(0.6)
                if not self._pu_gear_open(ph):
                    return True
        return not self._pu_gear_open(ph)

    def pu_select_row(self, ph, i):
        """Сделать активной строку i (0..): снять старую галочку, поставить новую, OK; Purple может «тупить» -
        после OK открываем окно ещё раз и проверяем, что отмечена именно она. -> (ок?, всего строк)."""
        for att in range(1, 4):
            if not self._pu_gear(ph):
                self.log("запуск L2M: окно шестерёнки не открылось", level="warn")
                continue
            rows = self._pu_rows(ph)
            if i >= len(rows):
                self._pu_ok(ph)
                self.log.sleep(1)
                return False, len(rows)
            x, _y, _w, _h = self.win.rect(ph)
            self._pu_changed = True
            if rows[i][1] and sum(r[1] for r in rows) == 1:
                self._pu_changed = False
                self._pu_ok(ph)                       # нужная строка уже выбрана - просто закрываем окно
                self.log.sleep(1.2)
                return True, len(rows)
            for j, r in enumerate(rows):
                if r[1] and j != i:
                    self._pu_gear_click(ph, x + 450, r[0])
                    self.log.sleep(1.2)
            if not rows[i][1]:
                self._pu_gear_click(ph, x + 450, rows[i][0])
                self.log.sleep(1.2)
            if self.pu_cancel_danger(ph):
                raise RuntimeError("Purple показал вопрос об удалении/выходе - запуск остановлен")
            rows2 = self._pu_rows(ph)
            good = len(rows2) == len(rows) and [r[1] for r in rows2] == [j == i for j in range(len(rows))]
            if not good:
                self.log.shot(self.grab(), f"purple_sel{i + 1}_a{att}_after")
                self.log(f"запуск L2M: после кликов строк {len(rows2)}, отмечена "
                         f"{[j + 1 for j, r in enumerate(rows2) if r[1]] or 'ни одна'}", level="warn")
            if not good:
                self.log(f"запуск L2M: галочки встали не так (попытка {att}) - исправляю", level="warn")
                continue                              # окно не закрываем - на следующей попытке поправим галочки в нём же
            if not self._pu_ok_sure(ph):
                self.log.shot(self.grab(), f"purple_ok_stuck{i + 1}")
                self.log(f"запуск L2M: после OK окно шестерёнки не закрылось (попытка {att}) - повторяю", level="warn")
                continue
            self.log.sleep(1.2)
            # что Purple переключился, проверяем по нику у кнопки запуска (launch_l2m_profile2), без переоткрытия меню
            return True, len(rows)
        self._pu_escape()
        return False, 0

    def _pu_rowmap_path(self):
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "purple_rows.json")

    def _pu_rowmap(self):
        import json
        try:
            with open(self._pu_rowmap_path(), encoding="utf-8") as f:
                return {k: int(v) for k, v in json.load(f).items()}
        except (OSError, ValueError):
            return {}

    def _pu_rowmap_set(self, k, i):
        import json
        m = {kk: v for kk, v in self._pu_rowmap().items() if v != i}     # строка i теперь у этого ника
        m[k] = i
        with open(self._pu_rowmap_path(), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)

    # ---------- ники, вход, запуск выбранной строки ----------
    @staticmethod
    def _letters(s):
        from .cycle import nick_key
        return "".join(ch for ch in nick_key(s or "") if ch.isalnum())

    def canon(self, raw_name, names):
        """Ник, прочитанный с кнопки (с мусором OCR: «. Hanniba», «Lakemc•reci»), -> ближайший из известных ников."""
        import difflib
        r = Launchers._letters(raw_name)
        if len(r) < 2:
            return ""
        best, score = "", 0.0
        for n in names:
            sc = difflib.SequenceMatcher(None, r, Launchers._letters(n)).ratio()
            if sc > score:
                best, score = n, sc
        return best if score >= 0.6 else ""

    def _opened(self, nick, raw, nick_of, names):
        return any(self.canon(nick_of(h), names) == nick for h in raw())

    def say(self, text):
        cb = getattr(self, "notify", None)
        if cb:
            try:
                cb("⚠️ " + text)
            except Exception:
                pass

    LOGIN_WORDS = ("идентификатор/электрон", "номер телефона", "qr-код", "оставаться в системе", "регистрация",
                   "пароль", "password")

    def pu_login_prompt(self, ph):
        """Purple просит войти заново (аккаунт давно не авторизовался): окно «Глобально / Идентификатор / QR-код»."""
        txt = " ".join(t for t, _, _ in self._pu_lines(ph, 150, 60, 950, 700))
        return sum(w in txt for w in self.LOGIN_WORDS) >= 2

    def pu_dismiss_login(self, ph, nick):
        """Закрыть окно входа (Esc, затем крестик окна) - пароли агент не вводит никогда."""
        self._pu_escape()
        if self.pu_login_prompt(ph):
            self.lclick(ph, 849, 172, 1266, 820)              # крестик в правом верхнем углу окна входа
            self.log.sleep(1.2)
        shot = self.log.shot(self.grab(), "purple_login")
        self.log(f"запуск L2M: {nick or 'аккаунт'} - Purple просит войти заново (пароль). Пропускаю", level="warn", shot=shot)
        if nick:
            self.say(f"L2M {nick}: Purple просит войти заново (пароль) - пропустил. Зайдите в этот аккаунт вручную один раз.")

    def launch_selected(self, ph, raw, nick):
        """Запуск выбранной строки: кнопка -> ждём окно. Purple просит пароль - пропуск с сообщением.
        Окно не открылось - ещё одна попытка, потом снимок и сообщение (а не молча к следующему)."""
        for att in (1, 2):
            if self._pu_gear_open(ph) and not self._pu_ok_sure(ph):
                shot = self.log.shot(self.grab(), "purple_gear_stuck")
                self.log(f"запуск L2M: {nick} - окно шестерёнки не закрывается, кнопку запуска не жму", level="warn", shot=shot)
                return False
            t1 = time.time()
            while time.time() - t1 < 6 and not self.pu_play_ready(ph):
                self.log.sleep(0.5)
            if not self.pu_play_ready(ph):
                if self._opened_any_new(raw, None):
                    return True
                shot = self.log.shot(self.grab(), "purple_play_grey")
                self.log(f"запуск L2M: {nick} - кнопка запуска серая (уже запущен или Purple занят)", level="warn", shot=shot)
                self._grey = True
                return False
            if not self.vram_ok(f"L2M {nick}"):
                return False
            before_set = set(raw())
            self.log(f"запуск L2M: {nick} - запускаю" + (" (вторая попытка)" if att > 1 else ""))
            self.win.activate(ph)
            self.lclick(ph, 1195, 622, 1266, 820)
            t1 = time.time()
            while time.time() - t1 < 75:
                self.log.sleep(1.5)
                if self._opened_any_new(raw, before_set):
                    self.log(f"запуск L2M: {nick} - окно открылось")
                    self.log.sleep(3)
                    self._handover(raw, before_set)
                    return True
                if time.time() - t1 > 4 and self.pu_login_prompt(ph):
                    self.pu_dismiss_login(ph, nick)
                    return False
            shot = self.log.shot(self.grab(), "purple_no_window")
            self.log(f"запуск L2M: {nick} - окно игры не открылось за 75 с (попытка {att})", level="warn", shot=shot)
        self.say(f"L2M {nick}: аккаунт выбран и запущен в Purple, но окно игры не открылось (2 попытки). Снимок в журнале.")
        return False

    @staticmethod
    def _opened_any_new(raw, before_set):
        return before_set is not None and any(h not in before_set for h in raw())

    def _pu_emap_path(self):
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "purple_accounts.json")

    def _emap_lookup(self, emap, sig):
        """Ник по отпечатку строки (допускаем мелкие отличия отрисовки)."""
        if not sig:
            return ""
        best = min(((self._sig_dist(sig, k), v.get("nick", "")) for k, v in emap.items() if isinstance(v, dict)),
                   default=(999, ""))
        return best[1] if best[0] <= 60 else ""

    def _emap_store(self, emap, sig, nick, label):
        for k in [k for k, v in emap.items() if isinstance(v, dict) and self._sig_dist(k, sig) <= 60]:
            emap.pop(k)
        emap[sig] = {"nick": nick, "label": label}
        self._pu_emap_save(emap)

    def _app_nick(self, label, names):
        """Ник по логину из приложения: метка строки - начало почты. Только однозначное совпадение."""
        try:
            rows = (getattr(self, "accounts", None) or (lambda: []))() or []
        except Exception:
            rows = []
        kk = self.latin(label)
        hits = [r.get("nickname") for r in rows if str(r.get("game", "")).lower().replace(" ", "").startswith("l2")
                and r.get("login_local") and (self.latin(str(r["login_local"])).startswith(kk)
                                              or (len(str(r["login_local"])) >= 3 and kk.startswith(self.latin(str(r["login_local"])))))]
        return (self.canon(hits[0], names) or hits[0]) if len(hits) == 1 else ""

    def _pu_emap(self):
        """Метка почты -> ник (выучено по нику у кнопки запуска; можно поправить руками в purple_emails.json)."""
        import json
        try:
            with open(self._pu_emap_path(), encoding="utf-8") as f:
                return dict(json.load(f))
        except (OSError, ValueError):
            return {}

    def _pu_emap_save(self, m):
        import json
        with open(self._pu_emap_path(), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)

    def _pu_emap_from_app(self, emap, keys, names):
        """Связь «почта -> ник» из приложения (логины аккаунтов L2M): метка строки - начало почты. Берём только
        однозначные совпадения и только для строк, которые агент ещё не проверял по нику у кнопки."""
        try:
            rows = (getattr(self, "accounts", None) or (lambda: []))() or []
        except Exception:
            rows = []
        accs = [(self.latin(str(r.get("login_local") or "")), r.get("nickname")) for r in rows
                if str(r.get("game", "")).lower().replace(" ", "").startswith("l2") and r.get("login_local")]
        changed = False
        for k in keys:
            if not k or k in emap:
                continue
            kk = self.latin(k)
            hits = [n for loc, n in accs if loc.startswith(kk) or (len(loc) >= 3 and kk.startswith(loc))]
            if len(hits) == 1:
                cn = self.canon(hits[0], names) or hits[0]
                emap[k] = cn
                changed = True
        if changed:
            self._pu_emap_save(emap)
            self.log("запуск L2M: связь почта -> ник взята из приложения: "
                     + ", ".join(f"{k}={v}" for k, v in emap.items()))

    def _pu_wait_name(self, ph, names, prev="", timeout=6):
        """Ник у кнопки запуска после выбора строки: ждём, пока Purple его обновит, и читаем дважды одинаково.
        -> (ник из списка или '', как прочитано)."""
        last, raw_name = None, ""
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.log.sleep(0.6)
            self.pu_open_panel(ph)                               # после OK панель могла закрыться
            raw_name = self._pu_panel_name(ph)
            cn = self.canon(raw_name, names)
            if cn and cn == prev and time.time() - t0 < 3:
                continue                                         # Purple ещё показывает прошлый ник - ждём смены
            if cn and cn == last:
                return cn, raw_name
            last = cn
        return last or "", raw_name

    def _handover(self, raw, before_set):
        """Новое окно сразу доводим до охоты и усыпляем (on_new от Runner), и только потом запускаем следующее -
        иначе несколько проснувшихся клиентов грузят ПК одновременно."""
        cb = getattr(self, "on_new", None)
        if not cb:
            return
        new = [w for w in raw() if w not in before_set]
        if getattr(self, "_pending", None) is not None:
            self._pending_new = new               # запуск «наперёд»: окно доведём позже, пока грузятся следующие
            return
        for h in new:
            try:
                cb(h)
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                self.log(f"запуск L2M: новое окно {h} довести не удалось ({e!r})", level="warn")

    def launch_l2m_profile2(self, raw, missing, nick_of, on_new=None):
        """Аккаунты второго профиля Purple: основной + все из шестерёнки, чьих окон нет. missing - ники без окон.
        raw() - все окна L2M; nick_of(h) - ник из заголовка окна. В конце Purple возвращается на профиль 1."""
        from .cycle import nick_key
        ph = self.find_launcher(PURPLE_EXE, 600, 400, 90, PURPLE_PATH)
        if not ph:
            self.log("запуск L2M: окно Purple не найдено", level="error")
            return False
        if self.win.is_min(ph) or self.win.is_max(ph):
            self.win.restore(ph)
        self.win.move(ph, 726, 349, 1266, 820)
        self.log.sleep(0.8)
        want = {nick_key(n) for n in missing}
        opened = lambda: {nick_key(nick_of(h)) for h in raw()}
        self.on_new = on_new
        self._ph = ph
        switching = getattr(self, "pu_switch_on", False)
        try:
            if switching:
                if not self.pu_switch_profile(ph, 2):
                    return False
            elif not self.pu_is_profile(ph, 1):
                # все аккаунты в шестерёнке NickName; меню учётных записей агент не трогает никогда
                shot = self.log.shot(self.grab(), "purple_profile")
                self.log("запуск L2M: Purple не на NickName - аккаунты из шестерёнки не запускаю (меню учётных записей "
                         "не трогаю, зайдите в NickName сами)", level="error", shot=shot)
                return False
            if not self.pu_main_running(ph, raw):
                self.log("запуск L2M: основной аккаунт не запущен", level="warn")
                return False
            self.log("запуск L2M: Purple на NickName, основной аккаунт запущен - иду по строкам шестерёнки")
            self.log.sleep(3)
            # По порядку персонажей. Строки в шестерёнке Purple пересортировывает (почты смещаются), поэтому
            # строку ищем по МЕТКЕ ПОЧТЫ («sh», «moraine_ba», «mage»), а связь «почта -> ник» проверяем и учим
            # по нику у кнопки запуска.
            names = list(getattr(self, "l2m_order", []) or [])
            for n in missing:
                if n not in names:
                    names.append(n)
            todo = sorted(missing, key=lambda n: names.index(n) if n in names else 99)
            emap = self._pu_emap()
            queue = list(todo)
            requeued = set()
            # [purple] launch_ahead = N: пока новое окно грузится, Purple уже запускает следующие (до N окон
            # ждут своей очереди). Окно доводится до охоты и сна в порядке запуска. 1 - строго по одному.
            ahead = max(1, int(getattr(self, "launch_ahead", 1) or 1))
            self._pending = [] if ahead > 1 and on_new else None

            def verify(nick, sig, label, tag, hs):
                new = {self.canon(nick_of(h), names) for h in hs} - {""}
                if not sig or not new:
                    return
                if nick not in new:
                    other = sorted(new)[0]
                    self._emap_store(emap, sig, other, label)
                    self.log(f"запуск L2M: в «{tag}» оказался {other}, а не {nick} - связь исправлена", level="warn")
                    if nick not in requeued:
                        requeued.add(nick)
                        queue.append(nick)             # нужный аккаунт ещё не запущен - поищем его ещё раз
                else:
                    self._emap_store(emap, sig, nick, label)

            def flush_one():
                rec = self._pending.pop(0)
                for h in rec[4]:
                    try:
                        if self.win.exists(h):
                            on_new(h)
                    except Exception as e:
                        if isinstance(e, Stopped):
                            raise
                        self.log(f"запуск L2M: новое окно {h} довести не удалось ({e!r})", level="warn")
                verify(*rec)

            while queue or self._pending:
                if self._pending and (not queue or len(self._pending) >= ahead):
                    flush_one()
                    continue
                nick = queue.pop(0)
                self.log.check_stop()
                if self._opened(nick, raw, nick_of, names):
                    continue
                if self.pu_login_prompt(ph):
                    self.pu_dismiss_login(ph, "")
                tried = set()
                found = False
                for _step in range(10):
                    self.win.activate(ph)
                    self.log.sleep(0.5)
                    prev = self.canon(self._pu_panel_name(ph), names) if self.pu_panel_open(ph) else ""
                    if not self._pu_gear(ph):
                        self.log("запуск L2M: окно шестерёнки не открылось", level="warn")
                        break
                    rows = self._pu_rows(ph)
                    # кто в какой строке: по отпечатку строки (выучено), иначе по логину из приложения (метка почты)
                    who = []
                    for r in rows:
                        label, sig = (r[2] if len(r) > 2 else ""), (r[3] if len(r) > 3 else "")
                        known = self._emap_lookup(emap, sig)
                        if not known and label:
                            known = self._app_nick(label, names)
                        who.append((known, label, sig))
                    order = sorted(range(len(rows)), key=lambda j: (
                        0 if who[j][0] == nick else 1 if not who[j][0] else 2))
                    order = [j for j in order if (who[j][2] or str(j)) not in tried]
                    if not order:
                        self._pu_close_gear(ph)
                        break
                    i = order[0]
                    known, label, sig = who[i]
                    tried.add(sig or str(i))
                    tag = label or f"строка {i + 1}"
                    self.log(f"запуск L2M: {nick} - выбираю «{tag}»" + ("" if known == nick else
                             f" (по прошлому опыту это {known})" if known else " (ещё не знаю, чей это аккаунт)"))
                    ok, _ = self.pu_select_row(ph, i)
                    if not ok:
                        continue
                    cn, raw_name = self._pu_wait_name(ph, names, prev if getattr(self, "_pu_changed", True) else "")
                    if cn and sig:
                        self._emap_store(emap, sig, cn, label)
                    if cn == nick or (not cn and known == nick):
                        # ник у кнопки не прочитался, но строка известна как нужная - запускаем; окно проверим по заголовку
                        found = True
                        if not cn:
                            self.log(f"запуск L2M: ник у кнопки не прочитался, но «{tag}» - это {nick} по прошлому опыту - запускаю")
                        break
                    if not cn and not known:
                        # строка незнакомая и ник у кнопки не читается (бывает у ников с редкими буквами): запускаем
                        # и узнаём аккаунт по заголовку открывшегося окна - иначе этот аккаунт не запустится никогда
                        found = True
                        self.log(f"запуск L2M: «{tag}» - ник у кнопки не читается, запускаю и узнаю по заголовку окна")
                        break
                    self.log(f"запуск L2M: «{tag}» - это {cn or '«' + (raw_name or '?') + '»'}, а нужен {nick} - ищу дальше")
                if not found:
                    shot = self.log.shot(self.grab(), "purple_nick_notfound")
                    self.log(f"запуск L2M: аккаунт {nick} в шестерёнке не нашёл - пропускаю", level="warn", shot=shot)
                    self.say(f"L2M {nick}: не нашёл этот аккаунт в шестерёнке Purple - пропустил")
                    continue
                had = {self.canon(nick_of(h), names) for h in raw()}
                if self._pending is not None:
                    self._pending_new = []
                    self._grey = False
                    if self.launch_selected(ph, raw, nick):
                        self.log(f"запуск L2M: {nick} грузится, пока запускаю следующего (в очереди {len(self._pending) + 1})")
                        self._pending.append((nick, sig, label, tag, list(self._pending_new)))
                    elif self._grey and nick not in requeued:
                        # серая кнопка: строка не переключилась (29.11 у кнопки остался «Мұха») - ещё раз в конце очереди
                        requeued.add(nick)
                        queue.append(nick)
                        self.log(f"запуск L2M: {nick} - строка не переключилась, повторю в конце очереди")
                    continue
                if self.launch_selected(ph, raw, nick) and sig:
                    # проверка по заголовку нового окна: кто открылся на самом деле - то и запоминаем
                    new = {self.canon(nick_of(h), names) for h in raw()} - had - {""}
                    if new and nick not in new:
                        other = sorted(new)[0]
                        self._emap_store(emap, sig, other, label)
                        self.log(f"запуск L2M: в «{tag}» оказался {other}, а не {nick} - связь исправлена", level="warn")
                        if nick not in requeued:
                            requeued.add(nick)
                            queue.append(nick)             # нужный аккаунт ещё не запущен - поищем его ещё раз
                    elif nick in new:
                        self._emap_store(emap, sig, nick, label)
            return all(self._opened(n, raw, nick_of, names) for n in missing)
        finally:
            self.on_new = None
            self._pending = None
            try:
                if switching:
                    self.pu_switch_profile(ph, 1)                         # следующий запуск начинается с профиля 1
            except Exception as e:
                if isinstance(e, Stopped):
                    raise
                self.log(f"запуск L2M: не вернул Purple на профиль 1 ({e!r})", level="warn")

    # ---------- Purple: Lineage2M ----------
    def pu_violet(self, ph):
        x, y, _w, _h = self.win.rect(ph)
        scr = self.grab()
        v = 0
        for px, py in ((1185, 618), (1195, 630), (1205, 618)):
            p = scr.pixel(x + px, y + py)
            if p is not None:
                r, g, b = int(p[0]), int(p[1]), int(p[2])
                if b > 200 and b - g > 150 and b - r > 80:
                    v += 1
        return v >= 2

    def pu_second_click(self, ph):
        t0 = time.time()
        while time.time() - t0 < 3 and not self.pu_violet(ph):
            self.log.sleep(0.2)
        if not self.pu_violet(ph):
            self.log("запуск L2M: фиолетовой кнопки второго аккаунта не видно - жму по месту кнопки", level="warn")
            self.lclick(ph, 1200, 623, 1266, 820)
            self.log.sleep(1.5)
            return False
        for i in range(1, 6):
            self.win.activate(ph)
            self.lclick(ph, 1200, 623, 1266, 820)
            t1 = time.time()
            while time.time() - t1 < 4:
                if not self.pu_violet(ph):
                    self.log("запуск L2M: второй аккаунт запущен (кнопка посерела" + (f", с {i}-го клика" if i > 1 else "") + ")")
                    return True
                self.log.sleep(0.2)
            self.log("запуск L2M: Purple не принял клик по второму аккаунту, повторяю", level="warn")
        return False

    def launch_l2m(self, clients, on_unknown, want=(1, 2)):
        if getattr(self, "main_off", lambda: False)():
            self.log("запуск L2M: основной аккаунт в офлайн-каче - не запускаю", level="warn")
            return len(clients()) > 0
        # второй профиль Purple открывается только при запущенном основном, поэтому «только 2-й» = запускаем оба
        need = 2 if 2 in want else 1
        if getattr(self, "rows_mode", False):
            need = 1                                   # второй и остальные - строками шестерёнки (launch_l2m_profile2)
        if len(clients()) >= need:
            self.log("запуск L2M: нужные клиенты уже открыты")
            return True
        ph = self.find_launcher(PURPLE_EXE, 600, 400, 90, PURPLE_PATH)
        if not ph:
            self.log("запуск L2M: окно Purple не найдено", level="error")
            return False
        if self.win.is_min(ph) or self.win.is_max(ph):
            self.win.restore(ph)
        self.win.move(ph, 726, 349, 1266, 820)
        self.log.sleep(0.8)
        self.win.activate(ph)
        self.log.sleep(0.5)
        if self._pu_gear_open(ph):
            self.log("запуск L2M: окно шестерёнки осталось открытым - закрываю")
            self._pu_close_gear(ph)
        # Муха и Отто - в профиле 1 (NickName); Purple мог остаться на профиле 2 после ручной игры
        if not self.pu_switch_profile(ph, 1):
            self.log("запуск L2M: Purple не на профиле NickName - Муху и Отто не запускаю, чтобы не открыть чужие аккаунты",
                     level="error")
            return False
        t0 = time.time()
        last_st = ""
        unk = 0
        second_clicked = False
        second_ok = False
        tries = 0
        while time.time() - t0 < 360 and len(clients()) < need:
            self.win.activate(ph)
            self.log.sleep(0.6)
            prun = bool(self.find_rel(ph, "pu_running"))
            st = ""
            if self.find_rel(ph, "pu_multi"):
                st = "multi"
            elif self.find_rel(ph, "pu_play"):
                st = "play"
            elif self.find_rel(ph, "pu_home"):
                st = "home"
            elif prun:
                st = "running"
            if not st:
                unk += 1
                if unk % 8 == 0:
                    # 07.12 07:03-07:11: Purple только что запустился, обновился и перерисовал окно - тот же экран «Мои игры»
                    # 8 мин не узнавался по старому окну, а вторая попытка (окно найдено заново) узнала его сразу.
                    # Не узнаём - ищем окно Purple заново и ставим на место
                    ph2 = self.find_launcher(PURPLE_EXE, 600, 400, 90, PURPLE_PATH)
                    if ph2:
                        if ph2 != ph:
                            self.log(f"запуск L2M: окно Purple сменилось ({ph} -> {ph2}) - работаю с новым")
                        ph = ph2
                        if self.win.is_min(ph) or self.win.is_max(ph):
                            self.win.restore(ph)
                        self.win.move(ph, 726, 349, 1266, 820)
                        self.log.sleep(0.8)
                if unk == 30:
                    shot = self.log.shot(self.grab(), "unknown_purple")
                    try:
                        diag = f" (окно {ph}, место {self.win.rect(ph)}, на переднем плане {self.win.foreground() == ph})"
                    except Exception:
                        diag = ""
                    self.log("запуск L2M: экран Purple не распознан 30 циклов" + diag, level="warn", shot=shot)
                    on_unknown(None, 0, shot, "")
                self.log.sleep(1.5)
                continue
            unk = 0
            if st != last_st:
                self.log(f"запуск L2M: экран Purple '{st}', клиентов {len(clients())}" + (", основной запущен" if prun else ""))
                last_st = st
            before = len(clients())
            if st == "home":
                self.lclick(ph, 416, 251, 1266, 820)
                self.log.sleep(1.5)
            elif st == "play":
                if not self.vram_ok("L2M основной аккаунт"):
                    break
                self.lclick(ph, 1070, 718, 1266, 820)
                t1 = time.time()
                while time.time() - t1 < 90 and len(clients()) <= before and not self.find_rel(ph, "pu_running"):
                    self.log.sleep(1)
                self.log.sleep(1.5)
            elif st == "running":
                if second_clicked:
                    self.log.sleep(2)
                else:
                    t1 = time.time()
                    while time.time() - t1 < 90 and len(clients()) < 1:
                        self.log.sleep(0.5)
                    if need == 1:
                        self.log(f"запуск L2M: основной клиент {'открылся' if clients() else 'не открылся'} за {int(time.time() - t1)} с "
                                 "(второй аккаунт выключен в приложении)")
                        continue
                    self.log(f"запуск L2M: основной клиент {'открылся' if clients() else 'не открылся'} за {int(time.time() - t1)} с, открываю список аккаунтов")
                    self.log.sleep(2.5)
                    self.lclick(ph, 1215, 719, 1266, 820)
                    self.log.sleep(1)
            elif st == "multi":
                if prun:
                    second_ok = self.pu_second_click(ph)
                    second_clicked = True
                else:
                    self.log("запуск L2M: панель открыта, основной аккаунт не запущен - закрываю панель")
                    self.lclick(ph, 1215, 719, 1266, 820)
                    self.log.sleep(1)
            if second_clicked:
                t1 = time.time()
                while time.time() - t1 < (60 if second_ok else 35) and len(clients()) < 2:
                    self.log.sleep(0.5)
                if len(clients()) >= 2:
                    break
                tries += 1
                if tries >= 4:
                    break
                self.log("запуск L2M: второй клиент не открылся, повторяю клик", level="warn")
                second_clicked = False
                last_st = ""
        self.log(f"запуск L2M: итого клиентов {len(clients())}")
        return len(clients()) >= need
