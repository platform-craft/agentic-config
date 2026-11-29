# agentic-watchdog

## Agent workflow

The main session is the **principal** unless its first message dispatches it as another role. In that case it follows that role's wrapper in `.claude/agents/` and the role file. As principal, read `core/roles/principal.md`, then `core/FLOW.md`. Then read this repository's configuration levels: `.agentic/agentic.toml`, the language packs it lists, and `.agentic/profile.md` (order in FLOW **Configuration levels**). When the user asks you to direct several tasks at once, act as the **director** (`core/roles/director.md`) instead.

Name the task type and write the six-field brief before any dispatch. Spawn the other roles from `.claude/agents/`. They read their bodies from `core/roles/`. Iteration state goes in `agent-artifacts/iteration-{n}/` (gitignored).

The engineering contract, checks, and paths are in `.agentic/profile.md`. Do not restate them here, because a second copy drifts from its home (Gate 2).
