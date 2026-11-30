# OS-level write containment

Status: *Deferred* (2026-11-29, by the user). Micro VMs are being built in parallel and need one shared agentic config first. Until then the work goes to delivery. The user: "sandbox is chasing perfection when we are pursuing micro vms in tandem, but it's blocked by non unifomr agentic config. hence this repo. the approach now is delivery and advanced security much later". The engine's checks stay the guard, and the shell write check stays best-effort. This record holds the design for when containment is picked up again.

## Context

The permission engine (`agentic_director/engine.py`, `shell.py`) decides each shell command from its text. Reviews on 2026-11-29 found nine bypasses of its write and git-dir checks on main and three more on the best-effort shell write check. Interpreter stdin, script files, globs and variables reach any path the user's account can write, and no text reader sees them. The user set a rule: if the last review of shell write reach still found escapes, stop and switch to a sandbox decision. On 2026-11-29 the user chose "Fix 3, land best-effort", with this record next.

The layout the sandbox must fit:

- Each task is a git worktree. Its common dir (`git rev-parse --git-common-dir`, `.bare` in this layout) sits outside the worktree. It holds objects, refs, `config`, `hooks/`, and one `worktrees/<name>/` folder per worktree.
- The director starts each principal in a Herdr pane. A Claude Code principal runs the engine as a PreToolUse hook. An OpenCode principal runs against an OpenCode server that `agentic-director watch` polls. Codex runs as a cross-harness review peer.
- Users run Linux with Nix. The store is read-only, and the dev shell is entered before the harness starts.
- `allowed_dirs` in the director's configuration names the directories outside the worktree that a session may use.

Harness facts come from each harness's documentation, read on 2026-11-29. A fact marked *unverified* could not be confirmed there. The first implementation unit checks each one with a running process (FLOW Gate 14).

## Decision

Each session the director launches writes only to its **write roots**. The operating system enforces them for the shell and every child process, whatever the command text looks like. The write roots are:

- the task worktree, except its `.git` file and the harness files below.
- each `allowed_dirs` entry.
- a per-session temporary folder.
- for a session that commits (a principal), these common-dir paths only: `objects/`, `refs/`, `logs/`, `packed-refs`, and the session's own `worktrees/<name>/`, except its `commondir`, `gitdir` and `config.worktree`. A review peer gets no common-dir path.

Every other common-dir path stays read-only. This covers `config`, `hooks/`, `modules/`, and the folders of other worktrees. A write there, or a repointed `commondir` or `gitdir`, makes a later git run outside any sandbox read a `config` or hook the agent wrote. Whether commit, fetch, merge and push need any other common-dir path is *unverified*. One gap is known. Git writes lock and state files at the top of the common dir, such as `packed-refs.lock`, `gc.pid`, `gc.log` and `shallow`. So with the top level read-only, ref deletion, `fetch --prune`, `git branch -d` of a packed ref, `pack-refs` and `gc --auto` may fail (*unverified*).

The **harness files** are every file that can declare hooks, MCP servers, permissions or sandbox settings. Today that is `.claude/settings*.json`, `.claude/hooks/`, `.claude/agents/`, `.claude/skills/`, `.claude/commands/`, `.mcp.json`, `opencode.jsonc`, `.opencode/` and `.codex/`. Whether agent, skill and command frontmatter can declare hooks or a permission mode is *unverified*. Unit 1 confirms the list against each harness's documentation. These files run code outside the sandbox or set its roots. They stay read-only in every sandbox, and the engine denies a file-tool write to them.

| | Claude Code | Codex | OpenCode |
|---|---|---|---|
| Contains writes | its built-in sandbox (bubblewrap on Linux) | `--sandbox workspace-write` (bubblewrap on Linux) | `bwrap` around the OpenCode server, started by the director |
| Fixed settings | tracked `.claude/settings.json`, written by the composer from `core/harness/claude.toml` | the `[director] launch` tokens | the director's fixed `bwrap` arguments |
| Per-task roots | `sandbox.filesystem.allowWrite` and `denyWrite` in a settings file in the director's state folder | `sandbox_workspace_write.writable_roots`, set by the launcher (how is *unverified*) | `bwrap` bind arguments |
| Network | the proxy allowlist holds the host of each `[publication] remotes` entry and nothing else | the workspace-write default, off (*unverified*) | open, because the server needs its model API and the director needs its port |
| Reads | open, the default | open | open |

**Claude Code.** The settings are `sandbox.enabled = true`, `sandbox.failIfUnavailable = true`, `sandbox.allowUnsandboxedCommands = false`, and an empty `sandbox.excludedCommands`. An excluded command is matched by its text, which is the weakness this record removes. The director passes the per-task file with `claude --settings <file>`. The flag, its precedence over project settings, and how its arrays merge are *unverified*. A director-written `.claude/settings.local.json` is the fallback, and unit 1 checks both. The roots use `allowWrite`. The record does not use `--add-dir`, because it also widens the file tools (*unverified*). Edit, Write and NotebookEdit do not run inside the sandbox. They stay on the hook's path check and the engine's harness-file deny. The sandbox protects `.claude/settings*`, `.claude/hooks` and `.mcp.json` from Bash. The per-task `denyWrite` adds `opencode.jsonc` and `.opencode/`. The hook, Herdr's agent-state hook and the `gitea` MCP server run outside the sandbox, so liveness and the host integration keep working.

**Codex.** A review peer writes its report inside the worktree, so its `writable_roots` holds only the `allowed_dirs` entries. A Codex principal needs a common-dir allowlist and network for a push. Codex documents no read-only path inside a writable root (*unverified*). The director therefore starts no Codex principal until that is settled.

**OpenCode.** OpenCode has no OS sandbox, so the director starts one OpenCode server per task under `bwrap`. The arguments make `/` read-only, add `/dev`, `/proc` and a private `/tmp`, and bind each write root read-write. They bind the read-only exceptions over the roots, and they end the sandbox with the director. The exact flags and their behaviour are *unverified*. `~/.config/opencode` and the worktree's `opencode.jsonc` and `.opencode/` stay read-only. A permission `allow` written there would hide prompts from the watch loop. OpenCode's data and cache folders, and Herdr's state socket, stay writable, because the server cannot run without them (paths *unverified*). The file tools run in the server process, so they are contained too (*unverified*). The watch loop reaches each server on its own port.

**What stays the engine's job.** A sandbox limits where a write lands, not what a command does inside the roots. These checks stay, unchanged:

- `BASE_FORBIDDEN`, `extra_forbidden` and the project's `deny` rules. They stop force and default-branch pushes, history rewrites, host merges, and `rm -rf` inside the roots.
- The git-config, remote, alias and git-dir checks. They reject early with a hint the agent can act on. They are the only guard for a Codex common dir.
- The secret-text checks and Read denies, because reads stay open.
- The cwd check and the file-tool path checks, because Claude Code's file tools are not sandboxed.
- The MCP checks, the unpublished count and the liveness stops.
- The hook's own install. The hook runs outside the sandbox, so its code loads from a path the session cannot write ([usage](../usage.md#the-agentic-director-command)).

The engine adds one deny: a file-tool write to a harness file.

The shell write check stays as a fallback. It gives an early, readable reject, and it covers a session the director did not launch.

**Failure when the sandbox is missing.** Every path fails closed:

- Before launch, the director checks that `bwrap` runs from its own Nix environment, and also `socat` for Claude Code. On failure it does not open the task and reports to the user.
- Claude Code: `failIfUnavailable` makes a missing sandbox an error instead of an unsandboxed run. `allowUnsandboxedCommands = false` ignores the `dangerouslyDisableSandbox` retry.
- Codex: its behaviour without bubblewrap is *unverified*, so the director's check is the guard.
- OpenCode: if `bwrap` fails, no server starts, and the watch loop stops with `server-unreachable`.
- The director launches no harness on a platform where it has no sandbox, for example OpenCode outside Linux.

**More reach.** A session gets more reach only through `allowed_dirs`, which the user edits in the director's configuration outside the repository. That one list feeds the engine's cwd and path checks and every harness's write roots. Roots are fixed at launch. The agent asks through a stop, the user adds the directory, and the director restarts the session. A grant lifts a command stop. It never widens a write root, and no setting lets a command run outside the sandbox.

**Required and optional.** Required: the write roots, the read-only common-dir paths and harness files, the fail-closed settings and launch check, and the `allowed_dirs` mapping. Every bypass the reviews found was a write outside the worktree or into git config, and each item closes one class. The Claude Code network entry for the push host is required for publication, if the empty default blocks the push (*unverified*). Optional: enforcing the Claude Code keys through managed settings, which bind every session on the machine.

## Constraints

- FLOW **Existing tools first**: Claude Code and Codex use bubblewrap on Linux. The director builds a `bwrap` argument list and writes no sandbox code. Whether nixpkgs packages `bwrap` is *unverified*.
- Profile contract: standard-library Python, and every adapter fails closed.
- Brief exclusion: no engine shell check is removed.
- The Nix store stays readable, and the dev shell environment passes into the sandbox unchanged.

## Consequences

- The composer owns the `sandbox` key of `.claude/settings.json`, as it owns `permissions` today. A sandboxed session cannot write the harness files, so the user runs the composer outside the sandbox.
- FLOW **Launch commands** must let the director, and a principal starting a peer, add write-root arguments after the listed tokens.
- OpenCode runs one server per task, so each watch target names its own server.
- A principal can write the shared objects and the refs of other branches. Host branch protection and the forbidden push rules are the limit.
- Branch tracking writes `config`. A branch the agent creates with tracking, and `git push -u`, then fail inside the sandbox. A yes to the first open question changes the FLOW publish rule and the `git push -u origin *` allow in `core/harness/claude.toml`.
- Home caches are not write roots. `nix shell nixpkgs#tea` and package-manager caches fail inside a sandbox. Host work uses the MCP server.
- A session the user starts by hand is outside this decision. Only the engine's checks guard it.

Follow-up implementation units, as one pull request series:

1. **Write roots and Claude Code.** The director computes the roots, runs the launch check, and writes the per-task settings file. The composer gains a `[sandbox]` table in `core/harness/claude.toml`. The engine gains the harness-file deny. The FLOW amendment and `docs/usage.md` land with it. Runtime evidence: a write outside the roots from `bash` and from `python3 -c` fails, a write to a read-only common-dir path fails, and a commit and a push succeed. So do `fetch --prune`, `git branch -d` of a packed ref, and `gc --auto`.
2. **OpenCode.** The director starts a per-task server under `bwrap`, and the watch configuration gains a per-target server. Runtime evidence as in unit 1, plus a watch slice that reads the server's status.
3. **Codex peers.** The launcher sets `writable_roots` from `allowed_dirs`. Runtime evidence: a peer writes its report, and a write outside the roots fails.

Each unit stops and reports when:

- a harness cannot hold a path read-only inside a writable root, including a missing file such as `config.worktree`. The unit does not drop the exception.
- a sandbox needs a tool outside nixpkgs or a third-party Python package (profile contract).
- unit 2 needs a watch configuration change beyond a per-target server.
- a git operation needs a common-dir path outside the allowlist. The unit does not make that folder writable.

## Answers (user, 2026-11-29)

- Upstream: "expliti remote /origin setting on init of work is better". The director sets the branch's remote and upstream when it opens the task, and publication uses a plain push.
- SSH: "ssh is fine for now, not seeing as an attack vector". The remote stays on SSH.
- Codex principals: "approved".
- Herdr inside the sandbox: not pursued. The record is deferred (see Status).

## Considered options

- **Harden the shell-text checks only.** Twelve bypasses in one day show that text reading cannot hold write reach.
- **Landlock launcher.** It needs no user namespace. Python's standard library has no binding, so it needs a new tool. Its features depend on the kernel version (*unverified*).
- **Wrap only OpenCode's shell.** It needs a documented shell-path setting (*unverified*). The file tools, plugins and language servers would stay outside.
- **Anthropic's sandbox-runtime for OpenCode.** It would add Claude Code's network proxy as a standalone command. Its existence as a packaged tool and its stability are *unverified*. Unit 2 checks it first, under **Existing tools first**.
- **Containers or VMs.** The Nix store, the dev shell, Herdr panes and the TUI all need passing through. The cost is high for the same write roots.
- **One OpenCode server for every task.** It contains each task only to the union of all tasks.
- **`bwrap` around every harness.** Claude Code and Codex already sandbox their shell, and a nested sandbox may fail (*unverified*).
- **`settings.local.json` in the worktree as the only roots file.** A file inside the worktree is safe only while the engine's deny holds. A file outside the worktree does not depend on it. It stays the fallback.
- **`excludedCommands` for `git push`.** It is matched by text.
