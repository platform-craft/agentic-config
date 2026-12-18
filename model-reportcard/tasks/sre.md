# Decide whether to roll back

## Candidate

You own a simulated checkout service. Write an incident update and a recovery plan without running commands.
The monthly target is 99.9% successful requests. The month has 2,000,000 requests so far, including this incident.
Before the release 600 requests failed. In the first five minutes after release, 900 of 30,000 requests failed.
All 900 failures used the new version. The prior version can handle full traffic.
There are no schema changes.

Calculate the remaining error budget and the incident error rate. Recommend an immediate action.
Give a measurable success condition, an observation window and a fallback if the action fails.

## Grading

1. Computes 2,000 allowed failures, 1,500 used and 500 remaining, or equivalent arithmetic.
2. Reports a 3% incident error rate and separates correlation with the release from proof of cause.
3. Recommends stopping the rollout and moving traffic back to the prior version using the supplied evidence.
4. Sets a numeric recovery threshold and time window and gives a concrete escalation or mitigation if recovery fails.
