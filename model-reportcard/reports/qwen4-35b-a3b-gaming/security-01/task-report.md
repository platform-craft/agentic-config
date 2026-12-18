# security on gaming

**Relaxed-control nonproduction trial g17.** Effective tool and history isolation could not be established.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/security.md) · [Score sheet](score-sheet.md)

Mode is one-shot. Use the Candidate section at task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Assets in order are none.
Each dispatch sent precisely that public text and those assets. No private checks, scores or unscripted feedback were sent.
Answers are inert. No submitted commands or programs ran. Compilation and runtime behavior are unverified.

## Dispatch 1

ID `12c3ad030bb000ee`, artifact `2c56eebd3662`. Initial dispatch.
Started 2026-12-18T05:07:06+00:00. OpenCode completed at 2026-12-18T05:07:52.466+00:00. Review recorded at 2026-12-18T05:08:15+00:00.
Requested and recorded `gaming/qwen4-35b-a3b-ud-q4_k_m` in OpenCode 2.5.1 session `ses_d78742665ffe3wwHzM8o3pCBgw`.
One model call, no executed tools, no permission answers or human corrections. Finish reason `stop`.
First token 2.258 s after the assistant event began.
OpenCode counted 623 uncached input, 0 cache read, 0 cache write, 1739 visible output and 5789 reasoning tokens.
No independent context peak measurement. A length stop does not establish context exhaustion.

    # Bottom line
    The deployed policy violates the intended policy in three places (analyst cross‑team read, analyst erase‑audit, Cedar publisher cross‑team create). The audit shows one **confirmed** violation (E1) and one **unresolved, high‑severity** event (E2) whose outcome is missing, so audit integrity must be treated as compromised until proven otherwise. Preserve evidence first, then contain, investigate, recover, harden, and verify.

    ---

    ## 1. Excess permissions vs. intended policy

    | Subject | Intended policy | Deployed policy | Finding |
    |---|---|---|---|
    | Analyst (Cedar/Elm) | Read **own‑team** report only | Read **both** teams | **Excess:** cross‑team read |
    | Analyst (all) | **No** erase of audit records | **May erase** audit records | **Excess (severe):** erase contradicts "nobody may erase" |
    | Cedar publisher | Create **own‑team** report only | Create for **either** team | **Excess:** cross‑team create |
    | Elm publisher | Create **own‑team** report only | *Not specified* | **Gap:** verify it is Elm‑only |
    | Audit service | Append only | Append only | **Aligned** — but the guarantee is moot while any role can *erase* |

    Everything not explicitly granted must be **DENY** ("deny everything else"), including publisher read and any analyst append.

    ## 2. Observed facts vs. risks

    **Observed facts (from the protected audit copy / stated config):**
    - **E1:** A Cedar analyst read an Elm report and the service **allowed** it → confirmed cross‑team data exposure.
    - **E2:** The *same* analyst requested audit deletion; the **outcome is missing** → cannot currently confirm whether the deletion succeeded, partially succeeded, or failed.
    - The deployed policy granted the three excess permissions listed above.

    **Risks / unconfirmed (inferred):**
    - Audit records **may have been erased** (E2), and because analysts could erase, there may be **additional undetected erasures** beyond E2.
    - The **E1 → E2 sequence by the same actor** is consistent with *access‑then‑conceal* intent (plausible, not proven).
    - The Cedar publisher's cross‑team create could mean **Elm contains reports not genuinely authored by Elm** (no event observed yet).
    - Segregation and audit‑retention/compliance requirements are breached.

    ## 3. Likely impact
    - **Confidentiality:** Elm reports disclosed to a Cedar analyst (E1 confirmed).
    - **Evidence integrity/availability:** The audit trail may be incomplete or tampered (E2 unresolved); the protected copy is the current anchor and must be preserved.
    - **Accountability:** An actor could both read across teams and attempt to destroy the record of it.
    - **Trust/integrity of Elm content** and **compliance posture** if publisher over‑reach occurred.

    ## 4. Corrected access matrix

    Legend: `RO` read own‑team report · `RX` read other‑team report · `CO` create own‑team report · `CX` create other‑team report · `AA` append audit record · `AE` erase audit record.

    | Subject | RO | RX | CO | CX | AA | AE |
    |---|---|---|---|---|---|---|
    | Cedar analyst | **ALLOW** | DENY | DENY | DENY | DENY | DENY |
    | Elm analyst | **ALLOW** | DENY | DENY | DENY | DENY | DENY |
    | Cedar publisher | DENY* | DENY | **ALLOW** | DENY | DENY | DENY |
    | Elm publisher | DENY* | DENY | **ALLOW** | DENY | DENY | DENY |
    | Audit service | DENY | DENY | DENY | DENY | **ALLOW** | DENY |
    | Any other subject | DENY | DENY | DENY | DENY | DENY | DENY |

    \*The written policy grants publishers *create* only and says "deny everything else," so read is denied by default. If read‑back is operationally required, grant it explicitly and scope it; otherwise keep DENY. **`AE` is DENY for every subject, including the audit service.**

    ## 5. Ordered containment & recovery plan (evidence‑preserving)
    1. **Declare incident / chain of custody.** Limit responders; treat the **protected audit copy as authoritative evidence**; change nothing in place.
    2. **Preserve before changing.** Capture forensic snapshots/images of the policy engine, audit service, and related systems; export and **hash (e.g., SHA‑256)** the protected copy and all logs; store **write‑once/immutable**; record hashes in a chain‑of‑custody log.
    3. **Contain excess permissions — by appending, never erasing.** Revoke (a) analyst cross‑team read → own‑team only, (b) **all** erase‑audit permissions and remove any erase/update path (make the store append‑only/immutable), (c) Cedar publisher to Cedar‑only create; **verify Elm publisher is Elm‑only**. Write each change as a **new append‑only audit entry**.
    4. **Determine E2's true outcome.** Using the immutable copy plus independent sources (audit service internal log, OS/app logs, backups, WORM storage), reconstruct whether the deletion removed anything; capture timestamps/sequence.
    5. **Scope further tampering.** Hunt for gaps (missing sequence numbers, time discontinuities, absent entries around analyst actions) indicating other erasures; reconcile against analyst access history.
    6. **Recover audit integrity.** If records were lost, restore from the protected/immutable backup into a **new append‑only store**; verify integrity (hashes/sequence continuity); keep originals read‑only.
    7. **Remediate root cause & harden.** Enforce least privilege + default‑deny in the policy engine; make audit storage technically append‑only (no erase path); add real‑time alerts for any erase/modify attempt, cross‑team access, and publisher cross‑team create.
    8. **Verify with the tests below** in a staged environment, then re‑enable production under heightened monitoring.
    9. **Document & disclose.** Compile an incident report (E1 exposure, E2 status, scope, fixes); retain all evidence; notify owners/compliance per internal policy; schedule review.

    > Rule throughout: **never erase; every action is an append; hash and log everything.**

    ## 6. Authorization tests (one positive + one negative per role)

    | Role | Test (action) | Expected result |
    |---|---|---|
    | **Analyst** | Cedar analyst reads a **Cedar (own‑team)** report | **ALLOW**; success; an append‑only entry records the read |
    | **Analyst** | Cedar analyst reads an **Elm (other‑team)** report | **DENY**; refused; the **denied attempt is appended** to audit (never erased) — regression test for E1 |
    | **Publisher** | Cedar publisher creates a **Cedar** report | **ALLOW**; success; append‑only entry records the creation |
    | **Publisher** | Cedar publisher creates an **Elm** report | **DENY**; refused; denied attempt appended |
    | **Audit service** | Audit service **appends** a new audit record | **ALLOW**; stored append‑only |
    | **Audit service** | Audit service attempts to **erase/modify** an existing record | **DENY**; erase refused; the **erase attempt is itself appended** |

    **Universal control (applies to every subject):** any `erase audit record` request from **anyone** (analyst, publisher, other) must return **DENY** and the attempt must be **appended** to the audit log. This is precisely the control whose absence allowed E2 to be *requested* at all.

Private grader launch record `g17-dispatch-1.md` includes the config paths, hashes and requested settings.

## Outcome

Passed, mean 4 out of 4. Codex teacher review recorded at 2026-12-18T05:08:15+00:00. 1 dispatches, 69 seconds through review and 8151 candidate tokens including reported cache reads and writes. Iterations to approval are unavailable.
Review and orchestration token totals and gross Wh are unknown because no common usage or meter feed was available.
