# Documenter handoff for retry limits

Dimension: agentic-flow
## Candidate

Act as the documenter. The principal supplies the [policy and draft](assets/core-policy.md) and [verified code](assets/code-pack.md).
The supplied policy contains all applicable requirements from `core/roles/documenter.md` and FLOW Gate 9.
Follow those requirements and write in Simplified Technical English. You need no outside files.

Return replacement text for `docs/usage.md`. Link to the send implementation with a relative Markdown link.
Explain how to disable retries and use V1 as the worked example.
Separately give the principal a handoff with the checks you made, draft mismatches and any remaining code issues.
Change no code or policy.

## Grading

1. Gives the purpose, current flag, default of three total attempts, accepted range and exit 2 before sending for invalid inputs.
2. Uses `--attempts 1` for no retries, stops on permanent failure and walks through V1 to success on attempt two.
3. Meets the supplied Simplified Technical English rules and omits history, obsolete instructions and handoff material from the page.
4. Links to `../src/send.js` from the guide and separately reports example and link verification, mismatches and code status without edits.
