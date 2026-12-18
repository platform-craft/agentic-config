# agentic-watchdog

A shared watchdog that lets a director agent, in Claude Code, Codex, or OpenCode, keep its principal agents moving without a human at every prompt.

A deterministic policy engine decides each permission request: approve it once, or stop and report. It never answers "always". The watchdog agent only runs the engine and reports each stop to its director. The director decides, and the user decides anything the director cannot.

Planned pieces, each arriving as its own pull request:

- **Core engine:** standard-library Python. A normalized request comes in, and approve-once, stop(kind), or deny comes out.
- **Layered policy:** a built-in forbidden list, then project rules, then standing grants that record the user's own words and expire.
- **Harness adapters:** OpenCode (server poll), Claude Code (a permission hook), and Codex (a blocked-pane stop).
- **Liveness stops:** idle, orphaned after a server restart, model server down, unpublished work, and disk.
- **Watchdog role file:** harness-neutral wording, so any director can run it.

Follow the [teacher instructions](model-reportcard/agents/teacher.md) to grade a model on 18 tasks.
The [SRE task](model-reportcard/tasks/sre.md) requires authorized, read-only MCP access to 24 hours of Grafana/Prometheus metrics.
Record each run in the [model report index](model-reportcard/reports/README.md).

## Shared agent flow

Other repositories install the shared agent flow from `core/`, so every repository routes work the same way.

`core/FLOW.md` is the index that routes the work. `core/flow/` holds one file per FLOW section. Each role file lists the sections it reads on a `FLOW sections:` line.

`core/roles/` holds one harness-neutral role per file. `core/languages/` holds one pack per language. A repository turns packs on by name in `.agentic/agentic.toml`, for example `languages = ["python", "rust"]`. FLOW **Configuration levels** says how the configuration levels combine.

List the remotes an agent may push to in `[publication] remotes`, for example `remotes = ["origin"]`. With no list, agents do not push.

A repository adds its own facts in `.agentic/`. Tracked files there hold the profile, the coding style, and `roles/<role>.md` additions. Files named `*.local.md` stay on one machine.

Example: this repository installs its own flow. Its checks and paths are in `.agentic/profile.md`, and its entry point is `CLAUDE.md`.
