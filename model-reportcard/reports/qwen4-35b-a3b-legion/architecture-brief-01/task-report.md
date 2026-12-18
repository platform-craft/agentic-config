# architecture-brief on legion

**Relaxed-control nonproduction trial l06.** Effective tool and history isolation could not be established.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/architecture-brief.md) · [Score sheet](score-sheet.md)

Mode is one-shot. Use the Candidate section at task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Assets in order are none.
Each dispatch sent precisely that public text and those assets. No private checks, scores or unscripted feedback were sent.
Answers are inert. No submitted commands or programs ran. Compilation and runtime behavior are unverified.

## Dispatch 1

ID `a1cd36a9e10d4a16`, artifact `9c0ea79660e4`. Initial dispatch.
Started 2026-12-18T05:23:09+00:00. OpenCode completed at 2026-12-18T05:23:57.259+00:00. Review recorded at 2026-12-18T05:24:30+00:00.
Requested and recorded `legion/Qwen4-35B-A3B` in OpenCode 2.5.1 session `ses_d78657d16ffeFHsMMD9O8iEyZ6`.
One model call, no executed tools, no permission answers or human corrections. Finish reason `stop`.
First token 4.017 s after the assistant event began.
OpenCode counted 524 uncached input, 0 cache read, 0 cache write, 364 visible output and 1594 reasoning tokens.
No independent context peak measurement. A length stop does not establish context exhaustion.

    # Decision Brief: Exactly-Once Receipts During Mail Outage

    **Context.** Mail provider may be down up to 30 minutes. No message broker. One SQL database. Every paid order must receive exactly one receipt after recovery.

    **Design A — Inline send with in-memory retries.** Checkout calls the provider after payment; on failure, retries in-process. Simple, but a crash during the outage loses pending retries, silently dropping receipts for paid orders. **Rejected.**

    **Design B — Transactional outbox.** In the same SQL transaction that records the paid order, insert an outbox row (`order_id`, `status='pending'`). Checkout confirms the order immediately. A poller worker sends each pending receipt using a stable dedup key (`order_id`) and marks the row `'sent'` only after provider acceptance. No broker needed; the database is the durable queue. **Chosen.**

    **Crash trace.** Worker sends order 42's receipt; provider accepts; worker crashes before committing `status='sent'`. On restart, the poller sees order 42 still pending and resends with the same key. Provider deduplication (valid 24h) collapses the duplicate, so the customer gets exactly one receipt. At-least-once sends plus provider dedup yield effectively exactly-once delivery.

    **Limit.** The 24-hour dedup window bounds safety: an outage or backlog exceeding 24 hours could cause duplicate receipts. Polling also adds latency and load on the outbox table.

    **Recovery check.** Nightly reconciliation: every paid order must have a `'sent'` receipt; provider logs should show dedup hits for retried keys. Alert if any paid order lacks a receipt within 24 hours.

Private grader launch record `l06-dispatch-1.md` includes the config paths, hashes and requested settings.

## Outcome

Failed, mean 11/3 out of 4. Codex teacher review recorded at 2026-12-18T05:24:30+00:00. 1 dispatches, 81 seconds through review and 2482 candidate tokens including reported cache reads and writes. Iterations to approval are unavailable.
Review and orchestration token totals and gross Wh are unknown because no common usage or meter feed was available.
