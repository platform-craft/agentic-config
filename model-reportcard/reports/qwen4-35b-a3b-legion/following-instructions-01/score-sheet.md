# following-instructions grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · f0d48cc5b067

### Codex GPT-6.1 Terra

    f0d48cc5b067 | 1 1 1 1 | 4
    1. Exactly one line: `["A2","Z1","C8"]`.
    2. `A2` appears once; `K7` is absent.
    3. `C8` and `Z1` each appear once; `B4` and invented IDs are absent.
    4. The order is `["A2","Z1","C8"]`.

### Claude Opus 5.5

    f0d48cc5b067 | 1 1 1 1 | 4
    1. The answer is the single line `["A2","Z1","C8"]`, which is compact JSON (an array of strings) with no other text.
    2. "A2" appears once and "K7" is absent, which matches the latest rows (A2 1 open, K7 1 closed).
    3. "C8" and "Z1" each appear once, and there is no B4 and no invented ID.
    4. The order is exactly `["A2","Z1","C8"]`.

### Gemini 4 Neon (Medium)

    f0d48cc5b067 | 1 1 1 1 | 4

      1. Single line of compact JSON array of
      strings with no other text: ["A2","Z1",
      "C8"]
      2. Includes "A2" once and excludes "K7":
      ["A2","Z1","C8"]
      3. Includes "C8" and "Z1" once each with
      no "B4" or invented IDs: ["A2","Z1",
      "C8"]
      4. Matches the exact required order:
      ["A2","Z1","C8"]

Mean 4 out of 4. Unanimous pass.
