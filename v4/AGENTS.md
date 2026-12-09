# How the agent team works (charter)

**Goal.** The owner does not sift through logs or hunt for errors: he makes decisions. The agents see, count and compile
a fix queue; Claude (development) fixes the queue by root cause. Quality degradation is caught by numbers, not by
impression.

## Who is responsible for what
| Agent | File | Metric | What it does itself | Writes to the owner only if |
|---|---|---|---|---|
| Log Reader | `core/crew.py` LogReader | run warnings; the problem book (in how many of the last 10 runs it occurred) | writes `reports/OPEN_ISSUES.md` - the fix queue; chronic ones (≥3 of 10) are listed separately | something new or chronic appeared |
| Run comparison | `core/runwatch.py` | seconds per window, "did not react" per window against the median of 5 runs | a signal into the log | it became noticeably worse |
| Tester | `core/tester.py` | screens, captions, recording rehearsals after each update | compares with the previous update | the number of unreadable shots grew (the baseline is now 42 of 91 - an open problem) |
| Time reconciler (TimeKeeper) | `core/crew.py` TimeKeeper | the shop refresh time | keeps it within ±3 h of 06:00 UTC | observations contradict |
| Storekeeper | `core/crew.py` Storekeeper | alchemy materials | warns once | not enough even for one cycle |
| Scout | `core/scout.py` | game announcements | - | there is news |
| PC Watchdog | `core/team.py` | video card, memory, disk, Windows updates | - | a problem |
| Secretary | `core/team.py` | the single voice outward | urgent at once, the rest into a digest | - |

## Rules
1. **An agent does not "report and forget".** Each has a metric, a threshold and an action. The result first goes into the queue
   (`reports/OPEN_ISSUES.md`), to the owner - only what needs his decision or where time/money is being lost.
2. **We do not hide noise.** "Familiar, not critical" - only what occurred in fewer than 3 of the last 10 runs. Anything
   more frequent is chronic and waits for a fix.
3. **Development order (Claude).** Before any new feature: open `reports/OPEN_ISSUES.md` and `LESSONS.md`;
   close the top chronic issue. A fix = the root cause (by diagnostic numbers, not a guess) + a test + a line in
   `FEATURES.md` if shared code is affected. After 3 runs check that the entry vanished from the book; if not -
   the cause was found wrongly, search again.
4. **Gate after an update.** The next two runs: something new or growth of a chronic issue = a regression; rollback to
   `.deploy/agent_good`, not patches on top.
5. **Shared code - only with a check of all scenarios** (`FEATURES.md`): RF, Vampir, L2M are different; a fix of one step
   must not change the behaviour of the others.
6. **The owner's files are not deleted or rewritten without asking** (`core/safedel.py`).
7. **Tests (more in `tests/AUDIT.md`).** Logic with state (the queue, "done" marks, time, restart) -
   only by simulation on real data (`tests/test_sim_queue.py`). A new test is first shown failing on the old
   code. A test checking source text does not count.

## Current state (v4) — read this first in a new chat
*Updated 2026-12-08. Keep this section short: state and queue only; history is in git, details in `LESSONS.md`.*

**In production.** v4 is the real agent (`v4/agent.py`), the app runs from `v4/app` (Docker project `game-tracker`, volume
`game-tracker_pgdata`). v3 is frozen (tag `v3-stable-20261207`), its morning task is Disabled, "GameLauncher v4 AGENT"
(logon +40 s, `agent.py --morning`) is the morning start. Stop key: **Pause/Break** (F12 is taken by another program).

**Queue (in this order).**
1. Check the next morning run (log lines `агент запущен`, `ПОЛНЫЙ ЦИКЛ закончен`) and the first real run of the click guard:
   grep the log for `клик не отправлен` — frequent hits mean a legitimate window is being blocked (`[safety] click_guard`).
   - Morning 08.12 (07:04, before both fixes were deployed): NameError `t1` broke the L2M "I open it myself" pass after the
     first window and dropped those windows from the summary ("L2M 1/1", "5 of 5" are understated). Fixed in 27f5505.
     The click guard went live at 08:48, so its first full cycle is still unchecked; also check the L2M count there.
   - 08.12 18:28: the silence watchdog restarted the agent during a long L2M alchemy forecast (Brinisbar). Fixed (a log line
     every minute of waiting); check after deploy that a forecast over 15 min survives. Confirmed 20:10 (6 min, no restart).
   - 08.12 20:08 (06aHa): after a long summon animation the agent did not wait for the bag (one card left, souls skipped, a
     click hit a quest). Fixed: wait for the bag after «Выход», no clicks in it while it is gone. Check: grep `сумки нет на экране`.
   - 08.12 20:17 (06aHa): a server announcement («... в локации Гиран.») was reported as the alchemy item. Fixed: sentences
     ending with «.» are never the item (item lines are «• +N Name •»). Replay of all 10 saved frames: 9 right, 1 «не прочитан».
   - 09.12 morning = patch day: Purple timer instead of «Играть», RF «патч другого приложения», Vampir «загрузка доп. ресурсов»
     were treated as failures (≈40 min of retries); the scout said «техработ нет» because its AI is skipped with games open
     (VRAM < 7 GB, 38 of 40 answers None). Fixed: these screens raise `GameUpdating` → the game is postponed (scout window
     `src: launch`), check after it ends; the scout logs «НЕ проверено ИИ» and tells the owner once.
   - Owner: the patch must be downloaded, and only in the FIRST window (a second window during the patch breaks both). Done:
     `patch_gate` in rf/vampir game.yaml + netmarble `patch_gate()`: window 1 → «Начать загрузку» / «Загрузить» → wait for a
     login screen → only then window 2. Engine states rf_update / v_update press the same buttons. Purple: update button in place
     of «Играть» by words from l2m game.yaml `purple_update` (no frame of it yet - verify on the next L2M update).
     Check on the next patch day: grep `первое окно просит патч`, `отложено до`.
   - 09.12 after the patch: 3 of 5 «сбой» runs were manual Stop (the app shows them as failures - the app code is not in
     this repo, open). 1715 lost: unread gear OK + Esc taught «row 8 = 06aHa» (fixed 7ecb2c4, memory heals itself).
     Season pass: a new tab «Экспериментальная Лаборатория Мимира» kept the dot on 8/8 - now every top tab with a red dot is
     visited, an unknown one in strict mode (only buttons read as «Получить»). Spend guard in collector.gate for claim/dot,
     all games: no press when the row shows a PRICE («за N алмазов/ключей», «цена N», «стоимость N»). Cards/souls: no 30/25
     caps, open until the search is empty. Known pre-existing failure: tests/test_bag_full.py::test_no_claim_when_full (no ctx).
   - Summon loop: bottom strip read without calm wait, 0.4 s poll, animation taps by their own clock (~2 s, ~4 s).
     Most of a summon is the game itself (loading «Поиск информации», reveal) - ~3 s a press is the floor.
   - Mail: Einhasad question twice and not fewer letters - stop, note, no second visit (_mail_einhasad).
   - VRAM gate need is per game from real measurements (vram_took.json, 1.6x typical + 300, never above min_free);
     a confirmed gear nick is removed from other rows.
   - RF window launched by hand: map_window gives the only unmapped window to the only account without a live entry
     and writes the map (core/cycle.py).
   - Offline mark removed when the window of an "offline" account is open 2 min while the agent is quiet (07:48 RF crash
     marked "closed by you"; manual relaunch kept the mark: app «💤1», diamond run skipped the account).
   - Summon speed-up: quick presses on summon screens, «Повтор» price row checked once per batch (strip still checks SPEND_RX
     every step); mail stops after 2 presses with the same letter count even with the Einhasad question.
   - 11:22 regression fixed (3140b07): the new-tab mode searched «Получить» over the whole window and pressed the reward track
     (Обычный/Премиум) 15 times. Now task «Получить» only in the task column, a dead press at the same place stops.
     App: «остановлено вручную» shows «⏹ остановлен вами» and is not counted as a failure (app/frontend AgentPage.jsx).
   - 09.12 Process Lasso replaced by the agent (core/resources.Priorities, prio_loop every 2 s): background game windows -
     below normal CPU, low I/O and memory priority, EcoQoS; the foreground one and windows younger than 300 s - normal;
     all games on cores 2-15. With Lasso running the agent keeps off (owner closes Lasso + ProcessGovernor and its
     autostart). Committed memory in the PC snapshot (09.12: 78 of 93 GB, page file system managed) + guard at 95%.
     Check after the restart: log `ресурсы: окон игр`, no `не дала изменить`, summon/login speed in the front window as before.
     Live 16:30: 13 of 13 managed, cores 0-1 at 20-26% vs ~58% on game cores; game total unchanged (~57%, games already at
     minimum graphics). Owner: NO hard CPU cap (Job Object) for now - risk of disconnects/anti-cheat for ~10-15% CPU.
2. Stage C: the reverse memory sync to v3 (`autonomo/platform/statesync.py`) stays until ~2026-12-10, then switch it off.
3. Stage D: delete the transition code (statesync with v3, the 7-day text fallback in `events`), rename old memory files.
4. Open bugs: RF Brinisbar offline remainder is not read (OCR garbage, agent answers "No"); Vampir anti-cheat error
   E019101A (cause unknown, user relaunches by hand); Russian strings passed through variables (collector statuses,
   `KIND_TITLES`, deploy labels).
5. Publication ("Autonomo" repo): secrets to env vars, demo plugin, README/CI, screenshots with blurred nicks.

**How to apply a change.** Commit, then write `v4/deploy_request.json`
(`{"backend": false, "frontend": false, "agent": true, "reason": "..."}`): the agent applies it itself when idle
(DB backup, health check, rollback). Last-good copy: `.deploy/agent_good`.

**Traps.**
- Clicks: all input goes through `autonomo/platform/input.py`; `target(h)` sets the window a click is checked against
  (set in `run_client` and `Collector.click`); launcher clicks and separate passes (diamonds, RF offline remainder) are not guarded yet.
- Messages: user-facing text goes through `T("id", ...)` with ru and en entries; `tests/test_i18n_calls.py` checks kwargs against
  placeholders; `tests/test_cyrillic_ratchet.py` allows Russian literals only for OCR/game words (baseline can only go down).
- Some tests exec sliced `agent.py` source and need `T` in their namespace.
- The full pytest run does not fit in 180 s here: run it in chunks, and only the tests relevant to the change.
- After a `git commit` from the sandbox, `.git/*.lock` files remain: rename them with `mv`, never delete.
- Anchors (`plugins/*/anchors/*.png`): `TRANSBLACK_PREFIX` makes pure-black pixels transparent; exact-colour match otherwise.

**Owner's rules.** Answer briefly; shell commands one per block, numbered, with the expected output; never delete or
overwrite his files (move to a `to-delete` folder, he empties it); find the global root cause first, not piecemeal patches;
recommend which model to switch to before each new task; don't dump raw logs into the chat — count and summarise them.
