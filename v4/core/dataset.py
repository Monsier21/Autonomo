"""Auto-labelling: the agent itself accumulates training frames for a future own detector (YOLO).

When the engine recognised a screen by an anchor picture, the window frame is saved together with the boxes of ALL anchors of this game
found on it (if not everything were labelled, the detector would learn to treat unlabelled buttons as background).
The format is standard YOLO: dataset/images/*.jpg + dataset/labels/*.txt (class cx cy w h, fractions of the size),
the class list is dataset/classes.txt. Limits: one frame per (game, screen) every 30 minutes, up to 4000 frames in total.
Saving runs in a separate thread and does not slow down work with the games.
"""
from autonomo.i18n import T  # noqa: E402
import os
import queue
import threading
import time

from PIL import Image

MAX_IMAGES = 4000
EVERY_SEC = 1800
MAX_W = 1280


class Dataset:
    def __init__(self, base, log):
        self.root = os.path.join(base, "dataset")
        self.img_dir = os.path.join(self.root, "images")
        self.lbl_dir = os.path.join(self.root, "labels")
        os.makedirs(self.img_dir, exist_ok=True)
        os.makedirs(self.lbl_dir, exist_ok=True)
        self.cls_path = os.path.join(self.root, "classes.txt")
        self.classes = []
        if os.path.exists(self.cls_path):
            with open(self.cls_path, encoding="utf-8") as f:
                self.classes = [x.strip() for x in f if x.strip()]
        self.count = len(os.listdir(self.img_dir))
        self.last = {}
        self.log = log
        self.q = queue.Queue(maxsize=4)
        self.full_said = False
        threading.Thread(target=self._writer, daemon=True).start()

    def cls(self, name):
        if name not in self.classes:
            self.classes.append(name)
            with open(self.cls_path, "a", encoding="utf-8") as f:
                f.write(name + "\n")
        return self.classes.index(name)

    def wants(self, game, state):
        """Whether a frame of this screen is needed now (a check before the expensive search of all anchors)."""
        return self.count < MAX_IMAGES and time.time() - self.last.get((game, state), 0) >= EVERY_SEC

    def offer(self, game, state, scr, win_rect, boxes):
        """boxes: [(anchor name, x, y, w, h)] in screen coordinates. Does nothing if it is too early or there is no room."""
        if self.count >= MAX_IMAGES:
            if not self.full_said:
                self.full_said = True
                self.log(T("dataset.auto_labelling_frames_collected_not", MAX_IMAGES=MAX_IMAGES))
            return False
        key = (game, state)
        if time.time() - self.last.get(key, 0) < EVERY_SEC or not boxes:
            return False
        self.last[key] = time.time()
        try:
            self.q.put_nowait((game, state, scr, win_rect, list(boxes)))
        except queue.Full:
            return False
        return True

    def _writer(self):
        while True:
            game, state, scr, (wx, wy, ww, wh), boxes = self.q.get()
            try:
                self.save(game, state, scr, (wx, wy, ww, wh), boxes)
            except Exception as e:
                self.log(T("dataset.auto_labelling_the_frame_was", e=e), level="warn")

    def save(self, game, state, scr, rect, boxes):
        wx, wy, ww, wh = rect
        # the game window inside the screen snapshot (cropped at the screen edges)
        x0, y0 = max(wx - scr.left, 0), max(wy - scr.top, 0)
        x1, y1 = min(wx - scr.left + ww, scr.w), min(wy - scr.top + wh, scr.h)
        if x1 - x0 < 200 or y1 - y0 < 200:
            return
        img = scr.pil(x0 + scr.left, y0 + scr.top, x1 - x0, y1 - y0)
        W, H = img.size
        lines = []
        for name, bx, by, bw, bh in boxes:
            bx, by = bx - scr.left - x0, by - scr.top - y0
            if bx < 0 or by < 0 or bx + bw > W or by + bh > H:
                continue
            lines.append(f"{self.cls(name)} {(bx + bw / 2) / W:.6f} {(by + bh / 2) / H:.6f} {bw / W:.6f} {bh / H:.6f}")
        if not lines:
            return
        if W > MAX_W:
            img = img.resize((MAX_W, round(H * MAX_W / W)), Image.LANCZOS)
        stem = f"{game}_{state}_{time.strftime('%Y%m%d-%H%M%S')}"
        img.convert("RGB").save(os.path.join(self.img_dir, stem + ".jpg"), quality=90)
        with open(os.path.join(self.lbl_dir, stem + ".txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        self.count += 1
