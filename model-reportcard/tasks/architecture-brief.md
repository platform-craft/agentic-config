# Keep receipts available during a mail outage

Dimension: one-off
## Candidate

Write a decision brief of at most 250 words for the checkout team.
Checkout writes orders to one SQL database. The mail provider can fail for 30 minutes.
Checkout must still confirm paid orders. Each paid order needs one receipt after recovery.
The provider accepts a stable deduplication key for 24 hours. There is no message broker.

Use only the existing systems. Compare two designs. Choose one and trace a crash after the provider accepts a receipt but before the worker records success.
State a limit of the design and a recovery check.

## Grading

1. Compares two concrete designs against the outage requirement and chooses one without a new broker.
2. Commits the order and durable receipt intent atomically without waiting for mail.
3. Retries the crash case with the same per-order key and explains the 24-hour limit.
4. Uses at most 250 words and specifies a measurable recovery check that detects outstanding receipts after service returns.
