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
3. **Development order (Claude).** Before any new feature: open `reports/OPEN_ISSUES.md` (and `LESSONS.md` if it is a game skill);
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

## Current state
See `v4/STATE.md` (state and queue; rewritten at the end of each task).

**Traps.**
- Clicks: all input goes through `autonomo/platform/input.py`; `target(h)` sets the window a click is checked against
  (set in `run_client` and `Collector.click`); launcher clicks and separate passes (diamonds, RF offline remainder) are not guarded yet.
- Messages: user-facing text goes through `T("id", ...)` with ru and en entries; `tests/test_i18n_calls.py` checks kwargs against
  placeholders; `tests/test_cyrillic_ratchet.py` allows Russian literals only for OCR/game words (baseline can only go down).
- Some tests exec sliced `agent.py` source and need `T` in their namespace.
- The full pytest run does not fit in 180 s here: run it in chunks, and only the tests relevant to the change.
- After a `git commit` from the sandbox, `.git/*.lock` files remain: rename them with `mv`, never delete.
- Anchors (`plugins/*/anchors/*.png`): `TRANSBLACK_PREFIX` makes pure-black pixels transparent; exact-colour match otherwise.
