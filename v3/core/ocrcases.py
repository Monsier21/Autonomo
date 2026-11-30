"""Снимки распознавания текста: случаи, где агент прочитал подписи не так («почт а» вместо «Почта»).

Сборщик сохраняет такой случай сам (картинка без сжатия + что прочитано + какие подписи ожидались) в
training/ocr_cases/. Тестировщик после каждого обновления агента заново распознаёт эти снимки на ПК (тем же
распознаванием Windows) и проверяет, что все ожидаемые подписи находятся. Тесты Claude проверяют то же по
сохранённому тексту (что разбор строк выдерживает такие разрывы)."""
import glob
import json
import os
import time

from . import safedel

KEEP = 30                                    # случаев на игру и вид


def root(base):
    return os.path.join(base, "training", "ocr_cases")


def nospace(lines):
    return "".join(w["t"] for _, ws in lines for w in ws).replace(" ", "")


def check_lines(lines, expect):
    """Подписи, которые на снимке ЕСТЬ (буквы подряд в тексте), но разбор их не находит; и которых нет вовсе."""
    from .collector import Collector
    txt = nospace(lines)
    found = {h[3] for h in Collector.phrase(lines, tuple(expect))}
    unmatched = [e for e in expect if e.replace(" ", "") in txt and e not in found]
    absent = [e for e in expect if e.replace(" ", "") not in txt]
    return unmatched, absent


def save_case(base, game, kind, img, lines, offset, expect, scale, why=""):
    """img - PIL картинка области (без сжатия), lines - прочитанное (экранные координаты), offset - левый верх области."""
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
    """На ПК: заново распознать каждый снимок и проверить подписи. [(случай, не разобраны, нет вовсе)]."""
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
