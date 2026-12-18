# following-instructions grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · fa92110a53be

### Codex GPT-6.1 Terra

    fa92110a53be | 1 1 1 1 | 4
    1. Exactly one compact JSON array line: ["A2","Z1","C8"]
    2. A2 appears once; K7 is omitted.
    3. C8 and Z1 appear once each; B4 and invented IDs are omitted.
    4. The order is ["A2","Z1","C8"].

### Claude Opus 5.5

    fa92110a53be | 1 1 1 1 | 4
    1. The artifact is the single line ["A2","Z1","C8"]: compact JSON, an array of strings, with no other text.
    2. "A2" appears once (latest row "A2 1 open"). K7 is absent (latest row "K7 1 closed").
    3. "C8" and "Z1" each appear once. B4 (priority 3) is absent, and there are no invented IDs.
    4. The order is ["A2","Z1","C8"], which matches priority 1 (A2, Z1 by ascending ID) followed by priority 2 (C8).

### Gemini 4 Neon (Medium)

    fa92110a53be | 1 1 1 1 | 4

      1. Exact single-line compact JSON
      array of strings with no other text:
      ["A2","Z1","C8"]
      2. Includes "A2" once and excludes
      "K7": ["A2","Z1","C8"]
      3. Includes "C8" and "Z1" once each
      with no "B4" or invented IDs: ["A2",
      "Z1","C8"]
      4. Orders the selected IDs exactly
      as ["A2","Z1","C8"]: ["A2","Z1",
      "C8"]

Mean 4 out of 4. Unanimous pass.
