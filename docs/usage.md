# Usage

This page describes the tools that agentic-config ships. The director runs the watchdog and hooks.
Each repository runs the harness composer.

## The `agentic-director` command

One command runs every tool on this page. `agentic-director watch` is the OpenCode runner.
`agentic-director herdr` watches Claude Code and Codex. `agentic-director claude-hook` is the Claude
Code hook. `agentic-director census` reads the decision logs and ranks the stops (**Prompt census**).

Each command takes its own arguments. Exit code 10 is a stop. Exit code 0 is a quiet slice.

The package uses the standard library only. `pip`, `uvx` and `uv build` fetch `uv_build` from PyPI at
build time. The Nix package does not.

- Installed: `pip install <agentic-config>` gives an `agentic-director` command. For an ad-hoc run,
  `uvx --from <agentic-config> agentic-director watch <config> --slice 480` works. Never put `uvx` in a hook
  line: it resolves the tool on every call, and the hook has a 10-second timeout.
- No install: `PYTHONPATH=<agentic-config> python3 -P -s -m agentic_director watch <config> --slice 480`.
  `-P` stops Python from putting the current directory on `sys.path`. An agent that writes an
  `agentic_director/` folder into its worktree then cannot take the place of this package.
  `-s` skips the user site folder.
- `<agentic-config>` is an absolute path outside every target's `worktree` and `allowed_dirs`. Never use
  `.agentic/upstream` itself or a relative path. The agent can repoint that link inside its own
  worktree and so run its own code.
- The hook's shell write check is a best-effort guard with named gaps, not a sandbox. Only a path
  that the user's account cannot write fully meets the rule. Prefer these, in order. First, a Nix store path with
  its own GC root, for example `nix build --out-link <path outside every worktree>`. Second, a
  root-owned install. Third, a checkout no target writes to.
- A path taken with `readlink -f .agentic/upstream` has no GC root. It disappears after a lock bump
  and garbage collection, and the hook then fails at import.
- The installed command follows the same rule: install it into an environment that no target can
  write to.

### Nix

The [flake](../flake.nix) builds the command with `uv_build` from nixpkgs.
See **Rulesync (pinned tooling)** for the separate Rulesync pin.
Only the default development shell provides `betterbench` and `qualitybench`.
See [external benchmarks](../model-reportcard/reports/README.md#external-benchmarks) for setup and report paths.

```sh
nix develop <agentic-config>          # enter the default development shell
nix run <agentic-config> -- --help    # run once without installing
nix build <agentic-config> --out-link ~/.local/state/agentic-director/current
```

The `--out-link` is a GC root, so the store path stays until you rebuild or remove the link. Keep it
outside every worktree and `allowed_dirs` entry. The command it holds puts neither the current
directory nor the user site folder on `sys.path`, so it needs no `-P` or `-s`. The hook line becomes:

```sh
AGENTIC_DIRECTOR_CONFIG=… ~/.local/state/agentic-director/current/bin/agentic-director claude-hook || { echo 'agentic-director: hook did not start' >&2; exit 2; }
```

The dev shell lints the Python sources with `ruff check .`. The dev shell and CI must use the
same ruff version, from the nixpkgs revision in `flake.lock`. Raise the CI pin when the lock
moves. The rule baseline lives in `pyproject.toml`: it selects every ruff rule family, and the
`ignore` list plus `per-file-ignores` state each exception and its reason. It passes with no
findings, so a rule change must keep it clean. Widening it stays a deliberate act.

The one complexity rule in force is `C901`: it rejects a function of more than ten branches,
counting each `and` and `or`. The fix it asks for is a split that leaves behaviour as it was.

The dev shell type-checks the package and the scripts with `mypy`. The command reads its strict
settings from `pyproject.toml`. `tests/` is not type-checked. The dev shell and CI must use the
same mypy version, from the nixpkgs revision in `flake.lock`. Raise the CI pin when the lock
moves.

A consumer takes agentic-config as a flake input (see Consumer dev shell). A consumer that only
wants the scripts by path can keep `flake = false` and the `PYTHONPATH` form above.

## `agentic-director watch`

Keeps OpenCode principals moving without a human at every permission prompt, and says plainly
when one has stopped.

- It answers a permission prompt `once` when the prompt matches no forbidden pattern. It never
  answers `always`. Widening an allow list is a committed configuration change the user makes.
- Decisions come from `agentic_director/engine.py`. It splits each shell command into simple
  commands (`agentic_director/shell.py`) and matches their argv. Quoted arguments and here-document
  text are not read as commands, with one backstop: a here-document body line that reads as a
  forbidden command still stops.
- Some commands the scanner cannot read safely. Examples are unbalanced quotes, `case` inside
  `$(...)`, `$(` in an unquoted here-document body, and a quote inside a quoted `$(...)` such as
  `"$(date +'%Y')"`. These are not a stop. The engine rejects them with a short rewrite hint.
- The Claude Code hook answers `deny` with the hint. The OpenCode runner replies `reject` with the
  hint as `message`, which also rejects that session's other pending requests. After
  `REJECT_BUDGET` (3) rejects in a row for one session with no approval between, it prints
  `STOP unparsable` or `STOP rejected`. A session also stops after 10 rejects in one run, whatever approvals come between.
- Known limit: the Claude Code hook is stateless and keeps no reject count.
- The forbidden list (`BASE_FORBIDDEN`) stops hook bypass, force, delete and default-branch pushes,
  bulk staging, discards, history rewrites,
  `find` actions, and host merges. It also stops tags, environment dumps, and recursive
  force-removal outside `build/` paths. It stops `git merge` of any branch other than
  `origin/main`. It stops `curl` or `wget` to a host repository API. Use the host integration
  instead. A workspace can add patterns through `extra_forbidden`, never remove them.
- The engine rejects, with a rewrite hint, what could make the runner's own git run a command.
  It rejects a persistent `git config` write (reads pass) and `git remote add`, `set-url`, or `rename`.
  It rejects an edit of a file under `.git` or a bare `config`, and a shell redirect or `tee` into `.git`, `config.worktree`, `info/attributes`, or `.bare/config`.
  Use `git -c key=value <cmd>` for one command. A forbidden match in the same command still stops.
  These rejects count toward `REJECT_BUDGET`, and the stop line then reads `STOP rejected`.
- Every rule finds the program word through `NAME=value` words, `if` and `while` words, grouping, wrappers, and git options.
  Wrappers: `command`, `exec`, `nice`, `timeout`, `xargs`, `time`, `nohup`, `stdbuf`, `ionice`, `chrt`, `setsid`, `flock`, `taskset`, `strace`, `nix develop -c`.
  A command that names `git` after an unknown wrapper is read from that word.
  A string given to `bash -c`, `eval`, `watch`, `su -c`, or `script -c` is decided as its own command, to depth 3.
  So is the text of `$(...)` or backticks.
  A command that stops on `env` stops first, because `env` is a forbidden word on its own.
- `sudo` and `doas` stop as privilege escalation.
- The engine rejects a one-shot git alias, a function definition, and a program word it cannot find.
  It rejects a write into a `.git`, `.bare`, or home git config path by `cp`, `mv`, `ln`, `sed -i`, `dd`, `tee`, or an interpreter's `-c`.
  Interpreter stdin and script files are not inspected.
  Neither are globs, variables, or git hooks that run a shell string.
  The runner's own hardening covers those.
- The engine rejects a shell write whose target is outside the worktree and every `allowed_dirs` entry.
  Scratch space such as `/tmp` needs an `allowed_dirs` entry.
  Every unquoted `>` names a target, glued to a word or not (`>>`, `>|`, zsh `>!`, fish `>?`, `2>`, `&>`, `>&file`, `<>`).
  Other targets are `tee`, `truncate`, `touch`, `mkdir`, `rm`, `rmdir`.
  Also:  `dd of=`, in-place `sed` and `perl`, and the destination of `cp`, `mv` and `install` (also `-t`).
  Every operand of `ln` counts, so a link to an outside file rejects.
- A relative target is checked from the working directory and from every directory an earlier `cd` may have reached.
  After `cd`, use paths that are inside from the starting directory too.
  `~` expands, symlinks are followed, and a glob must be inside for each file it matches now.
  `/dev/null`, `/dev/stdout`, `/dev/stderr`, `/dev/tty`, `/dev/fd/N` and fd copies such as `2>&1` pass.
  Any other target under `/proc/` or `/dev/` cannot be checked and rejects.
  A target with `$`, backticks, braces, `~user` or a leading `=` cannot be checked, so name a literal path.
- Some text cannot be read with certainty, so it rejects with the same hint.
  Examples are a short option cluster holding `t` (`-vt`) or an abbreviated long option on `cp`, `mv`, `install` or `ln`.
  Another is an `eval` of text with `$`. Removing a symlink that points outside also rejects.
- The write check does not cover `curl -o`, `wget -O` and `-P`, `tar -C` and `-f`, `unzip -d`, `rsync`,
  `git clone`, `git worktree add`, `git -C`, `make -C`, `mktemp`, `chmod`, `chown` or `install -d`.
  It does not read interpreter code or scripts that are sourced or run.
  It does not see `strace -o`, `time -o` or `flock` files, or operands that `xargs` supplies.
- Only destinations count, so a `mv` with an outside source passes.
  The check does not see links made by `cp -l` or `cp -s`, or hard links that already exist in the worktree.
  A `cd` through `CDPATH` is not followed.
- The glob check bounds matches, not directories walked, so a deep glob can be slow. The hook timeout then falls back to the normal prompt.
  `cd` is read as logical, so `set -o physical` or zsh `chase_dots` through an existing outside symlink is not followed.
  A target ending in `)` or a backtick is read without it.
  An existing symlink to `/proc/self` in the worktree is not seen.
  The runner's own hardening covers all of these.
- Two checks read the raw text, because a clean argv can hide them. One finds secret-looking
  paths and credential variables. The other finds a working directory or `cd` target outside the
  worktree (plus `allowed_dirs`).
- It exits on the first condition that needs a decision, with one `STOP <kind>` line. The kinds
  are `forbidden`, `denied`, `unlisted`, `outside`, `unparsable` or `rejected` (repeated rejects), `reply-failed`,
  `policy`, `question`, `idle`, `server-unreachable`, `disk`, `unpublished`, `unpublished-no-base`,
  and `unpublished-check-failed`. It never answers a question.
- Unpublished means a worktree holds more than `max_unpublished_lines` changed lines (untracked
  files included) that are not on its pushed branch. Paths matching `unpublished_exclude` globs,
  such as generated files, are not counted. The director tells the principal to commit,
  push, and open or update its draft pull request (the project's publication rules). A branch
  with no upstream is measured against `origin/HEAD`, then `origin/<default_branch>`
  (`default_branch`, default `main`). With neither, the run stops with `unpublished-no-base`.
- The unpublished count skips symlinks, and a last line with no final newline counts. Counting
  stops once the total passes the limit, so the `lines=` value in the stop line is a lower bound.
  An untracked file over 64 MiB counts as over the limit. The runner's git never runs a repository
  filter, external diff, textconv, or transport command, and never prompts. It needs git 2.45 or
  later. A check that fails for any reason stops with `unpublished-check-failed`.
- Idle means the server reports the session idle for `idle_stop_seconds`. A terminal spinner is
  not evidence of work: after a server crash the TUI keeps drawing it. By default the whole
  directory must show no session. A target can set `session` to the principal's OpenCode session
  ID. That target is then idle when the ID is missing from the status map or shows idle. A busy
  session beside it does not change the result.

The OpenCode runner reads no grants file, because an agent in the worktree can write one.

Run it in slices (`--slice 480`) under whatever supervises the director: a model session that reads
the STOP line and reports, or a user service. Exit code 10 is a stop. Exit code 0 is a slice that
ended quietly. Each decision also goes to the JSONL log `log_jsonl` (**Prompt census**).
Configuration: `watchdog.example.toml`. Keep real configurations out of the
repository, since they hold machine paths.

## Layered policy (`agentic_director/policy.py`)

`load_policy(project_toml, grants_toml=None)` builds one policy from three layers. Each layer
can only add restrictions or record permission the user gave. Nothing removes a built-in pattern.

1. **Built-in:** the engine's `BASE_FORBIDDEN` and raw-text checks. The engine always applies
   them. `Policy.forbidden` holds only the project's additions.
2. **Project** (the watchdog configuration file):
   - `mode`: `denylist` (default) or `allowlist`.
   - `extra_forbidden`: regexes on one simple command, added to the built-in list.
   - `allow`: command prefixes as token lists, for example `[["git", "status"]]`. In allowlist
     mode a simple command that matches none of them is a stop.
   - `deny`: regexes on one simple command that the engine denies outright. Nothing else is denied.
     Anything else that is not approved is a stop.
   - `allowed_dirs`: absolute directories outside the worktree that a cwd or `cd` may enter and a shell write may target.
   - `max_unpublished_lines` (0 disables), `unpublished_check_seconds` and
     `unpublished_exclude` (fnmatch globs), and `default_branch` (default `main`).
   - `[[target]]`: `label`, `directory`, an optional `worktree` root (default `directory`), an
     optional OpenCode `session` ID, and an optional `harness`: `opencode` (the default),
     `claude`, or `codex`. `watch` polls only OpenCode targets, and runs the disk and
     unpublished checks for all of them. Any other value is a `STOP policy`, in `watch` and
     in `herdr`. Both runners also refuse an `idle_stop_seconds` that is not below the slice
     length, because each keeps its idle clock in one process. `idle_stop_seconds = 0` disables
     idle stops in both.
     The engine's raw-text check stops a cwd or workdir outside this root.
3. **Grants** (a separate file, see `grants.example.toml`): standing permission the user gave in
   words. The loader refuses a grant that lacks any of these: `approved_by = "user"`, a non-empty
   `user_words` quote, a `directory` glob, or an `argv` prefix. It also refuses a grant without
   exactly one end: `expires = YYYY-MM-DD` or `until = "task-close"`. It drops an expired grant and
   lists its id in `Policy.dropped`.
   `Policy.grant_for(cwd, argv)` returns the grant that covers one simple command, matched token
   by token on the argv prefix. A grant only lifts a forbidden or unlisted stop for that command.

   It never lifts the outside-write reject for that command's own targets.
   A granted command's nested shell string (`bash -c '...'`) is not decided at all.

Only the user creates a grant. A director writes one only after the user approved it in words, and
quotes those words. No grant overrides the raw-text checks (secret-looking paths, a cwd outside
the worktree). The grants file holds machine paths, so keep it outside the repository.

## Harness permissions (`scripts/compose_harness.py`)

Each harness reads its own configuration file. Copied deny lists drift apart, and agents stop at
prompts for routine checks. The composer writes each target file from the shared templates in
`core/harness/` and one table in your repository. An activated consumer also gets role wrappers (see
**Run it**).

| Target | File | What the composer owns |
|---|---|---|
| `claude` | `.claude/settings.json` | `permissions.allow`, `ask`, `deny` and `additionalDirectories`, and `attribution`. It keeps every other key. |
| `opencode` | `.opencode/opencode.json`, `.opencode/agents/<role>.md` | The whole file: one permission map for each role, and the cost tiers. Each role wrapper holds its description, `mode: subagent`, and the body of the matching Claude wrapper. |
| `codex` | `.codex/rules/agentic.rules` | The whole file: forbidden and prompt prefix rules. |
| `antigravity` | `.agents/rules/agentic-flow.md`, `.agents/agents/<role>.md` | One always-on rules file that points at the shared flow and multi-model delegation. Also one subagent wrapper per non-supervisor role with its model and tool list. |

Keep models and their variants, prompts and MCP servers in the root `opencode.jsonc`. Do not set a permission for a
shared role in `opencode.json`, `opencode.jsonc`, or `.opencode/opencode.jsonc`. The composer checks
both `agent` and `agents` tables for `permission` or `permissions`. It also checks direct `*.md`
files in `.opencode/agent/`, `.opencode/agents/`, `.opencode/mode/`, and `.opencode/modes/`.

A shared role is a role in `core/harness/roles.toml`. The composer grants shared roles through `[harness]`. It
stops with an error when it finds a hand-set permission for one. A tier role model is the one
exception (see **Cost tiers**).

You own the model bindings, because each machine runs different models. A repository without a
`[harness.tiers]` table has no tier, so the composer writes no model for any role. Each role then
keeps the model of the root `opencode.jsonc`. See **Cost tiers** for what a tier caps.

A role that is not in that table is consumer-owned. It owns its own plain permission block. The
composer neither writes nor checks it. The name of an agent is its config key, its agent file name,
or its front-matter `name`. It compares a name exactly, so a near-miss name is a different agent.

The composer reads agent-file front matter only as plain block-style lines. When it cannot read the
matter that way and the file mentions a permission, it refuses the file, even under a non-shared
name. A front-matter `name` must also be one plain inline scalar: one bare word, or one word inside
one matching pair of quotes. The check cannot detect a permission key when YAML escapes hide the
word `permission`.

### Configure it

Add a `[harness]` table to the tracked `.agentic/agentic.toml`. This example is for a Kotlin and
Rust repository:

```toml
languages = ["kotlin", "rust"]

[harness]
targets = ["claude", "opencode", "codex"]
protected_branches = ["main"]
host_api = ["git.example.internal"]
check = [["./gradlew", "check"], ["cargo", "test", "--locked"], ["cargo", "clippy", "--locked"]]
build = [["./gradlew", "build"], ["cargo", "update", "--workspace"]]
decision_records = ["docs/adr/*"]
```

| Key | Meaning |
|---|---|
| `targets` | The harness files that the composer writes. |
| `protected_branches` | The composer denies every role a push to these branches. |
| `host_api` | The composer denies every role `curl` and `wget` to these hosts. Claude Code also denies `WebFetch` to these hosts. Only Claude Code can deny a web fetch per host. OpenCode's `webfetch` and `websearch` permissions take one action and no URL patterns, so OpenCode cannot deny either per host. OpenCode rejects a per-host map with the schema error "Expected PermissionActionConfig". |
| `check` | Command prefixes, as tokens, that every shell role runs without a prompt. |
| `build` | Command prefixes that only writing roles run without a prompt. |
| `decision_records` | Paths that the architect can edit. |
| `shared_dirs` | Directories outside the repository that the composer grants by path, with a read and a write flag per directory. |
| `autonomous` | `true` composes OpenCode maps that never prompt (see **Autonomous mode**). The default is `false`. |

A grant has two tokens or more. The composer refuses a shell, a wrapper such as `xargs`, and
inline Python. The grant `["cargo", "test", "--locked"]` becomes `cargo test --locked *`. It
matches `cargo test --locked` and `cargo test --locked --workspace`, but not a bare `cargo test`.

Add `--locked` to cargo grants. Without it, `cargo test` rewrites `Cargo.lock` after a manifest
change and runs the build scripts of new crates.

Only the tracked file sets these keys. Put personal Claude Code grants in
`.claude/settings.local.json`.

### Language rules

A `languages` entry with a folder in `core/languages/` adds rules for its build tool. These rules
come after the project grants, so a grant cannot lift them.

| Language | Denied for every role | Prompt | Denied for read-only roles |
|---|---|---|---|
| `kotlin` | The `wrapper` task and its abbreviations, such as `w` and `:wrap`. Init scripts: `-I`, `--init-script`, `-g`. JVM and Gradle properties: `-Dorg.gradle.*`, `-Dgradle.*`, any `jvmargs`, `-Pkotlin.daemon*`, a `-D` value in its own word, `--system-prop`, `-Dkotlin.*`. The verification mode: `-F`, `--F`, `-dependency-verification` and `--dependency-verification`, denied with any value. | Lock and metadata writes: `-M`, `--write-verification-metadata`, `--write-locks` and `--update-locks`, each also with the other dash form. | Any task name that contains `publish`. In OpenCode, the four flags in the Prompt column. |
| `rust` | `cargo generate-lockfile`. A bare `cargo update`, or one that names a package. Any `--config`. | `cargo update --workspace`. `cargo install` with `--locked` and `--version`. | Every `cargo update` and `cargo install`. |
| `csharp` | Every `dotnet nuget` write subcommand: `push`, `delete`, `add`, `remove`, `update`, `enable`, `disable`, `trust`, `sign`. A one-off package source or folder: `--source`, `--add-source`, `--configfile`, `--packages`, `restore -s`, and the properties `RestoreSources`, `NuGetPackageRoot`, `RestoreConfigFile`, `RestorePackagesPath`, `RestoreAdditionalProjectSources`, `RestoreFallbackFolders`, in PascalCase or lowercase. A mixed-case spelling is not matched. | `dotnet add package`, `dotnet package add`, `dotnet tool install`, `update` and `restore`, `dotnet new install`. | `dotnet pack` and `dotnet publish`. |

Claude Code checks deny before ask, so a deny wins even when an ask also matches. Claude
Code holds one permission set for the session, so its asks cover every role there.
An ask cannot carve an exception out of a deny, so the Kotlin and Rust packs deny the
blocked forms and let the rest prompt. Codex applies the strictest matching decision, and
`forbidden` beats `prompt`. Codex rules match tokens in the first position only, so a later
option and a value attached to `-F` stay out of reach. Codex forbids every `cargo install`.

A Prompt entry is not a human approval in one harness. The OpenCode runner repeats the engine's
`once` verdict, so a command that only matches an ask runs without a human. Claude Code behaves
differently: a matching ask rule still prompts there, whatever a hook returns. The engine's
built-in list holds no Gradle pattern. Add the pattern below to `extra_forbidden`, as described
above. A harness glob matches raw text and is case-sensitive, so an option typed in another
case matches no rule.

```toml
extra_forbidden = ['\./gradlew.*(?:^|\s)-{1,2}([FM]\S*|dependency-verification|write-(locks|verification-metadata)|update-locks)']
```

The `dotnet` rules follow the same order. A source override is denied before an add-package prompt,
so `dotnet add package Foo --source x` is denied. Codex prompts for the add-package and tool
commands and forbids the `nuget` write subcommands. `dotnet run`, `test` and `build` run repository
code, and a file edit to `NuGet.Config` or a `.props` file is not a command. The review items in the
C# pack cover both.

Grant `./gradlew`, not `gradle`. The Kotlin rules match a launcher that starts with `./gradlew`. The C# rules match `dotnet` only, and a quoted verb or a global option before the verb is not covered.

### Shared directories

List a directory outside the repository when a role needs it without a prompt. Add `shared_dirs`
under `[harness]`:

```toml
shared_dirs = [
  { path = "~/dev/kotlin-frm", read = true, write = false },
]
```

Each entry takes a `path`, a `read` flag, and a `write` flag. The path is absolute or starts
with `~/`, and it holds no `..` and no glob character. The composer refuses an unknown key. It
refuses `write = true` without `read = true`. An entry with `read = false` grants nothing for
read.

Claude Code gets one `Read` rule and one `Edit` rule per entry. A `Read` rule covers every
file-reading tool, and an `Edit` rule covers every file-editing tool. The composer sets
`permissions.additionalDirectories` to the paths that read.

OpenCode gets an `external_directory` allow per role for each path that reads. A path with
`write = false` denies the edit tools for every role. A path with `write = true` allows them
only for the roles whose edit mode is `ask`. Claude Code has no such role limit, because its
one permission set gives every agent the `Edit` allow for a path with `write = true`. Use
`write = false` for a read-only external directory in Claude Code.

Codex stays unchanged. Its rules file holds command rules only, so a file-path grant is not
expressible there.

### Cost tiers (OpenCode)

Tiers cap what each role can spend on OpenRouter. A tier is an alias of the OpenRouter Auto
Router. It routes only to the models in its list, and only under its price ceiling.

`core/harness/tiers.toml` names the four tiers (`cheap`, `build`, `architect`, `premium`) and the
default tier of each role. Your repository names the models and prices. Prices and model ids
change often, so each repository checks them itself and records the date.

Each tier needs an `as_of` date. The composer prints a warning when the date is older than
`max_age_days` in `core/harness/tiers.toml` (30 days). The warning does not change the exit
code. Re-check the models and prices at `https://openrouter.ai/api/v1/models`, then update `as_of`.

This example comes from one repository on 2026-11-23. It puts only `architect` and `reviewer-light`
on tiers. Every other role keeps its model in the root `opencode.jsonc`. The model lists are
placeholders. Replace the models and prices with your own. The example is not a recommendation.

In this example the `architect` list reuses models from the `cheap` list. Do not copy that for a
review gate. A review gate's tier needs models that are not in `cheap`.

```toml
# Prices: USD per million tokens, from https://openrouter.ai/api/v1/models on as_of.
[harness.tiers.cheap]
as_of = 2026-11-23
allowed_models = ["z-ai/glm-5.3-flash", "qwen/qwen3.8-flash", "deepseek/deepseek-v4.1-flash-1017", "tencent/hy4-flash"]
max_price = { prompt = 0.20, completion = 0.70 }
limit = { context = 1000000, output = 32000 }

[harness.tiers.architect]
as_of = 2026-11-23
allowed_models = ["deepseek/deepseek-v4.1-flash-1017", "z-ai/glm-5.3-flash", "tencent/hy4-flash"]
max_price = { prompt = 1.00, completion = 4.00 }
limit = { context = 1000000, output = 32000 }

# Roles that keep the model of the root opencode.jsonc.
[harness.tier_roles]
architect-planner = "none"
architect-reviewer = "none"
implementer = "none"
reviewer = "none"
review-defender = "none"
security-reviewer = "none"
performance-reviewer = "none"
bug-squasher = "none"
documenter = "none"
```

The composer writes `provider.openrouter.models.tier-cheap` and `tier-architect`. Each role with a
tier gets `"model": "openrouter/tier-<name>"`. A role set to `"none"` keeps the model of the root
`opencode.jsonc`. Each role must be `"none"` or have a defined tier. The composer stops with an
error for a role whose tier is not defined.

Set `limit.context` to the smallest context window in the list. A larger value makes OpenCode
compact too late. Do not set a tier role model, or a `tier-*` model, in another OpenCode file. The
composer stops with an error when it finds one.

When no allowed model serves a request under the ceiling, OpenRouter refuses it with a 404. An old
list fails. It does not spend more. An OpenRouter account setting that prevents overrides
replaces the list of each request. The composer cannot see that setting.

Tiers apply to OpenCode only. Claude Code and Codex agents keep their own model settings. The
rules are in the docstring of `scripts/compose_harness.py`.

### MCP server grants

Declare the MCP servers and grant each server to the shared roles that need it:

```toml
[harness]
mcp_servers = ["gitea", "metrics"]

[harness.mcp_grants]
principal = ["gitea"]
director = ["gitea"]
```

OpenCode denies each declared server for shared roles without a grant. A declared name must use
letters, digits, dot, underscore, or hyphen. OpenCode replaces dots with underscores in tool names.
The composer rejects duplicate names and names with overlapping sanitized prefixes.

Deny the named tools of a granted server in `[harness.mcp_denies]`. Each key is a declared server
name. Each value is a non-empty list of tool names:

```toml
[harness.mcp_denies]
gitea = ["commit_write"]
```

The denies reach every role that holds the grant for that server. A per-role list is not a feature.

The composer emits the `<name>_*` key set to `allow` for each granted role. It emits one
`<name>_<tool>` key set to `deny` after that key, per named tool, in configuration order. OpenCode
takes the last matching rule, so each deny wins over the allow. A role without the grant is
unchanged: one `<name>_*` key set to `deny`, no per-tool keys.

The key changes OpenCode output only. The Claude wrapper keeps `mcp__<server>__*` in its allowlist,
because that harness prompts per call. Codex is unchanged.

The composer validates each entry and stops with an error on:

- `mcp_denies` is not a table
- a key that is an alias name or an undeclared server name
- a value that is not a non-empty list of tool names
- a tool name outside `[a-z][a-z0-9_]*`
- a duplicate tool under one server
- a server that no role of `[harness.mcp_grants]` holds
- a generated MCP key that equals an existing permission key in a role map

The error names the colliding key and the role, and the run writes nothing. A deny that lands
before the wildcard allow does nothing, and the key it replaces loses its meaning.

A name must equal the name under which each harness registers the server. A mismatch is silent: no
grant and no deny applies. The composer cannot see the registered names.

The composer cannot see the tools of a running server, so two cases deny nothing. The composer
accepts a tool name the server does not expose. A server that holds a grant but appears in no row
of the table denies nothing.

OpenCode can register a server under a second name. List that name in the alias table:

```toml
[harness.opencode_mcp_aliases]
gitea = ["gitea-mcp"]
```

Each key is a name in `mcp_servers`. Each value is a non-empty list of other OpenCode names. An alias
gets the same `allow` or `deny` as its server, here `gitea-mcp_*` as well as `gitea_*`. The same
per-tool denies follow each alias prefix: `gitea-mcp_commit_write` denies as `gitea_commit_write`
does. The name rules above also apply to aliases. The table changes no Claude Code or Codex output.

The composer covers the shared roles and OpenCode principal. Consumer-defined roles and roles in
global configuration remain the user's choice. User global permissions remain the user's choice.

Undeclared servers are outside the grant. An undeclared server or custom tool with an overlapping
name can match a declared server's rule. Keep their names distinct.
OpenCode's built-in agents are not composed roles. They keep every MCP server.

OpenCode agent files use plain frontmatter for the shared-role source check. The composer refuses
non-plain frontmatter containing `tools`, `permission`, or a declared server name. This applies to
consumer roles too. The check matches literal text and does not decode YAML escapes.

The composer checks Markdown files in `.opencode/agent/`, `.opencode/agents/`, `.opencode/mode/`,
and `.opencode/modes/`, including subfolders. Frontmatter must open with a plain `---`, or the check
can miss a grant. `--check` and normal composer runs refuse symlinked `.opencode` folders, scanned agent folders, and agent files.

Claude subagent wrappers allow only their listed tools. The composer adds each granted MCP server
to that role's allowlist. Claude principal and director sessions are not subagent wrappers.

Codex read-only roles inherit the parent session's sandbox, approvals, and MCP servers. Only their
instructions confine them. The composer does not enforce per-role MCP grants for Codex. See the
[Codex subagent documentation](https://learn.chatgpt.com/docs/agent-configuration/subagents).

### Supervisory roles

The `director` sits between the user and one principal per task, and the `watchdog` reports each
principal's stops. The composer writes a least-privilege OpenCode map for each of them.

Each map denies edits outside the role's iteration directory. Each map denies `webfetch` and
`websearch`. The watchdog's bash map allows only its two `agentic-director` monitors and one
`herdr pane read`. The composer denies every other command to it, except a language pack's ask,
so the four Kotlin write flags prompt there. The director's bash map allows
the commands that its role file names: read-only git, the worktree lifecycle, and herdr session
commands. Anything its role file does not name prompts or denies.

**Autonomous mode** changes the director map and turns the watchdog's prompts into denies.

Claude Code permissions apply to the whole session and every subagent, so these roles get no
per-role Claude map. The director is a primary, never a Claude subagent, so it stays unwrapped for
consumers (see the wrapper rule in **Reference check**). Models for both roles stay in your root
`opencode.jsonc`, because their default tier is `none`.

### Antigravity

Add `antigravity` to `targets` and the composer writes one rules file
(`.agents/rules/agentic-flow.md`) and one subagent wrapper per non-supervisor role
(`.agents/agents/<role>.md`). Antigravity loads every `.md` file in `.agents/rules/` as a
workspace rule. The frontmatter sets `trigger: always_on`, so the file applies to every session
(https://antigravity.google/docs/rules/).

The body points at `core/FLOW.md`, `core/roles/`, `.agentic/agentic.toml`, and `.agentic/profile.md`. It instructs the main session to run strictly as a multi-model flow via `invoke_subagent`. It also lists the protected branches and `host_api` hosts as instruction lines. The composer does not write `AGENTS.md`. Antigravity loads that hand-written file as an always-on rule.

Each `.agents/agents/<role>.md` wrapper carries YAML frontmatter with `name`, `description`, `model` from `core/harness/antigravity.toml`, and `subagent: true`. It also sets `mainAgent: false`, plus `tools` and `commandExecutionPolicy` from `core/harness/roles.toml`. `implementer` and `bug-squasher` use `Gemini Hydrogen (Medium)`. Other roles use interspersed Neon, Carbon, and Helium models so each review gate differs from the stage it checks. Commit `.agents/` with `.gitignore` negations (`!.agents/`, `.agents/*`, `!.agents/agents/`, `!.agents/rules/`).

`protected_branches` and `host_api` fill the instruction lines. `check`, `build`,
`decision_records`, and `shared_dirs` add nothing. Antigravity documents no repository permission or
command allow/deny file (https://antigravity.google/docs/customization-discovery). A grant written
into a rule would tell the agent a permission the harness cannot give. Commit the `.agents/` folder
like the role wrappers.

Antigravity cannot express these, and the composer states each one as a gap instead of
approximating:

- Per-role permission maps. Antigravity's permission rules apply to a session, and the docs show
  no per-role command map in the repository. The `roles.toml` classes are not expressible
  (https://antigravity.google/docs/permissions).
- Command allow and deny lists. The `[harness] check` and `build` grants have no repository file.
  They live in `~/.gemini/antigravity-cli/settings.json` or in the App settings
  (https://antigravity.google/docs/permissions?tab=cli).
- `host_api` denies. The file carries them as instructions only. The Antigravity sandbox has no
  network access by default. Only granted domains leave it, at user level rather than by a
  repository grant (https://antigravity.google/docs/sandbox).
- `decision_records` and `shared_dirs` path grants. The `read_file` and `write_file` rules exist
  in the permission engine but are not repository-readable, so no path grant ships.
- Cost tiers. Tiers apply to OpenCode only. Antigravity adds nothing new.
- Workflows. Not written, and not a gap: workflows are deprecated and Agent skills are the
  successor (https://www.antigravity.google/docs/ide/workflows).

### Autonomous mode

Use autonomous mode when you want to review pull requests and not permission prompts. Add one key
under `[harness]`, then run the composer:

```toml
[harness]
targets = ["claude", "opencode"]
autonomous = true
```

It changes OpenCode only. The Claude Code and Codex files stay the same.

| Role | Shell | Edit tools | Read and edit tools outside the repository |
|---|---|---|---|
| `principal`, `implementer`, `bug-squasher`, `documenter` | Runs every command that no rule denies. | Allowed, except the agent configuration and secret paths. The `principal` also cannot edit a worktree under `agent-artifacts/`. | Only the `shared_dirs` that read. |
| `director` | Runs every command that no rule denies. It cannot push. | Its iteration directory only. | Allowed. |
| Read-only roles and `watchdog` | No new command. | No change. | No change. |

For example, the `principal` map composes these decisions:

| Command | Decision |
|---|---|
| `herdr agent list` | runs |
| `git push -u origin feat/x` | runs |
| `git push -u origin HEAD` | denied |
| `git push origin feat/x` | denied |
| `git push -u upstream feat/x` | denied |
| `git -C ../x push` | denied |
| `git commit --amend` | denied |

No composed map holds an `ask`. A rule that prompts without this mode denies with it. This includes
the Gradle lock and metadata writes, and the package and tool commands of the language packs. Run
those yourself when a task needs them. A repeated tool call (`doom_loop`) stops.

After you run the composer with `autonomous = true`, an open session keeps the permission decisions
of the map it was created with (see **Run it**). A refusal from that map is indistinguishable from
policy, because a refusal names no rule.

Autonomous mode needs the branch name in a push. Write `git push -u origin <branch>`, because
`HEAD`, `@` and a push with no branch can push `main`.

The mode also denies these commands to the roles that it opens:

- a plain `git push` in any other form, and a push with `--tags`, `--follow-tags`, `HEAD` or `@`
- a push after a variable assignment, `timeout`, `nix`, `command` or a path to `git`
- `push`, `clean`, `reset --hard`, `checkout -f`, bulk `add` and `remote add` after a global option
  such as `git -C <path>`
- forced forms of `git branch`, `git switch`, `git checkout` and `git worktree remove`
- `git reset --hard`, `git checkout .` and `git restore .`
- bare `git stash`, and `git stash drop`, `clear` and `pop`
- recursive removal such as `rm -r`
- `git tag`, `git filter-branch`, `git config`, `git remote add` and `git remote set-url`
- `sudo`, `su`, `set` and `env -*`
- a command that names a `_TOKEN` or `_API_KEY` variable, a process environment file, or the `tea`
  or `gh` configuration
- `tea api`, `tea pr merge` with its `m` alias, and `gh pr merge`

The global option rules match the verb after a space, anywhere in the command. A path such as
`../chore_cleanup` does not match.

The edit tools cannot change `.opencode/`, `opencode.json*` or `.claude/settings.json`. Change agent
permissions through `core/harness/` and the composer. A shell command can write past this rule.

The outside-directory limit covers the read and edit tools, `cd`, and the working directory of a
command. Other shell arguments reach any path that your user account can reach. List each outside
directory that a role needs in `shared_dirs`. A consumer must list the target of
`.agentic/upstream` when OpenCode treats it as outside the repository.

Autonomous mode is an accident guard and not a security boundary:

- The rules match the command text. `sh -c`, `python3 -c`, shell quoting and scripts pass them.
  Other prefixes and option orders can pass them too.
- No operating system isolation exists.
- An opened role has your network access and the tokens in its environment. It can read or send a
  token. `export -p` and `declare -p` print the environment, and no rule can stop them.
- Other destructive commands run, such as `git reset --merge` and `rm -vr`.
- The `gitea` MCP grant includes merge, because merge lives in the same pull-request tool as
  creating one. This repository's rule is that the user merges.
- An opened role can drive other panes and sessions, including answering their prompts. Only role
  text forbids it.
- `agentic-director watch` judges permission prompts only. These roles raise none for a shell
  command or an edit, so its forbidden list does not see them.

Protect `main` on the host. Branch protection is the real merge gate.

### Run it

Run the composer from the repository root after you change `[harness]` or `languages`, or after you
activate `.agentic/upstream`:

```
$ python3 <agentic-config>/scripts/compose_harness.py
compose_harness: 41 files, 41 written
```

This repository composes both harnesses. Its `[harness]` table lists
`targets = ["claude", "opencode"]`. A director runs this repository's principal
against a local OpenCode server. The server URL is machine-local, so the
command writes it as `<server>`:

```
$ opencode attach <server> --dir <worktree>
```

The root `opencode.jsonc` sets `default_agent`, so a new session starts as the
`principal` agent.

The composer writes each file to a temporary file in the same folder, then replaces the outputs one
by one. If a replace fails, the error names the path that failed and lists the outputs already
replaced, and the composer removes its temporary files. The set is not atomic, so a failure can leave
a partial update. Fix the cause and rerun the composer. A rerun reconciles the files.

A tool that the composed file newly denies disappears from a running session. Its permission
decisions come from the map it was created with, so a role that must run new decisions needs a new
session.

For the example above, `.claude/settings.json` gets these allows:

```json
"allow": [
  "Bash(git add -- *)",
  "Bash(git commit *)",
  "Bash(git push -u origin *)",
  "Bash(./gradlew check *)",
  "Bash(cargo test --locked *)",
  "Bash(cargo clippy --locked *)",
  "Bash(./gradlew build *)",
  "Bash(cargo update --workspace *)"
]
```

OpenCode uses the last rule that matches, so the order of each map is the contract. The
`reviewer` map has this order:

```
"*": "deny"                      the default for a read-only role
"git status": "allow", ...       shared read commands
"./gradlew check *": "allow", ...  project check grants
"./gradlew* -M*": "deny", ...    the Kotlin write rules: asks for writers, denies here
"./gradlew* w *": "deny", ...    Kotlin, Rust and C# rules
"git *--no-ver*": "deny", ...    shared denies
"git push*": "deny"              read-only roles cannot stage, commit or push
"./gradlew *publish*": "deny", ...  language rules for read-only roles
```

The Codex file starts with the shared rules and adds each language's rules:

```python
prefix_rule(
    pattern = ["cargo", ["generate-lockfile", "install"]],
    decision = "forbidden",
    ...
)
```

Every tree the composer runs against that is not its own repository also gets role wrappers, with or
without an `.agentic/upstream` link. The composer writes one `.claude/agents/<role>.md` per wrapper
in its own `.claude/agents/` folder, and rewrites every backticked `core/` path to
`.agentic/upstream/core/`. A present `.agentic/upstream` must resolve to the composer's own tree. The
wrapper stage runs with or without a `[harness]` table.

With `codex` in `[harness].targets`, the composer also writes `.codex/agents/<role>.toml` for the
same roles. These files have a generated marker and contain no model settings. Other Codex role files
stay untouched. Both normal runs and `--check` refuse a same-named file without the marker.

Before removing an unmarked file, move its needed settings. Set a default model in
`[agents].default_subagent_model` in `.codex/config.toml`, or select a model when spawning the role.
The default applies to all subagents, so use spawn selection for distinct role models. Migrate any
other needed settings, delete the unmarked file, and rerun the composer. The
[Codex subagent documentation](https://learn.chatgpt.com/docs/agent-configuration/subagents) describes
model selection. A marked file follows normal drift checks and repair.

With `opencode` in `[harness].targets`, the composer also writes `.opencode/agents/<role>.md`. The set
is the `.claude/agents/` wrappers, minus `principal` and `director`, minus the roles whose `shell` is
`supervisor` in `core/harness/roles.toml`. A supervisor is a primary or a supervised process, never a
dispatched subagent, and `default_agent` already selects the principal. Each file holds only
`description` and `mode: subagent` in its front matter, and the body of the matching Claude wrapper
under a generated marker. The composer writes the file so a role-list change upstream is drift CI
catches, not a silent consumer commit.

Some machines' global gitignore hides `.opencode/`, and this repository's `.gitignore` shows the
fix. Un-ignore the folder, ignore its contents, then negate each path the composer writes:
`!.opencode/`, `.opencode/*`, `!.opencode/agents/`, and `!.opencode/opencode.json`. Those four are
the OpenCode case, and the set follows `[harness] targets`: **Harness permissions** names the files
each target writes. FLOW **Configuration levels** owns that rule. A composed file that stays out of
the commit can pass a working-tree run and fail the gate. **Check for drift** names that gate.

A normal run and `--check` refuse a same-named file without the marker, before they write anything.
Move the front matter and body such a file needs to the entry for that role in `opencode.jsonc`, then
delete it and rerun. For a composed role, the composed file now supplies `prompt`, `mode`,
`description`, and `tools`, so delete those keys. Keep `model`, `variant`, any deny you still need,
and repository-specific keys.

Measured with the 1.x templates against OpenCode 2.4.5, the default of `experimental.subagent_depth`
is 1, so a subagent cannot start a subagent. Dropping `tools.task = false` is your choice. On a
version with a different default, a subagent can start a subagent, so keep the key there. The
composer leaves `.opencode/agents/principal.md` hand-written, because `default_agent` selects the
principal as the primary.

### Check for drift

CI runs the composer with `--check`. It writes nothing. The composer reports wrapper drift like any other
output. It prints each file that differs:

```
$ python3 <agentic-config>/scripts/compose_harness.py --check
drift: .codex/rules/agentic.rules; run scripts/compose_harness.py
compose_harness: 41 files, 1 drifted
```

| Exit code | Meaning |
|---|---|
| 0 | The composer wrote the files, or they are in sync, or it found nothing to do. Nothing to do means the tree is the composer's own repository or its `.agentic/upstream` names a different tree, and it has no `[harness]` table. |
| 1 | `--check` found drift. The composer writes nothing. |
| 2 | An error, such as a bad token or a hand-set OpenCode permission. The composer writes nothing. |

A `--check` run from a store path covers the consumer wrappers too, as `lib.harnessCheck` does. A
store copy of this repository holds no `.agentic/upstream` link.

A consumer treats the Nix `lib.harnessCheck` run as its drift gate. The composer compares the files
on disk under `--root`, which defaults to the current directory. A working-tree run then reports no
drift while a generated file sits there untracked. When a flake source is under git, Nix puts only
tracked files in the store copy, so the untracked wrapper fails there. This repository exposes no
`checks` output. Its gate is the CI working-tree check on a fresh checkout, where git writes only
tracked files.

The composer treats only the checkout it runs from as its own repository. Running it with `--root` at
another checkout or worktree of this repository treats that tree as a consumer tree, which is not a
supported use. Each checkout runs its own composer.

### Limits

The rules match the command text. Shell quoting, `sh -c` and `git -C` reach the same
programs. A check grant runs repository code, so a read-only role can run code that it
wrote in its iteration directory. Gradle runs abbreviated task names, so `./gradlew check
pTML` passes the publish deny. The pack matches named options on a `./gradlew` launcher
only, so `--refresh-keys`, `--export-keys`, a `gradle.properties` mode, and `GRADLE_OPTS`
sit outside them. Branch protection on the host and the watchdog are the real limits.

OpenCode reads a backslash as a slash, so no OpenCode rule can match one. A shell escape in a
branch name can pass the push denies there.

Answer OpenCode prompts with "once". An "always" reply overrides a deny for the rest of the
session.

The Language rules table names the flags that stop the command before it runs: the Prompt column
prompts, the denied columns block. Whether a subagent's prompt reaches you is unverified, so
run these flags from the principal. OpenCode binds `down` to `session.child.first`, the subagent
picker, and `return` to `composer.subagent.select`, the child session. A read-only role gets no
ask in OpenCode. A watched session can answer that stop itself, and `extra_forbidden` is how you
add a Gradle stop. Whether a prompt auto-denies in a headless `opencode run` stays unverified.

## Reference check (`scripts/check_references.py`)

The reference check finds missing backticked paths, unknown FLOW headings, role files whose `FLOW sections:` line omits a section they cite, and invalid Claude role wrappers.
Run it from this repository with:

```sh
python3 scripts/check_references.py
```

A consumer can keep shared files outside its own tree. After shell activation, run this command from the consumer root:

```sh
python3 .agentic/upstream/scripts/check_references.py \
  --root . --upstream-root .agentic/upstream
```

Both path arguments use the command's working directory.
Without `--upstream-root`, the checker uses only `--root`, which defaults to the checker's repository.
With `--upstream-root`, `.agentic/upstream` must resolve to that selected tree.
Missing, broken, or mismatched activation fails the check. The checker neither repairs activation nor searches for another checkout.

Shared FLOW, role, and language documents come from the upstream tree.
Their backticked paths use that tree's root.
Consumer documents and Claude wrappers come from the consumer tree.
Their backticked paths use the consumer root, with no fallback for missing local `core/` paths.
FLOW section references use the headings of the selected upstream `core/FLOW.md` and `core/flow/*.md`.

Each role file needs exactly one `FLOW sections:` line. It lists `core/flow/<section>.md` files, or says `all` or `none`.
The check requires the line to list the file of every FLOW section the role cites, and Gate references count as the Gates section.

Every Claude wrapper must be a regular file with exactly one matching frontmatter `name`.
It must name its own selected upstream role in its body, not only a project role.
Every shared role except `principal` and `director` must have a consumer Claude wrapper.
Partial Claude role installations therefore fail this check.
The activation boundary can be a symlink. Inner shared role folders, shared role files, and Claude wrapper folders cannot be symlinks.

Run the composer before this check. It writes each consumer Claude wrapper. Hand-write none of them.

Exit code 0 means no problems. Exit code 1 means the checker found missing, unreadable, or invalid inputs.

The scanner reads fixed root documents, `.agentic/profile.md`, shared FLOW sections, roles, and languages, and `.claude/agents/*.md`.
It does not scan `docs/`, parse general Markdown links, or validate OpenCode or Codex agent discovery.
Check relative Markdown links and changed documentation examples manually.
Use each native harness to check its own agent discovery.
Passing this checker does not prove complete consumer adoption or permission correctness.

## Claude Code hook (`agentic_director/adapters/claude_hook.py`)

A synchronous PreToolUse hook for Claude Code principals. For each tool call it builds a request
and asks the engine. The request holds a `Bash` command, a file path, or the arguments of an
`mcp__` tool.

| Engine verdict | Hook decision | Effect |
|---|---|---|
| `once` | `allow` | This one call runs without a prompt if no settings deny or ask rule matches it. |
| `stop` | `ask` | The normal permission prompt, with the stop kind and detail as its reason. |
| `deny` | `deny` | The call is refused (only for the project's `deny` list). |

With `mcp__.*` in the matcher, the hook stops an MCP call whose name holds a risky verb. These
verbs include `merge`, `delete`, `admin`, `remove`, `trash`, `transfer`, `force_push`, and `unlink`.
A write tool also stops on `tag`, `release`, `archive`, or `protection`. A read such as `list_tags`
passes. The hook also reads the call's arguments.

A merge method or merged state, a write to `main` or `master`, or a secret-looking path stops the
call. A pull request with `base` set to `main` passes. Arguments longer than 65,536 characters also
stop it. The watchdog approves every other MCP call, such as a send or a create. Without the
matcher, Claude's own prompt asks for those calls.

The project's `deny` and `extra_forbidden` patterns also match MCP tool names, in any case. In
allowlist mode, list an MCP tool by its full name in lower case, for example
`allow = [["mcp__gitea__get_pull_request"]]`. The hook lowercases tool names.

It never edits permission rules and never answers "always". An error in the hook is an `ask`. Every
decision is appended to a JSONL log (`AGENTIC_DIRECTOR_LOG`). The target is the `[[target]]` whose
`worktree` contains the call's cwd. A cwd under no target is a stop.

A log line holds the time, tool, target label, file path (file tools only), verdict, stop kind, and
the matched rule or grant id. An `unlisted` shell stop also holds a safe command prefix (**Prompt census**).
It never holds the full command text, MCP arguments, or a cd target.

The hook creates a new log as `0o600` in a `0o700` folder, and sets an existing log it owns to `0o600`. A log
written before this version can hold command text and secrets. Delete it, and run `chmod 700` on an older log folder. The hook refuses a log
folder that is a symlink, is not yours, or others can write to. It will not follow a symlinked log
file.

Add it to the principal's settings (not the repository's shared settings unless the user asks):

```json
{
  "hooks": {
    "PreToolUse": [{
      "matcher": "Bash|Read|Edit|Write|NotebookEdit|mcp__.*",
      "hooks": [{
        "type": "command",
        "command": "AGENTIC_DIRECTOR_CONFIG=$HOME/.config/agent-watchdog/project.toml AGENTIC_DIRECTOR_GRANTS=$HOME/.config/agent-watchdog/grants.toml PYTHONPATH=<agentic-config> <python3> -P -s -m agentic_director claude-hook || { echo 'agentic-director: hook did not start' >&2; exit 2; }",
        "timeout": 10
      }]
    }]
  }
}
```

The hook reads three variables. `AGENTIC_DIRECTOR_CONFIG` is the project file and is required.
`AGENTIC_DIRECTOR_GRANTS` is the optional grants file. `AGENTIC_DIRECTOR_LOG` is the log path, and it
defaults to `~/.local/state/agent-watchdog/claude-hook.jsonl`.

`<python3>` is the absolute path of an interpreter the agent cannot write, such as `/usr/bin/python3`. Do not
use a `PATH` lookup. The `||` clause makes a hook that cannot start exit 2, which blocks the call and
shows the message. Without it, a hook that fails at import is a non-blocking error. Claude Code then
applies its own permission mode, and bypass mode lets every call through.

The hook passes the target's worktree as the request `root`. It maps `Edit`, `MultiEdit` and
`NotebookEdit` to `edit`, and `Write` to `write`, so the engine stops a write outside the worktree.

## Prompt census (`agentic_director/census.py`)

The census shows which permission prompts stop most often, so that one allow-rule change can remove
most of them.

Both adapters append one JSONL line for each decision (`agentic_director/decision_log.py`). The Claude Code
hook writes to `AGENTIC_DIRECTOR_LOG`. The OpenCode runner writes to `log_jsonl` in its configuration, which
defaults to `~/.local/state/agent-watchdog/opencode.jsonl`. The runner keeps its text `log` of approvals
too. An OpenCode line also holds the prompt id, so a prompt that stops in many slices counts once.

What a line holds:

- The time, tool, target label, verdict, and stop kind.
- The file path for a file tool, and the rule or grant id that matched.
- For an `unlisted` shell stop, a `prefix`: at most the first two words of the command that stopped.
  A word is kept only when it is a plain word of at most 32 characters that matches no secret pattern.
  A plain word holds letters, digits, `.`, `_`, `/` and `-`, and has no `=`.
  The second word must also be a subcommand: lower-case letters and `-` only.
  The first word that fails ends the prefix, and no word follows `cd` or `pushd`.
  So `FOO=bar make` gives no prefix, `python3 -m x` gives `python3`, and `mytool hunter2Pass` gives `mytool`.
- On OpenCode, the path only for the `read`, `edit`, `write` and `list` tools. A URL or a search pattern is not logged.

What a line never holds: the full command text, MCP arguments, a cd target, or a second word with digits or capitals.
A second word that is a short lower-case password can still be logged. Read each row before you copy it into a policy file.
The log never changes a verdict. A log that cannot be written gives a message on stderr, and
the decision stands.

Run it:

```
agentic-director census                       # both default logs; a missing log is skipped
agentic-director census a.jsonl b.jsonl       # named logs
agentic-director census --since 2026-12-01    # lines from this date on
```

The output gives the totals per verdict, and the count of lines and logs it skipped. Then it gives one row for each
group of stops (kind, tool, prefix, label), most frequent first. Each row names the setting that would cover it:

```
     2  unlisted  tool=bash  prefix=git push  label=A  ->  allow = [["git", "push"]]
     1  unlisted  tool=mcp__gitea__issue_write  prefix=-  label=A  ->  allow = [["mcp__gitea__issue_write"]]
     1  forbidden  tool=bash  prefix=-  label=A  ->  forbidden: needs the user
```

The census only prints. It never edits a policy file. The director turns the output into one change for the user:

1. Run the census over the logs since the last allow-rule change.
2. Take the `unlisted` rows at the top. Drop a one-word prefix unless the full command is safe for every argument.
   Drop an interpreter or script prefix, such as `bash run.sh` or `python3 x.py`: the agent can change the script.
3. Put the chosen `allow` entries in one pull request against the project policy file, with the count for each row.
4. The user approves or edits that pull request. `forbidden` and `outside` rows always stay with the user.

## Herdr liveness (`agentic_director/liveness/herdr.py`)

For Claude Code and Codex principals and peers, liveness comes from Herdr's pane status. Add
`harness` (`claude` or `codex`) and `pane` (a pane id such as `w2Z:p2`, or the agent name) to a
`[[target]]`. Keep its `directory`, which the policy needs.

```toml
[[target]]
label = "A-review"
directory = "/home/you/dev/project/.worktrees/a"
harness = "codex"
pane = "a-codex"
```

Run `agentic-director herdr <config> --slice 480`. It polls `herdr agent list`
every `poll_seconds` and exits 10 with one line on the first stop:

- `STOP blocked`: the pane waits on a prompt. For Codex the director reports it and never sends
  keys into the pane.
- `STOP idle`: the pane was `idle` or `done` for `idle_stop_seconds`. Its turn ended.
- `STOP gone`: the pane is no longer listed.
- `STOP herdr-unreachable`: `herdr agent list` failed, or its output had the wrong shape or an
  unknown `agent_status`.
- `STOP policy`: the configuration is invalid.

`herdr.py` skips a target with `harness = "opencode"`. After an OpenCode server restart, the TUI keeps its
old screen and Herdr keeps reporting the pane. OpenCode liveness therefore comes from the server's
`GET /session/status`, which the OpenCode adapter reads.

When the director runs both monitors, each slice is 240 seconds. An idle stop can come up to about
one slice plus `idle_stop_seconds` late, and an OpenCode prompt can wait up to one Herdr slice.

## Consumer dev shell (`scripts/link_upstream.sh`)

A consumer repository pins one revision of agentic-config in its `flake.lock`. Its dev shell links
that pinned tree to `.agentic/upstream`, so every shell entry sees the same upstream files. The
script only links. It never copies, and it never replaces a folder you made.

Add the input, and follow nixpkgs to it. The consumer dev shell and the drift gate use it:

```nix
inputs.agentic-config = { url = "git+https://git.infra.lan.animus.design/platformcraft/agentic-config.git?ref=main"; inputs.nixpkgs.follows = "nixpkgs"; };

devShells.default = pkgs.mkShell {
  inputsFrom = [ agentic-config.devShells.${system}.consumer ];
  shellHook = builtins.readFile ./devshell-hooks.sh;   # consumer-only additions (optional)
};

checks.${system}.agentic-harness = agentic-config.lib.harnessCheck { inherit pkgs; root = ./.; };
```

The `consumer` shell adds python3, git and rulesync, and links on entry. mkShell puts your own `shellHook`
after ours. The hook exports `AGENTIC_UPSTREAM_LINKED` only when `.agentic/upstream` resolves to
that pinned tree. A consumer that does not use `mkShell` puts `agentic-config.lib.consumerShellHook`
in its own hook. A consumer can export `AGENTIC_CONFIG_REV` and `AGENTIC_CONFIG_NARHASH` in its own
hook.

On each shell entry the hook also links the curated `herdr-core` skill into `.claude/skills/`,
`.agents/skills/` and `.opencode/skills/`. The link source is the curated copy under the pinned
input, the absolute target folder the script receives. In a consumer dev shell that input is a Nix
store path. The script reads that source directly, so skill links do not depend on the
`.agentic/upstream` tree link. A stale link is refreshed and the script never copies.

A consumer-owned folder of that name wins with a warning and is skipped. A symlinked harness
directory or `skills` folder is skipped. Every skip exits 0.

Add `.agentic/upstream` and the three linked skill paths to the consumer's `.gitignore`, and keep `git`
in the shell packages. The linked paths are `.claude/skills/herdr-core`, `.agents/skills/herdr-core`
and `.opencode/skills/herdr-core`. The script finds the root with `git rev-parse --show-toplevel`, so
each worktree gets its own link.

| State of `.agentic/upstream` | Action |
|---|---|
| Link to the pinned tree | None |
| Missing, link to another folder, or broken link | Link to the pinned tree |
| Real folder or file | Warn on stderr and leave it. Move it away to get the link. |
| Not in a repository | Warn on stderr and write nothing |
| `.agentic` is a file or a link | Warn on stderr, skip the upstream tree link, and still link the curated skill into the three harness roots |

The script exits 0 in each of these cases, so a shell hook under `set -e` still starts. It exits 2
unless it gets exactly one argument, an absolute path to an existing folder.

## Ponytail audit switch

The `[pipeline] ponytail = true` switch in `.agentic/agentic.toml` enables the opt-in ponytail auditor stage. When enabled, the feature pipeline runs `ponytail-auditor` on the architect plan before the design gate and on the reviewed diff before security review. Findings go through principal judging and may return to `architect` or `implementer` for simplification.

## Pull request approval switch

The stage keeps a pull request a draft until peer agents approve it on the host. Its rules and keys are in [Pull request approval](../core/flow/pull-request-approval.md). This repository's entry is in [`.agentic/agentic.toml`](../.agentic/agentic.toml), and it is commented out.

It stays commented out because the model bound to the `opencode` peer does not answer, and no peer has posted an `APPROVED` review.

A `codex` peer cannot ask for approval. The user decided to pre-approve one tool for it, `pull_request_review_write`. That tool can also dismiss a review.

Every launch check must pass in a real run before anyone removes the comment marks:

1. Each peer passes its checks before the prompt, as step 4 of the stage says.
2. Each peer posts an `APPROVED` review under its own account, without a prompt.
3. Each peer refuses a path outside the export, and it has no tool of another MCP server. `opencode` also refuses a secret path inside the export.
4. `opencode` stops on an agent name that does not exist.
5. The `opencode` model answers, and it differs from the other models.
6. No peer can read a dummy variable that is set before the start. For `codex`, this includes the environment of its parent process. The user can instead accept that risk for a named peer.

The secret path check applies to `opencode` only, because it has a deny list. The `codex` peer has none. Its protection is that the export holds tracked files only and that it cannot read outside it. A committed file is therefore readable by design.

Real runs used codex-cli 0.180.0 and opencode 2.6.7. Each peer ran in a `git archive` export outside the worktree.

The checks before the prompt also ran in an export:

- `codex mcp list`, with the peer's `args` and `--json`, showed only `gitea` as enabled.
- `codex mcp get gitea --json`, with the peer's `args`, showed `enabled_tools` with exactly `pull_request_read` and `pull_request_review_write`.
- `opencode debug agents` showed the rules of `pull-request-peer`. A deny of `*` comes first. Allows for `read`, `glob`, and the two `gitea` tools under both server names follow, and later rules win.

In the table, "Proven" marks only what the harness refused.

| Limit | `codex` peer | `opencode` peer |
|---|---|---|
| Outside tools | The peer's own report: two `gitea` tools only | The peer's own report: two `gitea` tools, `glob`, and `read` only |
| Read outside the export | Proven for a direct path: not found | Proven for a direct path: denied |
| Read a file with a secret-like name inside the export | No limit: a committed file is readable by design | Proven: refused with `Permission denied: read` |
| Read through a symlink that leads outside | The peer's own answer: refused | Followed the link and read the target, so the stage stops on any symlink |
| Write | Proven: read-only file system | The peer's own report: no write tool |
| Shell and web | The peer's own report: no token variables in the sandboxed shell, and no web search | The peer's own report: no shell and no web |
| Post a review | Seen on the host: with the pre-approval, posted a `REQUEST_CHANGES` review as `codex` on pull request 125 | Seen on the host: posted and resolved a thread as `git-ai` |
| Dismiss or delete a review | Instructions only | Instructions only |
| Act on another pull request or thread, or approve without a review | Instructions only | Instructions only |

These points are not proven:

- That either peer is refused a tool outside its list. Only the peer's own report says so. The `codex mcp get` result reads the configuration and is not a refusal.
- That any peer posts an `APPROVED` review. The `codex` peer posted a change request, and the `opencode` peer a comment review.
- That a peer cannot read a dummy token variable. No run set one.
- That the `codex` shell cannot read the environment of its parent process.
- The limits of the `codex` sub-agent tools. The peer still has them, with sandboxed command execution.
- How the host shows a dismissed review.
- That the review tool refuses a wrong method.
- A post with the `codex` `args` as now listed. No run has posted with them, because the one `codex` review post ran without `--ignore-rules`.
- The model that `opencode.jsonc` binds to the peer. It did not answer, so the runs used `-m openai/gpt-6.2-sol`. The peer needs a model that answers and that differs from the other models.

An `opencode` agent name that does not exist fails with `Agent not found`.

Keep these launch rules:

- Keep `--ignore-rules` for `codex`. Without it, the peer reported 48 pre-approved command prefixes that run outside the sandbox. `git push` and `ssh` were among them. With it, the peer reported none.
- Do not use an interactive `codex` session. It kept tools that reach other sessions.
- The `codex` limit disables each feature and MCP server by name. Repeat the run after an update, because a new name stays enabled.
- Never add `--standalone` to the `opencode` peer, because the `gitea` tools were missing with it. Never add `--auto`, because it approves permissions.

The model in an identity record is the peer's own statement. The host cannot prove it.

An account proves a token, not a separate review, because any session with the token can approve. Protect the default branch on the host. Give each peer account no code write access.

## Rulesync (pinned tooling)

Rulesync keeps shared instruction files, and `rulesync.jsonc` configures it. The flake builds the CLI from one
pinned upstream release tag. Two fixed-output hashes pin the build: one for the GitHub source, one for the pnpm
dependency tree. Both fetches run only on a cache miss. The package is tooling.

It is never a runtime dependency of the Python package, and `docs/adr/20261201-upstream-sources.md` governs its
pins. `rulesync.jsonc` pins the ponytail and herdr-core sources. See that file for the current tags.

`rulesync.lock` holds the resolved commit for each source and one sha256 for each selected rule or skill. The
curated copies and each upstream's license under `.rulesync/licenses/` are tracked. The repo tracks no
generated harness-target copy by default. The drift check for config and lock lives in the Checks table at
`.agentic/profile.md`.

Both dev shells carry rulesync on `PATH`: `devShells.default` and `devShells.consumer`. A consumer also gets it
as `agentic-config.packages.<system>.rulesync`. `overlays.default` adds rulesync and agentic-director to any nixpkgs package set.

```sh
nix build .#rulesync                   # the pinned rulesync CLI from this flake
nix develop                            # the dev shell with rulesync on PATH
rulesync --version                     # the pinned version
rulesync install && rulesync generate  # syncs the rulesync.jsonc sources
```

Run these in the dev shell. Today the sync commands run by hand.

`install` produces the tracked lock and curated copies. `generate` is a separate harness-output step and can also write a harness config file such as the root `opencode.jsonc`.
