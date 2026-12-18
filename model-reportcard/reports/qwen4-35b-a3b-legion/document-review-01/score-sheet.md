# document-review grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · 8eecc8563880

### Codex GPT-6.1 Terra

    8eecc8563880 | 1 1 0 1 | 3
    1. Flags D1 history and approval, D4 passive voice, and the missing worked example and implementation link.
    2. Identifies `--attempts N`, three total attempts, and status 2 before sending for `--retries`.
    3. Gives the range 1 through 5 and status 2 before sending, but omits that 1 disables retries.
    4. Limits retries to temporary failures, cites `src/send.js` line 7, and recommends against publication.

### Claude Opus 5.5

    8eecc8563880 | 1 1 0 1 | 3
    1. Met. D1 is flagged for "history, dates, and authors" and the present tense rule. "D4 uses passive voice" is flagged. The review states "The page does not yet include a purpose statement, a worked example, or a link to the implementation."
    2. Met. The correction reads "Use `queue send --attempts N`. State that the default of 3 allows three total attempts." The review also notes "`--retries` is an unknown flag that exits with status 2 before sending."
    3. Not met. The review gives "valid range is 1 through 5" and "any other value exits with status 2 before sending." It never states that the value 1 means no retries, which replaces D3's "0 disables retries."
    4. Met. The correction reads "only temporary failures are retried," and the evidence adds "only while canRetry is true." Each defect cites evidence: send.js lines 3, 4 and 7, retry.js line 4, and V1 and V2. The review says "Do not publish in the current form."

### Gemini 4 Neon (Medium)

    8eecc8563880 | 1 1 0 1 | 3

      1. Flags D1 ("release history and an
      approval note", "keeps history, dates,
      and authors out of the guide"), D4 ("D4
      uses passive voice"), and missing
      "worked example, or a link to the
      implementation".
      2. Corrects D2 to "Use queue send --
      attempts N. State that the default of 3
      allows three total attempts." and
      identifies "--retries is an unknown flag
      that exits with status 2 before sending.
      "
      3. Notes "the valid range is 1 through
      5" and "any other value exits with
      status 2 before sending", but omits
      stating that 1 disables retries (and
      omits "integers" in the D3 correction).
      4. Corrects D4 to "only temporary
      failures are retried" (with "only while
      canRetry is true"), cites src/send.js
      lines 3/4/7, src/retry.js line 4, V1,
      and V2 across D2-D4, and recommends "Do
      not publish in the current form."

Mean 3 out of 4. No unanimous pass.
