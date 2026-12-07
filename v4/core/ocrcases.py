"""Text recognition snapshots: cases where the agent read the captions wrongly ("почт а" instead of "Почта").

The Collector saves such a case itself (an uncompressed picture + what was read + which captions were expected) in
training/ocr_cases/. After each agent update the Tester recognises these snapshots again on the PC (with the same
Windows recognition) and checks that all expected captions are found. Claude's tests check the same on the
saved text (that line parsing survives such breaks)."""
import glob
import json
import os
import time

from . import safedel

KEEP = 30                                    # cases per game and kind


def root(base):
    return os.path.join(base, "training", "ocr_cases")


def nospace(lines):
    return "".join(w["t"] for _, ws in lines for w in ws).replace(" ", "")


def check_lines(lines, expect):
    """Captions that ARE on the snapshot (letters in a row in the text) but the parsing does not find them; and those that are not there at all."""
    from .collector import Collector
    txt = nospace(lines)
    found = {h[3] for h in Collector.phrase(lines, tuple(expect))}
    unmatched = [e for e in expect if e.replace(" ", "") in txt and e not in found]
    absent = [e for e in expect if e.replace(" ", "") not in txt]
    return unmatched, absent


def save_case(base, game, kind, img, lines, offset, expect, scale, why=""):
    """img - PIL picture of the area (uncompressed), lines - what was read (screen coordinates), offset - the top-left of the area."""
    d = root(base)
    os.makedirs(d, exist_ok=True)
    name = f"{game}_{kind}_{time.strftime('%Y%m%d_%H%M%S')}"
    img.save(os.path.join(d, name + ".png"))
    ox, oy = offset
    with open(os.path.join(d, name + ".json"), "w", encoding="utf-8") as f:
        json.dump({"game": game, "kind": kind, "scale": scale, "expect": list(expect), "why": why,
                   "lines": [[t, [[w["t"], int(w["x"] - ox), int(w["y"] - oy), int(w["w"]), int(w["h"])] for w in ws]]
                             for t, ws in lines]}, f, ensure_ascii=False)
    old = sorted(glob.glob(os.path.join(d, f"{game}_{kind}_*.json")))
    for j in old[:-KEEP]:
        for p in (j, j[:-5] + ".png"):
            try:
                safedel.remove_file(p, d, "старый случай OCR сверх лимита", audit=False)
            except OSError:
                pass
    return name


def load_cases(base):
    out = []
    for j in sorted(glob.glob(os.path.join(root(base), "*.json"))):
        try:
            d = json.load(open(j, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        d["lines"] = [(t, [dict(t=w[0], x=w[1], y=w[2], w=w[3], h=w[4]) for w in ws]) for t, ws in d["lines"]]
        d["png"] = j[:-5] + ".png"
        d["name"] = os.path.basename(j)[:-5]
        out.append(d)
    return out


def check_cases(base, ocr):
    """On the PC: re-recognise every snapshot and check the captions. [(case, not parsed, not found at all)]."""
    from PIL import Image
    from .collector import _n
    res = []
    for c in load_cases(base):
        try:
            img = Image.open(c["png"]).convert("RGB")
            lines = []
            for ln in ocr.read(img, c.get("scale") or 1):
                ws = [dict(t=_n(w["text"]), x=w["x"], y=w["y"], w=w["w"], h=w["h"]) for w in ln.get("words") or []]
                lines.append((_n(ln["text"]), ws))
        except Exception:
            continue
        un, ab = check_lines(lines, c["expect"])
        res.append((c["name"], un, ab))
    return res
