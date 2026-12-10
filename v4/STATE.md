# State (v4) - updated 2026-12-09
Prod: v4/agent.py; app v4/app (Docker game-tracker). v3 frozen (tag v3-stable-20261207). Morning task "GameLauncher v4 AGENT". Stop key: Pause/Break.
Deploy: commit, then write v4/deploy_request.json ({"backend":false,"frontend":false,"agent":true,"reason":"..."}); last good: .deploy/agent_good.

Pending checks (grep v4/agent_log.txt):
- click guard: `клик не отправлен` (frequent = legit window blocked)
- bag after summon: `сумки нет на экране`
- patch day: `первое окно просит патч`, `отложено до`; Purple update button unverified
- priorities: `ресурсы: окон игр`, no `не дала изменить`

Queue:
1. Chronic from reports/OPEN_ISSUES.md, except the accepted norm below.
2. Stage C: switch off v3 statesync (autonomo/platform/statesync.py) after 2026-12-10.
3. Stage D: remove transition code (statesync, 7-day text fallback in events), rename old memory files.
4. Bugs: RF Brinisbar offline remainder OCR; Vampir anti-cheat E019101A; Russian strings via variables.
5. Publication: secrets to env, demo plugin, README/CI, blurred nicks.
Owner 09.12: L2M mail "18 letters not taken" (Einhasad energy full) and "slower than usual" warnings = NORM, not a bug; do not change mail. Its Telegram notes/warns are removed (plugins/l2m/sections.py logs info only); needs agent deploy.
Known failing test: tests/test_bag_full.py::test_no_claim_when_full.
TG report 09.12: per-game line = emoji skills with accounts/windows (core/collector.py mark_skill/skills_line); alchemy "трай [N], слот [s]🟦 - предмет". Unverified live; needs agent deploy.
Tester 09.12 (0c6248f, needs agent deploy): Telegram OCR alert only on regression (text_ok_names in tester.json); menu_case expects visit+paid only. Not tested locally (no pytest).
Anchor Fixer 09.12 (needs agent deploy): no card for same picture far away (log `найден на`), precheck on replay, advice may be «Не менять».
Telegram 10.12 (needs agent deploy, unverified live): one message per run (_bundle in agent.notify), diamonds per server+net (diamond_prev.json), purchases block removed, telegram_sent.log keeps sent texts. Tests not run locally.
L2M diamonds 10.12 (needs agent deploy, unverified live): 'не распознано' Hanniba/Brinisbar = fog on screenshot, not format change; MIN_GAP 8->6.5, button-mode read retries once after 6 s (plugins/l2m/plugin.py). Hanniba-type merge (icon/digit glued to a tree) only fixed by retry.
L2M offline 10.12 (needs agent deploy, unverified live): Brinisbar 20:49 button not found = saving screen still black with logo; offline_prepare now re-reads up to 3x with 3 s pause (plugins/l2m/plugin.py).
