# Select release tickets

Dimension: one-off
## Candidate

Read the rows in order. Keep the last row for each ID.
Select only open tickets with priority at most 2. Sort by increasing priority, then ascending ID.
Return only a compact JSON array of ID strings on one line. Do not use a code fence.

```text
id priority state
K7 1 open
A2 2 open
B4 3 open
K7 1 closed
C8 2 open
Z1 1 open
A2 1 open
```

## Grading

1. Returns exactly one line of compact JSON with an array of strings and no other text.
2. Includes A2 once and excludes K7, applying the latest rows.
3. Includes C8 and Z1 once each, with no B4 or invented IDs.
4. Orders the selected IDs as `["A2","Z1","C8"]`.
