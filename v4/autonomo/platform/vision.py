"""Recognition: screen snapshot, picture anchors (exactly like ImageSearch in AutoHotkey) and text (Windows OCR)."""
import os
import re

import numpy as np
from PIL import Image

# Anchors that are searched only by bright pixels (black in the picture means "any background"). The rest - by the whole picture.
TRANSBLACK_PREFIX = ("rf_", "l2m_", "pu_", "rfl_", "nl_")
TRANSBLACK_NAMES = {"world_menu", "popup_title_b", "v_sleep", "v_curlist", "v_support_on", "v_support_toast"}
DARK_CHECK = {"rf_sleep", "rf_done", "v_sleep", "v_curlist", "v_support_toast"}   # grey captions of "sleeping" screens: the background around must be dark. rf_done (06.12 16:06): "In standby mode" was recognised on the light snow of the RF world - the window was taken as asleep and left awake


class Screen:
    """Snapshot of the whole desktop. Coordinates are screen ones (like the mouse)."""

    def __init__(self, arr, left=0, top=0):
        self.a = arr            # H x W x 3, int16, RGB
        self.left = left
        self.top = top

    @property
    def w(self):
        return self.a.shape[1]

    @property
    def h(self):
        return self.a.shape[0]

    def crop(self, x, y, w, h):
        x0, y0 = int(x - self.left), int(y - self.top)
        x0c, y0c = max(x0, 0), max(y0, 0)
        x1c, y1c = min(x0 + w, self.w), min(y0 + h, self.h)
        if x1c <= x0c or y1c <= y0c:
            return None
        return self.a[y0c:y1c, x0c:x1c]

    def pixel(self, x, y):
        xx, yy = int(x - self.left), int(y - self.top)
        if 0 <= xx < self.w and 0 <= yy < self.h:
            return self.a[yy, xx]
        return None

    def pil(self, x=None, y=None, w=None, h=None):
        a = self.a if x is None else self.crop(x, y, w, h)
        if a is None:                       # window off screen/minimised - an empty frame instead of a crash
            a = np.zeros((8, 8, 3), dtype=np.int16)
        return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def grab():
    import mss
    with mss.mss() as sct:
        mon = sct.monitors[0]   # the whole virtual screen
        shot = sct.grab(mon)
        arr = np.asarray(shot)[:, :, :3][:, :, ::-1].astype(np.int16)   # BGRA -> RGB
        return Screen(arr, mon["left"], mon["top"])


def from_file(path, left=0, top=0):
    return Screen(np.array(Image.open(path).convert("RGB")).astype(np.int16), left, top)


class Anchor:
    def __init__(self, name, x, y, w, h, path):
        self.name, self.x, self.y = name, x, y
        self.path = path
        img = np.array(Image.open(path).convert("RGB")).astype(np.int16)
        self.h, self.w = img.shape[:2]
        self.tb = name.startswith(TRANSBLACK_PREFIX) or name in TRANSBLACK_NAMES
        self.tol = 40 if self.tb else 50
        mask = img.sum(axis=2) > 0 if self.tb else np.ones(img.shape[:2], bool)
        self.py, self.px = np.where(mask)
        self.vals = img[self.py, self.px]
        rng = np.random.default_rng(7)
        self.sel = rng.choice(len(self.py), min(30, len(self.py)), replace=False) if len(self.py) else []
        self.dark = name in DARK_CHECK

    def find(self, scr, ex, ey, margin=40):
        """Looks for a picture whose top-left is near (ex, ey) +- margin. Returns (x, y) of the top-left or None."""
        x0 = int(ex - margin - scr.left)
        y0 = int(ey - margin - scr.top)
        x1 = int(ex + margin - scr.left)
        y1 = int(ey + margin - scr.top)
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, scr.w - self.w), min(y1, scr.h - self.h)
        if x1 < x0 or y1 < y0 or not len(self.py):
            return None
        oh, ow = y1 - y0 + 1, x1 - x0 + 1
        S = scr.a
        ok = np.ones((oh, ow), bool)
        for i in self.sel:
            sub = S[y0 + self.py[i]:y0 + self.py[i] + oh, x0 + self.px[i]:x0 + self.px[i] + ow]
            ok &= (np.abs(sub - self.vals[i]).max(axis=2) <= self.tol)
            if not ok.any():
                return None
        for ty, tx in np.argwhere(ok):
            X, Y = x0 + tx, y0 + ty
            if (np.abs(S[Y + self.py, X + self.px] - self.vals).max(axis=1) <= self.tol).all():
                if self.dark and dark_around(S, X, Y, self.w, self.h) < 13:
                    continue
                return int(X + scr.left), int(Y + scr.top)
        return None

    def find_ncc(self, scr, ex, ey, margin=30, thr=0.72):
        """Recognition by shape, not by exact colours: normalised correlation of the grey picture (like TM_CCOEFF_NORMED).
                The exact find() is capricious on icons over the live 3D world (the background changes) - here brightness and background do not matter.
                RF world: 0.80-0.90, menus/sections: no higher than 0.57 (measured on all snapshots of 27-30.11)."""
        if not hasattr(self, "_gray"):
            im = np.array(Image.open(self.path).convert("L")).astype(np.float32)
            self._gray = im - im.mean()
            self._norm = float(np.sqrt((self._gray ** 2).sum())) or 1.0
        x0, y0 = max(int(ex - margin - scr.left), 0), max(int(ey - margin - scr.top), 0)
        x1, y1 = min(int(ex + margin - scr.left), scr.w - self.w), min(int(ey + margin - scr.top), scr.h - self.h)
        if x1 < x0 or y1 < y0:
            return None
        g = scr.a[y0:y1 + self.h, x0:x1 + self.w].astype(np.float32).mean(axis=2)
        best, pos = -1.0, None
        for ty in range(y1 - y0 + 1):
            for tx in range(x1 - x0 + 1):
                w = g[ty:ty + self.h, tx:tx + self.w]
                w = w - w.mean()
                d = float(np.sqrt((w ** 2).sum()))
                if d < 1e-3:
                    continue
                c = float((w * self._gray).sum()) / (d * self._norm)
                if c > best:
                    best, pos = c, (tx, ty)
        if pos and best >= thr:
            return int(x0 + pos[0] + scr.left), int(y0 + pos[1] + scr.top)
        return None


def dark_around(S, fx, fy, w, h):
    n = 0
    for k in range(8):
        x = fx + int(round(w * (k + 0.5) / 8))
        for y in (fy - 6, fy + h + 6):
            if 0 <= y < S.shape[0] and 0 <= x < S.shape[1] and S[y, x].max() < 70:
                n += 1
    return n


def load_anchors(folder):
    out = {}
    ini = os.path.join(folder, "anchors.ini")
    if not os.path.exists(ini):
        return out
    for line in open(ini, encoding="utf-8-sig"):
        m = re.match(r"^(\w+)=(-?\d+),(-?\d+),(\d+),(\d+)", line.strip())
        if not m:
            continue
        name = m.group(1)
        p = os.path.join(folder, name + ".png")
        if os.path.exists(p):
            out[name] = Anchor(name, int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), p)
    return out


# ---------------- text: built-in Windows OCR ----------------
class Ocr:
    """Wrapper over Windows.Media.Ocr (the winocr package). If unavailable - available=False, only pictures work."""

    def __init__(self, lang="ru"):
        self.lang = lang
        self.available = False
        self.error = ""
        self.on_error = None
        try:
            import winocr  # noqa: F401
            self._winocr = winocr
            from winrt.windows.globalization import Language
            from winrt.windows.media.ocr import OcrEngine
            for tag in ([lang] if lang else []) + ["ru-RU", "ru", "en-US"]:
                if OcrEngine.is_language_supported(Language(tag)):
                    self.lang = tag
                    break
            self.available = True
        except Exception as e:
            self.error = str(e)

    def read(self, pil_img, scale=1):
        """Returns a list of lines: [{'text':..., 'x','y','w','h'}] in picture coordinates."""
        if not self.available:
            return []
        import asyncio
        img = pil_img
        if scale != 1:
            img = img.resize((img.width * scale, img.height * scale))
        async def _wait(op):
            return await op
        try:
            res = asyncio.run(_wait(self._winocr.recognize_pil(img, self.lang)))
        except Exception as e:
            self.error = str(e)
            if not getattr(self, "_err_logged", False) and self.on_error:
                self._err_logged = True
                self.on_error(f"OCR Windows: ошибка распознавания ({e})")
            return []
        lines = []
        for ln in res.lines:
            words = list(ln.words)
            if not words:
                continue
            xs = [w.bounding_rect.x for w in words]
            ys = [w.bounding_rect.y for w in words]
            xe = [w.bounding_rect.x + w.bounding_rect.width for w in words]
            ye = [w.bounding_rect.y + w.bounding_rect.height for w in words]
            lines.append({"text": ln.text, "x": min(xs) / scale, "y": min(ys) / scale,
                          "w": (max(xe) - min(xs)) / scale, "h": (max(ye) - min(ys)) / scale,
                          # separate words: menu captions on one line ("Event Promo Shop") are clicked by word
                          "words": [{"text": w.text, "x": w.bounding_rect.x / scale, "y": w.bounding_rect.y / scale,
                                     "w": w.bounding_rect.width / scale, "h": w.bounding_rect.height / scale}
                                    for w in words]})
        return lines


def norm_text(s):
    s = s.lower().replace("ё", "е")
    return re.sub(r"\s+", " ", s)
