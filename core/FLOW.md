# Agent flow

One central agent runs the flow: the **principal** is the user's single interaction point and the only agent that dispatches. Subagents cannot sub-delegate, so everything routes through it. This file sets the process for every harness and every repository that installs it, and it wins over a role file. The repository's own facts (contract, checks, paths, extra rules) come from its configuration levels below; nothing here names a language, build tool, or project.

## Configuration levels

A role reads these in order. A later level adds or tightens; it never removes a gate, a stop condition, or a forbidden action from an earlier one. When two levels conflict, the stricter rule wins. A repository that needs a base rule relaxed changes it upstream, not in a project or local file.

| Level | Path | Tracked | Holds |
|---|---|---|---|
| Base | `core/FLOW.md`, `core/roles/<role>.md` | upstream | process, gates, role contracts |
| Language | `core/languages/<lang>.md`, for each `languages` entry in `.agentic/agentic.toml` | upstream | idioms, check commands, review and security items per language |
| Project | `.agentic/profile.md`, `.agentic/coding-style.md`, `.agentic/roles/<role>.md`, `.agentic/glossary.md` | yes | contract location, glossary of project terms, checks, runtime proof commands, paths, decision-record and spec locations, deferred-work tracker, first-party libraries, recurring review findings, per-role addenda |
| Local | `.agentic/*.local.md`, `.agentic/roles/<role>.local.md`, `.agentic/agentic.local.toml` | no | one machine's or one person's notes and model choices |

`.agentic/agentic.toml` holds the machine-readable settings: languages, opt-in stages, cross-harness review, launch commands, publication attribution, and push remotes. A missing optional file is not an error. A missing `profile.md` is: stop and report it.

**Tracked agent files.** `.agentic/` is tracked like any other folder. Harness wrapper folders (`.claude/agents/`, `.opencode/agents/`, `.codex/`) are tracked through `!` negations in the repository `.gitignore`. Never force-add them. Never commit a machine-local harness file, such as `.claude/settings.local.json`.

## Harness wiring

Role bodies are harness-neutral and live only in `core/roles/`. Harness files are thin wrappers that point at the role and the configuration levels above; they carry the model, tools, and permissions, never role text.

| Harness | Principal | Spawnable roles |
|---|---|---|
| Claude Code | the main session (a subagent cannot spawn) | `.claude/agents/<role>.md` |
| OpenCode | `principal` (`mode: primary`) | `opencode.jsonc` agents as `mode: subagent` |
| Codex | the main session, per `.codex/config.toml` developer instructions | `.codex/agents/<role>.toml` |

Read-only roles write only their own files in the iteration directory they were handed, never a scratch, temp, or shared directory, and never run `git push`, `git commit`, or host API calls. Credentials come from the environment, never committed config.

Stage names as the user says them: *architecture review* = `architect-reviewer`; *adversarial review* = `reviewer` (find) → `review-defender` (defend) → principal (judge); *security review* = `security-reviewer` → `review-defender` → principal; *performance review* (opt-in) = `performance-reviewer` → `review-defender` → principal; *documentation* = `documenter`; *scope check* = the brief compare the principal performs, not an agent.

## Task types

Every brief names one task type. The type selects the pipeline.

| Task type | What it is | Pipeline |
|---|---|---|
| **Decision** | one governing decision in one decision record | brief (user-approved) → `architect` → `architect-reviewer` → scope gate → **user decision**. No implementer. |
| **Feature** | code under accepted decisions and merged specs | full pipeline |
| **Contained fix** | ≤5 lines, one non-generated file | compact brief → `bug-squasher` → `reviewer-light`; plus `security-reviewer` → `review-defender` → judge when Gate 8 lists the fix |
| **Documentation** | documentation the user asked for, with no code, no agent-tooling config, and no agent-policy file (FLOW, a role file, a language pack, `CLAUDE.md`, `AGENTS.md`) | `documenter` → `reviewer-light` |

A decision ends at a user decision, never at implementation. A reviewer verdict is not acceptance. A feature that needs an unresolved decision returns to the user as a decision proposal; it does not settle the decision inside a feature plan.

These pipelines are the only path to a merge. A single-session shortcut, such as a plan-then-ship skill, never replaces one.

## Roster

```
user ↔ principal — routing, briefs, dispatch, judging findings, final judgment
        ├── architect-planner  — user-led discussion partner; brief drafts; never dispatches
        ├── architect          — smallest gated design: a decision record or a feature design; no code
        ├── architect-reviewer — independent design gate: APPROVE / REVISE / BLOCK; owns the list of items to remove
        ├── implementer        — all code, tests, and named build config; owns formatting
        ├── reviewer           — adversarial reviewer; contract and scope focus; re-runs the checks
        ├── review-defender    — false-positive filter: CONFIRMED / REFUTED / DISPUTED
        ├── reviewer-light     — <50-line contained diffs; six-point checklist; read-only
        ├── security-reviewer  — strictly security, after adversarial review settles
        ├── performance-reviewer — opt-in; after adversarial review, before security
        ├── bug-squasher       — ≤5-line fixes
        └── documenter         — closes every feature, or records not-needed
```

When several tasks run at once, the `director` sits between the user and one principal per task, with the `watchdog` reporting each principal's stops. Inside a task this file applies unchanged.

## Pipelines

```
contained fix  bug-squasher → reviewer-light
               [security-reviewer → review-defender → judge]  when the fix touches anything Gate 8 lists
               principal publishes

documentation  documenter → reviewer-light
               principal publishes

decision       architect → architect-reviewer → scope gate (citation table) → user decision
               (at most one bounded revision; another cycle needs a new user decision)

feature        architect → architect-reviewer                      design gate, can BLOCK
               implementer                                         code + tests + profile checks
               review gate                                         <50 lines, contained: reviewer-light
                                                                   otherwise: reviewer → review-defender → judge
               [performance-reviewer → review-defender → judge]   when enabled
               security-reviewer → review-defender → judge    strictly security, final diff
               scope check                                         final diff against the frozen brief
               documenter                                          docs, or recorded not-needed
               publish                                             pull request description (Gate 7)
```

A confirmed defect at any review stage returns to `implementer`. The delta is then re-reviewed (`reviewer-light` for a contained delta) and re-checked by the stage that found it.

`review-defender` runs only on a set of findings. When a review stage reports no findings, skip its `review-defender` run. Every later stage still runs.

## Opt-in stages

`.agentic/agentic.toml` turns on optional stages; the default is off.

```toml
[pipeline]
performance = true        # performance-reviewer after adversarial review, before security

[review]
cross_harness = "codex"   # review-defender and security-reviewer run in a codex peer via Herdr
```

**Performance review.** When on, every feature runs it on the diff after adversarial review ends. Findings go through `review-defender` and judging. An authorized remediation returns to `implementer` and triggers affected adversarial and performance rechecks before security.

**Review independence.** Each review gate should use a model family different from the stage it checks; a same-family gate inherits that stage's blind spots. The rule applies when the harness or `cross_harness` offers another family. The default is a subagent in the principal's own harness. Every review report records its actual harness, session, model, and model family. It writes `unknown` for a value the runtime does not give. A configured role name never proves identity or independence. When `review-defender` shares a family with the review role whose findings it checks (`reviewer`, `performance-reviewer`, or `security-reviewer`), its report states `independence: same-family`. This holds with `cross_harness` too. The principal carries the record into judging. With `cross_harness` set, the principal runs `review-defender` (and the security reviewer) as a peer in another harness through Herdr:

1. `herdr pane split --current --cwd <worktree>` prints the new pane id. Then `herdr agent start <task>-<role> --kind <harness> --pane <id> -- <harness flags>`, using the harness's most restrictive approval mode that still lets the peer write its report (for example `--permission-mode manual` for Claude Code, `--sandbox workspace-write --ask-for-approval on-request` for Codex).
2. Write the dispatch to `dispatch-<role>.md` in the iteration directory, then send `herdr agent prompt <task>-<role> "Read and follow the dispatch at '<absolute path of dispatch-<role>.md>'." --wait --timeout <ms>`: a fixed sentence and the single-quoted path, no other interpolated text. The dispatch file names the role file, the configuration levels, the iteration directory, every input artifact by absolute path, and the report path to write. `agent_prompt_stalled` does not prove the prompt was never delivered, so never resend it blindly: inspect with `herdr agent get <task>-<role>` and `herdr agent read <task>-<role>`, and bring an unclear state to the user. `agent_blocked` means a permission prompt is pending: read its pane and handle it as a watchdog stop. The principal never approves a peer's permission prompt; it brings the prompt to the user, as the director does with a forbidden stop.
3. `herdr agent wait <task>-<role> --timeout <ms>`; it returns on idle, done, or blocked.
4. Read the report at the path you named.
5. `herdr pane close <id>` when the stage settles.

The peer gets the same inputs a subagent would, and its report records its identity as above.

**Launch commands.** `[director] launch` in `.agentic/agentic.toml` maps a Herdr agent kind to the arguments that start it, as tokens, for example `codex = ["--sandbox", "workspace-write", "--ask-for-approval", "on-request"]`. The listed arguments replace `<harness flags>` in step 1 and must still set the approval mode step 1 requires. The director starts a principal, and the principal starts a peer, of a listed kind only with its listed arguments, through Herdr. `[review] cross_harness` names an agent kind; its entry here, if any, starts the peer. With no entry for a kind, step 1 applies unchanged. Only the tracked file sets the table; a local file can remove an entry, never add or change one.

## Brief and growth limit

Before **every** dispatch, write a compact brief. It is the baseline for design, implementation, and review, not a target to fill. Six fields:

1. **Intent and acceptance criteria**: the user's request quoted verbatim with its date and source, named invariants, and an observable definition of done. A paraphrase is not the request. Every scope check compares against the quote.
2. **Deliverable concepts** — the responsibilities in this task; no implied future phases.
3. **Expected files and approximate diff** — files or bounded areas, plus an approximate changed-line count per pull request, tests included. Read-only delegates state `0 code lines`. For a decision: the owning record and a line budget.
4. **Dependencies** — existing libraries and APIs to use, proposed additions, and the decision records and specs the task builds against, with their status.
5. **Explicit exclusions**: adjacent features, refactors, infrastructure, documentation, and subsystems not authorized. For a decision: the deferred-work tracker the profile names. A baseline cleanup, such as a lint sweep, is excluded unless it is the brief. Never tighten a baseline as a side effect.
6. **Validation** — only the checks that prove the acceptance criteria.

Enumerate the deliverables as a numbered list inside the dispatch; completion is checked against that list, not the agent's summary. A deliverable you consciously drop moves to the exclusions. A decision brief is user-approved before drafting and fits in twenty lines. A brief that needs more holds two decisions; split it.

The principal **freezes the brief after the architecture gate**. A changed deliverable, an added dependency, a file outside the named area, or a projected diff above roughly **2×** its estimate is a scope expansion: the implementer stops and reports the brief, the current and projected delta, and the smallest options (shrink, split, re-scope). A nearby defect is raised, not auto-fixed. Only the principal changes the brief; material re-scopes return through `architect-reviewer`, and a change of user intent returns to the user. Record every change to the brief in the task's `principal-plan.md` **Amendments** table (`date | trigger | deliverable delta | approver`). The trigger is `user`, `reviewer`, or `growth-limit`. The table belongs to the task, not the iteration: copy it forward into each new iteration's plan. After **two** amendments, confirm with the user whether to merge or split before another.

**Size cap.** When the user names no size, a task holds at most 1,000 changed lines, tests included. Each pull request holds at most 1,000 changed lines, even when the user names a task size. A pull request may reach 1,100 lines when its own description says why splitting would cost more. A task of one pull request takes the same tolerance. Splitting the same work into more pull requests never answers the task size cap. No role asks the user to raise either cap. Past a cap, the implementer stops and reports options: shrink, split into separate tasks, or re-scope. The caps apply to tasks briefed after a repository adopts this flow. A task in flight at adoption keeps its own size, and the user names it.

## Existing tools first

Re-implementing a capability an existing dependency or tool already provides is never an incidental detail. This covers a standard, parser, protocol, schema engine, migration tool, serialization format, query language, cryptography primitive, or any subsystem whose job a maintained tool does.

- **Stop and report** when a dependency seems to lack a feature. Give the gap and its evidence: docs, source, or a failing minimal case. List the options in this order: configure it, use a documented extension point, contribute upstream, replace it.
- Wrapping an adopted library, or working around it in the caller, needs that report with a cited gap. A gap in a first-party library is fixed in that library, never worked around.
- Building a replacement needs an existing-library survey (supported platforms, current dependencies, maintained candidates, licensing, why reuse fails) and a **separately approved brief**. A survey result does not authorize adding a dependency.
- No re-architecture: do not change a module's shape unless the brief names it or the user approves it.

## Frozen records

Decision records and specs are evidence of what was agreed. They do not drift.

- **Decision records** live where the profile says (default `docs/adr/YYYYMMDD-<decision>.md`). Status moves *Proposed* → *Accepted* (user decision) → *Implemented* (an implementing pull request merged) → *Superseded by <record>*. Once *Implemented*, the body is frozen: the only permitted edit is the status line. A changed decision is a new record that supersedes the old one.
- **Condensing.** With the user's approval, a long *Implemented* record may be condensed. The condensed text is a new record that supersedes it. The original moves unchanged to the archive folder the profile names (default `docs/adr/archive/`). The move is the only change to the original, which keeps its status line. The new record names it as superseded and links its archived path. Links to it from other frozen records stay as they are.
- **Specs** merged to the default branch are frozen. Drafts change freely until they merge. Altering or archiving a merged spec needs the user's sign-off, recorded in the change that does it (`Approved-by: <user>, <date>, <reason>`). The preferred path is a **re-spec**: a new change that archives the old spec and writes a replacement, not an edit in place.
- **OpenSpec.** Frozen paths are the main specs, archived changes, and a merged change's proposal, design, and delta specs. After merge, only `tasks.md` checkboxes and a results section may change without the `Approved-by:` line above. An archive, or a sync that applies a MODIFIED, REMOVED, or RENAMED delta, needs the `Approved-by:` line above. When `openspec/` is a symlink, the profile lists each frozen path under both `openspec/` and the real folder.
- An agent that finds a frozen record wrong stops and reports it; it never edits the record to match the code, or the code to match a record it believes is stale.
- The profile names the frozen paths; the watchdog policy and CI enforce them where the repository has them.

## Pull request series

Merge often, in small pull requests. A feature larger than one reviewable change ships as an ordered series of pull requests, each published when ready.

- **The architect recommends the series**: each pull request with the user-facing capability it enables, its files, and an estimate. A pull request that cannot name one probably should not exist. The split follows what reviews and merges cleanly, not the order of `tasks.md`. The principal confirms it at the scope gate and the user approves it with the frozen brief.
- **No added scope.** The series only divides the approved work.
- **Small and standalone.** Each pull request passes the profile's checks and reviews without the ones after it. Aim for 500–700 changed lines including tests.
- **One per platform** when the same capability is built per operating system or platform, after the shared groundwork.
- **Publish as you go.** Open each pull request as a draft and push each finished pull request (see **Publication**). Never hold more than one pull request's work unpublished. Mark each one ready once it passes its gates, before you start the next. Stack the next branch on the previous one until it merges. Work without a series still publishes at each natural boundary.
- **Keep series short.** A series counts toward its task's size cap (see **Brief and growth limit**). Approving the series' estimates names a larger size. Much longer than five pull requests means the feature should be split; return to the user.

## Decision discipline

The rule against growth. Drafting loops add a capability per turn unless something outside the loop says no.

- **Budget.** One decision, at most one diagram, the line budget in the brief. An idea that does not fit gets one backlog line. The principal routes that line under Gate 4. The draft does not argue it.
- **Items to remove.** It is `architect-reviewer`'s primary output. It names each capability, abstraction, or mechanic in a draft or plan that lacks a citation. A citation is the user's verbatim words, or a record the user accepted, by its path. The verdict is **BLOCK** while the list is non-empty, however good the extra material is. This holds for decisions and features; contained fixes and trivial features (**Principal method** step 3) are exempt. Well-reasoned additions are the failure this gate exists to catch.
- **Citation table.** The principal's scope gate: one row per capability, with the brief line it satisfies or the backlog entry it moved to. The principal adds no row in neither column. Architect/reviewer disagreements go to the user as named questions.
- **One bounded revision**, then return to the user with the decision, the required/optional split, and remaining blockers.
- **Where work goes.** Deferred work goes to the deferred-work tracker the profile names, with activation criteria. Delivery dependencies and blockers go there too, as items the user tracks. Issues are filed only under Gate 4. Issues on the repository host are the recommended default; a backlog file is the fallback. Open questions go to the owning record. A sentence with no destination is not a deliverable.
- **Authority.** Reviewer `APPROVE` means the draft fits its brief. It does not accept the decision or authorize implementation; both stay with the user.

## Gates

Checked at review, built at implementation.

**Extra gates.** A profile may hold a fixed `## Extra gates` section. Each entry is numbered `E1`, `E2`, and so on, and states what it checks and how. Every review role reads that section and checks each entry like a numbered gate below. A missed extra gate fails the same way. An extra gate adds a check; it never relaxes a gate below.

1. **Contract** — the profile's engineering contract and the enabled language packs hold in the same change.
2. **Authority** — the change builds only on *Accepted* or *Implemented* decisions and merged specs. A merged spec or plan is authority to build against, never an order to start it. One rule, one home: a rule restated in a second document is a defect; a link is the fix.
3. **Checks** — the profile's required checks are green, or each unrun or failing check is reported with its reason and evidence. Never claim an unrun check passed. A change adds no analyzer violation to a touched file. A new baseline or exception entry is a stop unless the brief names it. A check set not to fail is not a pass: count its new violations. Fix the code; never suppress a diagnostic inline. Run locally the commands CI runs, with no local override.
4. **Follow-up capture**: every surviving `FOLLOW-UP` and every deferral gets an explicit disposition in the same pull request. It takes one of four dispositions: implemented after approval, an approved issue, a line in the profile's backlog file, or a reasoned user decline. Retained work blocks merge until it is approved, re-scoped into the brief, implemented, validated, and re-reviewed. Agents never file issues on their own. Only the principal files them. The principal lists proposed issues in the pull request or report, each citing `file:line` evidence. The user approves each one before it is filed. A task proposes at most five issues unless the user names a larger number for that task.
5. **Commit truthfulness** — the subject follows Conventional Commits, `type(scope): description`. When the profile names scopes, the scope is one of them. The message describes the actual diff. A `docs` or `chore` change that touches source or build files fails.
6. **Reference check** — an agent-config or decision-record change runs a relative-link and section-reference check over every changed document and the incoming references to moved sections; the review evidence lists each checked file and its result. An unresolved reference blocks merge.
7. **Human-readable pull request** — the description follows the repository's template, or **Summary** (problem, then how it is addressed, naming the governing record), **Code Highlight**, and **Relevant Files** in reading order. A feature's highlight shows the new API or call site with notes. A fix's highlight shows the problem, the old code and why it was wrong, and the new code. In a large diff, mark each file core, mechanical (pattern named once, files counted), or generated (generator and command named). Ship each independently deliverable change as its own pull request before you mark files. The description never names finding IDs, iteration numbers, decision labels, verdicts, model names, or `agent-artifacts/` paths. A moved dependency, lockfile, workflow, or agent-tooling command is named in the Summary with its reason. The title follows Gate 5.
8. **Security review** — every feature, and every contained fix touching a dependency manifest, lockfile, build script, CI workflow, agent-tooling config, or a process or network boundary, carries a `security-reviewer` verdict on the final diff. A confirmed high-severity `DEFECT` blocks.
9. **Documentation voice.** Every file an agent or a person reads uses Simplified Technical English (ASD-STE100), so that each reader gets one meaning. The scope is `core/`, `.agentic/` except local files, `docs/` except decision records and specs, every README, `CLAUDE.md`, and `AGENTS.md`. Write one topic per sentence, at most 20 words in an instruction and 25 in a description. A paragraph holds at most six sentences. Use active voice and present tense. Use *must* for a requirement and *can* for a possibility. Use one term for one meaning, the term the code uses. A project term that is not plain English goes in the repository's `.agentic/glossary.md` with its meaning. `core/` serves every repository, so it uses plain words, the **Roster** role names, and the defined terms *gate* and *harness* only. Give a short reason for each rule, unless the reason is obvious. Cut every word that carries no fact. Use no em dash, en dash, or semicolon, because each one joins two sentences. The profile's voice check tests the measured rules. Reviewers check the rest. Each page is complete on its own: it says why it exists and gives a worked example. An index, a spec, or a proposal keeps its own format and needs no example. A new page needs a reason an existing page cannot hold it. Document generated code through its generator. Descriptive pages state the current truth with no history except a short note on why a known piece of technical debt is kept. A changed rule replaces the old text, with no *superseded*, *previously*, or *now* narrative and no ruling attributed to a person or date. Decision records and specs follow **Frozen records** instead.
10. **Performance review** — when enabled, every feature carries a `performance-reviewer` verdict on the diff after adversarial review ends, before security review.
11. **Frozen records**: a diff fails when it edits the body of an *Implemented* decision record. It also fails when it edits a frozen spec without recorded user sign-off. Frozen specs are those listed under **Frozen records**.
12. **Documentation is part of done**: a feature delivers its required documentation in the same pull request. For an agent-policy change, FLOW and the role files are the owning guide. Missing required documentation blocks publication; a report, a review, or a follow-up never replaces it. A tree recorded *not needed* never waives the feature's required documentation. A change to a wire protocol, transport, or external behaviour updates its README in the same pull request. `reviewer`, `reviewer-light`, and the principal check it at the merge boundary.
13. **Remote CI**: CI on the pushed branch passes before the pull request is marked ready and before another branch stacks on it. A red run is the task's first defect. Nothing else in the task proceeds until it is fixed, or until the user knows why it cannot be. Gate 3's local checks never stand in for it. The gate applies when the repository runs CI on pushed branches.
14. **Runtime evidence**: a claim about runtime behaviour needs captured output from a real running process. Source reading and unit tests never prove it. The agent starts that process clean and excludes listeners the user owns. The profile names the run command. When the process cannot run, record the reason instead. Captured runtime evidence the user supplies is authoritative: record it and move on.

## Principal method

1. **Frame.** Restate the goal, constraints, and done. Name the task type and any assumption.
2. **Brief.** Six fields for every dispatch; compact for a contained fix; user-approved for a decision.
3. **Design before build** for anything non-trivial. A feature is trivial only when it is small and follows an example that the brief names. A trivial feature skips `architect` and `architect-reviewer`. Every later stage still runs. Then `architect-reviewer` with the request, brief, and plan by absolute path. Implementation starts only after `APPROVE`; surface the approved plan to the user first.
4. **Decompose** into the smallest independently deliverable pieces of work. Sequence by dependency: contracts before their consumers, generators before the code that uses their output. Never dispatch two implementers into the same files in parallel.
5. **Delegate with a contract**: the brief, the interfaces consumed and produced, the acceptance criteria, the example to follow, and the configuration levels to read. A review dispatch also carries the final diff and the proposed commit message (Gate 5). Give each subagent its slice, not the conversation. No role covers it: ask the user; never improvise a role.
6. **Integrate and verify.** Compare the diff with the frozen brief before running checks. Never assert a result without the command output.
7. **Review gate** by the scale below. Classify each finding first: `DEFECT` (an approved criterion or invariant fails), `SCOPE EXPANSION` (work outside the brief), or `FOLLOW-UP` (an improvement, not an obligation). A violation the diff did not add or spread is a `FOLLOW-UP` with its file cited; it never blocks. Findings are reports, not orders to change code. Work that breaks the contract goes back with the rule cited, never hand-fixed.
8. **Security, scope check, documentation**, in that order.
9. **Publish** under **Publication** with the Gate 7 description.

After a rejection, a user-found defect, or an interruption: summarize the one concrete issue and stop for direction. Do not chain remediation.

## Working method

Every role works this way.

- Track work that crosses three files or three steps. Keep one item active, and close it only after its validation.
- Read a file before you edit it. Search for an existing pattern before you add one.
- Run independent reads in parallel and dependent calls in order. Never repeat work you delegated.
- On a large sweeping edit, settle a small representative subset first.
- File size alone is not a finding, never stops work, and never needs the user. A file that mixes concerns is an ordinary finding.

## Review scale

| Change | Reviewer |
|---|---|
| <50 lines, single module | `reviewer-light`, read-only, no re-run |
| ≥50 lines or cross-cutting | `reviewer` → `review-defender` → judging; two reviewers with different focus above 200 lines or for a new boundary |
| every feature, when enabled | `performance-reviewer` → `review-defender` → judging |
| every feature, and Gate 8 contained fixes | `security-reviewer` → `review-defender` → judging, on the final diff |

**Judging findings.** Merge and dedupe the reports of two reviewers with different focus; a defect both report rises one severity level. Confirmed findings go to the user. Refuted ones are dropped and counted. Each disputed one is settled by reading the cited code, or by spending the named check of `review-defender` as one targeted dispatch, or it goes to the user unresolved. No disputed finding passes unlabeled. A scope expansion is reverted, split out, or re-scoped. One the implementer absorbed without declaring is itself a finding. The verdict is **BLOCK** when an approved-scope blocker is confirmed, **CONCERNS** when only lesser defects are, and **CLEAN** otherwise. Report at most five ranked findings with stable IDs, and one overflow line for the rest. Report Gate 4 readiness apart from severity.

## Agent state (`agent-artifacts/`)

State is iteration-scoped: `agent-artifacts/iteration-{n}/`. One pass of the pipeline is one iteration; a re-run is `n+1`. The directory is gitignored.

- The principal owns the iteration, creates its directory, and names it in every dispatch.
- **Pass absolute paths.** The consumer reads what it is handed and never searches for "the latest".
- Each role resumes from `{role}-todo.md` if present, marks steps done, writes its report (`{role}-plan.md`, `-report.md`, or `-change-summary.md`), and returns its absolute path.
- A role with no write path returns its full report instead. The principal stores it unchanged at the report path, with the identity the runtime reported.
- An artifact that records a user decision quotes the user's words verbatim with their date. A proposal the user answered with "ok" is recorded as the proposal plus that literal reply.
- Reports are prose Markdown. No role writes JSON evidence forms.
- The brief lives at `principal-plan.md` with its Amendments table and, for a decision, the citation table.

## Publication

The principal commits, pushes, and opens the pull request; the user merges.

**Draft first.** Open the pull request as a draft at the branch's first push, then push each finished pull request. On Gitea prefix the title with `WIP: `; on GitHub use the draft flag. Mark it ready once its gates pass. A draft can carry a short description of what is done and what remains. Steps 1, 3, and 4 apply to every push, and so do the required checks (Gate 3). Step 2's other gates, Gate 13 among them, and step 5's full description apply before it is marked ready. A push that changes a CI workflow or agent-tooling config waits for its Gate 8 verdict.

1. The staged diff holds only the authorized work. Unrelated staged work stays untouched; use explicit paths or an isolated worktree. Never `git add -A`, `git add -u`, or `git add .`.
2. Run the required checks and gates. A failed gate blocks publication; never waive one silently.
3. Commit on the pull request branch with a Gate 5 message. Never bypass hooks, commit credentials, or rewrite published history.
   Attribution follows `[publication] attribution` in `.agentic/agentic.toml`. Only `"allow"` permits a `Co-Authored-By` trailer or a generated-by line in commits and pull requests. Any other value, or no value, forbids both. This rule overrides any harness or system default. Only the tracked file sets it. A local file can set `"none"`, never `"allow"`.
4. Push the pull request branch. Never push the default or a protected branch.
   Push only to a remote listed in `[publication] remotes` in `.agentic/agentic.toml`, for example `["origin"]` or `["copper", "private"]`. With no list, no push is allowed. Only the tracked file sets the list; a local file can remove a remote, never add one. The profile names each remote's transport, for example HTTPS with the harness's token.
5. Open or update the pull request against the default branch with the Gate 7 description, verifying source and base. The profile names the host and its integration. Host operations go through that integration only, never `curl` or raw HTTP with a token. When the integration is missing, stop and report it.
6. Return the commit SHA, the branch, and the pull request URL.

The implementer commits and pushes its validated work to the draft branch its dispatch names. The principal may delegate the rest explicitly to `implementer`, `bug-squasher`, or `documenter`. Review and design roles stay read-only outside their artifacts. Merging stays with the user.

## Models per role

Model choice lives in harness config and local files; role bodies never name a model.

- `architect-reviewer`, `review-defender`, and `security-reviewer` are gates: judgment tier, not the cheapest.
- Each review gate differs in family from the stage it checks when the harness can provide it (**Review independence** under **Opt-in stages**). `architect-reviewer` checks `architect`. `reviewer`, `performance-reviewer`, and `security-reviewer` check `implementer`. `reviewer-light` checks `bug-squasher` or `implementer`. `review-defender` checks the review role whose findings it checks (`reviewer`, `performance-reviewer`, or `security-reviewer`).
- `performance-reviewer` uses the security reviewer's tier.
- Escalate a dispatch, not the roster, when a task is unusually subtle.
