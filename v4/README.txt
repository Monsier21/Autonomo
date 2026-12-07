GAMES v3 - a Python agent
=========================

What it is
  A single background process (a "v3" icon in the tray). It launches RF Online, Vampir and Lineage2M through their launchers,
  logs in to the games and turns on the schedule/support/saving mode. It works instead of v2.
  - In the morning after Windows login: waits for the network and runs a full cycle.
  - Every 2 hours (when nobody has been at the PC for 5+ minutes): a check - it repairs only crashed clients.
  - Commands from the app (the "PC" page and the "Check games" button) arrive at once.
  - Results and unknown screens with shots - to Telegram and to the run feed on the "PC" page.
  - Diamonds are still read by the first version (game-launcher.ahk) - after a full cycle the agent starts it itself.

Installation (once)
  1. install_v3.bat   - installs Python 3.12 (if missing) and packages, creates config.ini from the v1/v2 settings.
  2. switch_to_v3.bat - turns off the v2 tasks (without deleting them), creates the v3 task and starts the agent.
  To return to v2: restore_v2.bat.

Tray icon menu
  Full cycle / Check games / Only RF, Vampir, Lineage2M / Stop (F12) / log / shots / Exit.

Where things are
  games\*.yaml     - a description of each game: screens (an anchor picture), what to press, what counts as the goal.
                     The game updated and a new screen appeared - add an anchor to anchors\<game> and a line here.
  anchors\         - screen pictures (the same ones checked in v2).
  core\            - the engine: windows, mouse, recognition (pictures + Windows OCR), launchers, scenarios.
  config.ini       - app address/token, Telegram, watchdog frequency, paths. Do not publish (it holds keys).
  v3_log.txt       - the log; logs\*.jsonl - the same log by events; shots\ - shots (kept for 7 days).

Checks (for edits)
  .venv\Scripts\python -m pytest -q tests          - game configs + recognition on saved shots
  .venv\Scripts\python tools\sim_replay.py         - run the engine over the frames of a real run
