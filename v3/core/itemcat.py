"""Справочник предметов по значкам: агент один раз узнаёт название предмета (подсказка по щелчку), запоминает значок -
дальше узнаёт предмет по картинке, без щелчков (ваша идея 29.11: перебор клеток - нечеловеческое поведение).

Файлы: training/items/<игра>/index.json + значки 64x64 (png). Общий для всех аккаунтов игры.
Совпадение - и сам значок (корреляция ≥ 0.93), и угол с меткой заточки «+N» (средняя разница < 18): иначе «+0» и «+1»
одной вещи были бы неразличимы, а для алхимии это разные предметы."""
import json
import re
import os
import time

import numpy as np
from PIL import Image

SIZE = 64
NCC_MIN = 0.93
CORNER_MAX = 18.0
PAD = 6                      # допуск сдвига значка (px в шкале 64)


def _gray(a):
    a = a.astype(np.float32)
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def _ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else 0.0


def _corner(a):
    return a[int(SIZE * 0.66):, int(SIZE * 0.55):]           # правый нижний угол - метка «+N»


def norm_name(name):
    """Ключ предмета: без «+N», «(привяз.)», «(ивент)» - это признаки экземпляра, а не вида предмета."""
    n = re.sub(r"^\+\d+\s+", "", (name or "").strip().lower())
    n = re.sub(r"\s*\((привяз\.?|ивент)\)", "", n)
    return re.sub(r"\s+", " ", n).strip()


class ItemCatalog:
    def __init__(self, base, game):
        self.dir = os.path.join(base, "training", "items", game)
        self.path = os.path.join(self.dir, "index.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.items = json.load(f)
        except (OSError, ValueError):
            self.items = []
        self._img = {}
        dirty = False
        for it in self.items:                                # миграция: единый ключ без «(привяз.)», «+N»
            k = norm_name(it.get("name"))
            if k and k != it.get("name"):
                it["name"] = k
                dirty = True
        if dirty:
            self._save()

    @staticmethod
    def icon(scr, cx, cy, half):
        """Значок клетки (экранный кадр-массив, центр, полуразмер в пикселях кадра) -> 64x64 RGB."""
        a = np.asarray(scr)
        H, W = a.shape[:2]
        x0, y0 = max(0, int(cx - half)), max(0, int(cy - half))
        crop = a[y0:min(H, int(cy + half)), x0:min(W, int(cx + half)), :3]
        if crop.size == 0:
            return None
        return np.asarray(Image.fromarray(crop.astype(np.uint8)).resize((SIZE, SIZE)))

    def _load(self, it):
        if it["file"] not in self._img:
            try:
                self._img[it["file"]] = np.asarray(Image.open(os.path.join(self.dir, it["file"])).convert("RGB"))
            except OSError:
                self._img[it["file"]] = None
        return self._img[it["file"]]

    @staticmethod
    def area(scr, cx, cy, half):
        """Набор значков со сдвигом центра на -PAD..+PAD px кадра (шаг 2) - каждый ровно как icon(): 29.11 пересчёт
        размера «с запасом» давал другую интерполяцию - ожерелье не узнавалось (сходство 0.90 вместо ~1)."""
        out = []
        for dy in range(-PAD, PAD + 1, 2):
            for dx in range(-PAD, PAD + 1, 2):
                ic = ItemCatalog.icon(scr, cx + dx, cy + dy, half)
                if ic is not None:
                    out.append(ic)
        return np.stack(out) if out else None

    @staticmethod
    def _nocorner(a):
        """Значок без правого нижнего угла: там метка «+N» (заточка), а значок предмета от заточки не зависит."""
        b = a.copy()
        b[int(SIZE * 0.55):, int(SIZE * 0.50):] = 0
        return b

    def match(self, ic):
        """Название предмета по значку или None (не знаем / сомнительно / два разных предмета похожи).
        ic - icon() или area() (набор сдвигов). Сравнение - БЕЗ угла с меткой «+N»: заточку агент читает отдельно
        (метка и цвет), справочник отвечает только «что это за предмет». 29.11: серебряные «Пояс Цербера» и
        «Бирюзовое кольцо» похожи - если второе имя почти так же вероятно, не угадываем (None -> подсказка)."""
        if ic is None:
            return None
        wins = list(ic) if ic.ndim == 4 else [ic]
        gw = [_gray(self._nocorner(w)) for w in wins]
        scores = {}
        for it in self.items:
            ref = self._load(it)
            if ref is None:
                continue
            gr = _gray(self._nocorner(ref))
            r = max(_ncc(g, gr) for g in gw)
            if r > scores.get(it["name"], 0.0):
                scores[it["name"]] = r
        if not scores:
            return None
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        best_name, best = ranked[0]
        if best < NCC_MIN:
            return None
        if len(ranked) > 1 and ranked[1][1] >= best - 0.015:
            return None                                  # два РАЗНЫХ предмета почти неотличимы - узнаёт подсказка
        return best_name

    def rank(self, name):
        """Ранг (цвет названия: blue/red/purple/green/grey) или None - ещё не знаем."""
        return next((it.get("rank") for it in self.items if it.get("name") == name and it.get("rank")
                     and it.get("rank") != "other"), None)       # «other» - сбой замера цвета: считаем неизвестным, перемерим

    def add(self, ic, name, rank=None):
        """Запомнить значок с названием и рангом (если такой уже есть - счётчик и ранг)."""
        if ic is None or not name:
            return
        name = norm_name(name)
        known = self.match(ic) if ic.ndim == 3 else None
        if known == name:
            for it in self.items:
                if it["name"] == name:
                    it["seen"] = it.get("seen", 0) + 1
                    # 30.11: известный ранг одним чтением не перезаписываем (ошибка замера цвета красила синие в красные);
                    # менять ранг можно только у записи без ранга или с «other»
                    if rank and it.get("rank") in (None, "other"):
                        it["rank"] = rank
            self._save()
            return
        os.makedirs(self.dir, exist_ok=True)
        fn = f"{int(time.time() * 1000)}_{len(self.items)}.png"
        Image.fromarray(ic.astype(np.uint8)).save(os.path.join(self.dir, fn))
        it = {"name": name, "file": fn, "seen": 1, "added": time.strftime("%Y-%m-%d %H:%M")}
        if rank:
            it["rank"] = rank
        self.items.append(it)
        self._img[fn] = ic
        self._save()

    def forget(self, name):
        """Вы отклонили предмет (ответ «не то») - название из справочника убираем: в следующий раз агент прочитает
        подсказку заново, а не поверит ошибочной записи. Картинка остаётся на диске."""
        n = len(self.items)
        self.items = [it for it in self.items if it.get("name") != name]
        if len(self.items) != n:
            self._save()
        return n - len(self.items)

    def _save(self):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)


MARK_W, MARK_H = 24, 16


class MarkDigits:
    """Метка заточки «+N» у клетки сумки - по ЭТАЛОНАМ, а не OCR (29.11: OCR цифру «+1» в углу не читал вообще).
    Метка оранжевая: вырезаем её по цвету, приводим к 24x16 и сравниваем с эталонами training/items/marks/N_k.png
    (эталоны сняты с полноразмерного скрина сумки: 1, 3, 4, 5, 6; остальные цифры агент дообучает сам, когда
    OCR прочитал их уверенно). Не узнали - None, и клетка не берётся."""
    NCC_MIN = 0.80

    def __init__(self, base):
        self.dir = os.path.join(base, "training", "items", "marks")
        self.t = []                                           # (цифра, массив)
        try:
            for fn in sorted(os.listdir(self.dir)):
                m = re.match(r"^(\d)_\d+\.png$", fn)
                if m:
                    a = np.asarray(Image.open(os.path.join(self.dir, fn)).convert("L")).astype(np.float32)
                    self.t.append((int(m.group(1)), a))
        except OSError:
            pass

    @staticmethod
    def mask(scr, cx, cy):
        """Нормализованная маска метки клетки (центр в шкале 1920x1080) или None - метки нет."""
        a = np.asarray(scr)
        if a.ndim != 3 or a.shape[1] < 1500:
            return None
        k = a.shape[1] / 1920.0
        c = a[int((cy + 16) * k):int((cy + 48) * k), int((cx + 15) * k):int((cx + 48) * k)].astype(np.int16)
        if c.size == 0:
            return None
        R, G, B = c[..., 0], c[..., 1], c[..., 2]
        m = (R > 200) & (G > 150) & (G < 235) & (B < 170) & (R - B > 70)
        ys, xs = np.where(m)
        if len(ys) < 12:
            return None
        m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        if m.shape[1] > 27 * k:                               # «+11» и шире: две цифры - с «+1» не путаем, эталона не будет
            return np.zeros((MARK_H, MARK_W), dtype=np.float32)
        return np.asarray(Image.fromarray((m * 255).astype(np.uint8)).resize((MARK_W, MARK_H))).astype(np.float32)

    def read(self, mk):
        """Цифра по маске или None."""
        if mk is None or not self.t:
            return None
        best, dig = 0.0, None
        scores = {}
        for d, ref in self.t:
            r = _ncc(mk, ref)
            if r > scores.get(d, -1):
                scores[d] = r
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        d0, r0 = ranked[0]
        if r0 < self.NCC_MIN:
            return None
        if len(ranked) > 1 and ranked[1][1] >= r0 - 0.03 and (ranked[1][0] <= 4) != (d0 <= 4):
            return None                                       # 4 и 5 слишком похожи - не угадываем границу «до +4»
        return d0

    def learn(self, digit, mk):
        """Новый эталон (когда OCR уверенно прочитал цифру, а шаблона нет/сходство низкое)."""
        if mk is None or not (0 <= digit <= 9):
            return
        n = sum(1 for d, _ in self.t if d == digit)
        if n >= 6:
            return
        os.makedirs(self.dir, exist_ok=True)
        Image.fromarray(mk.astype(np.uint8)).save(os.path.join(self.dir, f"{digit}_{n + 1}.png"))
        self.t.append((digit, mk))
