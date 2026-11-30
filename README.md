# Game Autofarm Agent

A background Windows agent that keeps several game clients (RF Online, Vampir, Lineage2M) running
unattended: it launches them through their launchers, recovers crashed clients, collects rewards,
reads in-game currency and reports to a companion web app and Telegram.

The games expose no API, so everything is driven through the screen: window capture, template/anchor
matching, Windows OCR and hand-made digit templates, plus synthetic mouse input with a human-like rhythm.

> Personal automation project, shared as an engineering portfolio piece. Check each game's terms of
> service before running anything like this yourself.

## Highlights

- **Vision without APIs** - screen "anchors" (declared per game in `v3/games/*.yaml`), OCR, and
  per-game digit readers. Every reading is verified by an independent signal, not by repeating the same read.
- **Safety first** - paid or irreversible actions run only through whitelisted scenarios, in a
  *learning mode* that asks for confirmation in the app; suspicious values (a sudden drop of an
  in-game balance) are held until a second run confirms them.
- **Local AI agents with trust levels** - an Ollama model proposes actions as strict JSON from a
  whitelist; trust is `off / watch / suggest / auto`, and approved decisions become memory.
- **Operability** - run "film" (frames of every run), timing breakdown, run history with comparison,
  Telegram digest with de-duplication, deferred self-update with rollback, a tray menu.
- **Tests from real failures** - every production incident becomes a screenshot fixture and a test;
  skills are rehearsed against recorded demonstrations without launching a game.
- **Written-down lessons** - `v3/LESSONS.md` holds the rules learned from incidents, and
  `v3/tests/test_lessons.py` enforces the checkable ones.

## Architecture (agent v3)

```mermaid
flowchart LR
    Tray[Tray / app commands] --> Agent[agent.py: job queue, smart scheduler]
    Agent --> Launchers[launchers: start & recover clients]
    Agent --> Collector[collector: reward skills per game]
    Agent --> Cycle[cycle: diamonds / state reading]
    Collector --> Vision[vision + OCR + digit templates]
    Cycle --> Vision
    Vision --> Win[window capture & input]
    Agent --> Team[team: tester, scout, analyst, AI operator]
    Agent --> App[(Tracker app API)]
    Agent --> TG[Telegram]
```

Repository layout:

| Path | Purpose |
|---|---|
| `v3/agent.py`, `v3/core/` | agent, scheduler, collector, readers, deploy, helpers |
| `v3/games/*.yaml` | declarative per-game screens and click scripts |
| `v3/anchors/` | small reference images of game screens |
| `v3/tests/` | unit tests, screenshot fixtures, rehearsals of recorded skills |
| `v3/devtools/`, `v3/tools/` | rehearsal / replay / safe-patch helpers |
| `v3/FEATURES.md`, `v3/LESSONS.md` | feature map and rules learned from incidents |

The companion tracker (Node backend + web UI + database) lives in its own repository.

## Setup

1. Copy `v3/config.example.ini` to `v3/config.ini`, `settings.example.ini` to `settings.ini`,
   `diamonds.example.txt` to `diamonds.txt`, and fill in your own values (never commit them -
   they are in `.gitignore`).
2. Run `v3/install_v3.bat` (Python 3.12, dependencies from `v3/requirements.txt`).
3. Tests: `python -m pytest -q v3/tests` (pixel-level tests need only Pillow/NumPy; OCR-dependent
   ones need Windows).

## Status

License: MIT.

Working in daily use on a personal PC. Ongoing hardening: shared reader/click primitives, atomic state
storage, a typed exception hierarchy, and splitting the collector per game.
