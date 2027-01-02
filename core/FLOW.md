# Agent flow

One central agent runs the flow. This agent is the **principal**. It is the user's single interaction point and the only agent that dispatches. Subagents cannot sub-delegate, so everything routes through the principal.

This file and its section files set the process for every harness and every repository that installs it. They win over a role file, so one process holds everywhere. The repository's own facts come from its configuration levels below. These facts are the contract, checks, paths, and extra rules. Nothing here names a language, build tool, or project.

## Sections

Every role reads this file. Each other section is one file in `flow/`, beside this file. A role file names the section files its role reads. When a file you read cites a section you have not read, read that section file too.

| Section | File | Purpose |
|---|---|---|
| Task types | `core/flow/task-types.md` | The task types and the pipeline each one selects. |
| Roster | `core/flow/roster.md` | Who the roles are, who talks to whom, and what each may do. |
| Pipelines | `core/flow/pipelines.md` | The stages each task type runs, in order. |
| Opt-in stages | `core/flow/opt-in-stages.md` | Optional stages that `.agentic/agentic.toml` turns on. |
| Brief and growth limit | `core/flow/brief-and-growth-limit.md` | The six-field brief written before every dispatch, and the growth limit. |
| Existing tools first | `core/flow/existing-tools-first.md` | Reuse of an existing dependency or tool. |
| Frozen records | `core/flow/frozen-records.md` | Decision records and specs. |
| Pull request series | `core/flow/pull-request-series.md` | Ship a large feature as an ordered series of small pull requests. |
| Decision discipline | `core/flow/decision-discipline.md` | The rule against growth in drafting loops. |
| Pragmatic functional programming | `core/flow/pragmatic-functional-programming.md` | The code shape that design, implementation, and review aim for. |
| Gates | `core/flow/gates.md` | The numbered gates (Gate N) and extra gates. |
| Principal method | `core/flow/principal-method.md` | The steps the principal follows for each task. |
| Review scale | `core/flow/review-scale.md` | Which reviewer a change gets, by size and risk. |
| Publication | `core/flow/publication.md` | How the principal commits, pushes, and opens the pull request. |
| Pull request approval | `core/flow/pull-request-approval.md` | The opt-in stage where peer agents approve the pull request on the host. |
| Models per role | `core/flow/models-per-role.md` | Which model tier each role uses. |

## Configuration levels

A role reads these levels in order. A later level adds or tightens. It never removes a gate, a stop condition, or a forbidden action from an earlier level. When two levels conflict, the stricter rule wins. A repository that needs a base rule relaxed changes it upstream, not in a project or local file. This keeps one base rule for every repository.

| Level | Path | Tracked | Holds |
|---|---|---|---|
| Base | `core/FLOW.md`, `core/flow/<section>.md`, `core/roles/<role>.md` | upstream | process, gates, role contracts |
| Language | `core/languages/<lang>.md`, for each `languages` entry in `.agentic/agentic.toml` | upstream | idioms, check commands, review and security items per language |
| Project | `.agentic/profile.md`, `.agentic/coding-style.md`, `.agentic/roles/<role>.md`, `.agentic/glossary.md` | yes | contract location, glossary of project terms, checks, runtime proof commands, paths, decision-record and spec locations, deferred-work tracker, first-party libraries, recurring review findings, per-role addenda |
| Local | `.agentic/*.local.md`, `.agentic/roles/<role>.local.md`, `.agentic/agentic.local.toml` | no | one machine's or one person's notes and model choices |

`.agentic/agentic.toml` holds the machine-readable settings: languages, opt-in stages, cross-harness review, launch commands, publication attribution, and push remotes. A missing optional file is not an error. A missing `profile.md` is an error. Stop and report it.

**Tracked agent files.** `.agentic/` is tracked like any other folder. Harness wrapper folders (`.claude/agents/`, `.opencode/agents/`, `.codex/`) are tracked through `!` negations in the repository `.gitignore`. Never force-add them. Never commit a machine-local harness file, such as `.claude/settings.local.json`. A local file holds the settings of one machine only.

## Harness wiring

Role bodies are harness-neutral and live only in `core/roles/`. Harness files are thin wrappers that point at the role and the configuration levels above. They carry the model, tools, and permissions, never role text. This gives each rule one home.

| Harness | Principal | Spawnable roles |
|---|---|---|
| Claude Code | the main session (a subagent cannot spawn) | `.claude/agents/<role>.md` |
| OpenCode | `principal` (`mode: primary`) | the composed `.opencode/agents/<role>.md` files as `mode: subagent` |
| Codex | the main session, per `.codex/config.toml` developer instructions | `.codex/agents/<role>.toml` |
| Antigravity | the main session, per `.agents/rules/agentic-flow.md` | the composed `.agents/agents/<role>.md` files |

Read-only roles write only their own files in the iteration directory they were handed. They never write to a scratch, temp, or shared directory. They never run `git push`, `git commit`, or host API calls. One exception exists: a peer posts its own review, as **Pull request approval** says. Credentials come from the environment, never committed config. A committed credential leaks.

The user's words for a stage map to roles as follows. A fixed map gives each phrase one meaning.

- *architecture review* = `architect-reviewer`.
- *adversarial review* = `reviewer` (find) → `review-defender` (defend) → principal (judge).
- *security review* = `security-reviewer` → `review-defender` → principal.
- *performance review* (opt-in) = `performance-reviewer` → `review-defender` → principal.
- *documentation* = `documenter`.
- *scope check* = the brief compare the principal performs, not an agent.

## Working method

Every role works this way.

- Track work that crosses three files or three steps. A list shows what remains. Keep one item active, and close it only after its validation.
- Read a file before you edit it. Search for an existing pattern before you add one.
- Run independent reads in parallel and dependent calls in order. Never repeat work you delegated.
- On a large sweeping edit, settle a small representative subset first. A flaw then shows early.
- File size alone is not a finding, never stops work, and never needs the user. A file that mixes concerns is an ordinary finding.

## Agent state (`agent-artifacts/`)

State is iteration-scoped: `agent-artifacts/iteration-{n}/`. One pass of the pipeline is one iteration. A re-run is `n+1`. The directory is gitignored.

- The principal owns the iteration, creates its directory, and names it in every dispatch.
- **Pass absolute paths.** The consumer reads what it is handed and never searches for "the latest". A search can pick a stale file.
- Each role resumes from `{role}-todo.md` if present, marks steps done, writes its report (`{role}-plan.md`, `-report.md`, or `-change-summary.md`), and returns its absolute path.
- A role with no write path returns its full report instead. The principal stores it unchanged at the report path, with the identity the runtime reported.
- An artifact that records a user decision quotes the user's words verbatim with their date. A proposal the user answered with "ok" is recorded as the proposal plus that literal reply.
- Reports are prose Markdown. No role writes JSON evidence forms.
- The brief lives at `principal-plan.md` with its Amendments table and, for a decision, the citation table.
- Research briefs under `agent-artifacts/research/` are the one exception to iteration-scoped state. They keep their path across iterations.
