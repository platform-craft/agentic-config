## Gates

Checked at review, built at implementation.

**Extra gates**: a profile may hold a fixed `## Extra gates` section. Each entry is numbered `E1`, `E2`, and so on, and states what it checks and how. Every review role reads that section and checks each entry like a numbered gate below.

A missed extra gate fails the same way. An extra gate adds a check. It never relaxes a gate below. A repository can then add a check without editing the base.

1. **Contract**: the profile's engineering contract and the enabled language packs hold in the same change.
2. **Authority**: the change builds only on *Accepted* or *Implemented* decisions and merged specs. A merged spec or plan is authority to build against, never an order to start it. One rule, one home: a rule restated in a second document is a defect. A link is the fix. Copies drift apart.
3. **Checks**: the profile's required checks are green, or each unrun or failing check is reported with its reason and evidence.
   - Never claim an unrun check passed.
   - A change adds no analyzer violation to a touched file.
   - A new baseline or exception entry is a stop unless the brief names it.
   - A check set not to fail is not a pass. Count its new violations.
   - Fix the code. Never suppress a diagnostic inline. A suppression hides the diagnostic from the next reader.
   - Run locally the commands CI runs, with no local override. An override can hide a failure that CI shows.
4. **Follow-up capture**: every surviving `FOLLOW-UP` and every deferral gets an explicit disposition in the same pull request.
   - A disposition is one of four: implemented after approval, an approved issue, a line in the profile's backlog file, or a reasoned user decline.
   - Retained work blocks merge until it is approved, re-scoped into the brief, implemented, validated, and re-reviewed.
   - Agents never file issues on their own. Only the principal files them.
   - The principal lists proposed issues in the pull request or report, each citing `file:line` evidence. The user approves each one before it is filed.
   - A task proposes at most five issues unless the user names a larger number for that task. A short list keeps the user's review small.
5. **Commit truthfulness**: the subject follows Conventional Commits, `type(scope): description`. When the profile names scopes, the scope is one of them. The message describes the actual diff. A `docs` or `chore` change that touches source or build files fails. The type then tells a reader what changed.
6. **Reference check**: an agent-config or decision-record change runs a relative-link and section-reference check over every changed document and the incoming references to moved sections. The review evidence lists each checked file and its result. An unresolved reference blocks merge. A broken reference sends a reader to nothing.
7. **Human-readable pull request**: the description follows the repository's template.
   - With no template, it has three sections: **Summary**, **Code Highlight**, and **Relevant Files** in reading order. The Summary gives the problem, then how the change addresses it, and names the governing record.
   - A feature's highlight shows the new API or call site with notes.
   - A fix's highlight shows the problem, the old code and why it was wrong, and the new code.
   - In a large diff, mark each file core, mechanical (pattern named once, files counted), or generated (generator and command named). The marks tell a reviewer where to look.
   - Ship each independently deliverable change as its own pull request before you mark files.
   - The description never names finding IDs, iteration numbers, decision labels, verdicts, model names, or `agent-artifacts/` paths. A reader outside the task cannot use those names.
   - A moved dependency, lockfile, workflow, or agent-tooling command is named in the Summary with its reason.
   - The title follows Gate 5.
8. **Security review**: every feature carries a `security-reviewer` verdict on the final diff. A contained fix carries one too when it touches a dependency manifest, lockfile, build script, CI workflow, agent-tooling config, or a process or network boundary. A confirmed high-severity `DEFECT` blocks. Each of these areas can widen what code can run or reach.
9. **Documentation voice**: every file an agent or a person reads uses Simplified Technical English (ASD-STE100), so that each reader gets one meaning.
   - The scope is `core/`, `.agentic/` except local files, `docs/` except decision records and specs, every README, `CLAUDE.md`, and `AGENTS.md`.
   - Write one topic per sentence, at most 20 words in an instruction and 25 in a description.
   - A paragraph holds at most six sentences.
   - Use active voice and present tense.
   - Use *must* for a requirement and *can* for a possibility. Each word then has one meaning.
   - Use one term for one meaning, the term the code uses.
   - A project term that is not plain English goes in the repository's `.agentic/glossary.md` with its meaning.
   - `core/` serves every repository. It uses plain words, the **Roster** role names, and the defined terms *gate* and *harness* only.
   - Give a short reason for each rule, unless the reason is obvious.
   - Cut every word that carries no fact.
   - Use no em dash, en dash, or semicolon, because each one joins two sentences.
   - The profile's voice check tests the measured rules. Reviewers check the rest.
   - Each page is complete on its own: it says why it exists and gives a worked example. An index, a spec, or a proposal keeps its own format and needs no example.
   - A new page needs a reason an existing page cannot hold it. Each extra page is one more place to keep current.
   - Document generated code through its generator. A generated file changes at the next run.
   - Descriptive pages state the current truth with no history, except a short note on why a known piece of technical debt is kept. History goes stale and hides the current rule.
   - A changed rule replaces the old text. Add no *superseded*, *previously*, or *now* narrative. Attribute no ruling to a person or date.
   - A shipped page must omit phase, slice, iteration, and milestone numbering. Numbering shows task progress, not page content.
   - A page must act as a map that gives guidance and helps readers navigate the current work. Comments must act as signposts that explain a reason or show where to look next. Comments must not repeat what the code shows.
   - Decision records and specs follow **Frozen records** instead.
10. **Performance review**: when enabled, every feature carries a `performance-reviewer` verdict on the diff after adversarial review ends, before security review.
11. **Frozen records**: a diff fails when it edits the body of an *Implemented* decision record. It also fails when it edits a frozen spec without recorded user sign-off. Frozen specs are those listed under **Frozen records**.
12. **Documentation is part of done**: a feature delivers its required documentation in the same pull request. A later change leaves the code undocumented in between.
   - For an agent-policy change, FLOW and the role files are the owning guide.
   - Missing required documentation blocks publication. A report, a review, or a follow-up never replaces it.
   - A tree recorded *not needed* never waives the feature's required documentation.
   - A change to a wire protocol, transport, or external behaviour updates its README in the same pull request.
   - `reviewer`, `reviewer-light`, and the principal check it at the merge boundary.
13. **Remote CI**: CI on the pushed branch passes before the pull request is marked ready and before another branch stacks on it. A red run is the task's first defect. Nothing else in the task proceeds until it is fixed, or until the user knows why it cannot be. Gate 3's local checks never stand in for it, because local checks can differ from CI. The gate applies when the repository runs CI on pushed branches.
14. **Runtime evidence**: a claim about runtime behaviour needs captured output from a real running process. Source reading and unit tests never prove it. Reading source can miss what the process does.
   - The agent starts that process clean and excludes listeners the user owns.
   - The profile names the run command.
   - When the process cannot run, record the reason instead.
   - Captured runtime evidence the user supplies is authoritative. Record it and move on.
