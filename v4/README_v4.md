# v4 - a replica of v3 for the rebuild (since 07.12.2026)

- v3 reference: git tag `v3-stable-20261207`. v3 keeps working as before and is not touched.
- v4 is a copy of the v3 code and data as of 07.12 (without shots, logs, the Python environment and training/golden_candidates).
  It has its own memory files (a copy as of 07.12) - v4 does not corrupt v3 data. Python is shared, from v3\.venv.
- Only one agent runs at a time (a shared "already running" marker).

## Once
`setup_v4_once.bat` (as administrator) - creates the "GameLauncher v4 RESTART" task and the "Agent v4" shortcut. v4 is NOT started by this.

## Switching
- The "Agent v4" shortcut - closes the running agent (v3) and starts v4.
- The "Agent v3" shortcut - closes v4 and starts v3.
- The morning autostart: `setup_morning.bat` (as administrator) makes it start v4 (task "GameLauncher v4 AGENT", the v3 task is only disabled);
  `setup_morning.bat v3` rolls back.

## Before making v4 the main one
Copy the fresh memory files from v3 (*.json in the v3 root, training/items) - in v4 they are as of 07.12.
