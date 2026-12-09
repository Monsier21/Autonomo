# Autonomo (game agent)
Start: read `v4/STATE.md` only. Other docs on demand:
- `v4/FEATURES.md` before touching `v4/core/` or `v4/autonomo/platform/` (check RF, Vampir, L2M)
- `v4/LESSONS.md` before game-skill changes
- `v4/AGENTS.md` for agents, deploy, traps
- `v4/reports/OPEN_ISSUES.md` when choosing the next task
End of task: rewrite `v4/STATE.md` (<=1500 chars, done items removed, history in git).
STATE.md rules: re-read it right before writing and change only your own lines (other threads write it too); delete a pending check once a run confirmed it; commit STATE.md together with the fix.

Owner's rules:
- Answer briefly, in Russian.
- Shell commands for the owner: one per code block, numbered, with expected result.
- Never delete/overwrite owner's files; move to `to-delete` (he empties it).
- Root cause by log numbers first, not piecemeal patches. Chronic issues before new features.
- Run only tests relevant to the change.
- No raw logs in chat: count and summarize; use `log-analyst` / `reviewer` agents.
- Before a task recommend the model: Opus for planning/root cause, Sonnet for mechanical work.
- Ask clarifying questions before coding an open task.

Subagents (`.claude/agents`, local Claude Code only): `log-analyst` (run analysis), `reviewer` (pass it `git diff --stat` + file paths). Fix flow: root cause (Opus) -> plan -> fix + test (Sonnet) -> relevant tests -> reviewer -> deploy on owner's go.
Cloud thread (no `.claude/agents`): spawn a general-purpose agent with the text of `.claude/agents/<name>.md` as its prompt plus the task (it can use the device folder tools); for review also pass `git diff --stat` and file paths.
