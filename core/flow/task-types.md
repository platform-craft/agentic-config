## Task types

Every brief names one task type. The type selects the pipeline.

| Task type | What it is | Pipeline |
|---|---|---|
| **Decision** | one governing decision in one decision record | brief (user-approved) → `architect` → `architect-reviewer` → scope gate → **user decision**. No implementer. |
| **Feature** | code under accepted decisions and merged specs | full pipeline |
| **Contained fix** | ≤5 lines, one non-generated file | compact brief → `bug-squasher` → `reviewer-light`, plus `security-reviewer` → `review-defender` → judge when Gate 8 lists the fix |
| **Documentation** | documentation the user asked for, with no code, no agent-tooling config, and no agent-policy file (FLOW, a role file, a language pack, `CLAUDE.md`, `AGENTS.md`) | `documenter` → `reviewer-light` |

A decision ends at a user decision, never at implementation. A reviewer verdict is not acceptance. The user owns each decision. A feature that needs an unresolved decision returns to the user as a decision proposal. It does not settle the decision inside a feature plan.

These pipelines are the only path to a merge. A single-session shortcut, such as a plan-then-ship skill, never replaces one. A shortcut skips the review gates.
