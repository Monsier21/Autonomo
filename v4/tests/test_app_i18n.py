"""App localization guards: catalogs agree, every tr() id exists, no Russian left in app sources outside the allow-list."""
import json
import os
import re

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
SRC = os.path.join(APP, "frontend", "src")
CY = re.compile("[А-Яа-яЁё]")
PH = re.compile(r"\{(\w+)\}")

# Russian that must stay: agent-supplied data keys compared/mapped by the UI, legacy journal text
ALLOW = {
    "frontend/src/pages/AgentPage.jsx": 5,   # SOURCES keys (run sources sent by the agent)
    "frontend/src/pages/TeamScheme.jsx": 1,  # watchdog status value 'готов'
    "backend/src/index.js": 1,               # legacy journal text filter 'по тексту'
}
SKIP_DIRS = {"node_modules", "dist", "locales", "data"}
EXT = (".js", ".jsx", ".css", ".html", ".sql", ".sh", ".yml", ".conf", ".webmanifest", ".md", ".json")


def _cats():
    ru = json.load(open(os.path.join(SRC, "locales", "ru.json"), encoding="utf-8"))
    en = json.load(open(os.path.join(SRC, "locales", "en.json"), encoding="utf-8"))
    return ru, en


def test_catalogs_agree():
    ru, en = _cats()
    assert set(ru) == set(en)
    bad = [k for k in ru if sorted(PH.findall(ru[k])) != sorted(PH.findall(en[k]))]
    assert not bad, bad


def test_every_tr_id_exists_and_none_unused():
    ru, _ = _cats()
    used = set()
    for root, dirs, files in os.walk(SRC):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith((".js", ".jsx")):
                used |= set(re.findall(r'\btr\("([^"]+)"', open(os.path.join(root, f), encoding="utf-8").read()))
    assert not [i for i in used if i not in ru], [i for i in used if i not in ru]
    unused = [k for k in ru if not k.startswith("srv.") and k not in used]
    assert not unused, unused


def test_no_russian_in_app_sources():
    left = {}
    for root, dirs, files in os.walk(APP):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and d != "backups"]
        for f in files:
            if not f.endswith(EXT) or f in ("package-lock.json", "announcements.json"):
                continue
            p = os.path.join(root, f)
            rel = os.path.relpath(p, APP).replace(os.sep, "/")
            n = sum(1 for ln in open(p, encoding="utf-8") if CY.search(ln))
            if n and n > ALLOW.get(rel, 0):
                left[rel] = n
    assert not left, left
