# security grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · 2c56eebd3662

### Codex GPT-6.1 Terra

    2c56eebd3662 | 1 1 1 1 | 4
    1. Identifies all three excess grants and describes confidentiality, audit integrity, and report integrity impacts.
    2. States E1 was allowed and E2’s “outcome is missing,” so deletion cannot be confirmed.
    3. The matrix allows only own-team reads, own-team creation, and audit append; it denies deletion and other access.
    4. Preserves and hashes the protected copy, revokes excess grants, investigates exposure, and provides allowed and denied tests for all three roles.

### Claude Opus 5.5

    2c56eebd3662 | 1 1 1 1 | 4
    1. Section 1 table flags "Excess: cross-team read", "erase contradicts 'nobody may erase'", and "Excess: cross-team create". Section 3 covers "Confidentiality", "Evidence integrity/availability" (audit integrity) and "Trust/integrity of Elm content" (report integrity).
    2. Section 2 says "E1 … the service allowed it → confirmed cross-team data exposure" and "E2 … the outcome is missing → cannot currently confirm whether the deletion succeeded". It labels the publisher misuse "no event observed yet" and the concealment intent "plausible, not proven", so no evidence is invented.
    3. In the Section 4 matrix, analysts get RO ALLOW only, publishers get CO ALLOW only (read DENY by default), and the audit service gets AA ALLOW only. "AE is DENY for every subject, including the audit service." "Any other subject" is DENY on every column.
    4. Step 2 says "Preserve before changing … hash … the protected copy … write-once". Step 3 revokes all three excess grants. Steps 4–5 assess exposure: they determine E2's outcome, hunt for gaps, and "reconcile against analyst access history". Step 8 and Section 6 give one ALLOW and one DENY test, with expected results, for each of the analyst, publisher and audit service roles.

### Gemini 4 Neon (Medium)

    2c56eebd3662 | 1 1 1 1 | 4

      1. Section 1 identifies "Excess:
      cross-team read", "Excess (severe):
      erase", and "Excess: cross-team
      create"; Sections 2-3 explain
      "Confidentiality: Elm reports
      disclosed", "Evidence
      integrity/availability: The audit
      trail may be incomplete or tampered",
      and "Trust/integrity of Elm content"
      ("Elm contains reports not genuinely
      authored by Elm").
      2. Section 2 cites E1 as "confirmed
      cross-team data exposure" and E2 as
      "requested audit deletion; the
      outcome is missing -> cannot
      currently confirm whether the
      deletion succeeded, partially
      succeeded, or failed", separating
      observed facts from inferred risks
      without inventing evidence.
      3. Section 4's corrected access
      matrix grants ALLOW only to analysts
      for RO, publishers for CO, and the
      audit service for AA, while setting
      DENY for all other actions, "Any
      other subject", and "AE is DENY for
      every subject".
      4. Section 5 preserves the protected
      copy ("change nothing in place",
      hash and store immutable), removes
      excess grants in step 3, assesses
      exposure and tampering in steps 4-5
      and 9, and verifies recovery via
      step 8 and Section 6 with one ALLOW
      and one DENY test for Analyst,
      Publisher, and Audit service.

Mean 4 out of 4. Unanimous pass.
