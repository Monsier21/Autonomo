"""Move user-facing messages (log/say/notify calls) into the message catalog, in batches.

  python3 tools/i18n_msgs.py extract OUT.json FILE...      find calls whose message is a Russian string / f-string
  python3 tools/i18n_msgs.py show OUT.json A B            print "N|template|params" for items A..B-1
  python3 tools/i18n_msgs.py put OUT.json LINES.txt       lines "N|english template": writes ru/en catalog entries and
                                                          rewrites the call to T("id", name=expr...). Russian output stays byte-identical.
Only calls whose message argument is a plain string or an f-string are handled; concatenations are listed as skipped."""
import ast
import json
import os
import re
import string
import sys

CALLERS = {"log", "say", "notify"}
CYR = re.compile("[а-яёА-ЯЁ]")


def _area(path):
    p = path.replace("\\", "/")
    if p.startswith("plugins/"):
        parts = p.split("/")
        return "/".join(parts[:-1]), ".".join(parts[1:-1] + [os.path.splitext(parts[-1])[0]])
    return "autonomo", os.path.splitext(os.path.basename(p))[0]


def _name(node, used):
    if isinstance(node, ast.Name):
        n = node.id
    elif isinstance(node, ast.Attribute):
        n = node.attr
    else:
        n = "v"
    n = re.sub(r"\W", "_", n).strip("_") or "v"
    base, i = n, 1
    while n in used:
        i += 1
        n = f"{base}{i}"
    return n


def template(js):
    """JoinedStr/Constant -> (template, [(param, source)]) or None if not representable."""
    if isinstance(js, ast.Constant):
        return js.value.replace("{", "{{").replace("}", "}}"), []
    parts, params, seen = [], [], {}
    for v in js.values:
        if isinstance(v, ast.Constant):
            parts.append(v.value.replace("{", "{{").replace("}", "}}"))
        elif isinstance(v, ast.FormattedValue):
            src = ast.unparse(v.value)
            if src not in seen:
                seen[src] = _name(v.value, {p for p, _ in params})
                params.append((seen[src], src))
            spec = ""
            if v.format_spec is not None:
                if not all(isinstance(x, ast.Constant) for x in v.format_spec.values):
                    return None
                spec = ":" + "".join(x.value for x in v.format_spec.values)
            conv = {-1: "", 115: "!s", 114: "!r", 97: "!a"}[v.conversion]
            parts.append("{" + seen[src] + conv + spec + "}")
        else:
            return None
    return "".join(parts), params


def extract(files):
    items = []
    for f in files:
        src = open(f, encoding="utf-8").read()
        lines = src.split("\n")
        for n in ast.walk(ast.parse(src)):
            if not isinstance(n, ast.Call):
                continue
            fn = n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else None
            if fn not in CALLERS:
                continue
            arg = next((a for a in n.args if isinstance(a, (ast.Constant, ast.JoinedStr))
                        and CYR.search(ast.unparse(a))), None)
            if arg is None:
                bad = next((a for a in n.args if CYR.search(ast.unparse(a))), None)
                if bad is not None:
                    items.append({"file": f, "line": bad.lineno, "col": bad.col_offset, "eline": bad.end_lineno,
                                  "ecol": bad.end_col_offset, "skip": "complex", "src": ast.unparse(bad)})
                continue
            if isinstance(arg, ast.Constant) and not isinstance(arg.value, str):
                continue
            t = template(arg)
            if t is None:
                items.append({"file": f, "line": n.lineno, "skip": "format spec"})
                continue
            items.append({"file": f, "line": arg.lineno, "col": arg.col_offset, "eline": arg.end_lineno, "ecol": arg.end_col_offset,
                          "tpl": t[0], "params": t[1], "kind": fn})
    items = [dict(i, n=k) for k, i in enumerate(items)]
    return items


def slug(en):
    w = re.sub(r"[^a-z0-9 ]", " ", re.sub(r"\{[^}]*\}", " ", en.lower())).split()
    return "_".join(w[:5])[:40] or "msg"


def _yaml_str(s):
    return json.dumps(s, ensure_ascii=False)


def _chars(line, byte_col):
    return len(line.encode("utf-8")[:byte_col].decode("utf-8"))


def put(items, lines):
    import yaml
    # events.classify at migration time: codes the old wording carried (so analysts keep working in every language)
    sys.path.insert(0, os.getcwd())
    from autonomo.platform import events
    by = {}
    for ln in lines:
        if not ln.strip():
            continue
        k, en = ln.split("|", 1)
        by.setdefault(items[int(k)]["file"], []).append((items[int(k)], en.replace("⏎", "\n")))
    for f, lst in by.items():
        catdir, prefix = _area(f)
        cdir = os.path.join(catdir, "locales")
        os.makedirs(cdir, exist_ok=True)
        cats = {}
        for lang in ("ru", "en"):
            p = os.path.join(cdir, lang + ".yaml")
            cats[lang] = (p, yaml.safe_load(open(p, encoding="utf-8")) if os.path.exists(p) else {}) or {}
        src = open(f, encoding="utf-8").read().split("\n")
        edits = []
        for it, en in lst:
            ru = it["tpl"]
            names = [p for p, _ in it["params"]]
            for tpl in (ru, en):                           # same parameters in both languages
                got = {x[1] for x in string.Formatter().parse(tpl) if x[1]}
                assert got <= set(names), (it["n"], got, names)
            mid = f"{prefix}.{slug(en)}"
            id_, i = mid, 1
            while id_ in cats["ru"] and cats["ru"][id_] != ru:
                i += 1
                id_ = f"{mid}_{i}"
            sample = ru
            for nm in names:
                sample = sample.replace("{" + nm, "{" + nm)
            probe = re.sub(r"\{[^}]*\}", "1", ru.replace("{{", "(").replace("}}", ")"))
            codes, gparams = events.classify(probe)
            need = set(gparams) - set(names)
            if need:
                print(f"RENAME PARAMS item {it['n']} ({f}:{it['line']}): needs {sorted(need)}, has {names}")
            ent = ru if not codes else {"t": ru, "codes": codes}
            cats["ru"][1][id_] = ent
            cats["en"][1][id_] = en
            args = ", ".join(f"{p}={s}" for p, s in it["params"])
            new = f'T("{id_}"' + (", " + args if args else "") + ")"
            edits.append((it["line"], it["col"], it["eline"], it["ecol"], new))
        for l1, c1, l2, c2, new in sorted(edits, reverse=True):
            a, b = _chars(src[l1 - 1], c1), _chars(src[l2 - 1], c2)
            src[l1 - 1:l2] = [src[l1 - 1][:a] + new + src[l2 - 1][b:]]
        text = "\n".join(src)
        if "from autonomo.i18n import T" not in text:
            tree = ast.parse(text)
            first = next((n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom)) and not (
                isinstance(n, ast.ImportFrom) and n.module == "__future__")), None)
            at = (first.lineno - 1) if first else 0
            tl = text.split("\n")
            tl.insert(at, "from autonomo.i18n import T  # noqa: E402")
            text = "\n".join(tl)
        compile(text, f, "exec")
        for lang in ("ru", "en"):
            p, d = cats[lang]
            with open(p, "w", encoding="utf-8") as fh:
                for k in sorted(d):
                    v = d[k]
                    if isinstance(v, dict):
                        fh.write(f"{k}: {{t: {_yaml_str(v['t'])}, codes: {json.dumps(v['codes'])}}}\n")
                    else:
                        fh.write(f"{k}: {_yaml_str(v)}\n")
        open(f, "w", encoding="utf-8", newline="").write(text)
    print("applied", sum(len(v) for v in by.values()))


def mput(items, lines):
    """Manual migration of complex messages. Lines:
         N|ID|RU template|EN template|kwargs      replace item N's message argument by T("ID", kwargs); writes the catalog entries
         +|ID|RU template|EN template             catalog entry only (a sub-message used inside kwargs)
         N|!|python expression   replace the message argument by an expression (sub-messages come from + lines)
         N|=|kwargs                               item N is already T("id", ...) with Russian literals: replace the whole call's kwargs
       The catalog area follows the file of the previous N line (a `+` line goes to the area of the next N line)."""
    import yaml
    sys.path.insert(0, os.getcwd())
    from autonomo.platform import events
    pend, work = [], []
    for ln in lines:
        if not ln.strip() or ln.startswith("#"):
            continue
        head = ln.split("|", 2)
        parts = ln.split("|", 2 if (head[0] != "+" and head[1] in ("=", "!")) else 3 if head[0] == "+" else 4)
        if parts[0] == "+":
            pend.append(parts[1:4])
            continue
        work.append((int(parts[0]), parts[1:], pend))
        pend = []
    byfile = {}
    for n, parts, subs in work:
        byfile.setdefault(items[n]["file"], []).append((items[n], parts, subs))
    for f, lst in byfile.items():
        catdir, _ = _area(f)
        cdir = os.path.join(catdir, "locales")
        os.makedirs(cdir, exist_ok=True)
        cats = {}
        for lang in ("ru", "en"):
            p = os.path.join(cdir, lang + ".yaml")
            cats[lang] = (p, yaml.safe_load(open(p, encoding="utf-8")) if os.path.exists(p) else {}) or {}

        def add(id_, ru, en):
            probe = re.sub(r"\{[^}]*\}", "1", ru.replace("{{", "(").replace("}}", ")"))
            codes, _ = events.classify(probe)
            cats["ru"][1][id_] = ru if not codes else {"t": ru, "codes": codes}
            cats["en"][1][id_] = en
            for tpl in (ru, en):
                string.Formatter().parse(tpl)
        src = open(f, encoding="utf-8").read().split("\n")
        edits = []
        for it, parts, subs in lst:
            for sid, sru, sen in subs:
                add(sid, sru.replace("⏎", "\n"), sen.replace("⏎", "\n"))
            if parts[0] == "!":
                new = parts[1]
            elif parts[0] == "=":
                new = it["src"]
                m = re.match(r"T\((['\"][^'\"]+['\"])", new)
                new = f"T({m.group(1)}, {parts[1]})"
            else:
                id_, ru, en, kw = parts[0], parts[1], parts[2], parts[3] if len(parts) > 3 else ""
                add(id_, ru.replace("⏎", "\n"), en.replace("⏎", "\n"))
                new = f'T("{id_}"' + (", " + kw if kw.strip() else "") + ")"
            edits.append((it["line"], it["col"], it["eline"], it["ecol"], new))
        for l1, c1, l2, c2, new in sorted(edits, reverse=True):
            a, b = _chars(src[l1 - 1], c1), _chars(src[l2 - 1], c2)
            src[l1 - 1:l2] = [src[l1 - 1][:a] + new + src[l2 - 1][b:]]
        text = "\n".join(src)
        if "from autonomo.i18n import T" not in text:
            tree = ast.parse(text)
            first = next((n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom)) and not (
                isinstance(n, ast.ImportFrom) and n.module == "__future__")), None)
            tl = text.split("\n")
            tl.insert((first.lineno - 1) if first else 0, "from autonomo.i18n import T  # noqa: E402")
            text = "\n".join(tl)
        compile(text, f, "exec")
        for lang in ("ru", "en"):
            p, d = cats[lang]
            with open(p, "w", encoding="utf-8") as fh:
                for k in sorted(d):
                    v = d[k]
                    if isinstance(v, dict):
                        fh.write(f"{k}: {{t: {_yaml_str(v['t'])}, codes: {json.dumps(v['codes'])}}}\n")
                    else:
                        fh.write(f"{k}: {_yaml_str(v)}\n")
        open(f, "w", encoding="utf-8", newline="").write(text)
    print("applied", sum(len(v) for v in byfile.values()))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "extract":
        its = extract(sys.argv[3:])
        json.dump(its, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        print(len(its), "items,", sum(1 for i in its if "skip" in i), "skipped")
    elif cmd == "show":
        its = json.load(open(sys.argv[2], encoding="utf-8"))
        for i in its[int(sys.argv[3]):int(sys.argv[4])]:
            if "skip" in i:
                continue
            print(f"{i['n']}|{i['tpl'].replace(chr(10), '⏎')}|" + ",".join(p for p, _ in i["params"]))
    elif cmd == "mshow":                 # complex items: full source of the message argument
        its = json.load(open(sys.argv[2], encoding="utf-8"))
        for i in its[int(sys.argv[3]):int(sys.argv[4])]:
            if i.get("skip") == "complex":
                print(f"{i['n']}|{i['file']}:{i['line']}|{i['src']}")
    elif cmd == "mput":
        its = json.load(open(sys.argv[2], encoding="utf-8"))
        mput(its, open(sys.argv[3], encoding="utf-8").read().split("\n"))
    elif cmd == "put":
        its = json.load(open(sys.argv[2], encoding="utf-8"))
        put(its, open(sys.argv[3], encoding="utf-8").read().split("\n"))
