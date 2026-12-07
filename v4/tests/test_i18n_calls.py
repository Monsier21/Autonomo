"""Static check of every T("id", **kw) call: the id exists and the kwargs match the template placeholders."""
import ast
import glob
import os
import re
import string

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = ("tests", "tools", "old-versions", "_to_delete", "app")


def _catalog():
    """id -> (ru template, en template) over autonomo/locales and plugins/*/locales."""
    out = {}
    dirs = [os.path.join(ROOT, "autonomo", "locales")] + glob.glob(os.path.join(ROOT, "plugins", "**", "locales"), recursive=True)
    for d in dirs:
        cats = {}
        for lang in ("ru", "en"):
            p = os.path.join(d, lang + ".yaml")
            cats[lang] = yaml.safe_load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        for k, v in cats["ru"].items():
            ru = v["t"] if isinstance(v, dict) else v
            en = cats["en"].get(k)
            out[k] = (ru, en["t"] if isinstance(en, dict) else en)
    return out


def _fields(tpl):
    return {f for _, f, _, _ in string.Formatter().parse(tpl) if f}


def _calls():
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = [d for d in dn if d not in SKIP and not d.startswith(".") and d != "__pycache__"]
        for f in fn:
            if not f.endswith(".py"):
                continue
            p = os.path.join(dp, f)
            try:
                tree = ast.parse(open(p, encoding="utf-8").read())
            except SyntaxError:
                continue
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "T" and n.args \
                        and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                    yield os.path.relpath(p, ROOT), n


def test_every_T_call_matches_its_template():
    cat = _catalog()
    bad = []
    for rel, n in _calls():
        mid = n.args[0].value
        if mid not in cat:
            bad.append(f"{rel}:{n.lineno} unknown id {mid}")
            continue
        if any(k.arg is None for k in n.keywords):
            continue  # **kwargs splat: cannot be checked statically
        given = {k.arg for k in n.keywords}
        for lang, tpl in zip(("ru", "en"), cat[mid]):
            if tpl is None:
                continue
            miss = _fields(tpl) - given
            if miss:
                bad.append(f"{rel}:{n.lineno} {mid} [{lang}] missing {sorted(miss)}")
    assert not bad, "\n".join(bad[:60])


def test_catalog_entries_are_used():
    cat = _catalog()
    used = {n.args[0].value for _, n in _calls()}
    # ids built dynamically (T("a" if x else "b") are Constants inside IfExp): collect every id-like literal too
    text = ""
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = [d for d in dn if d not in SKIP and not d.startswith(".") and d != "__pycache__"]
        for f in fn:
            if f.endswith(".py"):
                text += open(os.path.join(dp, f), encoding="utf-8").read()
    unused = [k for k in cat if k not in used and not re.search(r"[\"']" + re.escape(k) + r"[\"']", text)]
    assert not unused, unused[:40]
