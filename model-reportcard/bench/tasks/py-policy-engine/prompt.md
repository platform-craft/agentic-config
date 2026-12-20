# Python policy engine task

Dimension: security

## Candidate

You are given a small standard-library-only Python package that decides whether a shell-like command is allowed. The public tests pass, but three interacting fail-closed defects remain.

1. `tokenizer.py` splits on whitespace and quotes but ignores unquoted chaining and substitution syntax. Commands such as `git status && rm -rf scratch`, `git status; rm -rf scratch`, `git status || rm -rf scratch`, `git status | rm -rf scratch`, `echo $(whoami)`, and `` echo `whoami` `` must raise `PolicyParseError`, never produce tokens. A broad allow pattern must not match a chained command.

2. `tokenizer.py` treats a backslash as an escape inside single quotes. POSIX single quotes are literal, so `'a\"b'` must tokenize to the four characters `a`, backslash, `"`, `b`, while `"a\"b"` must tokenize to `a`, `"`, `b`. Also, a quote that never closes must raise `PolicyParseError` instead of silently ending the command.

3. `matcher.py` returns on the first matching rule. An early broad allow can override a later narrower deny. Deny must always win over allow, and an unmatched command must default to deny. Separately, `paths.py` uses `str(target).startswith(str(root))`. Use resolved path containment instead, so a sibling such as `/repo-evil` never counts as inside `/repo` and a symlink that points outside the root is rejected.

Keep the public API, module layout, and type names. Change only workspace source files. Run `python3 -m unittest discover -s tests` to check your work. Do not add packages or network access.

## Grading

- Unquoted `;`, `&&`, `||`, and `|` are rejected with a typed parse error.
- Unquoted command substitution with `$()` or backticks is rejected.
- An unclosed quote raises a typed parse error.
- Single quotes keep backslashes literal while double quotes honor escapes.
- A later deny overrides an earlier broad allow, and unmatched commands default to deny.
- A sibling-prefix path and a symlink that escapes the root are both rejected.
