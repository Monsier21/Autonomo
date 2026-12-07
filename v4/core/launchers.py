"""Лаунчеры: Netmarble (RF Online, Vampir) и Purple (Lineage2M). Логика перенесена из проверенной v2."""
import os
import re
import subprocess
import time

import psutil
from .errors import Stopped

NETMARBLE_EXE = "netmarble launcher.exe"
NETMARBLE_PATH = r"C:\Program Files\Netmarble\Netmarble Launcher\Netmarble Launcher.exe"
from plugins.launchers.purple.launcher import PURPLE_EXE, PURPLE_PATH, PurpleMixin  # noqa: F401  (Purple - плагин лаунчера)


class Launchers(PurpleMixin):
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

    def say(self, text):
        cb = getattr(self, "notify", None)
        if cb:
            try:
                cb("⚠️ " + text)
            except Exception:
                pass

