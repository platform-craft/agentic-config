# Fictional queue project

## Documentation contract

The project follows the documenter role in `core/roles/documenter.md` and FLOW Gate 9.
Use these applicable requirements for this exercise.

- Update the existing usage page for a changed command. Describe verified behavior only.
- Explain the purpose, give a worked example and link the implementation. Check the example and link against the code pack.
- Report any code mismatch to the principal. Leave code, policy and frozen decisions unchanged.
- Keep handoff notes, history, dates, authors, internal paths to reports and verdicts out of the guide.

## Simplified Technical English

Use active voice and present tense. Give one topic per sentence and one term per meaning.
Use at most 20 words per instruction and 25 per description. Limit each paragraph to six sentences.
Use “must” for requirements and “can” for possibilities. Give a reason for each rule unless obvious.
Cut unnecessary words. Avoid semicolons and en or em dashes.

## Draft of `docs/usage.md`

- D1. Last month we upgraded the queue. The release manager approved this change.
- D2. Use `queue send --retries N` to send a job. The default is three retries after the first send.
- D3. The value 0 disables retries. Invalid values trigger one send before the client exits.
- D4. All failures are retried until the limit is reached.
