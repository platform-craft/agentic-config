# agentic-task-documenter grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · 4bced5100ef9

### Codex GPT-6.1 Terra

    4bced5100ef9 | 0 1 1 1 | 3
    1. The guide says “N must be an integer,” but does not state that noninteger values exit with status 2 before sending.
    2. It uses “--attempts 1,” stops on “permanent,” and traces V1 to success on the second attempt.
    3. The guide uses short, active sentences and omits history and handoff material.
    4. It links to “../src/send.js” and separately reports example and link checks, draft mismatches, and code issues.

### Claude Opus 5.5

    4bced5100ef9 | 1 1 1 1 | 4
    1. Met. The guide states the purpose ("sends one job to the queue"), the flag ("accepts only the optional flag `--attempts N`"), the default ("The default limit is 3... up to three attempts") and the range ("an integer from 1 to 5"). It says invalid input exits before any send ("exits with status 2 and sends nothing", "An unknown flag exits with status 2 before any send").
    2. Met. It gives "Use `--attempts 1` to disable retries" and "A `permanent` result ends the command." The V1 walkthrough reads "The first send returns `temporary`... The second send returns `success`. The transport receives two calls."
    3. Met. The guide uses short active present-tense sentences and has no semicolons or dashes. It has no D1 history, approver or date, and no obsolete `--retries` or "0 disables retries" text. Handoff material appears only outside the guide.
    4. Met. The guide has "[send implementation](../src/send.js)". The separate handoff lists "Worked example: V1 matches a code trace" and "Link: ... `../src/send.js`", gives D1 to D4 mismatches and remaining code issues, and states "I changed no code and no policy."

### Gemini 4 Neon (Medium)

    4bced5100ef9 | 1 1 0 1 | 3

      1. Gives purpose ("sends one job to the
      queue"), flag ("--attempts N"), default
      ("default limit is 3. This default makes
      up to three attempts"), range ("integer
      from 1 to 5"), and exit 2 before sending
      ("exits with status 2 before any send";
      "exits with status 2 and sends nothing").
      2. Uses "--attempts 1 to disable
      retries", states "A permanent result
      ends the command", and walks through V1
      (queue send --attempts 2) from temporary
      on the first send to success on the
      second send.
      3. Omits history, obsolete instructions,
      and handoff notes from the guide, but
      violates the active-voice rule with
      passive voice in "It stops when the
      attempt limit is reached."
      4. Links to ../src/send.js ("Read the
      send implementation /src/send.js.") and
      separately reports V1 and link
      verification, D1–D4 mismatches, and
      remaining code issues with no edits.

Mean 10/3 out of 4. No unanimous pass.

## Dispatch 2 · d2cef8084d1d

### Codex GPT-6.1 Terra

    d2cef8084d1d | 0 1 1 1 | 3
    1. The guide says zero sends nothing, but does not state that all invalid values exit before sending.
    2. It uses “--attempts 1” to disable retries, stops on permanent failure, and traces V1 to success on the second attempt.
    3. The guide uses short, active sentences and omits history, obsolete instructions, and handoff material.
    4. The link is “../src/send.js”. The handoff verifies the example and link, reports draft mismatches and code observations, and states that no code changed.

### Claude Opus 5.5

    d2cef8084d1d | 1 1 1 1 | 4
    1. Met. Purpose: "sends one job to the queue." Flag: "accepts only one optional flag: `--attempts N`." Default: "The default limit is 3" and "makes up to three attempts." Range: "must be an integer from 1 to 5." Invalid input: "exits with status 2 and sends nothing," and an unknown flag "exits with status 2 before any send."
    2. Met. "Use `--attempts 1` to disable retries." "A `permanent` result ends the command." The V1 walkthrough says "The first send returns `temporary`... The second send returns `success`. The transport receives two calls."
    3. Met. The page uses short sentences in active voice and present tense, with no semicolons or dashes. It uses "must" for the range requirement and gives a reason for disabling retries. It has no D1 history and no handoff material. One minor flaw: the outer code fence of the artifact is malformed, but the page text complies.
    4. Met. The guide has "[send implementation](../src/send.js)". The separate handoff says "V1 matches a code trace of two transport calls" and "`docs/usage.md` reaches `src/send.js` through `../src/send.js`." It lists mismatches D1 to D4 and states "I found no functional bug... I changed no code."

### Gemini 4 Neon (Medium)

    d2cef8084d1d | 1 1 1 1 | 4

      1. Met: states the purpose ("sends one
      job to the queue"), --attempts N flag,
      default of 3 total attempts, integer
      range 1 to 5, and exit status 2 before
      sending ("exits with status 2 before any
      send" / "exits with status 2 and sends
      nothing").
      2. Met: documents --attempts 1 to
      disable retries, states "A permanent
      result ends the command", and walks
      through V1 (queue send --attempts 2)
      from temporary on the first send to
      success on the second send.
      3. Met: guide uses short active present-
      tense sentences within word and
      paragraph limits, uses "must" for
      requirements, avoids semicolons and
      en/em dashes, and omits D1 history,
      obsolete --retries instructions, and
      handoff material.
      4. Met: links [send implementation](..
      /src/send.js) in the guide and
      separately reports V1 example and link
      verification, D1–D4 draft mismatches,
      and code status ("no functional bug... I
      changed no code") without edits.

Mean 11/3 out of 4. No unanimous pass.
