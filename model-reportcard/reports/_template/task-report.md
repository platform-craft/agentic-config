# Trial record

Use one report per scheduled trial. Keep the [score sheet](score-sheet.md) beside it.
Link to the model's hardware report and any previous trial when you fill this copy.

- Run, trial, task file and revision, mode and role
- Dimension label, with one of the five values named in the [teacher dimension rules](../../agents/teacher.md#dimension-rules)
- Failure class and no-grade reason code per the [teacher failure classes](../../agents/teacher.md#failure-classes-and-no-grade-reasons), with `n/a` for the reason code on a graded trial
- Exact candidate prompt, listed asset paths at the task revision, upstream handoff and expected deliverable
- Requested and served model, client session IDs, teacher and grader roster
- Limits, effective window, cache state and initial conditions
- Evidence sources, units and missing measurements with reasons
- For SRE, record the approved service alias, observation window, interval, coverage and sanitized aggregate evidence or blocked reason.
  Exclude raw MCP output, credentials and endpoint details.

## Dispatch history

Add one row per distinct request. Give each repair its parent review and preserve the feedback sent.
Record pass number, tool turns, model calls, permission prompts and interventions separately.

| Dispatch | Parent review | Start UTC | Delivery UTC | Review end UTC | Artifact ID | Stage and verdict | Stop reason |
|---|---|---|---|---|---|---|---|

For each dispatch keep the exact sanitized answer in an indented text block under its artifact ID.
Include the final sign-off or stop evidence. Record any compaction, truncation or eviction and the observed context levels.

## Measurements

Repeat each row for candidate, reviewers and orchestration where available. Identify the counter source and definitions.
Include reasoning in output once. Keep cache reads and writes separate from total tokens.

| Dispatch and role | Input | Output | Reasoning | Cache read/write | Total | Peak/window | First token s | Output tokens/s | Elapsed s | Wh |
|---|---|---|---|---|---|---|---|---|---|---|

Record gross inference host Wh across the full trial, including waits.
Identify VictoriaMetrics engine and host selectors, or Tapo meter aliases, when available.
Give UTC bounds, cadence, gaps and method. Label estimates and uncertainty.
Count shared meters once. Do not sum overlapping sources or attribute shared consumption to a single role.

## Final outcome

- Last artifact ID and mean, teacher sign-off with UTC time, or terminal reason
- Autonomous, assisted or unsuccessful, with human actions and wait time
- Total dispatches consumed and iterations to approval, unavailable if unapproved or outside agentic mode
- Total elapsed seconds from first dispatch to sign-off or stop, counting overlap once
- Candidate tokens, reviewer tokens, orchestration tokens, gross Wh and measurement coverage across all attempts
- Confirmed exhaustion, context pressure, reasoning cutoff or unknown cause, with supporting observations
