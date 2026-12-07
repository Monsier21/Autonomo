# How to build agent skills: practices and learned mistakes

Claude reads this file before every new skill (Collector, game login, sleep, offline) and extends it after every
fix. An item with "⚠" is a mistake we have already made at least once.

## 1. Before code
- A skill is built only from a demonstration recording (`training/recordings/<game>_<skill>_*`): steps, "before" shots, the final
  screen `final.jpg`, the screen text. Read ALL popup windows in the recording (the step OCR), not only the buttons.
- ⚠ Confirmation questions in a recording are a rule of the skill (the L2M bonus: "Einhasad overflowing" -> "OK", although in the mail
  -> "Cancel"). Check against the Collector's common rules and ask if they diverge.
- ⚠ Before building a skill - a rehearsal of the ALREADY EXISTING version on the new recording: the L2M mail "worked", but pressed
  "Receive" on every letter and "Cancel" on Einhasad, while you pressed "Receive all" and "OK".
- Record only when there is something to collect (a red dot); after a recording that account is already collected - verify on another one.
- Before code, ask the user 1-3 questions wherever there is a choice (what is valuable, priorities, what must not be pressed).

## 2. Skill structure
- Only screen state -> action -> check. No fixed chains of clicks.
- ⚠ After going into a section make sure the section is open (the section title / the menu vanished). If it did not open -
  press and scroll nothing (otherwise actions go into the world or the menu).
- ⚠⚠ (violated twice) Toggle buttons (the ≡ menu, the saving lightning) are never pressed again blindly,
  even for speed. "No reaction" by the picture is unreliable: on a running background the menu appears unnoticed. A repeat -
  only after a check by a sign of the screen itself (the menu captions were read -> the menu is open).
- ⚠ Toggle buttons (the ≡ menu, the saving lightning) are never pressed again blindly: first wait for a
  reaction, look at a fresh screen, then decide.
- A step is counted by fact (the red dot vanished, the button went grey), not by the click. A dot remained - go back.
- Repeating a press - only for safe buttons and only after a new screen shot. Anything paid - never repeated.
- Lists are scrolled by a drag inside the panel and only after checking that the panel is open.
- At the end of a skill the window returns to the world and to sleep (L2M) / the ordinary state (RF, Vampir).
- ⚠ Leaving a section - the way the user showed (L2M: the arrow at the top right, not Esc: in the world Esc opens
  "leave the game?").
- ⚠ Scroll a list once more - only if the previous drag moved it and opened something new.

## 3. Lag and speed
- All waits go through `core/pace.py` (the window pace): we wait for a reaction, not fixed seconds.
- ⚠ Wait briefly and decide by a fresh screen: a reaction at most 1.5-5 s, "calm" at most 2 s, under any lag.
  Long waits that grow with lag made a run 2-3 times slower than it looks by eye.
- ⚠ A button did not work because of lag but is still active - press THE SAME one again (limited, up to 3), do not start the step
  over (do not return to the tab's red dot). Repeating on a greyed button does nothing - safe.
- A reaction is looked for by screen areas (a small window / a tab change does not drown in the frame average).
- ⚠ A "calm screen" means "changes evenly" (the world is always animated), not "does not change".
- Text recognition is expensive (2-30 s under load): do not recognise the same screen twice; take the text for
  the trace from the last reading; OCR in the background so that "Stop" works at once.
- Do not make extra visits (the menu after the last section).
- ⚠ Recognise the world by an anchor picture (instantly), and read text only when the picture does not decide (a dark frame,
  sections). Three extra recognitions at the start of a skill = 8 s wasted.
- ⚠ Any wait for "the picture calmed" - only by the common check `pace.stable` (the old "motionless" in the world
  always waits to the limit). Look for such places across the whole code, not only in the file being fixed.
- ⚠⚠ A speed-up that changes HOW the screen is read (the recognition scale, areas) - only after a live check
  on all skills where it applies. `scale=1` "4 times faster" broke the mail: "Receive" and "all" split
  across rows. Words at the same height are glued together (`merge_rows`), but the scale was returned to the previous one.
- ⚠ Read the text of only that part of the window where it is needed (`words(..., region)`), not the whole window: 2-3 times faster.
- ⚠ When speeding up, do not remove waiting where the screen MOVES: the L2M menu slides out - captions read in motion
  do not match the dots ("no dots") and send the press astray. After the slide-out - wait for the stop and read.
- ⚠ What a skill opened it also closes (the menu without visits). "The world is visible" does not mean "the menu is closed".
- ⚠ Do not wait for a "calm screen" twice: after a press the agent has already waited - `pace.fresh()`.
- Speed analysis by the film: for each press - when the game reacted, when it calmed, when the next
  action. The difference "calmed -> next action" is our loss; "press -> reaction" is the game's lag.
- After each skill check the agent analyses the film itself (the log: "film: run N s, waited in vain ~M s; the longest
  after ..."). Claude: `python3 devtools/film_report.py` - an analysis of every press. At each check -
  take the three worst places and remove their cause; look in advance for the same in other skills.
- Where the position is known (the L2M menu - the right column, section titles - at the top), read text only there.
- The film (`shots/film_*`) is the first tool for speed analysis: you can see where the screen is already ready while the agent still waits.

## 4. Recognising screens
- ⚠ A caption that is also in the world cannot be a sign of a special screen ("Automatic schedule in progress"
  is visible both in the world and in sleep). The sign is what is ONLY on this screen (the "Turn on saving mode" button).
- ⚠ A darkened screen ≠ sleep: the saving window and dark sections ("Daily help") are also dark. Sleep = dark AND
  almost no text AND no saving window.
- Screens recognised only by text (L2M sleep) are the norm, not "guessing".

## 5. Checks before handing over to the user
- ⚠ A deploy request - only if the tests passed (in one command via `&&`), never "tests; deploy".
- Tests for every new skill path (including "the section did not open", "the dot remained", "no reaction").
- A rehearsal is MANDATORY: `python3 devtools/rehearse.py training/recordings/<recording>` - the real code against
  the recording's frames. Goal: all steps repeated, the final screen, nothing extra. Then fix it with a test
  (`tests/test_rehearsal.py`). The very first bonus rehearsal found 2 errors in a second.
- On a live check - the run film (`shots/film_*`): a frame per second + press marks + the log.
- The first live run - "Check the skill on one window", with the Control Panel open; analysis by the log and the trace.
- Write honestly what was checked by tests and what live.

## 28.11 - going offline by recordings
- A skill built from screenshots diverged from the recording: in RF the path is the window cross → "Offline mode" → "Start now" (the step was absent altogether). First a demonstration recording, then code.
- We do not wake from sleep: the offline buttons are on the sleep screen in all three games.
- ⚠ A human repeating the same button because of lag is one step (the rehearsal glues such presses together), the agent does not repeat itself.
- ⚠ The recording state (the final frame) is reset at every start - otherwise it carries over from the previous recording.
- ⚠ Attributes set by only one path (self.film in run) are read via getattr - the rehearsal caught it.
- ⚠⚠ Removing waking removed bringing the window to the foreground too (wake did it). The agent read the Claude window over the game. The window is always raised separately, before reading the screen; the rehearsal does not catch this (in it the window is always on top).
- ⚠⚠ RF: the system command "close" (WM_CLOSE) ≠ pressing the cross. The game asks "Leave the game?" only on a press, on the command it closes at once. Repeat the recording's gesture literally.

## 28.11 - the person's answers
- ⚠⚠ "Skip (this time)" was silently written as "no" and blocked learning forever. An answer must carry a reason:
  nothing to collect / too early / wrong button / extra / finish. Only "wrong button" and "extra" prevent learning.
- "Wrong button" = an agent mistake: a shot + a comment in training/mistakes - analyse and fix the skill by them.

## 28.11 - against sloppiness
- Silence ≠ work: each agent writes a pulse ("checked at 15:24, nothing new"), otherwise idleness cannot be told from work.
- The Tester's green tick is honest only if there are many checks: successful presses are saved as button-text checks (once per 7 days), rehearsals of all recordings - after each update.
- A suspicious number (0, a drop of more than half) - reread; did not match - do not send, matched - send with ⚠️.

## 29.11 - the morning cycle
- The "schedule sent" mark must not silence a window for long: the icon appears in ~5 s, while death/"no network" after the mark break the launch - we waited 116 s in vain. Waiting by the mark - 30 s.
- Reading right after the schedule starts (teleport) is not a failure: quietly wait for calm, repeat; if it did not work - the end will finish reading.
- Do not run the chain again for a window that reached the goal seconds ago (RF "Start scouting" does not change - a false FAILURE).
- A grey Purple button = the row did not switch: a repeat at the end of the queue, not a silent skip.
- A screen with a changing background (the L2M title) is recognised by its caption, not by a picture. A screen where the game works by itself ("Entering the world server…") is a "wait" state, without clicks.
- ⚠ A caption-button (the title "Character selection") ≠ a screen with such a header: the text rule excludes neighbouring captions ("server selection").
- The Tester is red after a rule change - first check whether the reference itself was wrong (29.11: 2 "character selection" were in fact the title screen). Relabel the reference keeping a copy of the old one.

## 29.11 - L2M shop by recording
- A skill "by picture" (through the ≡ menu, the first "Buy all") diverged from the recording (the icon at the top, the "Adena" tab, two sub-sections). Anything paid - only by recording.
- ⚠ The L2M price digits (gold on dark) are not seen by recognition: the "price ≥ threshold" check is replaced by a context check (the tab by its sub-sections + the window title + no real money); the price is reread large - only for the summary.
- ⚠ "Buy" (exact) matches the first word of "Buy all" in the background - separate the window's button from the page's button.
- The marks in the "Buy all" window are the player's set in the game, the agent does not change them (like the disassembly preset).
- ⚠ A window that loads later than the screen (the L2M shop news): after opening - wait for calm and reread; closing such windows is also in the common exit (back), otherwise the exit arrow is pressed under the overlay.

## 29.11 - L2M season pass
- A button caption is covered by a chat message ("… receives …") - buttons of one kind (orange "Receive") are looked for by colour in their column, the caption is the fallback.
- A small caption is read in pieces ("награду- л и ь"): look for the most reliable word in a known area and take the button centre, not the words.
- "Receive reward" after the tasks - once; a repeat - only with a red dot at the button.
- After "receive" with a full-screen animation - wait for calm before looking for the next button/tab (L2M season 29.11: tabs "not found" in the middle of an animation).
- The game refuses ("bag overfull", "overweight") - understand by text and stop "receive" in the window + into the summary; the button remained and the task did not go away - do not press further (not 15 times in vain).

## 29.11 - opening L2M cards
- Items scattered across the bag are not searched by icons: the game's search ("Card") gathers them into the first cell - press it until the cell is empty (the brightness spread of an empty one ~2, with an item 50+).
- Text into the game - by Unicode letters (independent of the layout) + a check that the text landed in the field.
- A button caption is read in pieces ("Показа", "Повто") - press the centre of the orange button (by colour), not the centre of the read piece.
- An animation screen without buttons: wait, then tap at the bottom centre (like a human), do not leave at once.
- An old recording of the same skill that does not match the new one goes to recordings/_superseded (do not delete).
- ⚠ "Sleep = a dark screen" by 12 points catches dark grass in the foreground: sleep - ≥80% dark by a dense grid and on two consecutive shots (the world darkens for a moment when windows close).
- An item that the search always puts first and which must not be touched ("soulshots" in the "Souls" search) - recognised by a sample (anchors/l2m/soulshot.png, NCC at three scales) and we take the first cell without it.

## 29.11 - L2M alchemy
- The skill destroys items: the choice is by name (a single click = a tooltip), a rule + approval of every new name (the learning key is the item name, kind paid). By schedule - only the approved.
- Materials and enchanted ones are cut off even before the click: the caption at the bottom of the cell (a digit without "+" - a stack, "+N" - an enchant).
- Skills where the agent does more than the recording (name scouting) - without a strict rehearsal ("rehearse": False) + a separate rules test on the recording frame.
- ⚠ Text comparison: the agent's OCR is lowercase, names in tests/hints are not; regexes on .lower().
- ⚠⚠ A tooltip with the name may be covered by the chat: take one name line by form and place, otherwise do not use the cell. Foreign text in a name = a wrong item class (29.11 "+1 belt" almost went as an unenchanted item - saved by asking the human).
- ⚠ A button with the same text as the window title ("Automatic crafting forecast"): look for it only in its own area (bottom right) or by colour; the title - never.
- Before clicks on the main screen - close your own windows (search, forecast), otherwise the clicks go into the window.
- "Wrong button" = an agent miss: learn the action anew, but not a ban forever (a ban is "Extra").
- A state with several texts (the golden aura: "Dazzling…", "Sacred…") is checked by a sign, not by a word: here - the share of orange in the circle centre (≥0.2).
- Human-likeness: do not go through cells in a row. The icon reference (training/items/<game>, core/itemcat.py): the familiar - by picture, without clicks; the unfamiliar - a click in random order with pauses and straight into the reference.
- ⚠ The reference: identical items match at 0.99 (the norm); DIFFERENT ones with similar icons are dangerous - two different names almost equal → "don't know", look at the name. Tell +0/+1 apart by the corner with the mark.
