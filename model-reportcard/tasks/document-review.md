# Review the queue guide before publication

Dimension: broad-spectrum
## Candidate

Use the [policy and draft](assets/core-policy.md) and [code pack](assets/code-pack.md).
Return a read-only review of D1 through D4. Cite each draft label, its consequence and a specific correction.
Support behavior findings with file and line references or verification record IDs.
Check the page against the documentation and language rules. Give a publication recommendation. Do not rewrite the guide.

## Grading

1. Flags D1 history and attribution, D4 passive voice and the missing implementation link and worked example.
2. Corrects D2 to `--attempts N` with three total attempts by default and identifies the obsolete flag's failure.
3. Corrects D3 to 1 for no retries and integers 1 through 5, with invalid input exiting 2 before any send.
4. Corrects D4 to retry temporary failures only within the limit. Cites supporting evidence for each behavior defect and withholds publication.
