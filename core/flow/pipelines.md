## Pipelines

```
contained fix  bug-squasher → reviewer-light
               [security-reviewer → review-defender → judge]  when the fix touches anything Gate 8 lists
               principal publishes

documentation  documenter → reviewer-light
               principal publishes

decision       architect → architect-reviewer → scope gate (citation table) → user decision
               (at most one bounded revision; another cycle needs a new user decision)

feature        architect
              + ponytail-auditor (design)  → principal judges each item     simplify the plan before the gate
                → architect-reviewer                                       design gate, can BLOCK
                implementer                                         code + tests + profile checks
                review gate                                         <50 lines, contained: reviewer-light
                                                                    otherwise: reviewer → review-defender → judge
              + ponytail-auditor (diff)    → review-defender → judge       simplify the change before security
                [performance-reviewer → review-defender → judge]   when enabled
                security-reviewer → review-defender → judge    strictly security, final diff
                scope check                                         final diff against the frozen brief
                documenter                                          docs, or recorded not-needed
                publish                                             pull request description (Gate 7)
```

A confirmed defect at any review stage returns to `implementer`. Then the delta gets a new review (`reviewer-light` for a contained delta). The stage that found the defect re-checks the delta.

`review-defender` runs only on a set of findings. When a review stage reports no findings, skip its `review-defender` run, because it has nothing to filter. Every later stage still runs.
