"""AI agent "Anchor Fixer": after a game update buttons/captions change a little, and an anchor picture stops
matching exactly. On an unfamiliar screen the Anchor Fixer looks for an anchor that "almost matched" (similar but not exact or
slightly shifted), cuts a new picture from the current screen and sends you "was / now" in the app.
It replaces the picture only after your "Accept" (the old one is kept in anchors/_backup).
"""
import json
import os
import re
import shutil
import time

import numpy as np
from PIL import Image

from . import safedel
from . import vision
from .ai import thumb_b64

NEAR = 0.80          # fraction of the picture's pixels matched with a relaxed tolerance - "almost matched"
EVERY_SEC = 6 * 3600  # one proposal per anchor at most once per 6 hours


def near_match(a, scr, ex, ey, margin=80):
    """(x, y, fraction) of the best "near match" of anchor a around (ex, ey); None if nothing similar."""
    if not len(a.py):
        return None
    tol = a.tol * 1.6
    x0 = max(int(ex - margin - scr.left), 0)
    y0 = max(int(ey - margin - scr.top), 0)
    x1 = min(int(ex + margin - scr.left), scr.w - a.w)
    y1 = min(int(ey + margin - scr.top), scr.h - a.h)
    if x1 < x0 or y1 < y0:
        return None
    S = scr.a
    rng = np.random.default_rng(11)
    pick = rng.choice(len(a.py), min(300, len(a.py)), replace=False)
    py, px, vals = a.py[pick], a.px[pick], a.vals[pick]
    best = (0.0, 0, 0)
    # coarse (step 2, 60 points) - fast, then precise around the best place: the CPU is busy for fractions of a second, not seconds
    q = rng.choice(len(py), min(60, len(py)), replace=False)
    for Y in range(y0, y1 + 1, 2):
        for X in range(x0, x1 + 1, 2):
            frac = float((np.abs(S[Y + py[q], X + px[q]] - vals[q]).max(axis=1) <= tol).mean())
            if frac > best[0]:
                best = (frac, X, Y)
    if best[0] < 0.35:
        return None
    _, cx, cy = best
    frac, X, Y = 0.0, cx, cy
    for dy in range(-3, 4):        # refinement to the pixel by 300 points (around the found place)
        for dx in range(-3, 4):
            xx, yy = cx + dx, cy + dy
            if 0 <= xx <= scr.w - a.w and 0 <= yy <= scr.h - a.h:
                f = float((np.abs(S[yy + py, xx + px] - vals).max(axis=1) <= tol).mean())
                if f > frac:
                    frac, X, Y = f, xx, yy
    return (X + scr.left, Y + scr.top, frac) if frac > 0 else None


class AnchorFixer:
    def __init__(self, base, games, api, log, notify, win, verify=None):
        self.base, self.games, self.api, self.log, self.notify, self.win = base, games, api, log, notify, win
        self.verify = verify          # Tester: after replacing a picture - an immediate check of the saved screens
        self.root = os.path.join(base, "anchors")
        self.prop = os.path.join(self.root, "_proposed")
        self.state_path = os.path.join(base, "anchor_fixer.json")
        self.last = {}

    def _st(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"pending": []}

    def _save(self, st):
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)

    def on_unknown(self, g, c, h, scr):
        """Screen not recognised: look for an "almost matched" anchor of this game. The proposal goes to the app. Presses nothing."""
        apos, _ = g.frame(self.win, h)
        cands = []
        for name in g.order:
            a = g.anchors.get(name)
            if not a or time.time() - self.last.get((g.id, name), 0) < EVERY_SEC:
                continue
            ex, ey = apos(a)
            if a.find(scr, ex, ey, 40):
                return None                  # something is recognised exactly - nothing to repair
            r = near_match(a, scr, ex, ey)
            if r and r[2] >= NEAR:
                cands.append((r[2], name, a, r[0], r[1], ex, ey))
        if not cands:
            return None
        frac, name, a, X, Y, ex, ey = max(cands, key=lambda t: t[0])
        self.last[(g.id, name)] = time.time()
        if any(p["game"] == g.id and p["name"] == name for p in self._st()["pending"]):
            return None
        return self.propose(g, h, name, a, scr, X, Y, ex, ey, frac)

    def propose(self, g, h, name, a, scr, X, Y, ex, ey, frac):
        new = scr.crop(X, Y, a.w, a.h)
        if new is None:
            return None
        new = np.clip(new, 0, 255).astype(np.uint8)
        old = np.array(Image.open(os.path.join(g.anchors_dir, name + ".png")).convert("RGB"))
        if a.tb:                                  # "bright pixels" anchor: the background stays black as in the old picture
            new = np.where((old.sum(axis=2) > 0)[:, :, None], new, 0).astype(np.uint8)
        d = os.path.join(self.prop, g.id)
        os.makedirs(d, exist_ok=True)
        p_new = os.path.join(d, name + ".png")
        Image.fromarray(new).save(p_new)
        # picture for you: was | now, enlarged
        k = max(1, min(4, 360 // max(a.w, a.h)))
        pair = Image.new("RGB", (a.w * 2 * k + 12, a.h * k), (40, 40, 40))
        pair.paste(Image.fromarray(old).resize((a.w * k, a.h * k), Image.NEAREST), (0, 0))
        pair.paste(Image.fromarray(new).resize((a.w * k, a.h * k), Image.NEAREST), (a.w * k + 12, 0))
        sx = (self.win.rect(h)[2] / g.geo["rw"]) if g.geo.get("mode") == "window" else 1.0
        dx, dy = round((X - ex) / sx), round((Y - ey) / sx)
        opts = [{"id": "accept", "label": "✓ Принять новую картинку", "action": "accept", "args": {}},
                {"id": "reject", "label": "✗ Не менять", "action": "reject", "args": {}}]
        r = self.api._req("POST", "/api/agent/ai/decisions", {
            "agent": "fixer", "key": f"{g.id}:{name}", "mode": "suggest",
            "question": (f"{g.title}: экран «{name}» перестал узнаваться точно (совпадает на {int(frac * 100)}%"
                         + (f", сдвиг {dx},{dy}" if dx or dy else "") + "). Слева - старая картинка, справа - новая. Заменить?"),
            "answer": {"action": "accept", "args": {}, "why": "похоже на обновление игры", "options": opts,
                       "suggested": "accept", "ask": True},
            "image": thumb_b64(pair, 900)}, timeout=20) if self.api else None
        rid = r.get("id") if isinstance(r, dict) else None
        if not rid:
            return None
        st = self._st()
        st["pending"].append({"game": g.id, "name": name, "id": rid, "dx": dx, "dy": dy, "at": time.strftime("%Y-%m-%d %H:%M")})
        self._save(st)
        self.log(f"Ремонтник якорей: {g.title} «{name}» совпадает на {int(frac * 100)}% - предложил новую картинку")
        self.notify(f"🔧 Ремонтник якорей: {g.title} - экран «{name}» перестал узнаваться (похоже, обновление игры). "
                    "Новая картинка ждёт вашего «Принять» в приложении (ПК → ИИ-агенты → Решения на проверку).")
        return rid

    def poll(self):
        """Your answers from the app: "Accept" - replace the picture (old one into _backup), "Keep" - delete the proposal."""
        st = self._st()
        left = []
        for p in st["pending"]:
            d = self.api._req("GET", f"/api/agent/ai/decisions/{p['id']}") if self.api else None
            if not isinstance(d, dict) or d.get("status") not in ("right", "fixed", "wrong"):
                left.append(p)
                continue
            act = "accept" if d["status"] == "right" else ((d.get("correction") or {}).get("action") or "reject")
            if act == "accept":
                self.apply(p)
            else:
                try:
                    safedel.remove_file(os.path.join(self.prop, p["game"], p["name"] + ".png"), self.prop, "отклонённое предложение якоря")
                except OSError:
                    pass
                self.log(f"Ремонтник якорей: «{p['name']}» - вы отказались, картинку не меняю")
        st["pending"] = left
        self._save(st)

    def apply(self, p):
        g = self.games.get(p["game"])
        folder = g.anchors_dir
        src = os.path.join(self.prop, p["game"], p["name"] + ".png")
        dst = os.path.join(folder, p["name"] + ".png")
        if not os.path.exists(src):
            return
        bk = os.path.join(self.root, "_backup", p["game"])
        os.makedirs(bk, exist_ok=True)
        bk_png = os.path.join(bk, f"{p['name']}_{time.strftime('%Y%m%d-%H%M%S')}.png")
        shutil.copy2(dst, bk_png)
        ini = os.path.join(folder, "anchors.ini")
        with open(ini, encoding="utf-8-sig") as f:
            ini_old = f.read()
        shutil.move(src, dst)
        if p.get("dx") or p.get("dy"):
            with open(ini, encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
            out = []
            for ln in lines:
                m = re.match(r"^(\w+)=(-?\d+),(-?\d+),(\d+),(\d+)(.*)$", ln.strip())
                if m and m.group(1) == p["name"]:
                    ln = f"{p['name']}={int(m.group(2)) + p['dx']},{int(m.group(3)) + p['dy']},{m.group(4)},{m.group(5)}{m.group(6)}"
                out.append(ln)
            with open(ini, "w", encoding="utf-8") as f:
                f.write("\n".join(out) + "\n")
        if g:                                     # picked up at once, without restarting the agent
            g.anchors = vision.load_anchors(folder)
        if self.verify:
            bad = [r for r in self.verify() if r[1] != r[2]]
            if bad:                               # the new picture broke recognition of other screens - rollback
                shutil.copy2(bk_png, dst)
                with open(ini, "w", encoding="utf-8") as f:
                    f.write(ini_old)
                if g:
                    g.anchors = vision.load_anchors(folder)
                self.log(f"Ремонтник якорей: после замены «{p['name']}» не узнаются {len(bad)} сохранённых экранов - "
                         "вернул старую картинку", level="warn")
                self.notify(f"🔧 Ремонтник якорей: новая картинка «{p['name']}» сломала узнавание {len(bad)} экранов "
                            f"(например {bad[0][0]}) - вернул старую. Ничего не изменено.")
                return
        self.log(f"Ремонтник якорей: «{p['name']}» заменён по вашему «Принять» (старая картинка в anchors/_backup)")
        self.notify(f"🔧 Ремонтник якорей: картинка «{p['name']}» заменена, агент уже узнаёт экран по-новому.")
