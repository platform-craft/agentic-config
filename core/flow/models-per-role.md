## Models per role

Model choice lives in harness config and local files. Role bodies never name a model, so a model change needs no role edit.

- `architect-reviewer`, `review-defender`, and `security-reviewer` are gates: judgment tier, not the cheapest.
- Each review gate differs in family from the stage it checks when the harness can provide it (**Review independence** under **Opt-in stages**). `reviewer`, `performance-reviewer`, and `security-reviewer` check `implementer`. `reviewer-light` checks `bug-squasher` or `implementer`. `review-defender` checks the review role whose findings it checks (`reviewer`, `performance-reviewer`, or `security-reviewer`).
- `review-defender` must differ in family from `reviewer` and `implementer` when **Review independence** provides another family. A same-family `review-defender` inherits their blind spots. `architect-reviewer` should differ in family from `architect` for the same reason.
- `performance-reviewer` uses the security reviewer's tier.
- Escalate a dispatch, not the roster, when a task is unusually subtle. Escalate a `reviewer` dispatch to the strongest configured model when the change touches a boundary. Treat the format that wraps a message sent between systems as a boundary. Treat a transport as a boundary. Treat the part of a change that puts a decision record into effect as a boundary. A stronger model lowers the risk of missing a boundary defect.
