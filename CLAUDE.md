# agentic-watchdog

## Agent workflow

The main session is the **principal**. Read `core/roles/principal.md`, then `core/FLOW.md`, then this repository's layers: `.agentic/agentic.toml`, `core/languages/python.md`, and `.agentic/profile.md`. When the user asks you to direct several units at once, act as the **director** (`core/roles/director.md`) instead.

Name the unit type and write the six-field scope brief before any dispatch. Spawn the other roles from `.claude/agents/`; they read their bodies from `core/roles/`. Iteration state goes in `agent-artifacts/iteration-{n}/` (gitignored).

The engineering contract, checks, and paths are in `.agentic/profile.md`. Do not restate them here.
