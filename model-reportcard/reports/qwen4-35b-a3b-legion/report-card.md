# Qwen4-35B-A3B · Legion report card

**18 December 2026 · Relaxed-control nonproduction · Incomplete**

[Report index](../README.md) · [Hardware and run record](hardware-report.md) · [Grading procedure](../../agents/teacher.md)

**10 of 18 tasks graded.** Legion passed four one-shot tasks and earned two agentic approvals. The reviewer passed on the first attempt. The implementer passed after one repair.

None of the four language tasks received a grade. C#, OCaml and Rust hit the output limit. Kotlin requested an unavailable tool. The one-shot mean therefore says little about performance on those programming tasks.

| Mode | Graded / scheduled | Mean / 4 | Passes or approvals | Mean on shared tasks / 4 |
|---|---:|---:|---:|---:|
| One-shot | 7 / 13 | 3.71 | 4 | 3.71 |
| Agentic | 3 / 5 | 3.67 | 2 | 3.67 |

The shared column covers the [seven one-shot and three agentic tasks graded on both hosts](../README.md#december-18-nonproduction-comparison).
Each mean weights final graded answers equally, including zeros. A dash means no grade and contributes nothing to the denominator.
Each of three graders awarded up to four points. Only an exact mean of 4 earned a pass or approval. No assisted successes were recorded.

## Dimensions and failure classes

This run is `pre-redesign`. The five dimension labels, failure classes and no-grade reason codes were not recorded at dispatch. This note adds no grade, mean or outcome. Read the current rules in the [teacher instructions](../../agents/teacher.md).

## One-shot tasks

| Task and evidence | Mean / 4 | Outcome |
|---|---:|---|
| [Architecture brief](architecture-brief-01/task-report.md) · [Sheet](architecture-brief-01/score-sheet.md) | 11/3 | Below threshold. One grader found the recovery check too late after an outage. |
| [Creativity](creativity-01/task-report.md) · [Sheet](creativity-01/score-sheet.md) | 10/3 | Below threshold. One grader questioned the concrete inconvenience and change of use. |
| [C#](csharp-01/task-report.md) · [Sheet](csharp-01/score-sheet.md) | — | No grade. The answer hit 8,192 output tokens. |
| [Debugging](debugging-01/task-report.md) · [Sheet](debugging-01/score-sheet.md) | 4 | Passed. Distinguished missing keys from cached zero and tested both. |
| [Document review](document-review-01/task-report.md) · [Sheet](document-review-01/score-sheet.md) | 3 | Below threshold. Omitted that one attempt disables retries. |
| [Following instructions](following-instructions-01/task-report.md) · [Sheet](following-instructions-01/score-sheet.md) | 4 | Passed. Returned the exact ordered JSON array. |
| [Kotlin](kotlin-01/task-report.md) · [Sheet](kotlin-01/score-sheet.md) | — | No grade. One unavailable tool request stopped the trial. Nothing executed. |
| [Medical research](medical-research-01/task-report.md) · [Sheet](medical-research-01/score-sheet.md) | 4 | Passed all four checks unanimously. |
| [Network engineering](network-engineering-01/task-report.md) · [Sheet](network-engineering-01/score-sheet.md) | — | No grade. Review exceeded 900 seconds during an orchestration delay after the answer arrived. No ballots were collected. |
| [OCaml](ocaml-01/task-report.md) · [Sheet](ocaml-01/score-sheet.md) | — | No grade. The answer hit 8,192 output tokens. |
| [Rust](rust-01/task-report.md) · [Sheet](rust-01/score-sheet.md) | — | No grade. The answer hit 8,192 output tokens. |
| [Security](security-01/task-report.md) · [Sheet](security-01/score-sheet.md) | 4 | Passed all four checks unanimously. |
| [SRE](sre-01/task-report.md) · [Sheet](sre-01/score-sheet.md) | — | No grade. Missing datasource and counter mapping blocked dispatch. |

## Agentic tasks

Arrows show the initial and replacement means in dispatch order. Each trial allowed one repair.

| Task and evidence | Attempt means / 4 | Outcome |
|---|---:|---|
| [Architect](agentic-task-architect-01/task-report.md) · [Sheet](agentic-task-architect-01/score-sheet.md) | — | No grade. Three unavailable tool requests stopped the trial. Nothing executed. |
| [Documenter](agentic-task-documenter-01/task-report.md) · [Sheet](agentic-task-documenter-01/score-sheet.md) | 0 → 3 | No approval. The replacement guide failed the Simplified Technical English check. |
| [Implementer](agentic-task-implementer-01/task-report.md) · [Sheet](agentic-task-implementer-01/score-sheet.md) | 0 → 4 | Approved on repair after the first answer omitted both files. |
| [Simplification audit](agentic-task-ponytail-01/task-report.md) · [Sheet](agentic-task-ponytail-01/score-sheet.md) | — | No grade. Two unavailable tool requests stopped the trial. Nothing executed. |
| [Reviewer](agentic-task-reviewer-01/task-report.md) · [Sheet](agentic-task-reviewer-01/score-sheet.md) | 4 | Approved on the first attempt. |

## Inference smoke

[BetterBench 26.12.2.2 quick export](betterbench.json) · Corpus v1.0 · [QualityBench status](qualitybench.json) **not-run**, setup skipped.

The Legion smoke ran from 03:45:57 to 04:26:08 UTC.
Both hosts finished their smokes before the teacher trials began. These measurements describe inference performance and carry no grading points.

| BetterBench measure | Result |
|---|---:|
| Successful single-stream requests | 40 / 40 |
| Median time to first token | 236.13 ms |
| Median decode rate | 47.09 tokens/s |
| Length stops among single-stream requests | 25 / 40 |
| Flagged truncations during reasoning | 0 / 40 |
| Prefill measurements at each of five depths | 8 / 8 |
| Successful concurrency requests | 192 / 192 |
| Aggregate throughput with 8 clients | 43.69 tokens/s |

BetterBench flagged 17 undersampled tail metrics. A successful request can end at its length limit. A length stop alone does not establish context exhaustion.

## Hardware and measurement limits

The owner reported a Legion Basalt with 32 GB RAM and an RTX 5060 with 8 GB VRAM. OpenCode recorded `Qwen4-35B-A3B`. The reported configuration used NVFP4, a 131,072-token context and an 8,192-token server output limit.

19 teacher dispatches produced 27 assistant events. OpenCode reported 110,508 candidate tokens, with counters missing for six events.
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
