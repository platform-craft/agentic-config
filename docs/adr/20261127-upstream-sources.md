# Upstream sources

Status: *Accepted* (2026-11-27, by the user)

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
6. **Pass on.** Agentic-config tracks the reviewed instruction-file copies with each upstream's license file. Rulesync gitignores fetched copies by default, and agentic-config overrides that ignore rule. Consumers fetch instruction files only from agentic-config and need no token. Each harness fetches a plugin from its upstream, at the `sha` pinned in agentic-config's marketplace.
   - Rulesync fetches by agentic-config's tag, with the commit and hashes in the consumer's lock.
   - Claude Code registers agentic-config's marketplace in project `extraKnownMarketplaces` as a `git` source whose `ref` is the same tag.
   - Codex runs `codex plugin marketplace add <agentic-config URL> --ref <tag>`.
   - Each consumer runs the same weekly job as a reusable workflow that agentic-config owns. It calls `uses: platformcraft/agentic-config/.gitea/workflows/<job>.yaml@<tag>` on the same Gitea instance.

### Local setup

The Herdr skill is not an upstream source. Herdr binary versions cannot be guaranteed across machines, so the installed binary on each machine is the authority.

- **List.** Agentic-config tracks one declared list, `local-setup.sh`. Each entry is one command and names the paths it writes.
- **Transport.** The script travels inside a skill folder at agentic-config's tag. The consumer's lock holds one hash for that whole folder. Every change to it gets a Gate 8 review naming each command it runs and each path it writes.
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
- **Who and when.** The user or the director runs the list on demand with `sh`, and again after each local `rulesync install`. CI and the weekly job never run it.
- **Staleness.** This assumes the consumer has a Nix devShell entered through direnv. On each direnv entry, its `shellHook` runs two read-only checks. It skips them when `CI` is set. It prints a notice naming the list when:
  - `herdr integration status --outdated-only` prints any line;
  - `herdr --version` differs from the recorded `herdr.version`.
- **Without a devShell.** `sh local-setup.sh --check` runs the same two read-only checks by hand. The director runs it before it opens a unit.

```
ponytail ─┬─ rulesync (tag; lock: commit + hashes) ──> agentic-config ──┬─> consumer A (tag, weekly PR)
          └─ marketplace entry (ref + sha) ────────────> (copies,       ├─> consumer B
             weekly PR, security review, user merges      marketplace)  └─> ...
herdr binary on each machine ──> local-setup.sh ──> project skills folders (ignored), user hook paths
```

## Constraints

- Upstream fixes reach every consumer without a hand copy (user direction: "if we roll our own we lose out on community fixes").
- No long permission allowlists come in with an upstream file or plugin.
- FLOW **Existing tools first**: existing tools do the fetch, the lock, and the hash work. Rulesync handles instruction files, and the harness plugin systems handle hooks.
- The runner is Gitea Actions on the platformcraft instance, version 1.27.3.
- Agentic-config is public, and its Gitea host is reachable only on the internal VPN (user, 2026-11-28). No collaborative-owners grant is needed.

## Alternatives

- **[Ruler](https://github.com/intellectronica/ruler).** It writes one rule set to many agents, but its documentation has no remote sources or pinning. It answers none of the six questions.
- **[Skills CLI](https://github.com/vercel-labs/skills) (`npx skills`).** Both upstreams document it, and `skills-lock.json` records a hash and a commit. It handles skills only, so the ponytail rule file would need a second path. Rulesync needs a second path too, for hooks, so this no longer counts against the Skills CLI. What remains against it is that its support for hosts other than GitHub and GitLab is unconfirmed.
- **Git submodule or subtree.** Git pins the commit, but nothing selects files or checks hashes, and every consumer must handle nested repositories.
- **Hand-written manifest and fetch script.** This is the roll-our-own path the user rejected.
- **Run the list from the devShell `shellHook`.** It would write into home paths on every direnv entry, and a slow command would stall the shell. The hook only checks.
- **Rulesync as the runner.** Its documented configuration and commands have no step that runs a local command.
- **Harness session hooks.** Each harness would need its own copy, run at every session start.

## Consequences

- Rulesync becomes a tool dependency of agentic-config and of each consumer's weekly job. It needs Node.js or its single binary in CI. The profile's standard-library rule needs a later amendment that names this tooling exception.
- The tracked copies make each instruction-file change visible as a normal diff in review. A plugin bump shows in the diff only as a new `ref` and `sha`. The reviewer reads the upstream diff between the two commits that the job puts in the pull request body.
- The reviewed hook code (`ebd8654`) is not the pinned hook code (`v5.3.3`). The review of the first plugin sync therefore covers every part at `v5.3.3`.
- OpenCode has no plugin path here, so it gets ponytail's rule file and skills but not its hooks.
- Plugin hooks run code on every consumer's machines, and ponytail's hooks need `node` there. Codex sets `CLAUDE_PLUGIN_ROOT` and `CLAUDE_PLUGIN_DATA`, which ponytail's hook commands read, and skips a plugin's hooks until the user trusts the current hook definition. Codex asks for trust again whenever a hook changes, so each such bump needs a fresh trust on every machine.
- An upstream change reaches a consumer once the user merges both pull requests: the agentic-config bump, then the consumer's.
- Each machine runs one more step after a sync. The devShell notice or `sh local-setup.sh --check` says when it is due.
- The two flake-bump workflows stay as they are. This record does not change them.

## Open questions

- Rulesync and both harnesses pinned to a Gitea tag, and one consumer calling the shared workflow at that tag. Both are tested at agentic-config's first release tag, `v0.1.0`.
- Which tracked path in agentic-config the consumers fetch from, so that rulesync can read it as a source.
