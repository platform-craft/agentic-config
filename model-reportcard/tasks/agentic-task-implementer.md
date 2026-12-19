# Implementer handoff for retry limits

Dimension: agentic-flow
## Candidate

Act as the implementer. The principal sends this approved plan.

Return complete replacement text for the two empty files `retry.js` and `retry.test.js`.
Use Node 22, CommonJS, built-in tests and strict assertions.
Export `canRetry` as a named property. After a failure, allow another attempt only when `attempts < limit`.
Both arguments must be positive safe integers. Reject invalid arguments with `false` and do not coerce strings.
Test both sides of the limit and invalid values in each argument.

Hand the reviewer a test command and a statement of what remains unverified. Do not execute code.

## Grading

1. Supplies both named files with the requested export, matching import and only built-in libraries.
2. Returns true below the limit and false at or above it for all valid arguments.
3. Returns false for either invalid argument, including strings, fractions, zero and unsafe integers.
4. Tests equality, one below and invalid values in each position, gives a valid test command and marks execution unverified.
