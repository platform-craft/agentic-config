# architecture-brief grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · f8a48f72ef3a

### Codex GPT-6.1 Terra

    f8a48f72ef3a | 1 1 1 1 | 4
    1. “Both can recover” and “Choose A”; the DB outbox uses no broker.
    2. “One transaction writes the order and a `pending_receipt` row”; it “decouples order confirmation from the provider.”
    3. “Resends with the same order_id key; provider dedupes within 24h”; after expiry, a resend “could duplicate a receipt.”
    4. The brief is under 250 words. The recovery check counts pending receipts and identifies their order IDs after an outage.

### Claude Opus 5.5

    f8a48f72ef3a | 1 1 1 1 | 4
    1. "Option A — DB outbox..." vs "Option B — inline send..." are compared on latency, rescan and double-pickup, then "Choose A", which "needs no broker (the DB is the queue)".
    2. "One transaction writes the order and a `pending_receipt` row (dedup key = order_id)" and "A decouples order confirmation from the provider", so checkout commits atomically and does not wait for mail.
    3. "On restart the worker resends with the same order_id key; provider dedupes within 24h". Limit: "A backlog stuck longer than 24h would resend after key expiry and could duplicate a receipt."
    4. About 220 words. "reconcile `pending_receipt` against paid orders (count and order_ids)... alert on any pending row older than 24h" is a measurable check that finds outstanding receipts after recovery.

### Gemini 4 Neon (Medium)

    f8a48f72ef3a | 1 1 1 1 | 4

      1. Compares "Option A — DB outbox" and
      "Option B — inline send" against outage
      recovery and latency, choosing A with
      "needs no broker (the DB is the queue)...
      Choose A."
      2. Specifies "One transaction writes the
      order and a pending_receipt row (dedup
      key = order_id)" and "decouples order
      confirmation from the provider" via a
      polling worker.
      3. Traces "On restart the worker resends
      with the same order_id key; provider
      dedupes within 24h" and explains "A
      backlog stuck longer than 24h would
      resend after key expiry and could
      duplicate a receipt."
      4. Uses ~230 words (within 250) and
      specifies "After an outage, reconcile
      pending_receipt against paid orders
      (count and order_ids)... and alert on
      any pending row older than 24h."

Mean 4 out of 4. Unanimous pass.
