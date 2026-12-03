## Models per role

Model choice lives in harness config and local files. Role bodies never name a model, so a model change needs no role edit.

- `architect-reviewer`, `review-defender`, and `security-reviewer` are gates: judgment tier, not the cheapest.
- Each review gate differs in family from the stage it checks when the harness can provide it (**Review independence** under **Opt-in stages**). `architect-reviewer` checks `architect`. `reviewer`, `performance-reviewer`, and `security-reviewer` check `implementer`. `reviewer-light` checks `bug-squasher` or `implementer`. `review-defender` checks the review role whose findings it checks (`reviewer`, `performance-reviewer`, or `security-reviewer`).
- `performance-reviewer` uses the security reviewer's tier.
- Escalate a dispatch, not the roster, when a task is unusually subtle.
