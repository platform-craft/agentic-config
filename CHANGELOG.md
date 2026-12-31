# Changelog

## Unreleased

- Add `--allow-resident-models` disjoint-card coexistence to `fleet_queue.py` and `relay.py`. Add sanitization, live TCO amortization curves, and dark-themed 4-tab views to `scatter.html`, and publish the 25-run report bundle under `model-reportcard/reports/fleet-20261230/`.
- Update the Pi harness to allow MCP with active tools, redact `PI_API_KEY` before writing evidence, and support `--lean-spec`. Guard occupied output directories and isolate C++ evaluator builds.
- Add `relay.py` for loopback usage injection, sampler overrides, and credential isolation, plus solo host support and per-task `real_issues` and `spec` splits. Add optional VictoriaMetrics energy telemetry and an offline `scatter.html` plot.
- Limit Radiance fleet responses to 1 MiB. Packed runs can reserve time for cleanup and refuse to unload a model if its load counters change.
- Add a [model report card](model-reportcard/agents/teacher.md) with 18 tasks, shared fixtures, three independent grades per attempt and per-model report templates.
- Pin BetterBench and QualityBench in the default Nix development shell. QualityBench setup stays manual.
- Add the opt-in **Pull request approval** stage. A pull request stays a draft until two peer agents on different models approve its head commit under their own host accounts and CI passes. `[review.pull_request]` on the default branch turns it on.
- The C# language pack allows a loop for effects, streaming, or speed, and no longer for readability or allocation. It then agrees with **Pragmatic functional programming**.
- Add the **Pragmatic functional programming** FLOW section: typed domain data, errors as values, a pure core, one home for each intent, and when to refactor. The design, implementation, and review roles read it. Gate change: the architecture gate asks no citation for such a refactor inside files the change already touches. A new module needs the user's approval before it enters a plan.
- Adopt Antigravity as a multi-model flow: add `core/harness/antigravity.toml`, compose `.agents/agents/<role>.md` subagent wrappers (Gemini Hydrogen for `implementer` and `bug-squasher`; interspersed Neon, Carbon, and Helium models for planning, architecture, review, defense, audit, security, and documentation), update `core/harness/antigravity.md` and `core/FLOW.md`, and enable `antigravity` in `.agentic/agentic.toml`.
- Add `agentic-director census`. It ranks the logged stops by kind, tool, command prefix and target, and names the `allow` entry that would cover each. It only prints. The OpenCode runner now also writes the JSONL decision log (`log_jsonl`). An `unlisted` shell stop logs at most its first two plain words, never the full command. See **Prompt census** in `docs/usage.md`.
- Add `[harness.mcp_denies]` to deny the named tools of a granted server to every role that holds the grant. The composer rejects a generated name that collides with an existing permission key. This repository denies the file-writing and destructive tools of `gitea`, while merge stays open inside the pull-request tool. See **MCP server grants** in `docs/usage.md`.
- State in `docs/usage.md` when a recomposed OpenCode permission map takes effect. A running session's permission decisions come from the map it was created with. An open session keeps enforcing the previous map after a rerun with `autonomous = true`, and a refusal from it names no rule.
- Separate in `docs/usage.md` the tools OpenCode offers a running session from the permission decisions that session makes. The decisions come from the map the session was created with, so a role that must run new decisions needs a new session. A tool that the composed file newly denies disappears from a running session.
- Add `[harness.opencode_mcp_aliases]` for a server that OpenCode registers under another name. Each alias gets the grants and denies of its server. This repository adds `gitea-mcp` for `gitea`, because the `gitea_*` rules did not match that name.
- Fix an OpenCode rule that denied every push of a branch name with a slash, such as `feat/x`. OpenCode reads a backslash in a rule as a slash. A push to `heads/<protected branch>` stays denied.
- Add `[harness] autonomous`. The OpenCode principal, director and writing subagents then run without permission prompts, and every remaining `ask` becomes `deny`. This repository turns it on.
- Add the C# language pack. It denies `dotnet nuget` write commands and one-off package sources, asks before a package or tool is added, and denies `dotnet pack` and `dotnet publish` for read-only roles.
- Fix Claude Code's deny rule for pushes with colon refspecs.
- The principal records what each completed task introduced in the changelog.
- The root opencode.jsonc binds a model for 14 of the 15 shared roles. The watchdog has none.
- The composer writes `.opencode/agents/<role>.md` for each wrapper role except the supervisor roles, marked as generated.
- The Kotlin pack prompts a writing role for Gradle metadata and lock writes (`-M`, `--write-verification-metadata`, `--write-locks`, `--update-locks`). The verification mode stays denied and now covers both dash forms.
- A consumer that updates past the OpenCode wrapper change must track the composed files. Un-ignore the folder, ignore its contents, then negate each path the composer writes: for OpenCode `!.opencode/`, `.opencode/*`, `!.opencode/agents/`, and `!.opencode/opencode.json`. See **Check for drift** in `docs/usage.md`.
