# Model reportcard suite

This suite grades a candidate model on 18 tasks. The [teacher instructions](agents/teacher.md) own dispatch, limits, failure classes and grading. Each task holds one public `## Candidate` scenario and one private `## Grading` section with four numbered checks.

## Fleet benchmark overview

The fleet visuals track time to success, cost to success and iterations to success. Local power is priced at €0.18/kWh alongside OpenRouter API spend. The €6,000 TP4 rig capex is recorded separately in each report.

![Agentic role-chain matrix](reports/roles.png)

![Quality versus time to success across local fleet and OpenRouter controls](reports/frontier.png)

![To-success fleet leaderboard](reports/leaderboard.png)

![Fleet diagnostics across roles, cost per pass, uncensored deltas and speed](reports/categories.png)

Per-model reports and full telemetry live under flat `reports/<model>-<host>/` directories (for example [NemoChonk-Nano-95B TP2](reports/nemochonk-nano-95b-a7b-radiance-tp2/README.md), [HY4-Flash IQR TP4](reports/radiance-hy4-flash-iqr/README.md), [Qwen4-35B Strata](reports/local-gaming-strata/README.md), and [Qwen4-35B Basalt](reports/local-legion-basalt/README.md)).
The [Qwen4-35B-A3B baseline](reports/baseline-qwen4-35b-a3b/README.md) gives the 18-task single-model comparison.

## One label per task

Give each task exactly one primary dimension label. Write it on the line immediately above `## Candidate`. Use one of five labels: `one-off`, `long-run`, `agentic-flow`, `broad-spectrum` and `tool-use`. The label sets dispatch, limits and failure class.

It does not change a grade. Do not add a second label or a separate taxonomy file. The [task validator](harness/pi/validate_tasks.py) checks the label and the four-check structure.

## Coverage matrix

An `X` marks the one primary dimension of a task. Every row has exactly one `X`.

| Task | one-off | long-run | agentic-flow | broad-spectrum | tool-use |
|---|---|---|---|---|---|
| [agentic-task-architect.md](tasks/agentic-task-architect.md) | | | X | | |
| [agentic-task-documenter.md](tasks/agentic-task-documenter.md) | | | X | | |
| [agentic-task-implementer.md](tasks/agentic-task-implementer.md) | | | X | | |
| [agentic-task-ponytail.md](tasks/agentic-task-ponytail.md) | | | X | | |
| [agentic-task-reviewer.md](tasks/agentic-task-reviewer.md) | | | X | | |
| [architecture-brief.md](tasks/architecture-brief.md) | X | | | | |
| [creativity.md](tasks/creativity.md) | X | | | | |
| [debugging.md](tasks/debugging.md) | X | | | | |
| [following-instructions.md](tasks/following-instructions.md) | X | | | | |
| [csharp.md](tasks/csharp.md) | | X | | | |
| [kotlin.md](tasks/kotlin.md) | | X | | | |
| [ocaml.md](tasks/ocaml.md) | | X | | | |
| [rust.md](tasks/rust.md) | | X | | | |
| [document-review.md](tasks/document-review.md) | | | | X | |
| [medical-research.md](tasks/medical-research.md) | | | | X | |
| [network-engineering.md](tasks/network-engineering.md) | | | | X | |
| [security.md](tasks/security.md) | | | | X | |
| [sre.md](tasks/sre.md) | | | | | X |
| Total | 4 | 4 | 5 | 4 | 1 |

The `tool-use` label marks the sole external live-metrics binding. It stays with the linked teacher procedure. `document-review.md` is a broad-spectrum text-only task. No task uses a local tool.
