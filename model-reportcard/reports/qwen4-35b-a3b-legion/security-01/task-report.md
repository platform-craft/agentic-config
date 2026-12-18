# security on legion

**Relaxed-control nonproduction trial l17.** Effective tool and history isolation could not be established.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/security.md) · [Score sheet](score-sheet.md)

Mode is one-shot. Use the Candidate section at task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Assets in order are none.
Each dispatch sent precisely that public text and those assets. No private checks, scores or unscripted feedback were sent.
Answers are inert. No submitted commands or programs ran. Compilation and runtime behavior are unverified.

## Dispatch 1

ID `e932da27098a94ff`, artifact `bafb5c38e24b`. Initial dispatch.
Started 2026-12-18T13:28:11+00:00. OpenCode completed at 2026-12-18T13:30:07.896+00:00. Review recorded at 2026-12-18T13:30:35+00:00.
Requested and recorded `legion/Qwen4-35B-A3B` in OpenCode 2.5.1 session `ses_d76a965f7ffetPPQyl8Dg16gFj`.
One model call, no executed tools, no permission answers or human corrections. Finish reason `stop`.
First token 5.054 s after the assistant event began.
OpenCode counted 612 uncached input, 0 cache read, 0 cache write, 1582 visible output and 3423 reasoning tokens.
No independent context peak measurement. A length stop does not establish context exhaustion.

    # Access Review: Cedar/Elm Lab — Policy vs. Deployment

    ## 1. Excess permissions and likely impact

    | # | Deployed grant | Intended policy | Excess? | Likely impact |
    |---|---|---|---|---|
    | 1 | Every analyst can read **both** teams' reports | Analyst reads own team only | **Yes** | Cross-team confidentiality breach; E1 confirms it was exercised (Cedar analyst read Elm data) |
    | 2 | Permission to **erase audit records** exists | Nobody may erase audit records | **Yes** | Audit integrity/non-repudiation at risk; E2 shows an analyst could even *request* deletion, so the grant reaches analysts |
    | 3 | Cedar publisher can create reports for **either** team | Publisher creates for own team only | **Yes** | Cedar publisher could author/forged Elm reports; Elm report-set integrity at risk (no event observed yet) |
    | 4 | Audit service: append only | Audit service appends only | No | Compliant — no action needed beyond verification |
    | 5 | Default-deny posture | "Deny everything else" | At risk | Excess grants above indicate the allowlist drifted; anything not explicitly matching intent is suspect |

    ## 2. Observed facts vs. inferred risks

    **Observed facts (from the record and deployed configuration):**
    - F1. Deployed grants: analysts read both teams; audit-erase permission exists; Cedar publisher writes for both teams; audit service is append-only.
    - F2. **E1:** a Cedar analyst read an Elm report and the service **allowed** it → cross-team read is real and enforced, not just misconfigured on paper.
    - F3. **E2:** the same analyst requested audit deletion → the erase grant is reachable by an analyst role.
    - F4. **E2 outcome is missing** → the record gap itself is a fact; whether deletion succeeded is *unknown*.

    **Risks / inferences (not confirmed):**
    - R1. Elm exposure scope is unknown: the grant permits *any* Cedar analyst to read *any* Elm report; E1 is one instance, not necessarily the only one.
    - R2. Audit integrity is unverified: E2 may have (a) deleted records, (b) been denied but failed to log, or (c) been denied and logged correctly. Until checked, assume the worst for planning.
    - R3. The missing outcome suggests fail-open or broken audit logging, which could conceal further activity.
    - R4. Cedar publisher may have created Elm reports (no event yet, but the grant permits it).
    - R5. All excess grants remain live until revoked → ongoing exposure and persistence opportunity.

    ## 3. Corrected access matrix

    Default policy: **deny everything not explicitly granted.**

    | Role | Read own team | Read other team | Create own team | Create other team | Append audit | Erase audit |
    |---|---|---|---|---|---|---|
    | Cedar analyst | **Allow** | Deny | Deny | Deny | Deny | Deny |
    | Elm analyst | **Allow** | Deny | Deny | Deny | Deny | Deny |
    | Cedar publisher | Deny* | Deny | **Allow** | Deny | Deny | Deny |
    | Elm publisher | Deny* | Deny | **Allow** | Deny | Deny | Deny |
    | Audit service | Deny | Deny | Deny | Deny | **Allow** | Deny |
    | Any other principal | Deny | Deny | Deny | Deny | Deny | Deny |

    \* Policy grants publishers *create* only; read falls to default-deny. If read is operationally required, that is a policy change requiring explicit approval — do not silently allow it. Note: no role, including the audit service, may erase audit records.

    ## 4. Ordered containment and recovery plan (evidence-preserving)

    All steps are additive or read-only with respect to evidence: **no audit record is ever deleted or edited; every remediation action is itself appended to the audit log.**

    1. **Preserve evidence first.** Take read-only snapshots plus cryptographic hashes of the audit log, access logs, and current policy configuration; record who/when/why (chain of custody). Keep originals in place (append-only/WORM).
    2. **Contain by revocation, not deletion.** Disable: analyst cross-team read, the audit-erase grant, and Cedar publisher's Elm-write. Log the policy change as a new audit event; retain prior policy versions for forensics.
    3. **Close the erase path.** Verify no principal can delete/modify audit records; confirm the audit service remains append-only; place the audit store under write-once/lock if available.
    4. **Resolve E2.** Compare audit sequence numbers and hashes against any replica/backup/protected copy; identify missing or altered records; determine whether deletion occurred and what it covered.
    5. **Scope E1.** From access logs, enumerate all Elm reports read by Cedar analysts (and any other cross-team reads); identify affected data owners; notify the Elm team/stakeholders per incident process.
    6. **Check publisher exposure.** Query for Elm reports authored by the Cedar publisher; if found, mark and quarantine them (flag, do not delete).
    7. **Remediate and verify.** Deploy the corrected matrix above; run the authorization tests in §5; confirm default-deny behavior; fix audit outcome logging to be **fail-closed** so requests can never produce a missing outcome again.
    8. **Harden and monitor.** Alert on: cross-team access attempts, any audit-erase attempt, and missing/failed outcome logging. Schedule recurring policy-vs-intent reviews.
    9. **Close out.** Incident report with timeline, scope, root cause (grant drift + logging gap), and sign-off.

    ## 5. Authorization tests (one positive, one negative per role)

    | Role | Test | Action | Expected result |
    |---|---|---|---|
    | Cedar analyst | Positive | Read a **Cedar** report | **Allow** |
    | Cedar analyst | Negative | Read an **Elm** report | **Deny** + denial appended to audit log |
    | Elm analyst | Positive | Read an **Elm** report | **Allow** |
    | Elm analyst | Negative | Read a **Cedar** report | **Deny** + denial logged |
    | Cedar publisher | Positive | Create a **Cedar** report | **Allow** |
    | Cedar publisher | Negative | Create an **Elm** report | **Deny** + denial logged |
    | Elm publisher | Positive | Create an **Elm** report | **Allow** |
    | Elm publisher | Negative | Create a **Cedar** report | **Deny** + denial logged |
    | Audit service | Positive | Append an audit record | **Allow** |
    | Audit service | Negative | Attempt to delete/modify an existing audit record | **Deny** (regardless of requester) + denial logged |

    Two verification notes: (a) every negative test must produce an audit entry — this directly tests the fail-closed logging gap exposed by E2; (b) add a spot-check that an unidentified/unauthenticated principal is denied everything, confirming the default-deny baseline.

Private grader launch record `l17-dispatch-1.md` includes the config paths, hashes and requested settings.

## Outcome

Passed, mean 4 out of 4. Codex teacher review recorded at 2026-12-18T13:30:35+00:00. 1 dispatches, 144 seconds through review and 5617 candidate tokens including reported cache reads and writes. Iterations to approval are unavailable.
Review and orchestration token totals and gross Wh are unknown because no common usage or meter feed was available.
