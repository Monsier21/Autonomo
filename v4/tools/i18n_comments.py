"""Dev tool: extract Russian comments/docstrings from .py files and apply their translations in place.
usage: i18n_comments.py extract OUT.json FILE...   |   i18n_comments.py apply IN.json
Only comments and docstrings are touched (never other strings); positions come from tokenize, so code is not altered."""
import ast
import io
import json
import re
import sys
import tokenize

CYR = re.compile("[а-яёА-ЯЁұҰ]")


def items(path):
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    docs = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant) \
                and isinstance(n.body[0].value.value, str):
            docs.add((n.body[0].value.lineno, n.body[0].value.col_offset))
    out = []
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        if t.type == tokenize.COMMENT and CYR.search(t.string):
            out.append({"id": f"{path}:{t.start[0]}:{t.start[1]}", "kind": "c", "text": t.string.lstrip("#").strip()})
        elif t.type == tokenize.STRING and t.start in docs and CYR.search(t.string):
            inner = t.string.lstrip("rRbBuU")
            q = inner[:3] if inner[:3] in ('"""', "'''") else inner[:1]
            out.append({"id": f"{path}:{t.start[0]}:{t.start[1]}", "kind": "d", "text": inner[len(q):-len(q)]})
    return out


def apply(path, tr):
    """Replace comments/docstrings (still Russian) by their translations; the file is written only if the result compiles."""
    src = open(path, encoding="utf-8").read()
    lines = src.split("\n")
    toks = []
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        key = f"{path}:{t.start[0]}:{t.start[1]}"
        if key in tr and t.type in (tokenize.COMMENT, tokenize.STRING) and CYR.search(t.string):
            toks.append((t, tr[key]))
    for t, new in sorted(toks, key=lambda x: x[0].start, reverse=True):
        (r1, c1), (r2, c2) = t.start, t.end
        if t.type == tokenize.COMMENT:
            lead = t.string[:len(t.string) - len(t.string.lstrip("#"))]
            repl = lead + " " + new.strip()
        else:
            inner = t.string.lstrip("rRbBuU")
            q = inner[:3] if inner[:3] in ('"""', "\'\'\'") else '"""'
            parts = new.split("\n")
            ind = " " * c1
            body = parts[0] + "".join("\n" + (ind + p if (p.strip() or i == len(parts) - 2) else "") for i, p in enumerate(parts[1:]))
            repl = q + body + q
            assert len(repl.split("\n")) == r2 - r1 + 1, f"{path}:{r1}: line count changed (keep the same number of newline marks)"
        before, after = lines[r1 - 1][:c1], lines[r2 - 1][c2:]
        lines[r1 - 1:r2] = (before + repl + after).split("\n")
    out = "\n".join(lines)
    compile(out, path, "exec")
    open(path, "w", encoding="utf-8", newline="").write(out)


if __name__ == "__main__":
    if sys.argv[1] == "extract":
        allx = []
        for f in sys.argv[3:]:
            allx += items(f)
        json.dump(allx, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        print(len(allx), "items")
    elif sys.argv[1] == "show":          # show ALL.json A B -> "N|kind|text" (newline shown as ⏎)
        d = json.load(open(sys.argv[2], encoding="utf-8"))
        for i in range(int(sys.argv[3]), min(int(sys.argv[4]), len(d))):
            print(f"{i}|{d[i]['kind']}|" + d[i]["text"].replace("\n", "⏎"))
    elif sys.argv[1] == "put":           # put ALL.json LINES.txt: lines "N|translation" -> applied in place
        d = json.load(open(sys.argv[2], encoding="utf-8"))
        tr, bad = {}, 0
        for ln in open(sys.argv[3], encoding="utf-8").read().split("\n"):
            if "|" in ln:
                n, t = ln.split("|", 1)
                if n.strip().isdigit() and int(n) < len(d):
                    tr[d[int(n)]["id"]] = t.replace("⏎", "\n")
        by = {}
        for k in tr:
            by.setdefault(k.rsplit(":", 2)[0], {})[k] = tr[k]
        for f, dd in by.items():
            apply(f, dd)
        print("applied", len(tr))
    else:
        data = json.load(open(sys.argv[2], encoding="utf-8"))
        tr = {k: v for k, v in data.items()}
        by = {}
        for k in tr:
            by.setdefault(k.rsplit(":", 2)[0], {})[k] = tr[k]
        for f, d in by.items():
            apply(f, d)
        print("applied", len(tr))
