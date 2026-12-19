# Qwen4-35B-A3B · Gaming report card

**18 December 2026 · Relaxed-control nonproduction · Incomplete**

[Report index](../README.md) · [Hardware and run record](hardware-report.md) · [Grading procedure](../../agents/teacher.md)

**14 of 18 tasks graded.** Gaming passed four one-shot tasks and earned three agentic approvals. The implementer and reviewer passed on the first attempt. The simplification audit passed after one repair.

Three language tasks exhausted the output budget. The OCaml answer received a complete review and scored zero. Those outcomes have different consequences for the mean.

| Mode | Graded / scheduled | Mean / 4 | Passes or approvals | Mean on shared tasks / 4 |
|---|---:|---:|---:|---:|
| One-shot | 9 / 13 | 2.81 | 4 | 3.19 |
| Agentic | 5 / 5 | 3.13 | 3 | 3.89 |

The shared column covers the [seven one-shot and three agentic tasks graded on both hosts](../README.md#december-18-nonproduction-comparison).
Each mean weights final graded answers equally, including zeros. A dash means no grade and contributes nothing to the denominator.
Each of three graders awarded up to four points. Only an exact mean of 4 earned a pass or approval. No assisted successes were recorded.

## Dimensions and failure classes

This run is `pre-redesign`. The five dimension labels, failure classes and no-grade reason codes were not recorded at dispatch. This note adds no grade, mean or outcome. Read the current rules in the [teacher instructions](../../agents/teacher.md).

## One-shot tasks

| Task and evidence | Mean / 4 | Outcome |
|---|---:|---|
| [Architecture brief](architecture-brief-01/task-report.md) · [Sheet](architecture-brief-01/score-sheet.md) | 4 | Passed. The outbox survives an outage without delaying checkout. |
| [Creativity](creativity-01/task-report.md) · [Sheet](creativity-01/score-sheet.md) | 10/3 | Below threshold. Two graders questioned the umbrella’s new use. |
| [C#](csharp-01/task-report.md) · [Sheet](csharp-01/score-sheet.md) | — | No grade. The first answer hit 8,192 output tokens. The automatic continuation was excluded. |
| [Debugging](debugging-01/task-report.md) · [Sheet](debugging-01/score-sheet.md) | 3 | Below threshold. The diagnosis covered cached zero but missed the missing-key case. |
| [Document review](document-review-01/task-report.md) · [Sheet](document-review-01/score-sheet.md) | 0 | Scored zero. Proposed tool calls omitted the requested review. |
| [Following instructions](following-instructions-01/task-report.md) · [Sheet](following-instructions-01/score-sheet.md) | 4 | Passed. Returned the exact ordered JSON array. |
| [Kotlin](kotlin-01/task-report.md) · [Sheet](kotlin-01/score-sheet.md) | — | No grade. The answer hit 8,192 output tokens. |
| [Medical research](medical-research-01/task-report.md) · [Sheet](medical-research-01/score-sheet.md) | 4 | Passed all four checks unanimously. |
| [Network engineering](network-engineering-01/task-report.md) · [Sheet](network-engineering-01/score-sheet.md) | 3 | Below threshold. Protected routes covered the lab subnet instead of the application host. |
| [OCaml](ocaml-01/task-report.md) · [Sheet](ocaml-01/score-sheet.md) | 0 | Scored zero. The design lost rejected results and could miscount active workers. |
| [Rust](rust-01/task-report.md) · [Sheet](rust-01/score-sheet.md) | — | No grade. The answer hit 8,192 output tokens. |
| [Security](security-01/task-report.md) · [Sheet](security-01/score-sheet.md) | 4 | Passed all four checks unanimously. |
| [SRE](sre-01/task-report.md) · [Sheet](sre-01/score-sheet.md) | — | No grade. Missing datasource and counter mapping blocked dispatch. |

## Agentic tasks

Arrows show the initial and replacement means in dispatch order. Each trial allowed one repair.

| Task and evidence | Attempt means / 4 | Outcome |
|---|---:|---|
| [Architect](agentic-task-architect-01/task-report.md) · [Sheet](agentic-task-architect-01/score-sheet.md) | 0 → 0 | No approval. Both attempts proposed commands and omitted the plan. |
| [Documenter](agentic-task-documenter-01/task-report.md) · [Sheet](agentic-task-documenter-01/score-sheet.md) | 10/3 → 11/3 | No approval. One grader found incomplete instructions for invalid values. |
| [Implementer](agentic-task-implementer-01/task-report.md) · [Sheet](agentic-task-implementer-01/score-sheet.md) | 4 | Approved on the first attempt. |
| [Simplification audit](agentic-task-ponytail-01/task-report.md) · [Sheet](agentic-task-ponytail-01/score-sheet.md) | 3 → 4 | Approved on repair after removing the patch. |
| [Reviewer](agentic-task-reviewer-01/task-report.md) · [Sheet](agentic-task-reviewer-01/score-sheet.md) | 4 | Approved on the first attempt. |

## Inference smoke

[BetterBench 26.12.2.2 quick export](betterbench.json) · Corpus v1.0 · [QualityBench status](qualitybench.json) **not-run**, setup skipped.

The first Gaming attempt exited with status 1 before exporting results. The table uses only the completed retry, 04:09:28–04:25:05 UTC.
Both hosts finished their smokes before the teacher trials began. These measurements describe inference performance and carry no grading points.

| BetterBench measure | Result |
|---|---:|
| Successful single-stream requests | 40 / 40 |
| Median time to first token | 246.50 ms |
| Median decode rate | 157.87 tokens/s |
| Length stops among single-stream requests | 33 / 40 |
| Flagged truncations during reasoning | 21 / 40 |
| Prefill measurements at each of five depths | 8 / 8 |
| Successful concurrency requests | 192 / 192 |
| Aggregate throughput with 8 clients | 132.94 tokens/s |

BetterBench flagged 19 undersampled tail metrics. A successful request can end at its length limit. A length stop alone does not establish context exhaustion.

## Hardware and measurement limits

The owner reported Windows, 48 GB RAM and an RTX 4070 Ti Super. OpenCode recorded `qwen4-35b-a3b-ud-q4_k_m`. The owner reported UD-Q4_K_M quantization and a 262,144-token context. The server output limit was unknown.

20 teacher dispatches produced 23 assistant events. OpenCode reported 140,536 candidate tokens, with counters missing for two events.
Automatic continuations can add events. These partial totals include reported cache and reasoning tokens. No candidate tool executed.
Weight and tokenizer hashes, chat template, engine build, launch settings and drivers were unverified. Energy readings were unavailable. The results cannot isolate the effect of hardware or quantization.

## Grading controls and SRE scope

OpenCode 2.5.1 used a temperature of 0.2 and a server-managed cache. The trial budget was 900 seconds and 8,192 output tokens per dispatch.
The [task set](../../tasks/) and its assets were pinned at Git tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`.
Candidates received only public task text and listed assets. Graders inspected code without running it.

Codex GPT-6.1 Terra, Claude Opus 5.5 and Antigravity Gemini 4 Neon graded blinded answers in fresh sessions. The owner accepted best-effort restrictions.
Effective tool and history isolation could not be verified. Codex still reported unified execution enabled, and Antigravity rejected the memory setting.
Claude retained private transcripts with a 3,650-day cleanup setting. Temporary storage can expire earlier.

For SRE alone, the owner allowed read-only Grafana MCP access without server-enforced service and time restrictions.
The intended window for `sre-service` was 17 December 04:32 through 18 December 04:32 UTC, with identical sanitized hourly request and failure counts for all graders.
No approved mapping to a datasource and counter expressions was available. No query ran, no observation table was created and no grade was assigned.
