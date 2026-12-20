# Agentic bench

Multi-file, synthetic benchmark tasks for Pi harness evaluation. Every task is a
self-contained micro-repository under `tasks/<name>/`. It contains:

- `task.json`: execution contract with Nix shell, tools, turn cap, and commands.
- `prompt.md`: the candidate-facing brief.
- `workspace/`: the seed repository given to the agent.
- `hidden/`: grader files injected only at evaluation time.

All tasks are sanitized synthetic fixtures. They hold no private paths, client
names, hostnames, or secrets. They need no network or package downloads. Each
language shell uses only its offline standard library or base toolchain.

## Tasks

| Task | Dimension | Nix shell | Tools | Max turns | Read-only |
| --- | --- | --- | --- | --- | --- |
| `kotlin-tx-dialect` | agentic-flow | `bench-kotlin` | read, write, edit, bash | 12 | no |
| `kotlin-model-router` | agentic-flow | `bench-kotlin` | read, write, edit, bash | 12 | no |
| `rust-reconciler` | agentic-flow | `bench-rust` | read, write, edit, bash | 12 | no |
| `csharp-feature-dag` | agentic-flow | `bench-dotnet` | read, write, edit, bash | 12 | no |
| `py-policy-engine` | security | `bench-python` | read, write, edit, bash | 12 | no |
| `readonly-adr-drift` | standards | `bench-python` | read, grep, find, ls, bash | 10 | yes |

The five coding tasks ship a seed. The seed passes its public build command. It
also leaves three interacting defects for the agent to fix. Their hidden harness
prints one `CHECK <name> PASS|FAIL [detail]` line per graded behavior. The
read-only audit task checks that the git tree stays clean. It also checks that
public tests stay untouched.

## Nix shells

The matching flake shell provides each task's toolchain. It is used for the
public build command and the hidden command.

- `nix develop .#bench-kotlin` provides `kotlinc` and a Java runtime.
- `nix develop .#bench-rust` provides offline Cargo and `rustc`.
- `nix develop .#bench-dotnet` provides the .NET 10 SDK. Telemetry is off and
  `HOME` is writable for offline builds.
- `nix develop .#bench-python` provides Python 3 and git, standard library only.

`bench.py` selects the shell from `task.json`. It invokes commands through a
non-login `bash -c`, so the flake PATH (for example `dotnet`) is preserved.

## Usage

From the repository root:

```bash
# Verify every seed without a live model: builds each seed, runs its hidden
# harness, and confirms the expected pass/fail pattern. Needs no --out/--model.
python3 model-reportcard/bench/bench.py --verify-seeds

# Run one task against a live Pi-compatible endpoint.
python3 model-reportcard/bench/bench.py \
  --task py-policy-engine \
  --out model-reportcard/bench/results \
  --base-url http://127.0.0.1:8080 \
  --model local-model

# Run every task in sequence.
python3 model-reportcard/bench/bench.py \
  --all \
  --out model-reportcard/bench/results \
  --base-url http://127.0.0.1:8080 \
  --model local-model
```

`--task`, `--all`, and `--verify-seeds` are mutually exclusive. Live runs also
accept `--max-turns` and `--max-tokens`. These override the task turn cap and
the default token budget.

## Seed verification rules

A coding seed is valid under three conditions. Its public build passes. Its
hidden harness exits zero. At least three hidden checks fail on the unmodified
seed. Those failures prove the defects are real and independently graded.

A read-only seed also needs a passing build and a zero hidden exit. In addition,
every workspace integrity check must pass. This proves the audit task starts
from a clean tree.
