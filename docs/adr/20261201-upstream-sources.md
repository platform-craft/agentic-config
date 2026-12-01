# Upstream sources

Status: *Accepted* (2026-12-01, by the user)

Supersedes [20261127-upstream-sources.md](archive/20261127-upstream-sources.md).

## Context

Agentic-config (this repository) passes shared agent files to consumer repositories. Some of those files come from third parties: the [Herdr](https://github.com/herdrdev/herdr) [skill](https://herdr.dev/docs/agent-skill/) and the [ponytail](https://github.com/DietrichGebert/ponytail) ruleset, skills, and plugin. Copying them by hand loses upstream fixes, and editing the copies forks them. The kjs and kotlin-frm repositories each run a weekly flake bump that opens a lock-only pull request, and the two copies have drifted apart.

## Decision

Two mechanisms carry upstream material. [Rulesync](https://github.com/dyoshikawa/rulesync) carries instruction files: rules, skills, commands, and subagents. Plugins and their hooks come through each harness's own plugin system, Claude Code and Codex first, using the plugin manifests ponytail already ships (`.claude-plugin/`, `.codex-plugin/`).

1. **Pin.**
   - *Instruction files.* Rulesync `sources` with its lock file pins them. Each source is pinned by tag, and `rulesync.lock` holds the resolved commit. It also holds one sha256 hash per rule file and one per skill folder, which covers every file in that folder. Ponytail starts at tag `v5.3.3`, the latest tag below the reviewed commit `ebd8654`. Rulesync is allowed as tooling: pinned, it runs only in the sync job and CI, and the Python package stays standard-library only.
   - *Plugins.* Agentic-config keeps one `.claude-plugin/marketplace.json`, which Claude Code and Codex read. It never adds `.agents/plugins/marketplace.json`, because Codex then ignores `.claude-plugin/`. Each entry name equals the upstream `plugin.json` name. The ponytail entry is a `url` source with `ref` set to `v5.3.3` and `sha` set to `7801d061243d7b753bad0e0b3c057cd250b11755`, the commit that tag resolves to. In [Claude Code](https://code.claude.com/docs/en/plugins/marketplace-reference), `ref` takes a branch or tag and `sha` a full commit; when both are set, Claude Code checks out `sha`. [Codex documents](https://developers.openai.com/codex/plugins/build) that a git-backed entry "may use `ref` or `sha`".
2. **Select.** Each rulesync source names its files in an explicit list, never `"*"`. The marketplace lists only the plugins in the common set. A selected plugin brings all its parts.
   - Ponytail's plugin brings its six skills and its hooks. In Claude Code it also loads the `band/register.tsx` module.
   - Rulesync still fetches ponytail's skills, so OpenCode gets them. Claude Code and Codex then hold two copies, which is harmless.
   - Rulesync takes ponytail's rule file from `.kiro/steering/ponytail.md`, which has frontmatter. The `.agents/rules/ponytail.md` copy has none, and `rulesync generate` fails on it.

   No upstream file or plugin may bring a permission list or an allowlist entry; a plugin that needs one is not taken.
3. **Update.** A weekly scheduled job opens one pull request on a reserved branch. In that pull request, `rulesync install --update` refreshes the lock and the fetched copies. Each marketplace entry's `ref` and `sha` move to the upstream's newest tag. The diff may touch only the lock, the fetched copies, and those two fields. For each plugin, the job puts the upstream diff between the old and new `sha` into the pull request body. The diff covers every part the plugin brings: its skills, its hooks and the files they run, and its modules. When that diff is too large, the job puts a compare link and a diffstat instead. The Gate 8 review covers that diff. The job never pushes to the default branch and never merges.
4. **Review.** Every update pull request is agent-tooling config (Gate 8), so it carries a `security-reviewer` verdict on the upstream diff. A selected plugin gets the same Gate 8 review over every part it brings. The review names what the plugin runs, what it reads and writes, and what it sends off the machine.
   - For ponytail, it runs `node` scripts on `SessionStart`, `SubagentStart` and `UserPromptSubmit`.
   - In Claude Code, `hooks/claude-band.json` loads the `band/register.tsx` module, with its own user settings.
   - It writes a row per task to `~/.config/ponytail/band/<project>.csv`. That ledger is on by default.
   - It has an optional `webhookUrl` (with an optional `webhookToken`) that sends each task's row off the machine.

   The user merges.
5. **Patch.** Nobody edits a fetched file. A needed change goes, in order, to a project layer that adds a rule and to an upstream contribution. Last, it goes to a local file of the same name. Rulesync then uses that file in place of the remote file. A local replacement names its reason and its upstream issue in its first lines. Nobody patches a plugin's hooks. If a hook is unacceptable, the plugin leaves the marketplace.
6. **Pass on.** Each consumer takes agentic-config as a Nix flake input. The consumer's `flake.lock` holds the pinned commit. Agentic-config tracks the reviewed instruction-file copies with each upstream's license file. Rulesync gitignores fetched copies by default, and agentic-config overrides that ignore rule. Consumers need no token, because agentic-config is public on the VPN host.
   - *Input.* The input URL is `git+https://git.infra.lan.animus.design/platformcraft/agentic-config.git?ref=main`. The input is a flake input and follows the consumer's nixpkgs: `inputs.nixpkgs.follows = "nixpkgs"`. The consumer uses its outputs: `devShells.<system>.consumer` through `inputsFrom`, `lib.harnessCheck` as the drift gate, and `lib.consumerShellHook` as the hook string. A consumer that takes only the scripts by path can keep `flake = false`. Tags mark releases only. A URL that names a tag uses the `ref=refs/tags/<tag>` form.
   - *Bump.* Each consumer's weekly flake bump runs `nix flake update`. That moves the lock to the newest commit on `main`. The pull request stays lock-only, and the user merges it.
   - *Link.* On each shell entry, the devShell `shellHook` finds the repository root with `git rev-parse --show-toplevel`. At that root, it links the pinned tree to `.agentic/upstream`. It also links each skill folder under `.rulesync/skills/` and `.rulesync/skills/.curated/` into `.claude/skills/`, `.agents/skills/` and `.opencode/skills/`. The link target is a read-only Nix store path.
   - *Collisions.* A linked upstream skill never lands in or over a tracked skill folder of the same name. The hook skips that link, and the consumer's tracked folder wins.
   - *Ignore rules.* The consumer's `.gitignore` lists `.agentic/upstream` and each linked skill path. Each new upstream skill therefore needs a tracked `.gitignore` edit in each consumer.
   - *Reference.* Harness wrappers in `.claude/agents/`, `.opencode/agents/` or `opencode.jsonc`, and `.codex/agents/` name each role file by its `.agentic/upstream/core/roles/` path. The consumer's `AGENTS.md` names each passed-on rule file by its `.agentic/upstream/.rulesync/rules/` path.
   - *Plugins.* Each harness fetches a plugin from its upstream, at the `sha` pinned in agentic-config's marketplace. Claude Code registers the marketplace in project `extraKnownMarketplaces` as a `directory` source at `.agentic/upstream`. Codex runs `codex plugin marketplace add ./.agentic/upstream`. The flake lock is then the one consumer pin.
   - *Staleness.* The hook rewrites the links on each shell entry. The links match the lock as of the last shell entry. A harness that starts outside the devShell finds no link, or the link from the last entry.
   - *Version.* The hook exports `AGENTIC_CONFIG_REV` and `AGENTIC_CONFIG_NARHASH` from `inputs.agentic-config`. Agents name that revision in their reports.
   - *Copies.* The hook links, exports, and checks. It never copies. One devShell command, `agentic-sync`, writes every file copied from the pinned tree. It seeds a missing language seed file and never overwrites an existing one. A seeded file then belongs to the consumer, so step 5 does not cover it. It runs the harness composer to write the harness permission files. It stamps `AGENTIC_CONFIG_REV` into each file it writes.
   - *Drift.* `agentic-sync --check` reports each stamp that differs from `AGENTIC_CONFIG_REV`. It fails when a composed file differs from the composer's output at that revision. CI and the director run it.
   - *Scope.* A consumer without a Nix devShell is out of scope. All current consumers have one (user, 2026-11-28).

### Local setup

The Herdr skill is not an upstream source. Herdr binary versions cannot be guaranteed across machines, so the installed binary on each machine is the authority.

- **List.** Agentic-config tracks one declared list, `local-setup.sh`. Each entry is one command and names the paths it writes.
- **Transport.** The script travels inside a skill folder in agentic-config. The consumer's `flake.lock` pins the whole tree, that folder included. Every change to it gets a Gate 8 review naming each command it runs and each path it writes.
- **Entries.** The first entries come from Herdr:
  - `herdr --skill` prints the skill. The entry redirects that output to `herdr/SKILL.md` in each harness's project skills folder. It writes `herdr --version` output to `herdr.version` beside it. The list also writes a matching ignore rule for those paths into the consumer's `.gitignore`.
  - `herdr integration install <harness>` installs Herdr's agent-state hooks for Claude Code, Codex, and OpenCode. The list skips OpenCode when `~/.config/opencode` is absent.
- **Herdr's hooks.** They come from `herdr integration install` and are checked with `herdr integration status`, not from the marketplace.
- **Rule.** A local command is idempotent, writes only its declared paths, and brings no permission list or allowlist entry.
- **Outputs.** The skill copies go to the project skills folders, which the consumer ignores. The `herdr --skill` entry also declares the consumer's `.gitignore`, where it writes the ignore rule. That file is tracked, so the user commits the change once. Herdr's hooks go to these user paths, observed with herdr 0.9.2:
  - Claude Code: `~/.claude/hooks/herdr-agent-state.sh`, and a `SessionStart` hook entry in `~/.claude/settings.json`;
  - Codex: `~/.codex/herdr-agent-state.sh`, a hook entry in `~/.codex/hooks.json`, and `[features] hooks = true` in `~/.codex/config.toml`;
  - OpenCode, under `~/.config/opencode/`: `plugins/herdr-agent-state.js`, `herdr-tui-session.js`, `tui.jsonc`, `cli.json`, and `herdr-opencode/tui.js`.

  Herdr writes no `trusted_hash`. Codex writes it to `~/.codex/config.toml` when the user trusts a hook.
- **Who and when.** The user or the director runs the list on demand with `sh`, and again after each merge that moves the agentic-config input. It runs the list from `.agentic/upstream`. CI and the weekly job never run it.
- **Staleness.** This assumes the consumer has a Nix devShell entered through direnv. On each direnv entry, its `shellHook` runs two read-only checks. It skips them when `CI` is set. It prints a notice naming the list when:
  - `herdr integration status --outdated-only` prints any line;
  - `herdr --version` differs from the recorded `herdr.version`.
- **Without direnv.** For a shell entered without direnv, `sh local-setup.sh --check` runs the same two read-only checks by hand. The director runs it before it opens a unit.

```
ponytail ─┬─ rulesync (tag; lock: commit + hashes) ──> agentic-config main
          └─ marketplace entry (ref + sha) ────────────> (copies, marketplace)
             weekly PR, security review, user merges           │
                                                                ▼
consumer flake.lock (weekly lock-only PR) ──> devShell shellHook ──> .agentic/upstream, skill links
herdr binary on each machine ──> local-setup.sh ──> project skills folders (ignored), user hook paths
```

## Constraints

- Upstream fixes reach every consumer without a hand copy (user direction: "if we roll our own we lose out on community fixes").
- No long permission allowlists come in with an upstream file or plugin.
- FLOW **Existing tools first**: existing tools do the fetch, the lock, and the hash work. Rulesync handles instruction files, and the harness plugin systems handle hooks.
- The runner is Gitea Actions on the platformcraft instance, version 1.27.3.
- Agentic-config is public, and its Gitea host is reachable only on the internal VPN (user, 2026-11-28). No collaborative-owners grant is needed.
- All consumers use Nix flake devShells (user, 2026-11-28: "all are using flake.nix dev shells").

## Alternatives

- **[Ruler](https://github.com/intellectronica/ruler).** It writes one rule set to many agents, but its documentation has no remote sources or pinning. It answers none of the six questions.
- **[Skills CLI](https://github.com/vercel-labs/skills) (`npx skills`).** Both upstreams document it, and `skills-lock.json` records a hash and a commit. It handles skills only, so the ponytail rule file would need a second path. Rulesync needs a second path too, for hooks, so this no longer counts against the Skills CLI. What remains against it is that its support for hosts other than GitHub and GitLab is unconfirmed.
- **Git submodule or subtree.** Git pins the commit, but nothing selects files or checks hashes, and every consumer must handle nested repositories.
- **Hand-written manifest and fetch script.** This is the roll-our-own path the user rejected.
- **Run the list from the devShell `shellHook`.** It would write into home paths on every direnv entry, and a slow command would stall the shell. The hook only checks.
- **Rulesync as the runner.** Its documented configuration and commands have no step that runs a local command.
- **Harness session hooks.** Each harness would need its own copy, run at every session start.
- **A tag in the input URL.** `nix flake update` never moves a tag. Each release would need a hand edit of `flake.nix` in every consumer. The bump would then stop being lock-only.
- **Copy the tree instead of a link.** A copy can drift from the lock and can be edited. The store link is read-only.
- **Link at the consumer's `core/`.** kjs already has a top-level `core/` folder.
- **Rulesync in each consumer, from agentic-config's tag.** It needs Node.js and a second weekly job in each consumer. It also adds a second pin beside `flake.lock`.

## Consequences

- Rulesync becomes a tool dependency of agentic-config's weekly job and CI only. It needs Node.js or its single binary there. Consumers need only Nix, which they already use. The profile's standard-library rule needs a later amendment that names this tooling exception.
- The tracked copies make each instruction-file change visible as a normal diff in review. A plugin bump shows in the diff only as a new `ref` and `sha`. The reviewer reads the upstream diff between the two commits that the job puts in the pull request body.
- The reviewed hook code (`ebd8654`) is not the pinned hook code (`v5.3.3`). The review of the first plugin sync therefore covers every part at `v5.3.3`.
- OpenCode has no plugin path here, so it gets ponytail's rule file and skills but not its hooks.
- Plugin hooks run code on every consumer's machines, and ponytail's hooks need `node` there. Codex sets `CLAUDE_PLUGIN_ROOT` and `CLAUDE_PLUGIN_DATA`, which ponytail's hook commands read, and skips a plugin's hooks until the user trusts the current hook definition. Codex asks for trust again whenever a hook changes, so each such bump needs a fresh trust on every machine.
- An upstream change reaches a consumer after two merges. The user merges the agentic-config bump. Then the user merges the consumer's flake bump.
- Each machine runs one more step after a sync. The devShell notice or `sh local-setup.sh --check` says when it is due.
- Each consumer's flake-bump workflow stays as it is. It now also moves the agentic-config input.
- `core/FLOW.md` names base and language paths as `core/...`. In a consumer, those paths resolve under `.agentic/upstream/`. FLOW **Configuration layers** needs one line that says so.

## Open questions

- Rulesync, and both harnesses reading the marketplace from `.agentic/upstream`, are tested at agentic-config's first release tag, `v0.1.0`. The same test checks that each harness reads role files and skills through the link.
