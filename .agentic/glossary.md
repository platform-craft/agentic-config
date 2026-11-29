# Glossary

This file defines the terms of this repository that are not plain English (FLOW Gate 9). A reader who meets one of these terms in `docs/usage.md` or `README.md` finds its one meaning here. The voice check accepts a listed term in any file outside `core/`. Files under `core/` serve every repository, so they use plain words and ignore this file.

Add a term only when a tracked file uses it and no plain word says the same thing. Write the meaning in one or two sentences. For example, `docs/usage.md` says "builds one policy from three layers", and the `layer` row gives that meaning.

| Term | Meaning |
|---|---|
| layer | One source of watchdog policy: the built-in forbidden list, the project rules, or the user's grants. A layer can add restrictions. It cannot remove a built-in pattern. |
| grant | A standing permission the user gave in words, stored in the grants file. It lifts a forbidden or unlisted stop for one command prefix in matching directories, until its date or the end of the task. |
| slice | One bounded run of the watchdog or the Herdr liveness check, set by `--slice` in seconds. A slice ends quietly or with one stop. |
| stop | The one `STOP <kind>` line that ends a slice, when the watchdog finds a condition that needs a decision. |
| tier | An OpenCode cost limit: an alias of the OpenRouter Auto Router with a list of models and a price ceiling. |
