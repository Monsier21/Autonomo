# Game Autofarm Agent

A background Windows agent that keeps several game clients (RF Online, Vampir, Lineage2M) running
unattended. It launches clients through their launchers, recovers closed or crashed windows, sends
idle characters into offline farming, collects rewards, reads in-game currency and reports to a
companion web app and Telegram.

The games expose no API, so everything is driven through the screen: window capture, anchor matching,
Windows OCR, hand-made digit templates, and synthetic mouse input with a human-like rhythm.

> Personal automation project, shared as an engineering portfolio piece. Check each game's terms of
> service before running anything like this yourself.

## What it does

- **Launch and recovery.** Starts clients from the Netmarble and Purple launchers, including single
  accounts chosen from the app, and restarts windows that fall out of the game.
- **Reward collection.** Per-game skills (mail, events, achievements, shops within allowed budgets),
  run by a smart queue that collects each account once per in-game day.
- **Offline farming.** Puts windows into offline mode, reads the remaining offline time from the
  game, and recommends the exact time to log off so the character lasts until the server refreshes
  the offline stock.
- **Currency readers.** Lineage2M and Vampir diamond counts. Vampir numbers are matched against
  font glyph templates, not only OCR, and every reading is checked by a second signal before it is sent.
- **Alchemy (Lineage2M).** Chooses ingredients by slot rules and an official item guide, and reports
  attempts and results per account to Telegram.
- **Safety.** Paid or irreversible actions run only through whitelisted scenarios. Suspicious values
  are held until a second run confirms them.
- **Local AI helpers with trust levels.** An Ollama model proposes actions as strict JSON from a
  whitelist. Trust is `off / watch / suggest / auto`.
- **Operability.** Run film (frames of every run), timing breakdown, run history with comparison,
  Telegram digest, deferred self-update with rollback, and a tray menu.
- **Tests from real failures.** Production incidents become screenshot fixtures and unit tests.

## Architecture (agent v3)

```mermaid
flowchart LR
    Tray[Tray / app commands] --> Agent[agent.py: job queue, scheduler]
    Agent --> Launch[launchers / cycle: start and recover clients]
    Agent --> Collect[collector + col_l2m / col_rf / col_vampir]
    Agent --> Offline[offline: idle farming and timers]
    Agent --> Read[diamonds, vdigits, guide: readings]
    Collect --> Vision[vision + OCR + templates]
    Read --> Vision
    Launch --> Vision
    Vision --> Win[window capture and input]
    Agent --> Team[team: tester, scout, analyst, AI operator]
    Agent --> Store[registry, crew, stock: state]
    Agent --> App[(Tracker app API)]
    Agent --> TG[Telegram]
```

Repository layout:

| Path | Purpose |
|---|---|
| `v3/agent.py` | agent entry point, job queue, tray, scheduler |
| `v3/core/` | launchers, cycle, collector and per-game skills, offline farming, readers, deploy, AI helpers |
| `v3/core/data/` | reference data shipped with the agent (item guide, Vampir digit templates) |
| `v3/games/*.yaml` | declarative per-game screens and click scripts |
| `v3/anchors/` | small reference images of game screens |
| `v3/tests/` | unit tests, screenshot fixtures, rehearsals of recorded skills |
| `v3/devtools/`, `v3/tools/` | rehearsal, replay, digit-template build and safe-patch helpers |
| `v3/FEATURES.md` | feature map |
| `v3/LESSONS.md` | rules learned from incidents; `v3/tests/test_lessons.py` checks the testable ones |

The companion tracker app (backend, web UI, database) is maintained separately and is not part of
this repository.

## Setup

1. Copy `v3/config.example.ini` to `v3/config.ini`, `settings.example.ini` to `settings.ini`, and
   `diamonds.example.txt` to `diamonds.txt`. Fill in your own values. Never commit them; they are
   listed in `.gitignore`.
2. Run `v3/install_v3.bat` (Python 3.12, dependencies from `v3/requirements.txt`).
3. Tests: `python -m pytest -q v3/tests`. Pixel-level tests need only Pillow and NumPy. OCR-dependent
   tests need Windows.

## Status

License: MIT.

In daily use on a personal PC. Ongoing work: making the per-game collector modules independent of
the shared collector, moving state into atomic storage, and tightening the reader and click
primitives shared by all games.
