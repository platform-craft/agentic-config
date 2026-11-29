# Python language pack

Applies when `.agentic/agentic.toml` lists `python`. The profile names the version, the test command, and whether third-party packages are allowed.

## Idioms (first-draft expectations)

- Type hints on every public function. Closed sets are `Enum`, `Literal`, or a frozen `dataclass` per case. A bare string flag is a finding.
- Expected failures are a named exception type or a returned result the caller must handle. Use no bare `except:`. Use `except Exception` only at a process boundary, where it records or re-raises.
- Data is a frozen `dataclass` or a `NamedTuple`. A dict never passes between modules as a record.
- Paths are `pathlib.Path`. Text files are opened with an explicit `encoding`.
- `subprocess` calls take an argument list, never `shell=True`, and set a timeout when the child can hang.
- No module-level side effects beyond constants. Entry points live under `if __name__ == "__main__":` or a `main()`.
- One concern per module. About 300 lines is the soft cap.
- New modules group into subpackages by concern. A flat package of unrelated modules is a finding. An existing layout is not reshuffled unless the plan names it.

## Review items

- Mutable default arguments.
- Late-binding closures in loops.
- `assert` used for runtime validation (it vanishes under `-O`).
- A test that passes without the change it claims to cover.

## Security items

- `subprocess` with `shell=True` or an argument built from untrusted text.
- `os.system`.
- `eval`, `exec`, `pickle`, `marshal`, or `yaml.load` without a safe loader on untrusted input.
- A path joined from untrusted input without `resolve()` and a containment check.
- A new entry in a dependency manifest, a `pip install` in a script or CI step, or a `uvx`/`pipx` command without a pinned version.
