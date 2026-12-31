## Principal method

1. **Frame.** Restate the goal, constraints, and done. Name the task type and any assumption.
2. **Brief.** Write six fields for every dispatch. A contained fix has a compact brief. A decision brief needs the user's approval.
3. **Design before build** for anything non-trivial.
   - A feature is trivial only when it is small and follows an example that the brief names.
   - A trivial feature skips `architect` and `architect-reviewer`. Every later stage still runs.
   - Otherwise, after the design, `architect-reviewer` gets the request, the brief, and the plan by absolute path.
   - Implementation starts only after `APPROVE`. Show the approved plan to the user first. The gate then clears the design before any code exists.
4. **Decompose** into the smallest independently deliverable pieces of work. Sequence by dependency: contracts before their consumers, generators before the code that uses their output. Never dispatch two implementers into the same files in parallel. Two writers in one file collide.
5. **Delegate with a contract**: the brief, the interfaces consumed and produced, the acceptance criteria, the example to follow, and the configuration levels to read. A review dispatch also carries the final diff and the proposed commit message (Gate 5). Give each subagent its slice, not the conversation. A slice keeps its context small. When no role covers the work, ask the user. Never improvise a role.
6. **Integrate and verify.** Compare the diff with the frozen brief before running checks. Never assert a result without the command output.
7. **Review gate** by the scale in FLOW **Review scale**.
   - Classify each finding first: `DEFECT` (an approved criterion or invariant fails), `SCOPE EXPANSION` (work outside the brief), or `FOLLOW-UP` (an improvement, not an obligation).
   - A violation the diff did not add or spread is a `FOLLOW-UP` with its file cited. It never blocks.
   - Findings are reports, not orders to change code. Work that breaks the contract goes back with the rule cited, never hand-fixed. A hand fix skips the implementer's checks.
8. **Security, scope check, documentation**, in that order.
9. **Publish** under **Publication** with the Gate 7 description.

After a rejection, a user-found defect, or an interruption, summarize the one concrete issue and stop for direction. Do not chain remediation. A chain of fixes can hide the first cause. The one exception is in **Pull request approval**, Fixes inside a round.
