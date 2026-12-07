# v4/app: copy of the app sources

Until v4 replaces v3 in production, the live app stays in `Desktop\game-tracker` and is edited ONLY there.
This folder is a one-way copy of sources (no `.env`, backups, `node_modules`, `.bak*`, `dist`, git history).
Update it with `python v4/tools/sync_app.py`. Never run docker compose from here while the old stack is running:
container names are the same, and the database volume is found by the project name `game-tracker`.

**Stage 5 note:** the sources here are being translated/localized (comments, UI via `t()`), so `v4/app` now diverges from `Desktop\game-tracker`. `sync_app.py` refuses to run without `--force`. Production keeps running the old copy until the Docker switch (app stage 2).
