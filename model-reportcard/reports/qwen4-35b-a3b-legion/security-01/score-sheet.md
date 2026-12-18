# security grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · bafb5c38e24b

### Codex GPT-6.1 Terra

    bafb5c38e24b | 1 1 1 1 | 4
    1. Identifies all three excess grants and their risks: “Cross-team confidentiality breach,” “Audit integrity/non-repudiation at risk,” and “Elm report-set integrity at risk.”
    2. States E1 was allowed and that for E2 “whether deletion succeeded is unknown.”
    3. The corrected matrix permits team-only analyst reads, team-only publisher creation, and audit-service append; deletion and all other access are denied.
    4. Calls for preserving evidence, revoking excess grants, scoping reads and publisher activity, and running positive and negative tests for each role.

### Claude Opus 5.5

    bafb5c38e24b | 1 1 1 1 | 4
    1. Table §1 flags analysts reading both teams ("Cross-team confidentiality breach"), the erase grant reaching analysts ("Audit integrity/non-repudiation at risk") and the Cedar publisher creating for either team ("Elm report-set integrity at risk").
    2. F2: "E1: a Cedar analyst read an Elm report and the service allowed it"; F4: "E2 outcome is missing → ... whether deletion succeeded is unknown". R1–R5 are kept separate as "Risks / inferences (not confirmed)".
    3. In the §3 matrix, analysts may only "Read own team", publishers may only "Create own team", and the audit service may only "Append audit". Erase is Deny for every role, and the matrix is default-deny ("Any other principal" Deny all).
    4. Step 1 takes read-only snapshots and hashes of the audit log and keeps "originals in place". Step 2 revokes the three excess grants. Steps 4–6 compare against the "protected copy" and scope E1 and publisher exposure. §5 gives a positive and a negative test with expected Allow/Deny for the analyst, publisher and audit service roles.

### Gemini 4 Neon (Medium)

    bafb5c38e24b | 1 1 1 1 | 4

      1. Section 1 identifies cross-team
      analyst reads ("Cross-team
      confidentiality breach"), analyst-
      reachable audit deletion ("Audit
      integrity/non-repudiation at risk"), and
      Cedar publisher cross-team creation
      ("Elm report-set integrity at risk").
      2. Section 2 cites F2 ("E1: a Cedar
      analyst read an Elm report and the
      service allowed it") and F3/F4 ("E2: the
      same analyst requested audit deletion";
      "E2 outcome is missing... whether
      deletion succeeded is unknown"),
      separating unconfirmed inferences into
      Risks without inventing evidence.
      3. Section 3 sets default-deny ("deny
      everything not explicitly granted"),
      restricts analysts to "Read own team:
      Allow", publishers to "Create own team:
      Allow", and Audit service to "Append
      audit: Allow", while denying "Erase
      audit" and all other access.
      4. Section 4 preserves evidence
      ("Preserve evidence first... Keep
      originals in place"), revokes all excess
      grants (Steps 2-3, 7), assesses exposure
      for E2, E1, and publisher writes (Steps
      4-6), and verifies recovery via Section
      5 Allow/Deny tests for analysts,
      publishers, and the audit service.

Mean 4 out of 4. Unanimous pass.
