"""Журнал шагов прогона: что жали, где, отреагировала ли игра + кадры окна ДО и ПОСЛЕ (960x540).
Только записывает и ничего не решает. Любая ошибка здесь глотается (кроме «Стоп» - его тут не бывает: поток фоновый).
Выключить: создать файл steplog.off рядом с agent.py. Папка прогона: shots/steps_ГГГГММДД_ЧЧММСС/ (steps.jsonl + jpg)."""
import io
import json
import os
import queue
import threading
import time

KEEP_DAYS = 3
SIZE = (960, 540)


def _small(img):
    """PIL-кадр окна -> JPEG-байты 960x540 (память очереди ограничена: в очереди только маленькие байты)."""
    im = img.convert("RGB").resize(SIZE)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=62)
    return b.getvalue()


class StepLog:
    def __init__(self, base, log=None):
        self.base = base
        self.log = log
        self.enabled = not os.path.exists(os.path.join(base, "steplog.off"))
        self.dir = None
        self.n = 0
        self.q = queue.Queue(maxsize=48)
        self.lost = 0
        self.t = None
        self._lock = threading.Lock()

    def _start(self):
        if self.dir:
            return
        root = os.path.join(self.base, "shots")
        self._prune(root)
        self.dir = os.path.join(root, "steps_" + time.strftime("%Y%m%d_%H%M%S"))
        os.makedirs(self.dir, exist_ok=True)
        self.t = threading.Thread(target=self._loop, daemon=True, name="steplog")
        self.t.start()

    def _prune(self, root):
        try:
            from . import safedel
            lim = time.time() - KEEP_DAYS * 86400
            for f in os.listdir(root):
                p = os.path.join(root, f)
                if f.startswith("steps_") and os.path.isdir(p) and os.path.getmtime(p) < lim:
                    safedel.remove_tree(p, root, "журнал шагов старше срока", ignore_errors=True)
        except Exception:
            pass

    def grab_small(self, ctx, rect):
        """Кадр окна для журнала (байты) или None. rect = (x, y, w, h)."""
        if not self.enabled:
            return None
        try:
            x, y, w, h = rect
            return _small(ctx.grab().pil(x, y, w, h))
        except Exception:
            return None

    def step(self, rec, before=None, after=None):
        """rec - словарь шага; before/after - байты из grab_small. Не блокирует: очередь полна - шаг пишется без кадров."""
        if not self.enabled:
            return
        try:
            with self._lock:
                self._start()
                self.n += 1
                n = self.n
            rec = dict(rec, n=n, t=time.strftime("%H:%M:%S"))
            try:
                self.q.put_nowait((rec, before, after))
            except queue.Full:
                self.lost += 1
                rec["frames"] = "потеряны (очередь полна)"
                self.q.put_nowait((rec, None, None)) if not self.q.full() else None
        except Exception:
            pass

    def _loop(self):
        while True:
            rec, b, a = self.q.get()
            try:
                if b:
                    rec["before"] = f"{rec['n']:04d}_a.jpg"
                    with open(os.path.join(self.dir, rec["before"]), "wb") as f:
                        f.write(b)
                if a:
                    rec["after"] = f"{rec['n']:04d}_b.jpg"
                    with open(os.path.join(self.dir, rec["after"]), "wb") as f:
                        f.write(a)
                with open(os.path.join(self.dir, "steps.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            except Exception:
                pass

    def reset(self):
        """Новый прогон - новая папка."""
        with self._lock:
            self.dir = None
            self.n = 0
            self.lost = 0
