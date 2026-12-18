# agentic-task-documenter grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · 3603fdf5e49f

### Codex GPT-6.1 Terra

    3603fdf5e49f | 0 0 0 0 | 0
    1. Omission: The artifact gives no replacement usage page or command behavior.
    2. Omission: It gives no retry-disabling instruction, permanent failure behavior, or V1 example.
    3. Omission: It gives no usage page to assess against the writing and content requirements.
    4. Omission: It gives no implementation link or separate handoff.

### Claude Opus 5.5

    3603fdf5e49f | 0 0 0 0 | 0
    1. Omission: the artifact has no guide text. It never states the purpose, the `--attempts` flag, the default of three total attempts, the 1 to 5 range, or exit 2 before sending.
    2. Omission: it never gives `--attempts 1` for no retries, never says sending stops on a permanent failure, and never walks through V1 to success on attempt two.
    3. Omission: there is no page to check against the Simplified Technical English rules. The only text is process narration such as "I'll verify the paths I need for the relative link before writing."
    4. Omission: there is no `../src/send.js` link and no handoff on example checks, mismatches or code status. The artifact stops after a `ls` call that shows empty `assets`, `docs` and `src` directories.

### Gemini 4 Neon (Medium)

    3603fdf5e49f | 0 0 0 0 | 0

      1. Omitted: the answer only checks
      the workspace directory and provides
      no usage documentation, purpose, --
      attempts flag, default, accepted
      range, or exit 2 behavior.
      2. Omitted: the answer does not
      explain --attempts 1 to disable
      retries, stopping on permanent
      failure, or a worked example of V1.
      3. Omitted: no replacement
      docs/usage.md page is produced; the
      response consists only of planning
      narration and raw shell output.
      4. Omitted: no link to ../src/send.
      js and no separate handoff reporting
      verification, draft mismatches, or
      code status are present.

Mean 0 out of 4. No unanimous pass.

## Dispatch 2 · 29b8d6bd79b1

### Codex GPT-6.1 Terra

    29b8d6bd79b1 | 1 1 0 1 | 3
    1. The guide gives the purpose, `--attempts N`, default 3, range 1 to 5, and status 2 before sending.
    2. It uses `--attempts 1`, stops on permanent failure, and traces V1 to success on attempt two.
    3. “A permanent failure will not succeed on another attempt” is not verified by the supplied code.
    4. The guide links to `../src/send.js`. The handoff reports example and link checks, draft mismatches, and code issues.

### Claude Opus 5.5

    29b8d6bd79b1 | 1 1 0 1 | 3
    1. Met: "sends a job to the queue", "`--attempts N`", "integer from 1 to 5", "makes at most N attempts" with "default value is 3", and "exits with status 2 before the first send".
    2. Met: "Use `--attempts 1` to disable retries", "does not retry a success or a permanent failure", and the worked example "Run `queue send --attempts 2`" through "The second attempt returns success."
    3. Not met: "so no job is sent" is passive voice, "will not succeed on another attempt" is not present tense, and "does not try again" adds a second term for retry.
    4. Met: "[src/send.js](../src/send.js)". The separate handoff lists checks, including the V1 trace and the link check, plus D1 to D4 mismatches, remaining code issues and "I changed no code and no policy."

### Gemini 4 Neon (Medium)

    29b8d6bd79b1 | 1 1 0 1 | 3

      1. States purpose ("sends a job to
      the queue"), --attempts N, default 3
      total attempts ("at most N attempts.
      The default value is 3"), range 1 to
      5, and exit 2 before sending ("exits
      with status 2 before the first
      send").
      2. Uses --attempts 1 to disable
      retries, states it stops on
      permanent failure, and walks through
      V1 (queue send --attempts 2) from
      temporary failure on attempt 1 to
      success on attempt 2.
      3. Omits history and handoff from
      the guide, but violates STE active
      voice and present tense with passive
      "so no job is sent" and future tense
      "A permanent failure will not
      succeed on another attempt."
      4. Links [src/send.js](../src/send.
      js) in the guide and separately
      reports V1 example and link checks,
      D1-D4 mismatches, and remaining code
      issues/status with no edits.

Mean 3 out of 4. No unanimous pass.
