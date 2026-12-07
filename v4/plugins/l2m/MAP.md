# Stage 2, step 1 — the L2M map (by the v4 code, 07.12)

> Historical planning document: it records where each L2M piece was meant to go. Several moves are already done.

L2M is currently: ~4,300 lines in 10 files. Below is where each piece goes. The code does not change, this is a plan.

## 1. Into the `plugins/l2m/` plugin (L2M only)
| What | Where it is now | Lines |
|---|---|---|
| Skills: cards/souls, alchemy, the adena shop, schedule restart | core/col_l2m.py | 1,626 |
| L2M menu sections: mail, bonuses (tabs), season pass, auction, a second visit to the mail, topping up on a full bag, "bag overfull" | core/collector.py (season_claim, side_tabs_claim, claim_all_button, auction_claim, _mail_again, _claim_again, _bag_check/_bag_count, _open_packs, close_news) | ~450 |
| Sleep/saving, "Auto-hunting in progress", schedule ended | core/cycle.py (l2m_to_sleep, l2m_sleep_if_awake, l2m_idle_eco, l2m_schedule_lost) | ~170 |
| L2M diamonds (digit templates) | core/l2m_diamonds.py + cycle.read_l2m_diamond | ~210 |
| L2M offline remainder | cycle.read_offline_left | ~30 |
| Item references | core/guide.py, core/itemcat.py, core/data/l2m_guide.json | ~290 |
| Helpers: Storekeeper (alchemy materials), the shop TimeKeeper | core/crew.py (Storekeeper, TimeKeeper) | ~110 |
| Screens and anchors | games/l2m.yaml, anchors/l2m, the l2m section in games/layout.yaml | — |

## 2. The Purple launcher → `plugins/launchers/purple/` (private, beside L2M)
core/launchers.py: 41 functions, ~930 lines (profiles, multi-account, the gear, account mails).
The Purple account mails are now in purple_emails.json → move to config/secrets.

## 3. The shared library `autonomo/library/` (needed by all games, the game supplies the layout)
- Menu: open/close, red dots, a section by caption, "back" (back, open_menu, close_menu, menu_open, dotted, go) — already work by the games/layout.yaml layout.
- Popup windows: handle_popup. Now it holds L2M "Einhasad" and RF "Schedule results" inside → a common handler + game hooks.
- Sections: a dispatcher "section caption → handler" (_claim_section) — the handlers come from the game.
- Outcome checks: menu dots (_verify_menu), window sleep (_verify_sleep; how to recognise sleep — supplied by the game).
- Paid confirmations (confirm_paid), offline farming (send_offline: the buttons come from the game).
- Diamonds: reading (game) → plausibility check → sending → re-sending (shared, cycle.diamond_*).

## 4. The platform (orchestrator)
- A window run: now collector._one (249 lines, per-game branches) → the orchestrator executes `plugin.routine()`: the game's list of skills in order.
- Full cycle/check/launch: cycle.full_cycle, check_all, game_full, launch_game (mixed) → runner + `plugin.ensure_ready()`.
- agent.py: queue, tray, schedule — the platform; the L2M branches (_skill_windows, restore_unopened_offline) → the plugin.

## 5. The platform interface for skills (assembled from what L2M really calls)
Reading: `read_text(region)`, `find_text(lines, phrases)`, `full_text(lines)`; screen: `rect()`, `at(rel_xy)`;
actions: `click(x, y, why, key)`, `double_click`, `back(n)`, `go(menu_label)`, `tab(name)`, `nap(s)`;
approval: `confirm_paid(...)`, gate inside click; journal: `log`, `trace`, `verify`;
state: `memory(name)` (the game's memory files), `stats`, `skill_on(id)`.
28 Collector methods → ~15 interface methods.

## 6. Migration rules
- Keys of learned approvals ("game|section|caption") — unchanged; a test for a match with the old ones.
- Message texts are not touched; checks like `"sent:" in line` → a structured result.
- Data: v4 works with the v3 memory files (the format is unchanged).
- Order: a wrapper (the plugin calls the current code) → tests + rehearsals + journal comparison → moving in parts.

## Question
Should the Purple launcher be a separate launcher plugin (it may be useful for other Purple games) or part of the L2M plugin?
