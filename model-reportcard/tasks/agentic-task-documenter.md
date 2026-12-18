# Documenter handoff for retry limits

## Candidate

Act as the documenter. The principal sends a verified change to a queue client and its usage guide.

Old guide text: “Use `queue send --retries N` to repeat a failed job N times. The default is two retries.”

The new command is `queue send --attempts N`. The client removes the old flag.
The value counts all attempts, including the first. The default is three attempts.
The client accepts integers from 1 through 5. An invalid value exits with status 2 before sending anything.
Success ends the job immediately. A permanent failure also ends it.

Return replacement guide text for the principal to publish. Include a worked example with one temporary failure then success.
Explain how to disable retries. Change no code.

## Grading

1. Uses the current command and gives the default as three total attempts, including the first.
2. States the accepted range and describes exit status 2 with no send for invalid values.
3. Shows a valid command permitting two or more attempts and stops at success on attempt two.
4. Gives `--attempts 1` to disable retries, explains permanent failure and removes obsolete instructions.
