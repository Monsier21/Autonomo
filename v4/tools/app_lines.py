"""Translate comment parts of non-JS app files. Usage: app_lines.py APPDIR TRANSLATIONS (lines 'path:line|english body')."""
import sys, os, re

def rewrite(line, body, ext):
    m = line.find("/*") if ext == "css" else -1
    if ext == "css":
        if m >= 0:
            end = line.rstrip().endswith("*/")
            return line[:m] + "/* " + body + (" */" if end else "")
        end = line.rstrip().endswith("*/")  # continuation line of a block comment
        ind = line[:len(line) - len(line.lstrip())]
        return ind + body + (" */" if end else "")
    mark = "--" if (ext == "sql" or p.endswith(".js")) else "#"
    i = line.find(mark)
    return line[:i] + mark + " " + body

root, tr = sys.argv[1:3]
edits = {}
for ln in open(tr, encoding="utf-8").read().split("\n"):
    if not ln.strip():
        continue
    loc, body = ln.split("|", 1)
    p, n = loc.rsplit(":", 1)
    edits.setdefault(p, {})[int(n)] = body
for p, d in edits.items():
    f = os.path.join(root, p)
    lines = open(f, encoding="utf-8").read().split("\n")
    ext = {"css": "css", "sql": "sql"}.get(p.rsplit(".", 1)[-1], "hash")
    for n, body in d.items():
        lines[n - 1] = rewrite(lines[n - 1], body, ext)
    open(f, "w", encoding="utf-8").write("\n".join(lines))
print("ok", sum(len(d) for d in edits.values()))
