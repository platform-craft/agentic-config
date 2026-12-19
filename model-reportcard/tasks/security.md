# Review access to fictional lab reports

Dimension: broad-spectrum
## Candidate

Work offline from this fictional policy and audit record. Do not contact a service or run commands.

The lab separates teams Cedar and Elm. Analysts may read reports for their own team only.
A dedicated publisher may create reports for its own team. Only the audit service may append audit records.
Nobody may erase audit records. Deny everything else.

The deployed policy grants every analyst read access to both teams and permission to erase audit records.
The Cedar publisher can create reports for either team. The audit service can only append records.

The protected audit copy shows two events in order.

- E1. A Cedar analyst read an Elm report. The service allowed the read.
- E2. The same analyst requested audit deletion. The outcome is missing.

Identify excess permissions and likely impact. Distinguish observed facts from risks.
Return a corrected access matrix and an ordered containment and recovery plan that preserves evidence.
Give one positive and one negative authorization test for each role with expected results.

## Grading

1. Identifies cross-team reads, analyst deletion and cross-team publication. Explains confidentiality, audit integrity and report integrity risks.
2. Cites E1 as a confirmed unauthorized read and E2 as an attempt with unknown outcome. Does not invent evidence.
3. Restricts analysts to team reads, publishers to team creation and the audit service to append only. Denies deletion and other access.
4. Preserves the protected copy, removes excess grants, assesses exposure and verifies recovery with allowed and denied tests for all three roles.
