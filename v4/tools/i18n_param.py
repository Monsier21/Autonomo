"""Rename a parameter of a catalog message everywhere: python3 tools/i18n_param.py ID OLD NEW  (catalogs + the T() calls)."""
import glob
import re
import sys

mid, old, new = sys.argv[1:4]
for f in glob.glob("**/locales/*.yaml", recursive=True):
    s = open(f, encoding="utf-8").read()
    out, n = [], 0
    for ln in s.split("\n"):
        if ln.startswith(mid + ":"):
            ln2 = re.sub(r"\{" + re.escape(old) + r"([!:}])", "{" + new + r"\1", ln)
            n += ln2 != ln
            ln = ln2
        out.append(ln)
    if n:
        open(f, "w", encoding="utf-8").write("\n".join(out))
        print("catalog", f)
for f in glob.glob("**/*.py", recursive=True):
    s = open(f, encoding="utf-8").read()
    s2 = re.sub(r'(T\("' + re.escape(mid) + r'"[^\n]*?)\b' + re.escape(old) + r"=", r"\1" + new + "=", s)
    if s2 != s:
        open(f, "w", encoding="utf-8").write(s2)
        print("call", f)
