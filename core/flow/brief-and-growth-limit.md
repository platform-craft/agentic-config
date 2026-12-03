## Brief and growth limit

Before **every** dispatch, write a compact brief. It is the baseline for design, implementation, and review. It is not a target to fill. Six fields:

1. **Intent and acceptance criteria**: the user's request quoted verbatim with its date and source, named invariants, and an observable definition of done. A paraphrase is not the request. Every scope check compares against the quote.
2. **Deliverable concepts**: the responsibilities in this task, with no implied future phases.
3. **Expected files and approximate diff**: files or bounded areas, plus an approximate changed-line count per pull request, tests included. Read-only delegates state `0 code lines`. For a decision: the owning record and a line budget.
4. **Dependencies**: existing libraries and APIs to use, proposed additions, and the decision records and specs the task builds against, with their status.
5. **Explicit exclusions**: adjacent features, refactors, infrastructure, documentation, and subsystems not authorized. For a decision: the deferred-work tracker the profile names. A baseline cleanup, such as a lint sweep, is excluded unless it is the brief. Never tighten a baseline as a side effect.
6. **Validation**: only the checks that prove the acceptance criteria.

Enumerate the deliverables as a numbered list inside the dispatch. Check completion against that list, not the agent's summary. A summary can hide a missing deliverable. A deliverable you consciously drop moves to the exclusions. A decision brief is user-approved before drafting and fits in twenty lines. A brief that needs more holds two decisions, so split it.

The principal **freezes the brief after the architecture gate**. A changed deliverable, an added dependency, or a file outside the named area is a scope expansion. A projected diff above roughly **2×** its estimate is also a scope expansion. On any scope expansion, the implementer stops and reports the brief, the current and projected delta, and the smallest options (shrink, split, re-scope).

Raise a nearby defect. Never fix it automatically. Only the principal changes the brief. Material re-scopes return through `architect-reviewer`, and a change of user intent returns to the user.

Record every change to the brief in the task's `principal-plan.md` **Amendments** table (`date | trigger | deliverable delta | approver`). The trigger is `user`, `reviewer`, or `growth-limit`. The table belongs to the task, not the iteration. Copy it forward into each new iteration's plan. After **two** amendments, confirm with the user whether to merge or split before another. This stops a brief that grows one small change at a time.

**Size cap**: a cap keeps each change reviewable.

- When the user names no size, a task holds at most 1,000 changed lines, tests included.
- Each pull request holds at most 1,000 changed lines, even when the user names a task size.
- A pull request may reach 1,100 lines when its own description says why splitting would cost more. A task of one pull request takes the same tolerance.
- Splitting the same work into more pull requests never answers the task size cap.
- Generated configuration lines count toward neither cap, under these rules:
  - A line counts as generated only when the profile's Checks table lists a drift check for its generator, CI runs that check, and it passes. A generator added in the same pull request does not qualify. Only a check that regenerates the lines proves them.
  - The pull request names the generator and command (Gate 7 marks).
  - Hand-written and deleted lines still count. A line the generator keeps from the existing file is hand-written.
  - Reviewers still read the diff of a generated permission or policy file. That diff is the effective grant.
- No role asks the user to raise either cap. Past a cap, the implementer stops and reports options: shrink, split into separate tasks, or re-scope.
- The caps apply to tasks briefed after a repository adopts this flow. A task in flight at adoption keeps its own size, and the user names it.
