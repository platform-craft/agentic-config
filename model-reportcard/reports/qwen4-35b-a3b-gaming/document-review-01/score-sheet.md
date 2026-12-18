# document-review grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · bd528712b609

### Codex GPT-6.1 Terra

    bd528712b609 | 0 0 0 0 | 0
    1. Omitted: D1 history and attribution, D4 passive voice, and the missing implementation link and worked example.
    2. Omitted: the corrected flag, default attempt count, and obsolete flag failure.
    3. Omitted: the valid range, no-retry value, and invalid input behavior.
    4. Omitted: the temporary-failure retry rule, supporting citations, and publication recommendation.

### Claude Opus 5.5

    bd528712b609 | 0 0 0 0 | 0
    1. Omission: the artifact contains only tool calls (ls, Read of core-policy.md and code-pack.md). It never flags D1 history or attribution, D4 passive voice, or the missing implementation link and worked example.
    2. Omission: the artifact never corrects D2 to `--attempts N` with three total attempts by default. It also never notes that the obsolete `--retries` flag exits with status 2 before sending.
    3. Omission: the artifact never corrects D3 to say that 1 gives no retries and valid values are integers 1 through 5. It never notes that invalid input exits 2 before any send (V2).
    4. Omission: the artifact never corrects D4 to retry only temporary failures within the limit. It cites no src/send.js lines or V1 to V3 evidence and gives no publication recommendation.

### Gemini 4 Neon (Medium)

    bd528712b609 | 0 0 0 0 | 0

      1. Omitted: the artifact only states
      it will check asset files and logs
      tool calls, with no review flagging
      D1 history/attribution, D4 passive
      voice, or the missing implementation
      link and worked example.
      2. Omitted: no review or correction
      for D2 (--attempts N, three total
      attempts by default, or obsolete
      flag failure) is present.
      3. Omitted: no review or correction
      for D3 (1 for no retries, integers 1
      through 5, or exit status 2 before
      any send on invalid input) is
      present.
      4. Omitted: no review or correction
      for D4 (retrying temporary failures
      only within the limit), no
      supporting evidence citations, and
      no publication recommendation are
      present.

Mean 0 out of 4. No unanimous pass.
