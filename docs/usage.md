# Usage

The director runs these on the machine. They take no repository-specific input beyond a
configuration file, so any project can use them unchanged.

## `watchdog.py`

Keeps OpenCode principals moving without a human at every permission prompt, and says plainly
when one has stopped.

- It answers a permission prompt `once` when the prompt matches no forbidden pattern. It never
  answers `always`; widening an allow list is a committed configuration change the user makes.
- The forbidden list (`BASE_FORBIDDEN`) escalates hook bypass, force or default-branch pushes,
  merges, tags, secret-looking paths, environment dumps, and recursive force-removal outside
  scratch build paths. A workspace can add patterns through `extra_forbidden`, never remove them.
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
