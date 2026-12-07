# Autonomo — architecture (approved 07.12.2026)

## Goals
1. A change to one game does not touch the other games or the platform.
2. A new game = a new plugin folder, the core does not change.
3. Not a single nick/mail/token in the code — everything is in the user's config.
4. Works for any user on any monitor (Windows).
5. Public, clear, without ban risks.

## Two repositories
- **Autonomo (public, GitHub, English):** the platform + the app + a demo plugin on a test application. Positioned as a window UI automation framework. No names or frames of real games.
- **Private (yours):** the L2M, RF, Vampir plugins, their anchors, frames, recordings. They connect to the platform by a path from the config.

## Structure
```
autonomo/
  platform/
    input/ vision/ ocr/ windows/ pace/   input, screen, recognition, windows, pace
    journal/        step journal, outcome checks, "Needs attention"
    gate/           training and approval: off / learning / auto / dry run
    runner/         queue, schedule, morning cycle, offline rules, "I'm playing", hang watchdog
    launchers/      launcher plugins (Purple, Netmarble...) — shared by several games
    services/       health, run_analyst, qa, notify, teach, scout
    integrations/   app API, Telegram
    deploy/         update and rollback (only when the tests of all games are green)
  plugins/demo/     a demo game on a test window (for the public repo and CI)
  app/              app 2.0 (Node + React + Postgres) — admin panel and settings
  config/           *.example.yaml
  docs/
data/<game>/        learned data (memory, item reference, recordings) — with the user, outside the repo
```
A game plugin (private repo): `game.py`, `skills/`, `screens.yaml`, `anchors/`, `tests/`, `fixtures/`, `services/` (its own helpers: for L2M — the Storekeeper, the shop TimeKeeper).

## Contracts
**GamePlugin:** `launcher`, `detect(screen)`, `wake/sleep(win)`, `read_currency(win)`, `offline_left(win)`, `skills()`, `news_sources()`.

**Skill:** `id`, `when(ctx)` → `run(ctx)` → `verify(ctx)` (mandatory). The platform itself provides: the step journal, approval of presses (gate), outcome checking, retry by a policy decision.

## The helper team → services
| Before | After |
|---|---|
| PC Watchdog, resources/video memory | services/health |
| Log Reader, run comparison, quality dashboard, profiler | services/run_analyst |
| Tester, Anchor Fixer | services/qa (+ the deploy gate) |
| Secretary | services/notify |
| Recording by demonstration, film, rehearsals | services/teach |
| Scout | services/scout (addresses come from the plugin) |
| Storekeeper, TimeKeeper | the L2M plugin |
| AI Operator | a switchable add-on, off by default |
| Predictor, second AI analysis, frame auto-labelling | remove |
| Database backup (WinRAR) | into the app |

## Any user's screen
- The agent sets the game window a fixed client-area size (e.g. 1280×720) — coordinates and anchors are the same on any monitor.
- Coordinates are in window fractions; anchors with scale adjustment; where possible — search by text.
- A first-run wizard: a check that key screens are recognised.
- Requirement: Windows 10/11 (Windows text recognition, window control).

## User config and data
- Accounts: game, nick, launcher + profile — in the app; sample `accounts.example.yaml`.
- Secrets (tokens, launcher mails): `.env` / the Windows credential store. Never in code or yaml.
- The app's admin panel: schedule, morning cycle, offline rules, smart queue, "I'm playing", video memory limit, priorities, skills per account, notifications. Everything has defaults.
- The app database: in the public repo — only the schema and demo data.
- Learned data: `data/<game>/`, the format version in the files; a migration script from v3.

## Messages and language

Every user-visible message is `T("id", **params)` (`autonomo/i18n.py`); text lives in `autonomo/locales/{ru,en}.yaml` and `plugins/*/locales`, language is `config.ini [ui] lang` (missing English falls back to Russian, `T` never raises). `T` returns a `Msg` carrying its id, event codes and parameters, so `Log` writes codes instead of wording and analysts never parse text (see `autonomo/platform/events.py`). Game recognition words and memory keys are data, not messages, and stay in the game's language.

The app does the same on its side: `tr(id, params)` over flat ru/en JSON catalogs, a RU/EN switch in the header, and `srv(text)` for server-supplied messages (the backend is English-only; catalogs hold the Russian versions under `srv.*`).

## Protection against breakage
- Tests for each game (reference frames + rehearsals); deploy is blocked if even one game fails.
- CI on GitHub: the platform + the demo plugin.
- The "no worse than v3" criterion: run time and the share of confirmed steps by the journal — no worse.

## Stages
1. Skeleton: platform/, contracts, gate, config, plugin loading. Moving the platform from v4 without changing behaviour.
2. L2M — a plugin (+ fixed window size, re-collecting anchors). Tests, rehearsals, a live v4 run.
3. RF — a plugin. 4. Vampir — a plugin.
5. Helper services under the new scheme.
6. App 2.0 in app/: settings admin panel, accounts, backup.
7. Public repo: English, demo plugin, README with a diagram, CI, disclaimer.
8. Autonomo (v4) — the main one, v3 — the fallback.

v3 keeps working as now at every stage.
