# Autonomo / game agent: rules for every session

At the start of each task read `v4/AGENTS.md`, section "Current state (v4)": state, queue, traps.
At the end of a task update that section (state and queue only; history stays in git).

## Owner's rules
- Answer briefly and to the point, in Russian.
- Shell commands for the owner: one per separate code block, numbered, with the expected result.
- Never delete or overwrite the owner's files without asking. Files that are no longer needed are moved to a `to-delete` folder; the owner empties it himself.
- On failures find the global root cause first (by numbers from the logs), not piecemeal patches of single steps. Shared code (`v4/core/`, `v4/autonomo/platform/`) is changed only after checking all scenarios (RF, Vampir, L2M; see `v4/FEATURES.md`).
- Chronic issues first (`v4/reports/OPEN_ISSUES.md`), then new features.
- Run only the tests relevant to the change, not the whole suite every time.
- Do not print raw logs into the chat: count, group, report the conclusion. Use the subagents in `.claude/agents` (`log-analyst`, `reviewer`) for big logs and for a fresh-eyes review.
- Before each new task recommend the model: Opus for planning and root-cause work, Sonnet for mechanical work by an agreed plan.
- Ask clarifying questions before starting code when the task is open.
