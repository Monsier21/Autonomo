"""Темп игры: «нажал -> убедился». Одно место для всех прогонов (Сборщик, вход в игру, сон, алмазы).

Под нагрузкой ПК игра отвечает на нажатие не за полсекунды, а за 3-15 с. Фиксированные паузы тогда приводят к
действиям по устаревшему кадру (кликнул, а экран ещё старый) и к повторным нажатиям. Поэтому:
  * отклик каждого окна меряется (сколько прошло от нажатия до изменения картинки) и усредняется;
  * stable() - ждать, пока картинка перестанет меняться (по кадру посреди перехода не действуем);
  * after_click() - ждать реакцию на нажатие (ожидание растёт вместе с откликом окна, 3..20 с);
  * factor() - во сколько раз растянуть обычные паузы и ожидания движка.
Мир игры анимирован постоянно, поэтому «изменилось/успокоилось» считается относительно фонового шума кадра."""
import time

import numpy as np

LO, HI = 1.5, 5.0                # пределы ожидания реакции, с: коротко ждём и решаем по свежему экрану
STABLE_MAX = 2.0                 # «экран успокоился» - не дольше, при любых лагах


def sig(a):
    """Отпечаток кадра: уменьшенная серая картинка (быстро сравнивать)."""
    if a is None:
        return None
    a = np.asarray(a)
    step = max(1, min(a.shape[0], a.shape[1]) // 60)
    return a[::step, ::step, :3].astype(np.int16).mean(axis=2)


def diff(a, b):
    if a is None or b is None or a.shape != b.shape:
        return 999.0
    return float(np.abs(a - b).mean())


def local_diff(a, b, n=6):
    """Самое сильное изменение среди участков кадра (сетка n x n): смена вкладки или маленькое окно меняют
    часть экрана - в среднем по всему кадру это тонет, а по участкам видно."""
    if a is None or b is None or a.shape != b.shape:
        return 999.0
    d = np.abs(a - b)
    hs, ws = max(1, d.shape[0] // n), max(1, d.shape[1] // n)
    return float(max(d[i:i + hs, j:j + ws].mean() for i in range(0, d.shape[0] - hs + 1, hs)
                     for j in range(0, d.shape[1] - ws + 1, ws)))


def cell_diffs(a, b, n=6):
    """Среднее изменение по каждому участку сетки n x n (массив n x n); None - кадры несравнимы."""
    if a is None or b is None or a.shape != b.shape:
        return None
    d = np.abs(a - b)
    hs, ws = max(1, d.shape[0] // n), max(1, d.shape[1] // n)
    out = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            out[i, j] = d[i * hs:(i + 1) * hs if i < n - 1 else d.shape[0], j * ws:(j + 1) * ws if j < n - 1 else d.shape[1]].mean()
    return out


class Pace:
    def __init__(self, grab, log=None, sleep=time.sleep):
        self.grab, self.log, self.sleep = grab, log, sleep
        self.lag = {}                     # окно -> средний отклик, с
        self.told = {}
        self._noise = {}                  # окно -> (когда, фоновое мерцание)
        self.settled = {}                 # окно -> когда экран последний раз успокоился (после нажатия)
        self._cells = {}                  # окно -> фон по участкам сетки 6 x 6 (для проверки реакции у места нажатия)

    # ---------- отклик окна ----------
    def note(self, h, secs):
        old = self.lag.get(h, 0.6)
        self.lag[h] = round(old * 0.6 + secs * 0.4, 2)
        if self.lag[h] > 2.5 and self.log and time.time() - self.told.get(h, 0) > 300:
            self.told[h] = time.time()
            self.log(f"темп: игра тормозит - отклик окна {self.lag[h]:.1f} с, жду дольше и проверяю каждое нажатие")

    def factor(self, h):
        """Во сколько раз растянуть обычные паузы: 1 при нормальном отклике, до 4 при сильных лагах."""
        return max(1.0, min(2.5, self.lag.get(h, 0.6) / 0.8))

    def timeout(self, h):
        return max(LO, min(HI, 1.0 + 0.8 * self.lag.get(h, 0.6)))

    # ---------- кадры ----------
    def frame(self, rect):
        x, y, w, hh = rect
        try:
            return sig(self.grab().crop(x, y, w, hh))
        except Exception:
            return None

    def noise(self, rect, gap=0.12, n=5):
        """Фоновое мерцание кадра (анимация мира): разница соседних кадров без нажатий (по участкам). Берём нижнюю четверть
        из нескольких пар (всплеск портит две соседние пары, остальные чистые): один кадр, пойманный посреди перерисовки, давал «фон» 90-120 при обычных 10-40 - порог
        1.8 x фон взлетал выше настоящей реакции (клик меняет кадр на 20-45) и игра «не отреагировала» (01.12).
        -> (последний кадр, фон)."""
        frames = [self.frame(rect)]
        for _ in range(n - 1):
            self.sleep(gap)
            frames.append(self.frame(rect))
        ds = sorted(local_diff(a, b) for a, b in zip(frames, frames[1:]))
        cds = [c for c in (cell_diffs(a, b) for a, b in zip(frames, frames[1:])) if c is not None]
        self._cells_now = np.quantile(np.stack(cds), 0.25, axis=0) if cds else None      # фон по участкам
        return frames[-1], ds[len(ds) // 4]

    def fresh(self, h, sec=None):
        """Экран только что успокоился после нажатия - повторно ждать не нужно."""
        if sec is None:
            from .shared import TUNING
            sec = TUNING["fresh_sec"]
        return time.time() - self.settled.get(h, 0) < sec

    def stable(self, rect, h=None, timeout=None, base=None):
        """Ждать спокойную картинку. Мир игры анимирован всегда, поэтому «спокойно» - это не «ничего не меняется»,
        а «меняется ровно»: два соседних изменения почти одинаковы (анимация мира), а не затухают/растут
        (переход между экранами). Почти неподвижный кадр - спокоен сразу."""
        timeout = min(timeout or STABLE_MAX, STABLE_MAX)
        t0, prev = time.time(), self.frame(rect)
        last = None
        while time.time() - t0 < timeout:
            self.sleep(0.15)
            cur = self.frame(rect)
            d = diff(prev, cur)
            if d <= max(4.0, 1.2 * (base or 0)):
                return True
            if last is not None and abs(d - last) <= 0.25 * max(d, last):
                return True
            prev, last = cur, d
        return False

    @staticmethod
    def near_cells(rect, pos, cells, n=6):
        """Участки сетки вокруг места нажатия (3 x 3) и их фон -> (срез строк, срез столбцов, фон) или None."""
        if pos is None or cells is None:
            return None
        x, y, w, hh = rect
        if w <= 0 or hh <= 0:
            return None
        ci = min(n - 1, max(0, int((pos[1] - y) / hh * n)))
        cj = min(n - 1, max(0, int((pos[0] - x) / w * n)))
        rs, cs = slice(max(0, ci - 1), min(n, ci + 2)), slice(max(0, cj - 1), min(n, cj + 2))
        return rs, cs, cells[rs, cs]

    def after_click(self, h, rect, before, base, quick=False, near=None):
        """После нажатия: дождаться изменения картинки и её успокоения. Возвращает секунды отклика или None.
        quick - вызывающий сам ждёт нужный экран (переход в меню/раздел): здесь только короткая проверка."""
        t0 = time.time()
        thr = max(9.0, 1.8 * base)             # кнопка посерела / окно закрылось - тоже реакция
        timeout = 1.0 if quick else self.timeout(h)
        while time.time() - t0 < timeout:
            self.sleep(0.12)
            cur = self.frame(rect)
            hit = local_diff(before, cur) > thr
            if not hit and near is not None:
                # реакция у места нажатия: кнопка/маленькое окно меняют кусочек кадра, а мир игры шумит так, что общий порог
                # выше этого изменения (05.12: 20+ ложных «не отреагировала» за сбор). Сравниваем с фоном ТЕХ ЖЕ участков.
                cd = cell_diffs(before, cur)
                if cd is not None:
                    rs, cs, ref = near
                    hit = bool((cd[rs, cs] > np.maximum(7.0, 2.5 * ref + 4.0)).any())
            if hit:
                secs = time.time() - t0
                self.note(h, secs)
                if not quick:
                    self.stable(rect, h, timeout=0.8)
                self.settled[h] = time.time()
                return secs
        if not quick:
            # 06.12 (журнал шагов, аукцион Мухи): фон кадра берётся из кэша (до 20 с) - он мог быть измерен на ДРУГОМ,
            # шумном экране (фон 29.7 -> порог 53.4), а нажатие было на спокойном: «Получить» сработал (алмазы 12 -> 21,
            # список очистился), изменение 16.3 сочли «нет реакции». Перед приговором меряем фон ЭТОГО экрана сейчас
            # (3 кадра) и сравниваем изменение с ним. Цена - только при промахе.
            cur, fresh = self.noise(rect, n=3)
            d = local_diff(before, cur)
            if d > max(9.0, 1.8 * fresh) and fresh < base:
                self._noise.pop(h, None)          # кэш фона был с другого экрана
                secs = time.time() - t0
                self.note(h, secs)
                self.settled[h] = time.time()
                return secs
        if not quick:
            self.note(h, timeout)             # реакции нет - окно, видимо, тормозит
        # для разбора ложных «не отреагировала»: насколько кадр изменился на самом деле и какой был порог
        self.last_miss = {"diff": round(local_diff(before, self.frame(rect)), 1), "thr": round(thr, 1),
                          "base": round(base, 1), "wait": round(time.time() - t0, 1)}
        return None

    def click(self, h, rect, do_click, still_there=None, retries=2, why="", quick=False, pos=None):
        """Нажать и убедиться: картинка изменилась. Не изменилась и цель всё ещё на месте (still_there) -
        нажать ещё раз (до retries). True - реакция была; False - не было (решает вызывающий)."""
        # мерцание кадра почти не меняется: считаем раз в 20 с на окно, иначе - только свежий кадр «до»
        cached = self._noise.get(h)
        if cached and time.time() - cached[0] < 20:
            before, base = self.frame(rect), cached[1]
        else:
            before, base = self.noise(rect)
            self._noise[h] = (time.time(), base)
            self._cells[h] = getattr(self, "_cells_now", None)
        near = self.near_cells(rect, pos, self._cells.get(h))
        for i in range(retries + 1):
            do_click()
            if self.after_click(h, rect, before, base, quick, near) is not None:
                return True
            if i == retries or (still_there is not None and not still_there()):
                break
            if self.log:
                self.log(f"темп: нет реакции на «{why or 'нажатие'}» за {self.timeout(h):.0f} с - нажимаю ещё раз ({i + 2})",
                         level="warn")
        return False
