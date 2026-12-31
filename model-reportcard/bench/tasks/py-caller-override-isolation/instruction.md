# Caller-scoped timeout override

`src/configlib.py` has a default timeout of 30.
Implement `current_timeout()` and `use_timeout(x)` in that file.
Inside `use_timeout(x)`, `current_timeout()` returns `x` for that caller.
`default_timeout()` and other callers still see 30.
Nested overrides restore the outer value.

Concurrent callers never share an override.
Change only `src/configlib.py`, and do not add files.
