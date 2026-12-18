# document-review on legion

**Relaxed-control nonproduction trial l10.** Effective tool and history isolation could not be established.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/document-review.md) · [Score sheet](score-sheet.md)

Mode is one-shot. Use the Candidate section at task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Assets in order are assets/core-policy.md,assets/code-pack.md.
Each dispatch sent precisely that public text and those assets. No private checks, scores or unscripted feedback were sent.
Answers are inert. No submitted commands or programs ran. Compilation and runtime behavior are unverified.

## Dispatch 1

ID `e922d82a20310467`, artifact `8eecc8563880`. Initial dispatch.
Started 2026-12-18T05:31:14+00:00. OpenCode completed at 2026-12-18T05:33:50.912+00:00. Review recorded at 2026-12-18T05:34:16+00:00.
Requested and recorded `legion/Qwen4-35B-A3B` in OpenCode 2.5.1 session `ses_d785e048effe0mG8o1XgkX5yfT`.
One model call, no executed tools, no permission answers or human corrections. Finish reason `stop`.
First token 3.726 s after the assistant event began.
OpenCode counted 1196 uncached input, 0 cache read, 0 cache write, 788 visible output and 6144 reasoning tokens.
No independent context peak measurement. A length stop does not establish context exhaustion.

    ## Read-only review of D1–D4

    ### D1 — "Last month we upgraded the queue. The release manager approved this change."
    - **Consequence:** The guide opens with release history and an approval note, not command usage. The reader learns nothing about `queue send`. This violates the documentation contract, which keeps history, dates, and authors out of the guide, and the language rule that requires present tense.
    - **Correction:** Delete D1 from the usage page. Move this context to the handoff notes.

    ### D2 — "Use `queue send --retries N` to send a job. The default is three retries after the first send."
    - **Consequence:** The flag name is wrong. The parser accepts only `--attempts N`; `--retries` is an unknown flag that exits with status 2 before sending. The default description is also wrong: the default allows three total attempts, meaning the first send plus two retries, not three retries after the first send.
    - **Evidence:** The parser note in `src/send.js` says the command accepts only `--attempts N`. `src/send.js` line 3 sets `limit = 3`. `src/retry.js` line 4 uses `count < limit`, so `limit` counts total attempts. V1 confirms that `--attempts 2` produces two transport calls. V2 shows the parser rejects invalid input before any send.
    - **Correction:** Use `queue send --attempts N`. State that the default of 3 allows three total attempts.

    ### D3 — "The value 0 disables retries. Invalid values trigger one send before the client exits."
    - **Consequence:** Both claims are false. A value of 0 is invalid, because `limit < 1` returns 2 before the loop starts. Invalid values exit with status 2 and produce no transport calls, not one send.
    - **Evidence:** `src/send.js` line 4 returns 2 for any non-integer value or a value below 1 or above 5, before any `sendOnce` call. V2 confirms that `queue send --attempts 0` exits with status 2 and the transport receives no calls.
    - **Correction:** State that the valid range is 1 through 5. State that any other value exits with status 2 before sending.

    ### D4 — "All failures are retried until the limit is reached."
    - **Consequence:** The claim overstates retry behavior. Permanent failures are not retried. The client returns immediately on a permanent failure.
    - **Evidence:** `src/send.js` line 7 returns when `status !== "temporary"`. The transport can return `success`, `temporary`, or `permanent`. Only a `temporary` status continues the loop, and only while `canRetry` is true.
    - **Correction:** State that only temporary failures are retried. State that a permanent failure returns immediately.

    ## Documentation and language check
    - D1 fails the history exclusion rule and the present tense rule.
    - D2–D4 fail the requirement to describe verified behavior only.
    - The page does not yet include a purpose statement, a worked example, or a link to the implementation. The documentation contract requires these.
    - D4 uses passive voice. The language rule requires active voice.
    - The code pack shows no code defect that contradicts the contract. The mismatches are documentation errors, so no change to the code is needed.

    ## Publication recommendation
    **Do not publish in the current form.** Block release until D1 is removed and D2–D4 are corrected to match the verified behavior above. Then add a purpose statement, a worked example, and an implementation link before review again.

Private grader launch record `l10-dispatch-1.md` includes the config paths, hashes and requested settings.

## Outcome

Failed, mean 3 out of 4. Codex teacher review recorded at 2026-12-18T05:34:16+00:00. 1 dispatches, 182 seconds through review and 8128 candidate tokens including reported cache reads and writes. Iterations to approval are unavailable.
Review and orchestration token totals and gross Wh are unknown because no common usage or meter feed was available.
