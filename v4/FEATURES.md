# Agent v4 feature map

**Why.** The same thing (a nick, window sleep, waiting, a "done" mark) is needed by several runs. Before, each had
its own copy, and a fix in one place broke another. Now such things live in `core/shared.py`, and this file says
who uses what. **Before a fix find the line here and check all the listed places; after the fix update the line.**

## Runs (who starts work with windows)
| Run | File | What it does |
|---|---|---|
| Full cycle (morning, "Launch windows") | `core/cycle.py`, `core/runner` | launching windows, login, auto-farm, diamonds "during the cycle" |
| Reward Collector | `core/collector.py` | mail, bonuses, season pass, auction, cards/souls, alchemy, diamonds after the window |
| Offline farming | `core/offline.py`, `core/offsched.py` | sending to offline, bringing out of offline, the remaining minutes |
| Diamonds ("Update diamonds") | `core/cycle.py` (`read_*_diamond`), `core/l2m_diamonds.py` | reading the number and sending it to the app |
| Smart debt queue | `agent.py` (`collect_tick`) | which of the open windows is not yet collected for the game day |
| Tester | `core/tester.py` | screens, text captions, recording rehearsals after an update |

## Cross-cutting things: the single place
| Thing | Where it lives | Who uses it (check on a fix) |
|---|---|---|
| Nick, look-alike letter equivalence | `core/shared.py`: `nick_key`, `NickMap` | the queue (`agent._open_accounts`), Collector (`run`, `day_done`, shop, cards, bag_state), `registry` (offline, offline_left), `cycle.win_nick/acc_name`. Memory files are read only through `NickMap` |
| Waiting for a condition | `core/shared.py`: `wait_until` (by time); `core/pace.py` (the game's reaction) | any "wait for a button/animation" loops: patience is set in **seconds**, not in a number of rounds (`_cards_result`: 15 s) |
| Sleeping screen | `core/shared.py`: `is_sleep_text`, `sleep_screen`; `L2.asleep` (dark screen) | `cycle.wake`, `read_rv_diamond`, `collector.wake/asleep_text` |
| Pace (pauses, hover, frame freshness) | `core/shared.py`: `TUNING`; `config.ini [speed]` | `collector.nap`, `pace.fresh`, `inputs.click(quick_hover)`, `_bag_settle`. Change **only** here |
| Pauses right after a click | `collector.nap(sec)` | only lines right after `self.click(...)` at the same level; in waiting loops use `self.log.sleep` |
| A press with a reaction check | `collector.click` -> `pace.click` | all Collector clicks; `_last_react` is read by `nap` |
| App localization (ru/en) | `app/frontend/src/i18n.js` (`tr(id, params)`, `srv(text)`), catalogs `app/frontend/src/locales/{ru,en}.json`; RU/EN switch in the header (stored in localStorage, reloads the page); the backend speaks English and known server messages are mapped via `srv.*` ids | all `app/frontend/src/**`. New UI text = `tr("File.some_id")` + an entry in both catalogs (guard: `tests/test_app_i18n.py`); number/date formats follow `locale()`. Migration tools: `tools/app_i18n.js`, `tools/app_scan.js` |
| Message catalog (ru/en) | `autonomo/i18n.py` (`T(id, **kw)` → `Msg`), catalogs `autonomo/locales/{ru,en}.yaml` and `plugins/*/locales`; language from `config.ini [ui] lang` | `agent.py`, `core/*`, plugins, launchers. User-visible text is never a literal in `log/say/notify` (guard: `tests/test_i18n.py`); a catalog entry that needs an event code declares it (`{t, codes}`) and uses the param names of that code |
| Journal event codes | `autonomo/platform/events.py` (the only message → code table); `Log` writes `codes` + parameters | `core/metrics.py` (dashboard), `core/crew.py` LogReader, `core/analyst.py`, step journal. Analysts read codes, never message wording; a new event they need = a new rule in `events.RULES` + a test in `tests/test_events.py` |
| Comparison with past runs | `core/runwatch.py`, `run_history.json` | the end of `Collector.run`; a signal into the log and Telegram |

## "Done" marks (memory files, all keyed by nick through `NickMap`)
| What | File | When it is set / removed |
|---|---|---|
| Run through for the game day | `collector_days.json` (`day_done/day_mark`) | a day from 08:00 Kyiv; the debt queue and "Collect selected" |
| Shop handled | beside `collector_memory`, `shop_done/shop_mark` | until the next game refresh |
| Cards/souls opened | `packs_memory.json` (`packs_mark/packs_clean`) | set only after a repeated "empty" check; lives no longer than `packs_ttl_h` (4 h); removed on a new issue (`packs_touch`) |
| Bag state | `bag_state.json` | used/capacity, "the bag was full" |
| Offline remainder | `offline_left.json`, `offline.json` | reading from the screen / sending to offline |

## Rules for changes
1. Found a bug - first a shot/case in `tests/test_regressions.py` (it fails), then the fix.
2. A shared thing is needed in two places - add it to `core/shared.py`, do not copy.
3. Changing speed - only through `TUNING`/`[speed]`; after a run look at the "run timing" and "comparison with past" lines.
4. "Done/empty" is remembered only with proof (a repeated check) and with an expiry.
5. After an update: a trial run ("🌅 collection imitation") on one window. The Tester and `runwatch` will say themselves if it is worse.
6. Every fix in `test_key_fixes_present_in_source` is protection against a fix that silently did not apply.

## Known unresolved
Rehearsals diverge from recordings (11 of 18: RF/Vampir "Events", "Shop", closing points); the RF menu is not read by OCR on two shots.

## Before changing a skill - LESSONS.md
Rules from mistakes (numbers, result checking, clicks, dots, menu) and a checklist "find the same in other games". Auto checks - `tests/test_lessons.py`.
Film replay without the game: `python tools/film_replay.py shots/film_...` (the RF auction section and red dots by frames).
