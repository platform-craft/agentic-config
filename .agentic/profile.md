# agentic-watchdog profile

This repository is both the upstream for `core/` and its first consumer. A change under `core/` changes every repository that installs it. Treat it as agent-tooling config (Gate 8).

## Contract

- Standard-library Python only, Python 3.11 or later (`tomllib`). Adding any third-party package, or a manifest that declares one, is a stop: return to the user. The one exception is `uv_build`, the build backend in `pyproject.toml` `[build-system]`. It is a build-time dependency and never a runtime one. The flake's Nix inputs are development and build tooling on the same terms: nixpkgs, and python3, git, uv and uv-build from nixpkgs. Pinned upstream tooling joins them on the same terms: the flake builds `rulesync` from its GitHub release tag, never a runtime dependency (`docs/adr/20261201-upstream-sources.md`).
- The engine is deterministic and never answers "always". A layer can add forbidden patterns. Nothing removes one from `BASE_FORBIDDEN` in `agentic_director/engine.py`.
- Every adapter fails closed: an error becomes a stop or an ask, never an approval.
- Examples to follow: `agentic_director/engine.py` for pure decision logic, `agentic_director/adapters/claude_hook.py` for an adapter, `tests/test_claude_hook.py` for tests.

## Components

| Path | Responsibility |
|---|---|
| `agentic_director/engine.py`, `shell.py` | request in, verdict out, and command tokenizing |
| `agentic_director/policy.py` | layered policy and user grants |
| `agentic_director/adapters/` | one harness adapter per file |
| `agentic_director/liveness/` | liveness stops per source |
| `agentic_director/decision_log.py`, `census.py` | the shared JSONL decision log, and the census that ranks its stops |
| `agentic_director/cli.py`, `__main__.py` | the `agentic-director` command: `watch`, `herdr`, `claude-hook`, `census` |
| `pyproject.toml` | package metadata and the build backend pin |
| `core/` | shared flow, roles, and language packs |
| `.agentic/`, `.claude/` | this repository's own configuration and wrappers |

## Checks

| Purpose | Command | When |
|---|---|---|
| Lint | `ruff check .` | every code change |
| Types | `mypy` (pyproject: strict over `agentic_director` and `scripts`) | every code change |
| Tests | `python3 -m unittest` | every code change |
| Compile | `python3 -m compileall -q agentic_director` | every code change |
| Format | none configured, so keep the surrounding style | author only |
| Agent config references | `python3 scripts/check_references.py` | changes under `core/`, `.agentic/`, `.claude/`, or to `CLAUDE.md`, `AGENTS.md`, `README.md` |
| Voice | `python3 scripts/check_voice.py` | changes to any file in the FLOW Gate 9 scope |
| Harness files | `python3 scripts/compose_harness.py --check` | changes under `core/harness/`, to `scripts/compose_harness.py`, or to `[harness]` in `.agentic/agentic.toml` |
| Rulesync pin and lock drift | `nix develop --command rulesync install --frozen` | changes to `rulesync.jsonc` or `rulesync.lock` |

The reference check reads backticked paths, FLOW section names, wrapper roles, and each role file's FLOW sections line. It does not check Markdown links or files under `docs/` yet.

## Extra gates

None.

## Paths

- Decision records: `docs/adr/YYYYMMDD-<decision>.md`. Specs: none.
- Frozen: `docs/adr/*` bodies once *Implemented*.
- Decision-record archive: `docs/adr/archive/`. A condensed record's original moves here unchanged (FLOW **Frozen records**).
- Deferred-work tracker: issues on the Gitea repository, filed under FLOW Gate 4, each with the condition that activates it.
- Usage docs: `docs/usage.md`. Pull request template: `.gitea/pull_request_template.md`. Gitea fills it in the web form only. An agent opening a pull request through the host integration reads it and follows it.
- Changelog: `CHANGELOG.md`.
- The machine-wide gitignore ignores `.claude/`. The repository `.gitignore` re-includes `.claude/agents/` with `!` negations (FLOW **Configuration levels**). Stage wrappers with a plain `git add -- <path>`.
- Worktrees: siblings of `main/` under the repository folder, one per branch. One folder per branch keeps parallel work apart.
- Push remote: `origin`, over SSH to the Gitea host. It is the only entry in `[publication] remotes`.
- Host: Gitea, `platformcraft/agentic-config`. Each harness has its own API token:
  - Claude Code: the `GITEA_CLAUDE_ACCESS_TOKEN` variable.
  - OpenCode: the `GITEA_AI_ACCESS_TOKEN` variable.
  - Codex: set in the `gitea` MCP server entry of `~/.codex/config.toml`.
- Host integration (FLOW **Publication** step 5): the `gitea` MCP server. This repository configures no `gitea` server for Claude Code. The user's own Claude Code configuration supplies it, and this repository pins no version of it. Codex uses its own `gitea` entry. Fallback: `tea` from `nix shell nixpkgs#tea`.
- A server entry added to `.mcp.json` is agentic config. It gets a Gate 8 review naming the server and its version. A server can act with any token it receives.
- `scripts/link_upstream.sh` runs in every consumer dev shell on entry. A change to it is agentic config. It gets a Gate 8 review naming each command it runs and each path it writes.

## Recurring review findings

- Agent attribution follows `[publication] attribution` in `.agentic/agentic.toml`. This repository allows it. Report a trailer only when it breaks that setting.
- Tests written against an older engine return shape break when stacked branches meet. Merge `main` and re-run before marking ready.
