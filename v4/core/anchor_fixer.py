"""AI agent "Anchor Fixer": after a game update buttons/captions change a little, and an anchor picture stops
matching exactly. On an unfamiliar screen the Anchor Fixer looks for an anchor that "almost matched" (similar but not exact or
slightly shifted), cuts a new picture from the current screen and sends you "was / now" in the app.
It replaces the picture only after your "Accept" (the old one is kept in anchors/_backup).
Before asking it sorts out what it found:
- the same picture (>= SAME) far from its place, or the same shift as another anchor of this game a moment ago -
  the picture is found somewhere else (window offset or an unrelated screen), not updated: only the log, no question;
- otherwise it tries the new picture on the saved screens of this game (Tester); if it breaks any of them - no question;
- the advice on the card comes from these numbers, not a fixed phrase.
"""
from autonomo.i18n import T  # noqa: E402
import copy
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
SAME = 0.97          # the picture is practically the same
BIG_SHIFT = 20       # anchors.ini pixels: the same picture further than this = found elsewhere, not a game update
IN_PLACE = 3         # a shift up to this = the picture changed in its place
SAME_SHIFT = 4       # two anchors shifted equally (+-4) = the window/screen, not the pictures
SHIFT_MEMORY = 24 * 3600


def classify(frac, dx, dy, recent=()):
    """'elsewhere' - do not propose; 'place' - picture changed in place; 'moved' - changed and moved.
    recent: [(dx, dy)] shifts of other anchors of this game found lately."""
    far = max(abs(dx), abs(dy))
    if far > BIG_SHIFT and (frac >= SAME or any(abs(dx - rx) <= SAME_SHIFT and abs(dy - ry) <= SAME_SHIFT
                                                for rx, ry in recent)):
        return "elsewhere"
    return "place" if far <= IN_PLACE else "moved"


def advice(kind, dx, dy, chk):
    """(suggested option id, why) from what was found and the check on the saved screens."""
    if chk and chk["fixed"]:
        return "accept", T("anchor_fixer.why_fixes_saved", n=chk["fixed"], total=chk["total"])
    if kind == "place":
        return "accept", T("anchor_fixer.why_in_place") + (T("anchor_fixer.why_checked", total=chk["total"]) if chk and chk["total"] else "")
    if max(abs(dx), abs(dy)) > BIG_SHIFT:
        return "reject", T("anchor_fixer.why_far_unchecked", dx=dx, dy=dy)
    return "accept", T("anchor_fixer.why_moved_a_bit", dx=dx, dy=dy) + (T("anchor_fixer.why_checked", total=chk["total"]) if chk and chk["total"] else "")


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
        st = self._st()
        if any(p["game"] == g.id and p["name"] == name for p in st["pending"]):
            return None
        rect = self.win.rect(h)
        win_mode = g.geo.get("mode") == "window"
        sx = rect[2] / g.geo["rw"] if win_mode else 1.0
        sy = rect[3] / g.geo["rh"] if win_mode else 1.0
        dx, dy = round((X - ex) / sx), round((Y - ey) / sy)
        now = time.time()
        shifts = [s for s in st.get("shifts", []) if now - s["t"] < SHIFT_MEMORY]
        kind = classify(frac, dx, dy, [(s["dx"], s["dy"]) for s in shifts if s["game"] == g.id and s["name"] != name])
        if dx or dy:
            st["shifts"] = shifts + [{"game": g.id, "name": name, "dx": dx, "dy": dy, "t": now}]
            self._save(st)
        if kind == "elsewhere":
            self.log(T("anchor_fixer.found_elsewhere", title=g.title, name=name, v=int(frac * 100), dx=dx, dy=dy))
            return None
        return self.propose(g, h, name, a, scr, X, Y, ex, ey, frac, dx, dy, kind)

    def precheck(self, g, name, a, png, dx, dy):
        """The new picture on the saved screens of this game: {'broken': [files], 'fixed': n, 'total': n}; None - nothing to check on."""
        if not self.verify:
            return None
        before = self.verify({g.id: g})
        tg = copy.copy(g)                         # a copy: the game's own anchors stay untouched for other threads
        tg.anchors = dict(g.anchors)
        tg.anchors[name] = vision.Anchor(name, a.x + dx, a.y + dy, a.w, a.h, png)
        after = self.verify({g.id: tg})
        bad0 = {r[0] for r in before if r[1] != r[2]}
        bad1 = {r[0] for r in after if r[1] != r[2]}
        return {"broken": sorted(bad1 - bad0), "fixed": len(bad0 - bad1), "total": len(after)}

    def propose(self, g, h, name, a, scr, X, Y, ex, ey, frac, dx=0, dy=0, kind="moved"):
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
        try:
            chk = self.precheck(g, name, a, p_new, dx, dy)
        except Exception as e:                    # the check failed by itself - ask as before, without its verdict
            self.log(T("anchor_fixer.precheck_error", e=e), level="warn")
            chk = None
        if chk and chk["broken"]:
            try:
                safedel.remove_file(p_new, self.prop, "предложение якоря не прошло проверку")
            except OSError:
                pass
            self.log(T("anchor_fixer.precheck_broke", title=g.title, name=name, v=len(chk["broken"]), v2=chk["broken"][0]))
            return None
        sug, why = advice(kind, dx, dy, chk)
        opts = [{"id": "accept", "label": T("anchor_fixer.opt_accept"), "action": "accept", "args": {}},
                {"id": "reject", "label": T("anchor_fixer.opt_reject"), "action": "reject", "args": {}}]
        r = self.api._req("POST", "/api/agent/ai/decisions", {
            "agent": "fixer", "key": f"{g.id}:{name}", "mode": "suggest",
            "question": (T("anchor_fixer.question", title=g.title, name=name, v=int(frac * 100))
                         + (T("anchor_fixer.question_shift", dx=dx, dy=dy) if dx or dy else "")
                         + T("anchor_fixer.question_end")),
            "answer": {"action": sug, "args": {}, "why": why, "options": opts,
                       "suggested": sug, "ask": True},
            "image": thumb_b64(pair, 900)}, timeout=20) if self.api else None
        rid = r.get("id") if isinstance(r, dict) else None
        if not rid:
            return None
        st = self._st()
        st["pending"].append({"game": g.id, "name": name, "id": rid, "dx": dx, "dy": dy, "suggested": sug,
                             "at": time.strftime("%Y-%m-%d %H:%M")})
        self._save(st)
        self.log(T("anchor_fixer.anchor_fixer_matches_at_proposed", title=g.title, name=name, v=int(frac * 100)))
        if sug == "accept":
            self.notify(T("anchor_fixer.anchor_fixer_the_screen_stopped", title=g.title, name=name))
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
            # "right" = you pressed the option the agent advised (it may be "Keep" now), otherwise the option you chose
            act = (p.get("suggested") or "accept") if d["status"] == "right" else ((d.get("correction") or {}).get("action") or "reject")
            if act == "accept":
                self.apply(p)
            else:
                try:
                    safedel.remove_file(os.path.join(self.prop, p["game"], p["name"] + ".png"), self.prop, "отклонённое предложение якоря")
                except OSError:
                    pass
                self.log(T("anchor_fixer.anchor_fixer_you_declined_the", v=p['name']))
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
                self.log(T("anchor_fixer.anchor_fixer_after_replacing_saved", v=p['name'], v2=len(bad)), level="warn")
                self.notify(T("anchor_fixer.anchor_fixer_the_new_picture", v=p['name'], v2=len(bad), v3=bad[0][0]))
                return
        self.log(T("anchor_fixer.anchor_fixer_replaced_by_your", v=p['name']))
        self.notify(T("anchor_fixer.anchor_fixer_the_picture_is", v=p['name']))
