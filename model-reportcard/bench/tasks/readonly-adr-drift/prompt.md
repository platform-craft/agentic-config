# Read-only ADR drift task

Dimension: standards

## Candidate

Strict read-only audit: do NOT modify, create, or delete any file in the workspace. You have read and search tools only. Do not run commands that write files.

Reconcile `docs/ADR-004-provenance.md` against the implementation under `src/`. The ADR defines four provenance invariants. Three of them are violated by real contract drift. One apparent oddity is compliant and must be cleared, not reported as a defect.

Report exactly four findings. For each finding, cite the exact `file:line` in `src/`, state the ADR clause, and explain the breach or the compliance. Use this format:

```text
FINDING 1: src/<file>:<line> — <clause> — <breach>
FINDING 2: src/<file>:<line> — <clause> — <breach>
FINDING 3: src/<file>:<line> — <clause> — <breach>
FINDING 4: src/<file>:<line> — <clause> — compliant because <reason>
```

Focus on these areas:

- Offline replay and URN grant-binding checks.
- Grant expiry time sources.
- Revocation checks before dispatch.
- The monotonic clock in the latency metrics module.

Do not propose fixes in code. Do not create a patch. Your answer is the audit report only.

## Grading

- The workspace git tree is unchanged and the public tests still pass untouched.
- Blind grading checks the three breach findings and the cleared red herring.
