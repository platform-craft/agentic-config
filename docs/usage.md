# Usage

The director runs these on the machine. They take no repository-specific input beyond a
configuration file, so any project can use them unchanged.

## `watchdog.py`

Keeps OpenCode principals moving without a human at every permission prompt, and says plainly
when one has stopped.

- It answers a permission prompt `once` when the prompt matches no forbidden pattern. It never
  answers `always`; widening an allow list is a committed configuration change the user makes.
- Decisions come from `agentic_watchdog/engine.py`. It splits each shell command into simple
  commands (`agentic_watchdog/shell.py`) and matches their argv, so text in here-documents and
  quoted arguments is not mistaken for a command. The forbidden list (`BASE_FORBIDDEN`) stops
  hook bypass, force and default-branch pushes, merges other than `origin/main`, tags,
  environment dumps, and recursive force-removal outside `build/` paths. A workspace can add
  patterns through `extra_forbidden`, never remove them.
- Two checks read the raw text, because a clean argv can hide them: secret-looking paths and
  credential variables, and a working directory or `cd` target outside the worktree (plus
  `allowed_dirs`).
- It exits on the first condition that needs a decision, with one `STOP <kind>` line: `forbidden`,
  `question`, `idle`, `server-unreachable`, `disk`, or `unpublished`. It never answers a question.
- Unpublished means a worktree holds more than `max_unpublished_lines` changed lines (untracked
  files included) that are not on its pushed branch. Paths matching `unpublished_exclude` globs,
  such as generated files, are not counted. The director tells the principal to commit,
  push, and open or update its draft pull request (the project's publication rules).
- Idle means the server reports the session idle for `idle_stop_seconds`. A terminal spinner is
  not evidence of work: after a server crash the TUI keeps drawing it.

Run it in slices (`--slice 480`) under whatever supervises the director: a model session that reads
the STOP line and reports, or a user service. Exit code 10 is a stop; 0 is a slice that ended
quietly. Configuration: `watchdog.example.toml`. Keep real configurations out of the repository,
since they hold machine paths.

## Layered policy (`agentic_watchdog/policy.py`)

`load_policy(project_toml, grants_toml=None)` builds one policy from three layers. Each layer
can only add restrictions or record permission the user gave; nothing removes a built-in pattern.

1. **Built-in:** the engine's `BASE_FORBIDDEN` and raw-text checks. The engine always applies
   them; `Policy.forbidden` holds only the project's additions.
2. **Project** (the watchdog configuration file):
   - `mode`: `denylist` (default) or `allowlist`.
   - `extra_forbidden`: regexes on one simple command, added to the built-in list.
   - `allow`: command prefixes as token lists, for example `[["git", "status"]]`. In allowlist
     mode a simple command that matches none of them is a stop.
   - `deny`: regexes on one simple command that the engine denies outright. Nothing else is denied;
     anything else that is not approved is a stop.
   - `allowed_dirs`: absolute directories outside the worktree that a cwd or `cd` may enter.
   - `hung_minutes`, `max_unpublished_lines` (0 disables), `unpublished_check_seconds` and
     `unpublished_exclude` (fnmatch globs).
   - `[[target]]`: `label`, `directory`, and an optional `worktree` root (default `directory`).
     The engine's raw-text check stops a cwd or workdir outside this root.
3. **Grants** (a separate file; see `grants.example.toml`): standing permission the user gave in
   words. The loader refuses a grant unless it has `approved_by = "user"`, a non-empty `user_words`
   quote, a `directory` glob, an `argv` prefix, and exactly one end: `expires = YYYY-MM-DD` or
   `until = "task-close"`. It drops an expired grant and lists its id in `Policy.dropped`.
   `Policy.grant_for(cwd, argv)` returns the grant that covers one simple command, matched token
   by token on the argv prefix. A grant only lifts a forbidden or unlisted stop for that command.

Only the user creates a grant. A director writes one only after the user approved it in words, and
quotes those words. No grant overrides the raw-text checks (secret-looking paths, a cwd outside
the worktree). The grants file holds machine paths, so keep it outside the repository.

## Herdr liveness (`agentic_watchdog/liveness/herdr.py`)

For Claude Code and Codex principals and peers, liveness comes from Herdr's pane status. Add
`harness` (`claude` or `codex`) and `pane` (a pane id such as `w2Z:p2`, or the agent name) to a
`[[target]]`; keep its `directory`, which the policy needs.

```toml
[[target]]
label = "A-review"
directory = "/home/you/dev/project/.worktrees/a"
harness = "codex"
pane = "a-codex"
```

Run `python3 -m agentic_watchdog.liveness.herdr <config> --slice 480`. It polls `herdr agent list`
every `poll_seconds` and exits 10 with one line on the first stop:

- `STOP blocked`: the pane waits on a prompt. For Codex the director reports it and never sends
  keys into the pane.
- `STOP idle`: the pane was `idle` or `done` for `idle_stop_seconds`; its turn ended.
- `STOP gone`: the pane is no longer listed.
- `STOP herdr-unreachable`: `herdr agent list` failed.

A target with `harness = "opencode"` is refused. After an OpenCode server restart the TUI keeps its
old screen and Herdr keeps reporting the pane, so OpenCode liveness comes from the server's
`GET /session/status`, read by the OpenCode adapter.
