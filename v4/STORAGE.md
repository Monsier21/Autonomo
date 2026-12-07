# What the agent stores and for how long

The agent deletes by itself only what it creates itself and what is recreated. It never deletes your files, settings or training.

| What | Where | How long it is kept |
|---|---|---|
| Screen shots (failures, unknown screens, unreadable diamonds) | `v3\shots` | 7 days |
| Log by day | `v3\logs` | 7 days (the dashboard metrics are kept in the app for 30 days) |
| General log | `v3\v3_log.txt` | trimmed at 3 MB |
| Frames for training | `v3\dataset` | no more than 4000 frames |
| Code versions for rollback | `v3\.deploy\agent_versions`, `game-tracker\backups\deploy_good\versions` | the last 5 |
| Old Docker images | Docker | removed after each app build (only unused ones) |
| Skill recordings, Collector memory, learned answers | `v3\training`, `*.json` | always (this is the training) |
| Settings | `config.ini`, `settings.ini`, `diamonds.txt` | always |
| Junk folders `_мусор_*` ("junk" in Russian) | root | not deleted; after 14 days a reminder once a week in the morning summary |

All deletion goes through one module (`core/safedel.py`): only inside its own folders, every deletion is written to `v3\deleted_log.txt` (shots and temporary files - without a record). To turn it off completely: `config.ini` → `[safety]` → `delete = off`.
