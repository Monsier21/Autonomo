"""Лаунчер Netmarble для RF Online и Vampir: навигация, выбор аккаунта, запуск и проверка загрузки.
Перенесено из core/launchers.py дословно (этап «лаунчер Netmarble»); Launchers получает эти методы через NetmarbleMixin."""
import os  # noqa: F401
import re  # noqa: F401
import subprocess  # noqa: F401
import time  # noqa: F401

import psutil  # noqa: F401

from core.errors import Stopped  # noqa: F401

NETMARBLE_EXE = "netmarble launcher.exe"
NETMARBLE_PROCS = ("netmarble launcher.exe",)            # процессы лаунчера (закрыть после запуска игр)
NETMARBLE_PATH = r"C:\Program Files\Netmarble\Netmarble Launcher\Netmarble Launcher.exe"


class NetmarbleMixin:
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
        from core.cycle import nick_key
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
