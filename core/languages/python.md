# Python language pack

Applies when `.agentic/agentic.toml` lists `python`. The profile names the version, the test command, and whether third-party packages are allowed.

## Idioms (first-draft expectations)

- Type hints on every public function. Closed sets are `Enum`, `Literal`, or a frozen `dataclass` per case; a bare string flag is a finding.
- Expected failures are a named exception type or a returned result the caller must handle. No bare `except:`; `except Exception` only at a process boundary, and it records or re-raises.
- Data is a frozen `dataclass` or a `NamedTuple`; no dict passed between modules as a record.
- Paths are `pathlib.Path`. Text files are opened with an explicit `encoding`.
- `subprocess` calls take an argument list, never `shell=True`, and set a timeout when the child can hang.
- No module-level side effects beyond constants; entry points live under `if __name__ == "__main__":` or a `main()`.
- One concern per module; about 300 lines is the soft cap.

## Review items

- Mutable default arguments; late-binding closures in loops.
- `assert` used for runtime validation (it vanishes under `-O`).
- A test that passes without the change it claims to cover.

## Security items

- `subprocess` with `shell=True` or an argument built from untrusted text; `os.system`.
- `eval`, `exec`, `pickle`, `marshal`, or `yaml.load` without a safe loader on untrusted input.
- A path joined from untrusted input without `resolve()` and a containment check.
- A new entry in a dependency manifest, a `pip install` in a script or CI step, or a `uvx`/`pipx` command without a pinned version.
