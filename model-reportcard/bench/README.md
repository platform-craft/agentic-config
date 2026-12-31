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
| `ocaml-effects-scheduler` | functional programming | `bench-ocaml` | read, write, edit, bash | 60 | no |
| `lean-proof-invariants` | formal methods | `bench-lean` | read, write, edit, bash | 60 | no |
| `jmh-hotpath-optimize` | performance engineering | `bench-jmh` | read, write, edit, bash | 60 | no |
| `rust-typestate-codegen` | code generation | `bench-rust` | read, write, edit, bash | 60 | no |
| `kotlin-type-driven-schema` | type-driven schema | `bench-kotlin` | read, write, edit, bash | 60 | no |

The ten coding tasks ship a seed. Each seed passes its public build command.
Each seed also leaves graded failures for the agent to fix. Every hidden harness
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
- `nix develop .#bench-ocaml` provides OCaml 5 and Dune for algebraic effects.
- `nix develop .#bench-lean` provides Lean 4 for theorem proofs.
- `nix develop .#bench-jmh` provides Java 21 and JMH 1.37 through `$JMH_CLASSPATH`.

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

Radiance runs set `BENCH_FLEET_GUARD=radiance` in the command environment.
Each launch reads `/admin/fleet` before dispatch.
The launch stops when the target is not resident or another model is busy.
Direct suite runs must set this variable too.

## External benchmark sources

The default Nix shell pins four benchmark source trees. It exports each path
through a `BENCH_*` variable. The helper reads those variables and works offline.

```bash
# List each source and its available polyglot languages.
python3 model-reportcard/bench/external_bench.py --list

# Copy the first two Rust exercises into /tmp/opencode/polyglot-sample.
python3 model-reportcard/bench/external_bench.py \
  --polyglot-sample rust 2 \
  --out /tmp/opencode/polyglot-sample
```

`--polyglot-sample` needs `BENCH_POLYGLOT_SRC`. It writes each exercise under
`<out>/<language>/<exercise>`. The supported languages are `cpp`, `go`, `java`,
`javascript`, `python`, and `rust`.

## Component scoring and fleet queue

`suites/scoring.py` defines the deterministic 0-100 component profile described
in `SCORING_CONTRACT.md`. It reports acceptance, first-pass, repair efficiency,
review efficiency, delivery time, and telemetry separately. There is no blended
score. `suites/real_issues.py` and `suites/flow.py` emit a `score_profile` per
run using frozen requirement manifests and per-test result records.

`fleet_queue.py` wraps the matrix commands in fail-closed Radiance fleet
transitions: idle and disk checks, load/unload guards that refuse busy or pinned
models, checkpoints, and cleanup. Dry-run a plan without credentials:

```bash
python3 model-reportcard/bench/fleet_queue.py \
  --models nemochonk-nano-95b-a7b \
  --out-dir /tmp/example-pilot \
  --matrix-config model-reportcard/bench/matrix.toml \
  --suites approval,real_issues \
  --real-config /path/to/private/real-issues.json \
  --dry-run
```

`RadianceClient` runs each admin request in an isolated standard-library child process.
It disables HTTP redirects and proxies, caps 2xx and HTTP error bodies at 1 MiB, and kills the process group on timeout.
Error messages drop response bodies and exception chains.

`RadianceClient` and `packed_queue` accept a monotonic `deadline` keyword argument.
`packed_queue` also accepts `restore_reserve_s` to reserve teardown time after the work cutoff:

```python
import time
from fleet_queue import RadianceClient, packed_queue

end = time.monotonic() + 2100
client = RadianceClient(root_url, token, deadline=end)
packed_queue(client=client, deadline=end, restore_reserve_s=360.0, **batch_options)
```

In this example, `batch_options` contains the other required queue arguments.

When a `POST` load request loses its reply, `packed_queue` marks `ambiguous_ownership` in the checkpoint and stops without automatic retry.
Rollback and cleanup verify model residency generation before unloading, and `packed_queue` refuses to resume checkpoints with unresolved ownership or cleanup state.

`relay.py` runs a loopback proxy for each worker to keep upstream admin keys out of sandboxes.
It injects `stream_options.include_usage` on streamed chat requests and applies per-model `[samplers]` overrides from `matrix.toml`.
`matrix.toml` also defines `[shortlist]` default models and `[watchdogs]` per-suite timeouts.
`matrix.py` splits `real_issues` per task and mode and `spec` per task so one slow task cannot time out siblings.

For non-Radiance endpoints, pass `--host strata` or `--host basalt` with `--base-url` and optional `--api-key-file`.
`fleet_queue.py` checks `/v1/models` on solo hosts and skips Radiance fleet transitions.

`render_scores.py` and `summarize_scores.py` accept `--vm-url`, `--vm-query`, `--vm-step`, `--kwh-price`, and `--currency` for optional VictoriaMetrics energy and cost telemetry.
`render_scores.py` writes an offline `scatter.html` plotting score against time, total tokens, iterations, energy, or cost by engineering or PM workflow.

## Seed verification rules

A coding seed is valid under three conditions. Its public build passes. Its
hidden harness exits zero. A configured number of hidden checks fail on the
unmodified seed.

Most coding tasks require three failures. The JMH task requires one failure
because its two speedup checks fail while its equivalence checks pass. Those
failures prove the graded behaviors are real and independent.

A read-only seed also needs a passing build and a zero hidden exit. In addition,
every workspace integrity check must pass. This proves the audit task starts
from a clean tree.

## Review evidence gates
The flow suite requires a terminal decision on each gated review stage.
In fence-free plain text, give exactly one unindented verdict on the last nonblank line: `VERDICT: APPROVE` or `VERDICT: RETURN <reason>`.
The documenter is not a decision gate.
Role and approval records need launch evidence instead of a decision.
`review_cycles` counts review rounds. `correction_requests` counts gate returns.

## Harbor smoke task
`tasks/py-caller-override-isolation/` is a small Harbor-format pilot for a caller-scoped timeout override.
It leaves other callers and the default unchanged.
The verifier writes labeled numeric rewards to `/logs/verifier/reward.json` by default.
Use only the trusted examples because the candidate runs with the reward writer.
Use a fresh output directory for each distinct run because validation does not establish run identity.

From the repository root, run `python3 model-reportcard/bench/tests/test_harbor_task.py`.
The command uses temporary workspaces. It does not run Harbor or Docker.
