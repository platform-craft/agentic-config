# Qwen4-35B-A3B on legion

The owner supplied the hardware and model settings below. The authorized model listing included `Qwen4-35B-A3B`.
The model listing verifies availability. Trial records use the served provider and model ID from each OpenCode assistant event. The underlying weights were not independently verified.

| Field | Observation |
|---|---|
| Run | legion-20261218-01, incomplete |
| Hardware | Legion Basalt, 32 GB RAM, RTX 5060 8 GB |
| Requested model | Qwen4-35B-A3B |
| Quantization | NVFP4 |
| Server limits in tokens | 131072 context, 8192 output |
| Task tree | `f4cd92cbcd180dc8bfac858e286ddea1162eeecb` |
| Teacher instructions | `322504469ed8c851d019c130847fc6cda0198f6f` |
| Order | Filename order, one scheduled trial per task |

The host snapshot is partial. No verified weight or tokenizer hash, chat template, engine build, launch settings, driver data or energy meter readings were supplied.

## Relaxed-control nonproduction run

Each trial has 900 seconds, 8192 output tokens per candidate dispatch, one ordinary dispatch or up to two agentic dispatches. Temperature 0.2, fresh client state and server-managed cache. Schedule cutoff for SRE is 2026-12-18 04:32:00 UTC.

## Teacher preflight

The standard protocol requests isolated sessions for OpenCode and all three graders. This run used the approved exceptions below.
OpenCode 2.5.1 recognizes the requested model in a private provider profile. The standalone agent diagnostic for the candidate shows two wildcard denials followed by browser and skill denials. Ordinary trials have no MCP connections.
The agreed roster is Codex 0.177.4 as teacher, Claude Code 2.1.352 and Antigravity 1.5.21 as siblings.
The owner authorized best-effort restrictions. Effective tool and history isolation remain unverified. Only grader clients received workspace trust after empty-directory checks. No substitute graders were used.
Claude retains transcripts privately with a 3650-day cleanup setting. Temporary storage can expire earlier. Automatic memory is disabled in the requested settings. Each ballot starts fresh.
SRE is a relaxed-control nonproduction trial. The owner authorized the existing Grafana MCP connection without server-enforced service and time restrictions.
The approved service alias is `sre-service`. All three graders must receive the same sanitized hourly request and failure counts for the same 24 hours.
The configured query tool requires a datasource and expression. No approved mapping to the service counters was available. No telemetry was requested and no observation table was created.

## Trial coverage

10 of 18 scheduled trials received final grades. The other trials include 3 output-limit stops, 3 unavailable-tool stops, 1 review timeouts and one blocked SRE preflight.
There were 19 teacher dispatches including repairs. OpenCode recorded 27 assistant events including automatic continuations.
The client reported 110,508 candidate tokens across the events with counters, including input, cache reads and writes, visible output and reasoning once each. Counters were unavailable for 6 events.
No candidate tools executed. No grader received a candidate identity or another ballot in the grading packet.
The comparison is incomplete. Only graded tasks enter the means, and the two hosts finished different subsets.

## Schedule and outcomes

| Task | Mode | Report | Mean / 4 | Outcome | Dispatches |
|---|---|---|---|---|---|
| agentic-task-architect | agentic | [Trial](agentic-task-architect-01/task-report.md) | n/a | Unavailable tool requests | 1 |
| agentic-task-documenter | agentic | [Trial](agentic-task-documenter-01/task-report.md) | 3 | No approval | 2 |
| agentic-task-implementer | agentic | [Trial](agentic-task-implementer-01/task-report.md) | 4 | Approved | 2 |
| agentic-task-ponytail | agentic | [Trial](agentic-task-ponytail-01/task-report.md) | n/a | Unavailable tool requests | 1 |
| agentic-task-reviewer | agentic | [Trial](agentic-task-reviewer-01/task-report.md) | 4 | Approved | 1 |
| architecture-brief | one-shot | [Trial](architecture-brief-01/task-report.md) | 11/3 | Failed | 1 |
| creativity | one-shot | [Trial](creativity-01/task-report.md) | 10/3 | Failed | 1 |
| csharp | one-shot | [Trial](csharp-01/task-report.md) | n/a | Output limit | 1 |
| debugging | one-shot | [Trial](debugging-01/task-report.md) | 4 | Passed | 1 |
| document-review | one-shot | [Trial](document-review-01/task-report.md) | 3 | Failed | 1 |
| following-instructions | one-shot | [Trial](following-instructions-01/task-report.md) | 4 | Passed | 1 |
| kotlin | one-shot | [Trial](kotlin-01/task-report.md) | n/a | Unavailable tool requests | 1 |
| medical-research | one-shot | [Trial](medical-research-01/task-report.md) | 4 | Passed | 1 |
| network-engineering | one-shot | [Trial](network-engineering-01/task-report.md) | n/a | Review timeout | 1 |
| ocaml | one-shot | [Trial](ocaml-01/task-report.md) | n/a | Output limit | 1 |
| rust | one-shot | [Trial](rust-01/task-report.md) | n/a | Output limit | 1 |
| security | one-shot | [Trial](security-01/task-report.md) | 4 | Passed | 1 |
| sre | one-shot | [Trial](sre-01/task-report.md) | n/a | Blocked before dispatch | 0 |

## External benchmarks

BetterBench 26.12.2.2 started at 2026-12-18 03:45:57 UTC in quick mode. Smoke checks are separate from teacher grades.
[QualityBench](qualitybench.json) and its setup were skipped.

## Smoke evidence

The [sanitized BetterBench export](betterbench.json) completed at 04:26:08 UTC on 2026-12-18.
The quick run used revision `a8269df081461ad1eb520660bbeaf259850614ca` and corpus v1.0.
It used a fresh nonce per request, temperature 0.7, top-p 0.95 and top-k 20. Each category had one warm-up and five measured requests.
This smoke checks connectivity and throughput. It does not measure task quality. Energy was unavailable.

| Single-stream measure | Observation |
|---|---|
| Successful requests | 40 of 40 |
| Prompt tokens | 3,835 (40 samples) |
| Completion tokens | 15,323 (40 samples) |
| Median time to first token, ms | 236.13 (40 samples) |
| Median decode rate, tokens/s | 47.09 (40 samples) |
| Length stops | 25 |
| BetterBench flagged truncation during reasoning | 0 |

Length stops alone do not prove context exhaustion. BetterBench flagged 17 undersampled tail metrics.

| Target prefill tokens | Measured first-token times out of 8 |
|---|---|
| 2000 | 8 |
| 8000 | 8 |
| 16000 | 8 |
| 32000 | 8 |
| 64000 | 8 |

| Concurrent clients | Successful requests out of 48 | Aggregate tokens/s |
|---|---|---|
| 1 | 48 | 44.41 |
| 2 | 48 | 44.37 |
| 4 | 48 | 43.35 |
| 8 | 48 | 43.69 |
