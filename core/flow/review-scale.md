## Review scale

| Change | Reviewer |
|---|---|
| <50 lines, single module | `reviewer-light`, read-only, no re-run |
| ≥50 lines or cross-cutting | `reviewer` → `review-defender` → judging, with two reviewers of different focus above 200 lines or for a new boundary |
| every feature, when enabled | `performance-reviewer` → `review-defender` → judging |
| every feature, and Gate 8 contained fixes | `security-reviewer` → `review-defender` → judging, on the final diff |

**Judging findings**:

- Merge and dedupe the reports of two reviewers with different focus. A defect both report rises one severity level, because two independent reports raise confidence.
- Confirmed findings go to the user. The one exception is in **Pull request approval**, Fixes inside a round. Refuted ones are dropped and counted.
- Settle each disputed finding in one of three ways. Read the cited code, or spend the named check of `review-defender` as one targeted dispatch, or send it to the user unresolved. No disputed finding passes unlabeled.
- A scope expansion is reverted, split out, or re-scoped. One the implementer absorbed without declaring is itself a finding.
- The verdict is **BLOCK** when an approved-scope blocker is confirmed. It is **CONCERNS** when only lesser defects are confirmed. It is **CLEAN** otherwise.
- Report at most five ranked findings with stable IDs, and one overflow line for the rest. A short list gets read. Report Gate 4 readiness apart from severity.
