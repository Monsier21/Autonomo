# Lessons: rules for skills in all games (RF, Vampir, L2M)

Read BEFORE writing or fixing any skill. Each rule comes from a real mistake; the date and what broke are in brackets.
Rules that can be checked by code are checked by `tests/test_lessons.py`. A new mistake = a new rule here + a check there.

## Checklist for any skill change
1. Is a rule from the list below violated? Fix it.
2. Find the same code in the OTHER games (`grep` for the error pattern) and fix it there too. A fix "in one game" is not done.
3. Fixture: the frame on which the error reproduced goes to `tests/fixtures/shots/` and a test on it (the test `test_every_fixture_is_used` makes sure fixtures do not gather dust).
4. A line in `FEATURES.md` if a cross-cutting mechanism is affected.

## Rules

### R1. A decision does not depend on a read number if it can do without
A number (bag fill, %, quantity) is needed only for the log. Skipping an action "because the number was not read" or "is below the threshold" is not allowed.
If the number really is needed (a purchase price, an item rank) - not read = a safe refusal with a clear log and a shot, not a guess.
(30.11: RF and Vampir disassembly was skipped on an unreadable/low fill, 4 times in a row.)

### R2. We read a number only from its own row, by caption
Not "the first row with digits in the area". The row is recognised by its caption (fuzzily: OCR confuses letters), neighbouring rows ("Diamond", "Farm diamond") and chat popup messages are never taken.
(30.11: a chat message above the row "Ordinary diamond 372" gave "1"; Vampir.)

### R3. A truncated reading is not a vote
If one reading is the beginning of another, longer one ("10" and "1068"), it is a lost tail (neighbouring digits merged, a thousands separator), we take the longer one. A vote count does not see this.
(30.11: RF "1 068" -> "10", a number with a thousands space.)

### R4. Check the result by an independent sign, not by the same method
"Reread - matched" by the same reader proves nothing (a repeatable error). A section switch - by the title colour, not by the dot vanishing. "The window opened" - by the caption of the window itself, not by the OCR of the header, which is not read while sliding out.
Anything suspicious (a drop by half, 0) is held until confirmed in the next run, not sent.

### R5. Clicks - by layout or by a read word, not "from a derivative"
A red dot is dim and "floats" - do not aim from it. Reliable: a fixed fraction of the window (the layout is constant) + a state check after the click. Already in the needed state - do not click (extra clicks, 30.11).

### R6. A red dot = permission. Without a dot we do not press
Tabs/sections without a red dot are not opened (an extra step). "Doing nothing" is an acceptable result of a run.

### R7. Windows and messages may appear over the target area
A popup chat, panel slide-out animations, banners. Reading "after N seconds" is fragile: wait for a readiness sign or read independently of overlays (R2).

### R8. Do not reopen the menu while it is open
"≡" is a toggle. Pass the menu snapshot (`lines`) on into the scenario, do not open it anew (30.11: the menu opened-closed-opened).

### R9. Waiting - by time, not by iteration count; a pause after an action - only after a verified click
(29-30.11: a general speed-up of pauses broke the card and soul animations.)

### R10. "Done" is set with proof and an expiry
The marks "cards/souls opened", "day done" store the time and expire; without proof (a read result) we do not set the mark. Nicks are compared through `nick_key`/`NickMap` (look-alike spellings of one nick).

### R11. A fix without a failing test is not done
First reproduce on a frame (a fixture), then fix. Did not find a way to reproduce - means the cause is not understood.

### R12. Sending to the app - only verified data
Any write to an external system (diamonds, marks) passes protection: validity (`DO.valid`), anything doubtful is not sent at once.

## Known open places (do not lose)
- The "Sales" tab with a red dot in the RF auction - deliberately not touched (decision 30.11).
- The summon screen without buttons on one account; the RF menu by OCR on two shots; Tester rehearsals (see `tests/test_rehearsal.py`).

### R13. Stop and errors
A user stop (`Stopped`, F12) is explicitly passed through `except Exception`: `if isinstance(e, Stopped): raise` (import from `core.errors`), not by comparing the class name.
We do not multiply broad `except Exception` and silent `except Exception: pass`: the ratchet test `test_r13_*` does not let the number grow; if you touch a place - narrow the type or write to the log and lower the number in the test.

### R14. Deleting files - only through `core/safedel.py`
The agent deletes only what it created itself and what is recreated (shots, temporary files, old versions for rollback). Each call names a `within` folder, the target must lie strictly inside it; the disk root, the home folder, the agent folder and the app are protected; links to folders are not deleted recursively; every deletion is written to `deleted_log.txt`; `config.ini [safety] delete = off` turns off all deletion. Direct `os.remove`/`rmtree`/`unlink` in code are forbidden by the linter `test_r14_*`. User files (settings, training, state) are never deleted - only archived or moved after asking.
