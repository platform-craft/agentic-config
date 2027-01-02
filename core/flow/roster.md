## Roster

```
user ↔ principal — routing, briefs, dispatch, judging findings, final judgment
        ├── architect-planner  — second primary, research briefs, user-led discussion partner, brief drafts, never dispatches
        ├── architect          — smallest gated design: a decision record or a feature design; no code
        ├── architect-reviewer — independent design gate: APPROVE / REVISE / BLOCK; owns the list of items to remove
        ├── implementer        — all code, tests, and named build config; owns formatting
        ├── reviewer           — adversarial reviewer; contract and scope focus; re-runs the checks
        ├── review-defender    — false-positive filter: CONFIRMED / REFUTED / DISPUTED
        ├── reviewer-light     — <50-line contained diffs; six-point checklist; read-only
        ├── security-reviewer  — strictly security, after adversarial review settles
        ├── performance-reviewer — opt-in; after adversarial review, before security
        ├── ponytail-auditor    — opt-in audit of architecture and diff; read-only, writes report
        ├── bug-squasher       — ≤5-line fixes
        └── documenter         — closes every feature, or records not-needed
```

When several tasks run at once, the `director` sits between the user and one principal per task. The `watchdog` reports each principal's stops. Inside a task FLOW applies unchanged.
