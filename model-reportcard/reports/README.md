# Model reports

Use the [teacher instructions](../agents/teacher.md) to grade a model on the [task set](../tasks/).
Each row links one run to its evidence.

| Model and revision | Run (UTC) | Task revision | Teacher and graders | Report card and hardware | One-shot mean / 4 (graded/scheduled) | Agentic mean / 4 (graded/scheduled) | Autonomous one-shot passes | Autonomous agentic approvals | Assisted successes | Dimensions | Failure classes / no-grade reasons | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Qwen4-35B-A3B · gaming · UD-Q4_K_M · revision unknown | 2026-12-18 03:45:57 | `f4cd92cbcd180dc8bfac858e286ddea1162eeecb` | Codex, Claude, agy | [Report card](qwen4-35b-a3b-gaming/report-card.md) · [Hardware](qwen4-35b-a3b-gaming/hardware-report.md) | 2.81 (9/13) | 3.13 (5/5) | 4 | 3 | 0 | pre-redesign | pre-redesign | Incomplete · relaxed-control nonproduction · pre-redesign |
| Qwen4-35B-A3B · legion · NVFP4 · revision unknown | 2026-12-18 03:45:57 | `f4cd92cbcd180dc8bfac858e286ddea1162eeecb` | Codex, Claude, agy | [Report card](qwen4-35b-a3b-legion/report-card.md) · [Hardware](qwen4-35b-a3b-legion/hardware-report.md) | 3.71 (7/13) | 3.67 (3/5) | 4 | 2 | 0 | pre-redesign | pre-redesign | Incomplete · relaxed-control nonproduction · pre-redesign |

New runs record the dimension and the failure class with each trial. Use the neutral fields in the [task report](_template/task-report.md) and the [score sheet](_template/score-sheet.md). The two rows above are `pre-redesign`. Their numbers stay as recorded.

## December 18 nonproduction comparison

The two hosts completed different tasks. The table below includes only tasks with complete grades on both hosts.

| Shared tasks | Gaming mean / 4 | Legion mean / 4 |
|---|---|---|
| 7 one-shot tasks | 3.19 | 3.71 |
| 3 agentic tasks | 3.89 | 3.67 |

The largest difference was document review. [Gaming](qwen4-35b-a3b-gaming/document-review-01/score-sheet.md) scored 0 and [Legion](qwen4-35b-a3b-legion/document-review-01/score-sheet.md) scored 3.
Both hosts earned unanimous approval on the implementer and reviewer tasks.

All trials used relaxed grader controls. Codex, Claude and Antigravity graded independently. Complete tool and history isolation could not be verified.

BetterBench quick results are separate smoke checks in each hardware report. QualityBench was skipped.

| Host | Graded | Dispatches including repairs | Output limit | Unavailable tools | Review timeout | SRE blocked |
|---|---|---|---|---|---|---|
| gaming | 14/18 | 20 | 3 | 0 | 0 | 1 |
| legion | 10/18 | 19 | 3 | 3 | 1 | 1 |

Neither SRE trial had the required datasource and aggregate query mapping. No metrics were queried.
The Legion network review timed out during an orchestration delay. No model failure was assigned.

## Add a run

1. Create `reports/{model}/` for the first run. Use a new `reports/{model}/{run}/` for each later run.
   For example, use `reports/sample/`, then `reports/sample/20261217-02/`.
   Use only lowercase ASCII letters, digits and internal hyphens. Never use a provider path or overwrite a run.
   Copy only the hardware report and three benchmark files from [the template](_template/) into the run directory.
2. Start a row above and link its [hardware report](_template/hardware-report.md) in the new directory.
   List all planned trials in its schedule before the first dispatch.
   For each trial, copy [task-report.md](_template/task-report.md) and [score-sheet.md](_template/score-sheet.md) together into a new trial subdirectory.
   Use the task name and a repeat number, such as `rust-01`. Link each task report from the schedule.
3. Keep the benchmark files beside the hardware report. The templates indicate no execution.
   Replace them only with verified, sanitized exports from the same configuration. Exclude active content and external resources from HTML.
4. Update the row after each trial. Give counts over scheduled trials in each mode.
   Separate assisted passes from assisted approvals. Use `n/a` for an empty mode.
   Mark the run incomplete for missing trials, missing grades, blocks or infrastructure failures.
   Link reruns separately and keep the original evidence.
5. Average final trial means separately for each mode. Give each graded trial equal weight, including failures.
   Include a trial only if its last dispatch has three valid ballots.
   Show graded and scheduled counts even when the mean is unavailable. Use `n/a` when no trial has a grade.
   Never compare runs with different task revisions or grader rosters.

Keep blocked SRE trials in the scheduled count. Omit sensitive metrics and endpoint details from the index.
Compare SRE grades or means that include SRE only for identical UTC windows and identical authorized, sanitized observation tables.

## External benchmarks

Wait for the user's exact approved call site before any live run.
Use the teacher tasks for the first run. You can add a separate BetterBench `run` smoke test with `--quick`.
Skip QualityBench and its setup for the first run. Keep benchmark results separate from teacher grades.

Use the [default development shell](../../flake.nix). Shell entry starts neither setup nor benchmarks.
Set `BETTERBENCH_HOME` and `QUALITYBENCH_HOME` to private directories outside the checkout for each run.

For a later approved QualityBench run, run `qualitybench setup` manually once per cache.
Setup uses Git and uv. Supply Docker or Podman for code tasks.
The flake does not pin the external harness environments, datasets or container image that setup downloads.

Stage raw files in a private directory outside the checkout. Use these relative paths there.
For later runs, insert `{run}/` after `{model}/` in both paths.

| Tool | Output option | Adjacent files |
|---|---|---|
| BetterBench | `--out model-reportcard/reports/{model}/betterbench.json` | `betterbench.html` |
| QualityBench | `--out model-reportcard/reports/{model}/qualitybench.json` | `qualitybench.html` and private per-item data in `qualitybench.qb/` |

Keep the entire `.qb/` directory private. Remove secrets, endpoint details and raw prompts from exports.
Both tools generate HTML with scripts. Publish only sanitized JSON at the same relative paths in the checkout by default.
Include sanitized HTML only after you remove all scripts, other active content and external resources.
Keep the `not-run` placeholders for skipped benchmarks.
