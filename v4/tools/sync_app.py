"""One-way sync of app sources: Desktop/game-tracker -> v4/app (no secrets, backups, deps, .bak files)."""
import os
import shutil
import sys

if "--force" not in sys.argv:
    sys.exit("v4/app is now translated and diverges from Desktop/game-tracker; syncing would overwrite it. Use --force only if you mean it.")
sys.argv = [a for a in sys.argv if a != "--force"]
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.expanduser("~"), "Desktop", "game-tracker")
DST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
TOP = ["backend/src", "backend/package.json", "backend/package-lock.json", "backend/Dockerfile.dev",
       "frontend/src", "frontend/public", "frontend/index.html", "frontend/vite.config.js", "frontend/nginx.conf",
       "frontend/package.json", "frontend/package-lock.json", "frontend/Dockerfile.dev", "frontend/Dockerfile.prod",
       "db/init.sql", ".env.example", "backups/backup.sh", "README.md"]
SKIP = ("node_modules", "dist", "__pycache__")
KEEP_LOCAL = {"docker-compose.yml", "SYNC.md"}          # edited here (compose project name), never overwritten
# personal data in app sources is replaced while copying (the working folder keeps it as is)
REPLACE = {"запас Мұха в 07:11": "запас одного аккаунта в 07:11",
           "источник - ваше сообщение 01.12 со ссылкой": "источник - официальная страница"}


def files(path):
    if os.path.isfile(path):
        yield path
        return
    for root, dirs, fs in os.walk(path):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for f in fs:
            if ".bak" not in f and not f.endswith((".t1", ".sql")) or f == "init.sql":
                yield os.path.join(root, f)


def main():
    n = 0
    for t in TOP:
        p = os.path.join(SRC, t)
        if not os.path.exists(p):
            continue
        for f in files(p):
            rel = os.path.relpath(f, SRC)
            if rel in KEEP_LOCAL:
                continue
            d = os.path.join(DST, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(f, d)
            if d.endswith((".jsx", ".js")):
                with open(d, encoding="utf-8") as fh:
                    txt = fh.read()
                new = txt
                for a, b in REPLACE.items():
                    new = new.replace(a, b)
                if new != txt:
                    with open(d, "w", encoding="utf-8", newline="") as fh:
                        fh.write(new)
            n += 1
    print(f"copied {n} files to {DST}")


if __name__ == "__main__":
    main()
