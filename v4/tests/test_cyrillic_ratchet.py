"""Final guard: Russian string literals in source code may only shrink.

Game-UI words for OCR are legitimate data; everything user-facing goes through
the catalog. The per-file baseline can only go down: when you remove literals,
lower the number (or delete the entry); a new file starts at zero.
"""
import io, json, os, re, subprocess, tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CY = re.compile("[а-яА-ЯёЁ]")


def _count(path):
    src = open(os.path.join(ROOT, path), encoding="utf-8", errors="ignore").read()
    lines = set()
    try:
        for t in tokenize.generate_tokens(io.StringIO(src).readline):
            if t.type == tokenize.STRING and CY.search(t.string):
                lines.add(t.start[0])
    except Exception:
        pass
    return len(lines)


def test_cyrillic_literals_never_grow():
    base = json.load(open(os.path.join(ROOT, "tests", "cyrillic_baseline.json")))
    files = subprocess.check_output(["git", "ls-files", "*.py"], cwd=ROOT, text=True).split()
    grew = []
    for f in files:
        if f.startswith("tests/") or "/locales/" in f:
            continue
        n = _count(f)
        if n > base.get(f, 0):
            grew.append(f"{f}: {n} > baseline {base.get(f, 0)}")
    assert not grew, "new Russian literals in code (use T()):\n" + "\n".join(grew)
