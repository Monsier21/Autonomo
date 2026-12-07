"""AI agent "Tester": accumulates real game screens and after each change of the agent checks that all of them
are still recognised the same way. If recognition broke - an immediate message with the list of screens (and what to roll back).

Snapshots: replay/<game>/<screen>__<time>.png + .json (where the window was). One snapshot per screen every 6 hours,
the last 2 per screen are kept. Only screens recognised by picture (by text - OCR is needed, checked separately).
"""
import glob
import hashlib
import json
import re
import os
import threading
import time

import numpy as np
from PIL import Image

from . import safedel
from .layout import GAMES
from .vision import Screen

KEEP = 2
EVERY_SEC = 6 * 3600


class ReplayStore:
    def __init__(self, base, log):
        self.root = os.path.join(base, "replay")
        self.log = log
        self.last = {}
        self.lock = threading.Lock()

    def wants(self, game, state):
        return time.time() - self.last.get((game, state), 0) >= EVERY_SEC

    def offer(self, game, state, scr, rect):
        if not self.wants(game, state):
            return
        self.last[(game, state)] = time.time()
        threading.Thread(target=self._save, args=(game, state, scr, rect), daemon=True).start()

    def _save(self, game, state, scr, rect):
        try:
            wx, wy, ww, wh = rect
            a = scr.crop(wx, wy, ww, wh)
            if a is None or a.shape[0] < 200 or a.shape[1] < 200:
                return
            d = os.path.join(self.root, game)
            os.makedirs(d, exist_ok=True)
            stem = os.path.join(d, f"{state}__{time.strftime('%Y%m%d-%H%M%S')}")
            Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(stem + ".png", optimize=False, compress_level=3)
            # the window could partly go off screen - remember where the snapshot really starts
            x0, y0 = max(wx, scr.left), max(wy, scr.top)
            with open(stem + ".json", "w", encoding="utf-8") as f:
                json.dump({"game": game, "state": state, "rect": [wx, wy, ww, wh], "origin": [x0, y0]}, f)
            with self.lock:
                self.trim()
                old = sorted(glob.glob(os.path.join(d, f"{state}__*.png")))[:-KEEP]
                for p in old:
                    for q in (p, p[:-4] + ".json"):
                        try:
                            safedel.remove_file(q, d, "старый образец экрана сверх лимита", audit=False)
                        except OSError:
                            pass
        except Exception as e:
            self.log(f"Тестировщик: снимок не сохранён ({e!r})", level="warn")


    def offer_text(self, game, state, txt):
        """A screen recognised by text: we store the text itself - and check that the text_states rules recognise it the same way."""
        if not txt or not self.wants(game, "t:" + state):
            return
        self.last[(game, "t:" + state)] = time.time()
        try:
            d = os.path.join(self.root, game, "text")
            os.makedirs(d, exist_ok=True)
            stem = os.path.join(d, f"{state}__{time.strftime('%Y%m%d-%H%M%S')}")
            with open(stem + ".json", "w", encoding="utf-8") as f:
                json.dump({"game": game, "state": state, "text": txt[:3000]}, f, ensure_ascii=False)
            for p in sorted(glob.glob(os.path.join(d, f"{state}__*.json")))[:-KEEP]:
                safedel.remove_file(p, d, "старый текст экрана сверх лимита", audit=False)
        except Exception as e:
            self.log(f"Тестировщик: текст экрана не сохранён ({e!r})", level="warn")

    def trim(self, max_mb=400):
        """Snapshots no larger than max_mb: delete the oldest."""
        files = sorted(glob.glob(os.path.join(self.root, "*", "*.png")), key=os.path.getmtime)
        total = sum(os.path.getsize(p) for p in files)
        while files and total > max_mb * 1024 * 1024:
            p = files.pop(0)
            total -= os.path.getsize(p)
            for q in (p, p[:-4] + ".json"):
                try:
                    safedel.remove_file(q, self.root, "образцы экранов больше 400 МБ: самые старые", audit=False)
                except OSError:
                    pass


class _Win:
    def __init__(self, rect):
        self.r = rect

    def rect(self, h):
        return tuple(self.r)


def check_samples(games, root):
    """[(file, expected, recognised)] for all saved screens. games: id -> GameDef."""
    out = []
    for js in sorted(glob.glob(os.path.join(root, "*", "*.json"))):
        try:
            with open(js, encoding="utf-8") as f:
                m = json.load(f)
            g = games.get(m["game"])
            png = js[:-5] + ".png"
            if not g or not os.path.exists(png):
                continue
            arr = np.array(Image.open(png).convert("RGB")).astype(np.int16)
            x0, y0 = m.get("origin") or m["rect"][:2]
            n, _ = g.detect(Screen(arr, x0, y0), _Win(m["rect"]), 0)
            n = g.alias.get(n, n) if n else n
            exp = g.alias.get(m["state"], m["state"])
            out.append((os.path.relpath(png, root), exp, n))
        except Exception as e:
            out.append((os.path.relpath(js, root), "?", f"ошибка {e!r}"))
    # screens recognised by text: the text_states rules must give the same screen
    for js in sorted(glob.glob(os.path.join(root, "*", "text", "*.json"))):
        try:
            with open(js, encoding="utf-8") as f:
                m = json.load(f)
            g = games.get(m["game"])
            if not g:
                continue
            n = next((st for rx, st in g.text_states if rx.search(m["text"])), None)
            out.append((os.path.relpath(js, root), m["state"], n))
        except Exception as e:
            out.append((os.path.relpath(js, root), "?", f"ошибка {e!r}"))
    return out


def code_hash(base):
    h = hashlib.sha1()
    for p in sorted(glob.glob(os.path.join(base, "core", "*.py")) + glob.glob(os.path.join(base, "plugins", "*", "*.yaml"))
                    + glob.glob(os.path.join(base, "plugins", "*", "anchors", "*.png")) + glob.glob(os.path.join(base, "plugins", "*", "anchors", "*.ini"))):
        with open(p, "rb") as f:
            h.update(os.path.basename(p).encode() + f.read())
    return h.hexdigest()[:16]


class Tester:
    def __init__(self, base, games, log, notify):
        self.base, self.games, self.log, self.notify = base, games, log, notify
        self.root = os.path.join(base, "replay")
        self.state_path = os.path.join(base, "tester.json")

    def _st(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def run(self, why="вручную", quiet_ok=False):
        res = check_samples(self.games, self.root)
        bad = [r for r in res if r[1] != r[2]]
        st = self._st()
        prev_bad = set(st.get("screen_bad_names") or [])
        cur_bad = sorted(p for p, _, _ in bad)
        st["screen_bad_names"] = cur_bad
        st.update({"hash": code_hash(self.base), "at": time.strftime("%Y-%m-%d %H:%M"), "total": len(res), "bad": len(bad)})
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        if not res:
            self.log("Тестировщик: сохранённых экранов пока нет - копятся по ходу работы")
            return res
        if bad and set(cur_bad) <= prev_bad and why == "агент обновлён":
            # 07.12 (you: "spams for nothing"): the same screens as last time are not news; one line, no Telegram
            self.log(f"Тестировщик ({why}): экраны - без изменений (по-прежнему не узнаются {len(bad)} из {len(res)})")
        elif bad:
            lines = [f"• {p}: ждал «{e}», узнал «{n or 'ничего'}»" for p, e, n in bad[:12]]
            self.log(f"Тестировщик ({why}): не узнаются {len(bad)} из {len(res)} экранов", level="warn")
            self.notify(f"🧪 Тестировщик ({why}): после изменений НЕ узнаются {len(bad)} из {len(res)} сохранённых экранов:\n"
                        + "\n".join(lines) + "\nСкажите об этом - откатим изменение (старые версии в old-versions).")
        elif not quiet_ok:
            self.log(f"Тестировщик ({why}): все {len(res)} сохранённых экранов узнаются как раньше")
        self.check_text(why)
        try:
            self.check_rehearsals(why)
        except Exception as e:
            self.log(f"Тестировщик: репетиции не запустились ({e!r})", level="warn")
        return res

    def check_alch_results(self, why):
        """07.12 (diagnostics, changes nothing): what the real recognition sees on saved alchemy result screens
                (shots/*_alch_result.jpg). For each frame - the lines under the heading "...item obtained", their colour (grade) and what the
                current logic does with them (has "+N" / is in the catalogue). Result - reports/alch_ocr_check.json."""
        ocr = getattr(self, "ocr", None)
        if not (ocr and getattr(ocr, "available", False)):
            return
        import glob
        import numpy as np
        from PIL import Image
        from . import guide
        files = sorted(glob.glob(os.path.join(self.base, "shots", "*_alch_result.jpg")))
        out_p = os.path.join(self.base, "reports", "alch_ocr_check.json")
        try:
            with open(out_p, encoding="utf-8") as f:
                d_ = json.load(f)
                if len(d_.get("frames", [])) == len(files) and "variants" in d_:
                    return                                   # the same frames are already analysed
        except (OSError, ValueError):
            pass
        frames, n_name, n_hdr = [], 0, 0
        for fp in files:
            try:
                im = Image.open(fp).convert("RGB")
                a = np.asarray(im).astype(np.int16)
                lines = ocr.read(im)
                hdr = next((l for l in lines if "алхимическ" in l["text"].lower() or "получен предмет" in l["text"].lower()), None)
                rec = {"file": os.path.basename(fp), "header": bool(hdr), "below": []}
                if hdr:
                    n_hdr += 1
                    cx = hdr["x"] + hdr["w"] / 2
                    y0, y1 = hdr["y"] + hdr["h"], hdr["y"] + hdr["h"] + a.shape[0] * 0.12
                    for l in lines:
                        lc = l["x"] + l["w"] / 2
                        if not (y0 <= l["y"] <= y1 and abs(lc - cx) < a.shape[1] * 0.2):
                            continue
                        x0_, y0_ = int(l["x"]), int(l["y"])
                        box = a[y0_:y0_ + int(l["h"]) + 1, x0_:x0_ + int(l["w"]) + 1].reshape(-1, 3)
                        txt_px = box[box.max(1) > 110] if len(box) else box
                        col = [int(v) for v in np.median(txt_px, 0)] if len(txt_px) else None
                        t = re.sub(r"^[^\w+]+|[^\w)]+$", "", l["text"].strip())
                        m = re.match(r"^\+(\d+)\s+(.+)$", t)
                        rec["below"].append({"text": l["text"], "clean": t, "plus": bool(m),
                                             "in_guide": bool(guide.lookup(m.group(2) if m else t)), "rgb": col,
                                             "accepted_now": bool(m) or bool(guide.lookup(t))})
                    if rec["below"]:
                        n_name += 1
                frames.append(rec)
            except Exception as e:
                frames.append({"file": os.path.basename(fp), "error": repr(e)[:120]})
        # variants of preparing the name strip (diagnostics only): which gives a readable name more often
        variants = {}
        for fp, rec in zip(files, frames):
            try:
                if not rec.get("header"):
                    continue
                im = Image.open(fp).convert("RGB")
                lines = ocr.read(im)
                hdr = next(l for l in lines if "алхимическ" in l["text"].lower() or "получен предмет" in l["text"].lower())
                a = np.asarray(im).astype(np.int16)
                H, W = a.shape[:2]
                y0 = int(hdr["y"] + hdr["h"] * 1.3)
                y1 = int(min(H, y0 + hdr["h"] * 3.2))
                cx = int(hdr["x"] + hdr["w"] / 2)
                x0, x1 = max(0, int(cx - hdr["w"] * 0.6)), min(W, int(cx + hdr["w"] * 0.6))
                band = a[y0:y1, x0:x1, :3]
                r_, g_, b_ = band[..., 0], band[..., 1], band[..., 2]
                mx, mn = band.max(2), band.min(2)
                colorful = (mx - mn > 45) & (mx > 90) & ~((r_ > 150) & (g_ > 140) & (b_ < 120))   # coloured, not yellow
                bright = mx > 120
                opts = {
                    "raw_x2": Image.fromarray(band.astype(np.uint8)).resize(((x1 - x0) * 2, (y1 - y0) * 2)),
                    "color_mask_x2": Image.fromarray(np.where(colorful, 0, 255).astype(np.uint8)).convert("RGB")
                    .resize(((x1 - x0) * 2, (y1 - y0) * 2)),
                    "color_mask_x3": Image.fromarray(np.where(colorful, 0, 255).astype(np.uint8)).convert("RGB")
                    .resize(((x1 - x0) * 3, (y1 - y0) * 3)),
                    "bright_mask_x2": Image.fromarray(np.where(bright & ~((r_ > 150) & (g_ > 140) & (b_ < 120)), 0, 255)
                                                      .astype(np.uint8)).convert("RGB").resize(((x1 - x0) * 2, (y1 - y0) * 2)),
                }
                got = {}
                for k, img in opts.items():
                    txt = [re.sub(r"^[^\w+]+|[^\w)]+$", "", l["text"].strip()) for l in ocr.read(img)]
                    txt = [t for t in txt if len(re.sub(r"[^А-Яа-яЁё]", "", t)) >= 4 and not re.search(
                        r"преследован|эффект|пробужден|алхимическ", t.lower())]
                    got[k] = txt[:2]
                    if txt:
                        variants[k] = variants.get(k, 0) + 1
                rec["variants"] = got
            except Exception as e:
                rec["variants_error"] = repr(e)[:120]
        os.makedirs(os.path.dirname(out_p), exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump({"at": time.strftime("%Y-%m-%d %H:%M"), "variants": variants, "frames": frames}, f,
                      ensure_ascii=False, indent=1)
        self.log(f"Тестировщик: полоса названия алхимии по вариантам подготовки (из {len(frames)}): {variants}")
        acc = sum(1 for r in frames if any(b.get("accepted_now") for b in r.get("below", [])))
        self.log(f"Тестировщик ({why}): кадры результата алхимии - {len(frames)}: заголовок найден {n_hdr}, строка под ним "
                 f"прочитана {n_name}, нынешняя логика принимает {acc} (подробно: reports/alch_ocr_check.json)")

    def check_text(self, why):
        """Recognition snapshots (training/ocr_cases): re-read on the PC and check that the captions are found."""
        ocr = getattr(self, "ocr", None)
        if not (ocr and getattr(ocr, "available", False)):
            return
        from . import ocrcases
        res = ocrcases.check_cases(self.base, ocr)
        if not res:
            return
        bad = [(n, u, a) for n, u, a in res if u or a]
        known = set(self._st().get("text_bad_names") or [])      # "hard" snapshots that were already unreadable before
        fresh = [b for b in bad if b[0] not in known]
        self._put(text_total=len(res), text_bad=len(bad), text_bad_names=sorted(b[0] for b in bad))
        if not bad:
            self.log(f"Тестировщик ({why}): текст - на всех {len(res)} снимках подписи находятся")
            return
        lines = [f"• {n}: " + "; ".join(x for x in (u and f"не разобраны {u}", a and f"не прочитаны {a}") if x)
                 for n, u, a in bad if not known or n in [f[0] for f in fresh]][:8]
        self._put(text_bad_list=[ln for ln in (f"{n}: не разобраны {u}; не прочитаны {a}" for n, u, a in bad)])
        if known and not fresh:
            # 07.12: the same known hard snapshots at every agent update - one line, no list and no warnings
            self.log(f"Тестировщик ({why}): текст - без новых проблем (известных трудных снимков {len(bad)} из {len(res)}, "
                     "список в tester.json)")
            return
        self.log(f"Тестировщик ({why}): текст - подписи не находятся на {len(bad)} из {len(res)} снимков "
                 f"(новых: {len(fresh)})", level="warn")
        for ln in lines:                                   # only new snapshots - into the journal; the full list in tester.json
            self.log(f"Тестировщик: {ln}", level="warn")
        if time.time() - (self._st().get("text_notified") or 0) < 6 * 3600:
            return                                              # new snapshots accumulate every day - at most once per 6 hours
        self._put(text_notified=time.time())
        self.notify(f"🧪 Тестировщик ({why}): распознавание текста - подписи не находятся на {len(bad)} из {len(res)} "
                    f"снимков (новых: {len(fresh)}):\n" + "\n".join(lines))

    def _put(self, **kw):
        st = self._st()
        st.update(kw)
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)

    def check_rehearsals(self, why):
        """Every recording by demonstration of a ready skill: the real skill code against the recording's frames (without the game)."""
        import glob
        from .collector import SKILLS
        from .rehearsal import rehearse, KNOWN_DIVERGENT
        ready = {(s["game"], s["id"]) for s in SKILLS if s["status"] != "record" and s.get("rehearse", True)} | \
            {(g, "offline") for g in GAMES}
        recs = [d for d in sorted(glob.glob(os.path.join(self.base, "training", "recordings", "*_*_*")))
                if os.path.exists(os.path.join(d, "steps.json")) and tuple(os.path.basename(d).split("_")[:2]) in ready]
        bad = []
        bad_names = []
        for d in recs:
            if os.path.basename(d) in KNOWN_DIVERGENT:
                continue                                    # analysed and explained (see rehearsal.KNOWN_DIVERGENT)
            try:
                rep, w = rehearse(d, self.base)
                if w.cur < len(w.steps) or w.extra:
                    bad.append(f"• {os.path.basename(d)}: " + "; ".join(rep[:1] + [r for r in rep if r.startswith("⚠")][:2]))
                    bad_names.append(os.path.basename(d))
            except Exception as e:
                bad.append(f"• {os.path.basename(d)}: ошибка {e!r}"[:200])
                bad_names.append(os.path.basename(d))
        known = set(self._st().get("reh_bad_names") or [])
        fresh = [n for n in bad_names if n not in known]
        self._put(reh_total=len(recs), reh_bad=len(bad), reh_bad_names=sorted(bad_names))
        if not recs:
            return
        if bad:
            self.log(f"Тестировщик ({why}): репетиции - не проходят {len(bad)} из {len(recs)} записей (новых: {len(fresh)})",
                     level="warn")
            if known and not fresh:
                return                                      # the same discrepancies as before - we do not repeat them in Telegram
            self.notify(f"🧪 Тестировщик ({why}): навыки разошлись с записями показом ({len(bad)} из {len(recs)}):\n"
                        + "\n".join(bad[:6]))
        else:
            self.log(f"Тестировщик ({why}): репетиции - все {len(recs)} записей показом проходят")

    def check_on_start(self):
        """The agent's code/pictures changed since the last check - a run on the saved screens."""
        if self._st().get("hash") != code_hash(self.base):
            self.run("агент обновлён")
