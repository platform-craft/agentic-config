# architecture-brief grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · 9c0ea79660e4

### Codex GPT-6.1 Terra

    9c0ea79660e4 | 1 1 1 1 | 4
    1. Compares “Inline send with in-memory retries” against “Transactional outbox,” choosing the latter with “No broker needed.”
    2. “In the same SQL transaction that records the paid order, insert an outbox row”; “Checkout confirms the order immediately.”
    3. The worker “resends with the same key”; the brief says the “24-hour dedup window bounds safety.”
    4. The brief is under 250 words and says: “Alert if any paid order lacks a receipt within 24 hours.”

### Claude Opus 5.5

    9c0ea79660e4 | 1 1 1 0 | 3
    1. Met: compares "Design A — Inline send with in-memory retries" (rejected because "a crash during the outage loses pending retries") with "Design B — Transactional outbox" (chosen, "No broker needed; the database is the durable queue").
    2. Met: "In the same SQL transaction that records the paid order, insert an outbox row (order_id, status='pending'). Checkout confirms the order immediately."
    3. Met: "the poller sees order 42 still pending and resends with the same key. Provider deduplication (valid 24h) collapses the duplicate", plus the limit "an outage or backlog exceeding 24 hours could cause duplicate receipts."
    4. Not met: the brief is about 233 words, which is within the limit, but the recovery check is "Nightly reconciliation... Alert if any paid order lacks a receipt within 24 hours." It is not tied to the provider's return, so it could miss outstanding receipts after a 30-minute outage for up to a day. Its threshold also matches the end of the dedup window.

### Gemini 4 Neon (Medium)

    9c0ea79660e4 | 1 1 1 1 | 4

      1. Compares "Design A — Inline send with
      in-memory retries" (rejected because "a
      crash during the outage loses pending
      retries") against "Design B —
      Transactional outbox" (chosen, noting
      "No broker needed; the database is the
      durable queue").
      2. States "In the same SQL transaction
      that records the paid order, insert an
      outbox row (order_id, status='pending').
      Checkout confirms the order immediately.
      "
      3. Traces order 42's crash before
      committing status='sent', resending
      "with the same key" (order_id), and
      explains "The 24-hour dedup window
      bounds safety: an outage or backlog
      exceeding 24 hours could cause duplicate
      receipts."
      4. Uses 239 words (at most 250) and
      specifies a measurable check: "Nightly
      reconciliation: every paid order must
      have a 'sent' receipt... Alert if any
      paid order lacks a receipt within 24
      hours."

Mean 11/3 out of 4. No unanimous pass.
